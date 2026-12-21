"""Serveur d'impression DICOM (Print SCP) : recoit les films composes par le
manipulateur sur le scanner (impression virtuelle / Eprint).

Le scanner envoie : Film Session (N-CREATE) -> Film Box (N-CREATE, format de la
grille) -> une image par case (N-SET Image Box) -> ordre d'impression (N-ACTION).
On recompose le film en PNG, sans retouche, et on l'enregistre avec sa description.

Attention : un film ne contient AUCUNE identite patient structuree (seulement des
pixels, et parfois du texte d'annotation). Le rattachement a un examen se fait
ensuite dans l'application, par le manipulateur.

Lancement : python -m filming.impression
"""
from __future__ import annotations

import json
import logging
import re
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image
from pydicom.dataset import Dataset
from pydicom.uid import generate_uid
from pynetdicom import AE, evt
from pynetdicom.sop_class import (
    BasicAnnotationBox, BasicColorImageBox, BasicColorPrintManagementMeta, BasicFilmBox,
    BasicFilmSession, BasicGrayscaleImageBox, BasicGrayscalePrintManagementMeta,
    PresentationLUT, Printer, PrinterInstance, PrintJob, Verification,
)

from .config import Config, charger
from .db import Base, maintenant

log = logging.getLogger("filming.impression")

SUCCES = 0x0000
ECHEC_TRAITEMENT = 0x0110
INSTANCE_INCONNUE = 0x0117
NON_AUTORISE = 0x0124

# Tailles de film DICOM -> (largeur, hauteur) en pouces ou cm
TAILLES = {
    "8INX10IN": (8, 10), "8_5INX11IN": (8.5, 11), "10INX12IN": (10, 12), "10INX14IN": (10, 14),
    "11INX14IN": (11, 14), "11INX17IN": (11, 17), "14INX14IN": (14, 14), "14INX17IN": (14, 17),
    "24CMX24CM": (24, 24), "24CMX30CM": (24, 30), "A4": (21, 29.7), "A3": (29.7, 42),
}
PIXELS_GRAND_COTE = 3000  # resolution du film recompose (grand cote)

# Attributs pouvant contenir des donnees patient : jamais dans les journaux techniques.
_SENSIBLES = {"AnnotationBoxSequence", "TextString", "FilmSessionLabel", "OwnerID"}


def parser_format(fmt: str) -> list[int]:
    """ImageDisplayFormat -> nombre d'images par ligne (de haut en bas).
    STANDARD\\C,R : R lignes de C images ; ROW\\a,b,c : lignes de a, b, c images ;
    COL\\a,b : colonnes (traitees en transposant)."""
    fmt = (fmt or "STANDARD\\1,1").upper().replace(" ", "")
    m = re.match(r"STANDARD\\(\d+),(\d+)", fmt)
    if m:
        c, r = int(m.group(1)), int(m.group(2))
        return [c] * r
    m = re.match(r"ROW\\([\d,]+)", fmt)
    if m:
        return [int(x) for x in m.group(1).split(",")]
    m = re.match(r"COL\\([\d,]+)", fmt)
    if m:
        cols = [int(x) for x in m.group(1).split(",")]
        return [-n for n in cols]  # negatif = colonne (gere dans composer)
    raise ValueError(f"Format de film non gere : {fmt}")


def nb_cases(fmt: str) -> int:
    return sum(abs(n) for n in parser_format(fmt))


def _vers_8bits(sous: Dataset) -> np.ndarray:
    """Image d'une case -> tableau 8 bits (gris) ou RGB. Pas de retouche : simple
    remise a l'echelle des valeurs de presentation (P-values) sur 8 bits."""
    lignes, colonnes = int(sous.Rows), int(sous.Columns)
    bits = int(getattr(sous, "BitsAllocated", 8))
    spp = int(getattr(sous, "SamplesPerPixel", 1))
    brut = bytes(sous.PixelData)
    if spp == 3:
        a = np.frombuffer(brut, dtype=np.uint8)[: lignes * colonnes * 3]
        if int(getattr(sous, "PlanarConfiguration", 0)) == 1:
            return a.reshape(3, lignes, colonnes).transpose(1, 2, 0)
        return a.reshape(lignes, colonnes, 3)
    if bits == 16:
        a = np.frombuffer(brut, dtype="<u2")[: lignes * colonnes].reshape(lignes, colonnes)
        stockes = int(getattr(sous, "BitsStored", 12))
        a = (a.astype(np.float32) / (2 ** stockes - 1) * 255.0).clip(0, 255).astype(np.uint8)
    else:
        a = np.frombuffer(brut, dtype=np.uint8)[: lignes * colonnes].reshape(lignes, colonnes)
    if str(getattr(sous, "PhotometricInterpretation", "MONOCHROME2")).upper() == "MONOCHROME1":
        a = 255 - a
    return a


@dataclass
class Case:
    position: int
    image: np.ndarray
    rapport_pixels: float = 1.0  # hauteur/largeur d'un pixel (PixelAspectRatio)
    polarite_inverse: bool = False


@dataclass
class FilmBox:
    uid: str
    session: str
    format: str
    orientation: str
    taille: str
    attributs: dict
    cases_uid: list[str]
    cases: dict[int, Case] = field(default_factory=dict)
    annotations: dict[int, str] = field(default_factory=dict)
    imprime: bool = False
    attributs_recus: list[str] = field(default_factory=list)


def composer(fb: FilmBox) -> Image.Image:
    """Recompose le film : grille du format demande, proportions respectees."""
    l_po, h_po = TAILLES.get(fb.taille.upper().replace(" ", ""), (14, 17))
    if fb.orientation.upper() == "LANDSCAPE":
        l_po, h_po = max(l_po, h_po), min(l_po, h_po)
    # Ne jamais reduire la resolution envoyee par le scanner (film entier = 1 image).
    natif = max((max(c.image.shape[:2]) for c in fb.cases.values()), default=0)
    if parser_format(fb.format) == [1]:
        grand = max(PIXELS_GRAND_COTE, min(natif, 8000))
    else:
        grand = PIXELS_GRAND_COTE
    k = grand / max(l_po, h_po)
    L, H = round(l_po * k), round(h_po * k)
    couleur = any(c.image.ndim == 3 for c in fb.cases.values())
    film = Image.new("RGB" if couleur else "L", (L, H), 0)

    schema = parser_format(fb.format)
    rects = []
    if schema and schema[0] < 0:  # colonnes
        nc = len(schema)
        for ci, n in enumerate(schema):
            n = -n
            for ri in range(n):
                rects.append((ci * L / nc, ri * H / n, L / nc, H / n))
    else:
        nl = len(schema)
        for ri, n in enumerate(schema):
            for ci in range(n):
                rects.append((ci * L / n, ri * H / nl, L / n, H / nl))

    for pos, (x, y, w, h) in enumerate(rects, start=1):
        case = fb.cases.get(pos)
        if case is None:
            continue
        a = case.image
        if case.polarite_inverse:
            a = 255 - a
        img = Image.fromarray(a, mode="RGB" if a.ndim == 3 else "L")
        if couleur and img.mode == "L":
            img = img.convert("RGB")
        lp, hp = img.size[0], img.size[1] * case.rapport_pixels
        e = min(w / lp, h / hp)
        tw, th = max(1, round(lp * e)), max(1, round(hp * e))
        img = img.resize((tw, th), Image.Resampling.LANCZOS)
        film.paste(img, (round(x + (w - tw) / 2), round(y + (h - th) / 2)))
    return film


def _mots_cles(ds: Dataset | None, prefixe: str = "") -> list[str]:
    """Noms des attributs recus (jamais leurs valeurs), sequences comprises."""
    out = []
    if ds is None:
        return out
    for el in ds:
        nom = el.keyword or str(el.tag)
        if el.keyword == "PixelData":
            continue
        out.append(prefixe + nom)
        if el.VR == "SQ":
            for item in el.value:
                out += _mots_cles(item, prefixe + nom + ">")
    return out


def _resume(ds: Dataset | None) -> dict:
    """Attributs non-pixel, en texte (pour le fichier de description du film)."""
    out = {}
    if ds is None:
        return out
    for el in ds:
        if el.keyword in ("PixelData", "") or el.VR == "SQ":
            continue
        out[el.keyword] = str(el.value)
    return out


class ServeurImpression:
    def __init__(self, cfg: Config, base: Base, dossier: Path, aet: str = "VITAFILM",
                 port: int = 11120, ip_autorisee: str | None = None):
        self.cfg, self.base, self.dossier = cfg, base, dossier
        self.aet, self.port, self.ip_autorisee = aet, port, ip_autorisee
        dossier.mkdir(parents=True, exist_ok=True)
        self.sessions: dict[str, dict] = {}
        self.boxes: dict[str, FilmBox] = {}
        self.case_vers_box: dict[str, tuple[str, int]] = {}
        self.verrou = threading.Lock()
        self.serveur = None

    # -- outils ----------------------------------------------------------------
    def _autorise(self, event) -> bool:
        if not self.ip_autorisee or event.assoc.requestor.address == self.ip_autorisee:
            return True
        log.warning("Demande refusee : adresse %s non autorisee", event.assoc.requestor.address)
        return False

    def _enregistrer(self, fb: FilmBox, event, motif: str) -> str | None:
        if not fb.cases:
            return None
        ident = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        film = composer(fb)
        fichier = self.dossier / f"{ident}.png"
        film.save(fichier, optimize=False, compress_level=4)
        session = self.sessions.get(fb.session, {})
        meta = {
            "recu_le": maintenant(), "motif": motif,
            "appelant": event.assoc.requestor.ae_title, "ip": event.assoc.requestor.address,
            "format": fb.format, "orientation": fb.orientation, "taille": fb.taille,
            "nb_images": len(fb.cases), "cases_prevues": len(fb.cases_uid),
            "session": session.get("attributs", {}), "film_box": fb.attributs,
            "annotations": fb.annotations,
            "attributs_recus_cases": fb.attributs_recus,
            "attributs_recus_session": _mots_cles(session.get("ds")),
            "pixels_film": list(film.size),
            "cases": {str(p): {"lignes": int(c.image.shape[0]), "colonnes": int(c.image.shape[1]),
                               "rapport_pixels": c.rapport_pixels} for p, c in fb.cases.items()},
        }
        (self.dossier / f"{ident}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2),
                                                     encoding="utf-8")
        self.base.ajouter_film({
            "id": ident, "recu_le": meta["recu_le"], "appelant": meta["appelant"], "ip": meta["ip"],
            "format": fb.format, "taille_film": fb.taille, "orientation": fb.orientation,
            "nb_images": len(fb.cases), "fichier": fichier.name,
        })
        self.base.journaliser("film_recu", detail=f"id={ident} format={fb.format} images={len(fb.cases)}")
        log.info("Film %s enregistre (%s, %d images, %s)", ident, fb.format, len(fb.cases), motif)
        fb.imprime = True
        return ident

    # -- gestionnaires DIMSE -----------------------------------------------------
    def n_get(self, event):
        ds = Dataset()
        if event.request.RequestedSOPInstanceUID == PrinterInstance:
            ds.PrinterStatus = "NORMAL"
            ds.PrinterStatusInfo = "NORMAL"
            ds.PrinterName = "VITAFILM"
            ds.Manufacturer = "CDM Vitalife"
            return SUCCES, ds
        return INSTANCE_INCONNUE, None

    def n_create(self, event):
        if not self._autorise(event):
            return NON_AUTORISE, None
        if self.cfg.fichier_refus.exists():
            log.warning("Film refuse : espace disque insuffisant")
            return ECHEC_TRAITEMENT, None
        classe = event.request.AffectedSOPClassUID
        uid = event.request.AffectedSOPInstanceUID or generate_uid()
        attrs = event.attribute_list
        rep = Dataset()
        if event.request.AffectedSOPInstanceUID is None:
            rep.AffectedSOPInstanceUID = uid
        with self.verrou:
            if classe == BasicFilmSession:
                self.sessions[uid] = {"attributs": _resume(attrs), "boxes": [], "ds": attrs}
                log.info("Session de film creee (%s)", ", ".join(sorted(k for k in _resume(attrs) if k not in _SENSIBLES)))
                for el in (attrs or []):
                    if el.VR != "SQ":
                        rep.add(el)
                return SUCCES, rep
            if classe == BasicFilmBox:
                fmt = str(getattr(attrs, "ImageDisplayFormat", "STANDARD\\1,1"))
                try:
                    n = nb_cases(fmt)
                except ValueError as exc:
                    log.warning(str(exc))
                    return 0x0106, None
                session = ""
                if "ReferencedFilmSessionSequence" in attrs and attrs.ReferencedFilmSessionSequence:
                    session = attrs.ReferencedFilmSessionSequence[0].ReferencedSOPInstanceUID
                couleur = "COLOR" in str(event.context.abstract_syntax) or \
                    event.context.abstract_syntax == BasicColorPrintManagementMeta
                classe_case = BasicColorImageBox if couleur else BasicGrayscaleImageBox
                cases_uid = [generate_uid() for _ in range(n)]
                fb = FilmBox(uid=uid, session=session, format=fmt,
                             orientation=str(getattr(attrs, "FilmOrientation", "PORTRAIT")),
                             taille=str(getattr(attrs, "FilmSizeID", "14INX17IN")),
                             attributs=_resume(attrs), cases_uid=cases_uid)
                self.boxes[uid] = fb
                for i, cu in enumerate(cases_uid, start=1):
                    self.case_vers_box[cu] = (uid, i)
                if session in self.sessions:
                    self.sessions[session]["boxes"].append(uid)
                for el in attrs:
                    if el.VR != "SQ":
                        rep.add(el)
                rep.ReferencedFilmSessionSequence = attrs.get("ReferencedFilmSessionSequence", [])
                refs = []
                for cu in cases_uid:
                    item = Dataset()
                    item.ReferencedSOPClassUID = classe_case
                    item.ReferencedSOPInstanceUID = cu
                    refs.append(item)
                rep.ReferencedImageBoxSequence = refs
                log.info("Film box creee : format %s, %d cases, %s %s", fmt, n, fb.taille, fb.orientation)
                return SUCCES, rep
            if classe in (PresentationLUT, PrintJob):
                for el in (attrs or []):
                    rep.add(el)
                return SUCCES, rep
        log.warning("N-CREATE non gere pour la classe %s", classe)
        return 0x0118, None

    def n_set(self, event):
        if not self._autorise(event):
            return NON_AUTORISE, None
        uid = event.request.RequestedSOPInstanceUID
        mods = event.modification_list
        with self.verrou:
            if uid in self.case_vers_box:
                box_uid, pos_def = self.case_vers_box[uid]
                fb = self.boxes.get(box_uid)
                if fb is None:
                    return INSTANCE_INCONNUE, None
                seq = mods.get("BasicGrayscaleImageSequence") or mods.get("BasicColorImageSequence")
                if not seq:
                    return SUCCES, Dataset()  # case laissee vide
                sous = seq[0]
                try:
                    image = _vers_8bits(sous)
                except Exception as exc:
                    log.warning("Image de case illisible : %s", type(exc).__name__)
                    return ECHEC_TRAITEMENT, None
                rapport = 1.0
                if "PixelAspectRatio" in sous and sous.PixelAspectRatio:
                    v, hz = (float(x) for x in sous.PixelAspectRatio)
                    rapport = v / hz if hz else 1.0
                pos = int(getattr(mods, "ImageBoxPosition", pos_def) or pos_def)
                fb.attributs_recus = sorted(set(fb.attributs_recus) | set(_mots_cles(mods)))
                fb.cases[pos] = Case(pos, image, rapport,
                                     str(getattr(mods, "Polarity", "NORMAL")).upper() == "REVERSE")
                return SUCCES, Dataset()
            if uid in self.boxes or uid in self.sessions:
                return SUCCES, Dataset()
        # Annotation box ou autre : accepte sans traitement
        return SUCCES, Dataset()

    def n_action(self, event):
        if not self._autorise(event):
            return NON_AUTORISE, None
        uid = event.request.RequestedSOPInstanceUID
        with self.verrou:
            if uid in self.boxes:
                boxes = [self.boxes[uid]]
            elif uid in self.sessions:
                boxes = [self.boxes[b] for b in self.sessions[uid]["boxes"] if b in self.boxes]
            else:
                return INSTANCE_INCONNUE, None
            try:
                for fb in boxes:
                    if not fb.imprime:
                        self._enregistrer(fb, event, "ordre d'impression")
            except Exception as exc:
                log.exception("Echec d'enregistrement du film : %s", type(exc).__name__)
                return ECHEC_TRAITEMENT, None
        rep = Dataset()
        rep.ReferencedPrintJobSequence = []
        return SUCCES, rep

    def n_delete(self, event):
        uid = event.request.RequestedSOPInstanceUID
        with self.verrou:
            if uid in self.boxes:
                fb = self.boxes.pop(uid)
                for cu in fb.cases_uid:
                    self.case_vers_box.pop(cu, None)
            elif uid in self.sessions:
                for b in self.sessions.pop(uid)["boxes"]:
                    fb = self.boxes.pop(b, None)
                    if fb:
                        for cu in fb.cases_uid:
                            self.case_vers_box.pop(cu, None)
        return SUCCES

    def fin_association(self, event):
        """Filet de securite : un film rempli mais jamais "imprime" est quand meme garde."""
        with self.verrou:
            for fb in list(self.boxes.values()):
                if fb.cases and not fb.imprime:
                    try:
                        self._enregistrer(fb, event, "fin de connexion sans ordre d'impression")
                    except Exception as exc:
                        log.warning("Film non enregistre : %s", type(exc).__name__)

    def connexion(self, event):
        log.info("Connexion entrante depuis %s:%s", event.address[0], event.address[1])

    def demande(self, event):
        rq = event.assoc.requestor
        contextes = [str(c.abstract_syntax.name) for c in rq.requested_contexts]
        log.info("Association demandee par AET %s (%s) vers AET %s, contextes : %s",
                 rq.ae_title, rq.address, event.assoc.acceptor.ae_title or "?", ", ".join(contextes))

    def rejet(self, event):
        log.warning("Association REJETEE (%s) : verifier l'AET appele (attendu %s)",
                    event.assoc.requestor.address, self.aet)

    def acceptee(self, event):
        acc = [str(c.abstract_syntax.name) for c in event.assoc.accepted_contexts]
        log.info("Association acceptee, contextes retenus : %s", ", ".join(acc) or "AUCUN")

    # -- serveur -----------------------------------------------------------------
    def demarrer(self, bloquant: bool = True):
        ae = AE(ae_title=self.aet)
        ae.require_called_aet = True
        for uid in (BasicGrayscalePrintManagementMeta, BasicColorPrintManagementMeta, PresentationLUT,
                    Printer, BasicFilmSession, BasicFilmBox, BasicGrayscaleImageBox, BasicColorImageBox,
                    BasicAnnotationBox, PrintJob, Verification):
            ae.add_supported_context(uid)
        handlers = [
            (evt.EVT_N_GET, self.n_get), (evt.EVT_N_CREATE, self.n_create),
            (evt.EVT_N_SET, self.n_set), (evt.EVT_N_ACTION, self.n_action),
            (evt.EVT_N_DELETE, self.n_delete), (evt.EVT_RELEASED, self.fin_association),
            (evt.EVT_ABORTED, self.fin_association),
            (evt.EVT_CONN_OPEN, self.connexion), (evt.EVT_REQUESTED, self.demande),
            (evt.EVT_REJECTED, self.rejet), (evt.EVT_ACCEPTED, self.acceptee),
        ]
        log.info("Serveur d'impression %s a l'ecoute sur le port %d", self.aet, self.port)
        self.serveur = ae.start_server(("0.0.0.0", self.port), block=bloquant, evt_handlers=handlers)
        return self.serveur

    def arreter(self):
        if self.serveur:
            self.serveur.shutdown()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s : %(message)s")
    logging.getLogger("pynetdicom").setLevel(logging.WARNING)
    cfg = charger()
    base = Base(cfg.base_sqlite)
    ServeurImpression(cfg, base, cfg.dossier_stockage.parent / "films", aet=cfg.aet,
                      port=cfg.port_impression, ip_autorisee=cfg.scanner_ip).demarrer()


if __name__ == "__main__":
    main()
