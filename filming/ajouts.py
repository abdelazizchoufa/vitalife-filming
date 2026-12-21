"""Images ciblees envoyees par Myrian (poste du radiologue) pour le livret.

Myrian envoie vers VITAFILM (port 11112) soit des images (captures, images derivees),
soit une selection d'images cles (objet DICOM "KO") qui designe des coupes deja recues.
Ces series ne sont pas des reconstructions du scanner : elles ne comptent ni dans la
completude ni dans les planches ; elles s'ajoutent comme pages du livret.

Regles : les fichiers d'origine ne sont jamais modifies (rendu en memoire seulement) ;
une image ajoutee appartient au meme StudyInstanceUID que l'examen, sinon elle est ignoree.
"""
from __future__ import annotations

import io
import logging

import numpy as np
from PIL import Image

from .config import Config

log = logging.getLogger("filming.ajouts")

LOCALES = {"127.0.0.1", "::1", "localhost"}

# Fenetres proposees pour les images en niveaux de gris (largeur, centre)
FENETRES = {"auto": None, "molles": (400, 40), "poumon": (1500, -600), "os": (2000, 500),
            "cerveau": (80, 40), "foie": (150, 60)}


def origine(cfg: Config, meta: dict, modalite: str | None) -> str:
    """'ajout' si la serie vient de Myrian (ou d'un autre poste que le scanner), sinon 'scanner'."""
    if (modalite or "").upper() == "KO":
        return "ajout"
    ip = (meta.get("RemoteIP") or "").strip()
    aet = (meta.get("RemoteAET") or "").strip()
    if cfg.myrian_aet and aet == cfg.myrian_aet:
        return "ajout"
    if cfg.myrian_ip and ip == cfg.myrian_ip:
        return "ajout"
    # Le pare-feu n'admet que le scanner et Myrian : une autre adresse que celle du scanner = Myrian.
    if cfg.scanner_ip and ip and ip != cfg.scanner_ip and ip not in LOCALES:
        return "ajout"
    return "scanner"


def references_ko(tags: dict) -> list[str]:
    """SOPInstanceUID designes par un objet 'images cles' (KO), dans l'ordre, sans doublon."""
    vus: list[str] = []

    def parcourir(x):
        if isinstance(x, dict):
            for cle, v in x.items():
                if cle == "ReferencedSOPInstanceUID" and isinstance(v, str) and v not in vus:
                    vus.append(v)
                else:
                    parcourir(v)
        elif isinstance(x, list):
            for v in x:
                parcourir(v)

    parcourir(tags.get("ContentSequence") or [])
    if not vus:  # certaines selections ne listent les images que dans l'evidence
        parcourir(tags.get("CurrentRequestedProcedureEvidenceSequence") or [])
    return vus


def extraire(orthanc, series_id: str, study_uid: str) -> list[dict]:
    """Images a ajouter au livret pour une serie Myrian : [{instance_id, source}]."""
    out: list[dict] = []
    for inst in orthanc.get(f"/series/{series_id}/instances"):
        t = orthanc.get(f"/instances/{inst['ID']}/simplified-tags")
        if (t.get("StudyInstanceUID") or "") != study_uid:
            continue
        mod = (t.get("Modality") or "").upper()
        if mod == "KO":
            for sop in references_ko(t):
                trouve = orthanc.http.post("/tools/lookup", content=sop)
                trouve.raise_for_status()
                cible = next((x for x in trouve.json() if x.get("Type") == "Instance"), None)
                if cible is None:
                    log.warning("Image cle non recue par VITAFILM (coupe absente)")
                    continue
                tc = orthanc.get(f"/instances/{cible['ID']}/simplified-tags")
                if (tc.get("StudyInstanceUID") or "") != study_uid:
                    log.warning("Image cle d'un autre examen ignoree")
                    continue
                out.append({"instance_id": cible["ID"], "source": "image_cle"})
        elif mod == "PR" or not t.get("Rows"):
            continue  # etat de presentation, rapport... : pas d'image a imprimer
        else:
            out.append({"instance_id": inst["ID"], "source": "image"})
    return out


def _premier(v) -> float | None:
    if v in (None, ""):
        return None
    try:
        return float(str(v).split("\\")[0])
    except ValueError:
        return None


def rendre(orthanc, instance_id: str, fenetre: str | None = None, max_px: int = 2000) -> Image.Image:
    """Image prete a imprimer (en memoire). Couleur conservee ; niveaux de gris fenetres."""
    t = orthanc.get(f"/instances/{instance_id}/simplified-tags")
    r = orthanc.http.get(f"/instances/{instance_id}/numpy", params={"rescale": "true"})
    r.raise_for_status()
    a = np.load(io.BytesIO(r.content))
    while a.ndim > 3 or (a.ndim == 3 and a.shape[-1] not in (1, 3, 4)):
        a = a[0]  # multi-images : la premiere
    if a.ndim == 3 and a.shape[-1] in (3, 4):
        if a.dtype != np.uint8:
            a = np.clip(a, 0, 255).astype(np.uint8)
        im = Image.fromarray(a[..., :3], "RGB")
    else:
        a = np.squeeze(a).astype(np.float32)
        choix = FENETRES.get(fenetre or "auto")
        w, c = choix if choix else (_premier(t.get("WindowWidth")), _premier(t.get("WindowCenter")))
        if not w or w <= 1:
            bas, haut = np.percentile(a, (0.5, 99.5))
            w, c = max(float(haut - bas), 1.0), float(haut + bas) / 2
        g = np.clip((a - (c - w / 2)) / w, 0, 1)
        if (t.get("PhotometricInterpretation") or "").upper() == "MONOCHROME1":
            g = 1 - g
        im = Image.fromarray(np.round(g * 255).astype(np.uint8), "L")
    # proportions physiques (pixels non carres)
    pas = [_premier(x) for x in str(t.get("PixelSpacing") or "").split("\\")] if t.get("PixelSpacing") else []
    if len(pas) == 2 and pas[0] and pas[1] and abs(pas[0] - pas[1]) > 1e-3:
        im = im.resize((im.width, max(1, round(im.height * pas[0] / pas[1]))), Image.Resampling.LANCZOS)
    if max(im.size) > max_px:
        e = max_px / max(im.size)
        im = im.resize((max(1, round(im.width * e)), max(1, round(im.height * e))), Image.Resampling.LANCZOS)
    return im


def _grille(lignes: int, colonnes: int) -> list[tuple[float, float, float, float]]:
    return [(c / colonnes, l / lignes, 1 / colonnes, 1 / lignes) for l in range(lignes) for c in range(colonnes)]


# Decoupages de page : nom -> (libelle, cases en fractions de la zone image : x, y, largeur, hauteur)
DISPOSITIONS: dict[str, tuple[str, list]] = {
    "1": ("1 image", _grille(1, 1)),
    "2h": ("2 images, l'une sous l'autre", _grille(2, 1)),
    "2v": ("2 images côte à côte", _grille(1, 2)),
    "3h": ("3 images, une sous l'autre", _grille(3, 1)),
    "3a": ("3 images : 1 grande en haut, 2 en bas", [(0, 0, 1, .5), (0, .5, .5, .5), (.5, .5, .5, .5)]),
    "3b": ("3 images : 2 en haut, 1 grande en bas", [(0, 0, .5, .5), (.5, 0, .5, .5), (0, .5, 1, .5)]),
    "4": ("4 images (2 × 2)", _grille(2, 2)),
    "4h": ("4 images, l'une sous l'autre", _grille(4, 1)),
    "6": ("6 images (2 × 3)", _grille(3, 2)),
    "8": ("8 images (2 × 4)", _grille(4, 2)),
    "9": ("9 images (3 × 3)", _grille(3, 3)),
    "12": ("12 images (3 × 4)", _grille(4, 3)),
}

# Zone image d'une page du livret (memes proportions que dans livret.page_image)
PAGE_L, PAGE_H = 1746, 2400


def disposition_auto(ids: list) -> list[dict]:
    """Mise en page par defaut : les images dans l'ordre, par 4 au plus, decoupage adapte au nombre."""
    pages = []
    for i in range(0, len(ids), 4):
        lot = ids[i:i + 4]
        d = {1: "1", 2: "2h", 3: "3a", 4: "4"}[len(lot)]
        pages.append({"disposition": d, "cases": list(lot)})
    return pages


def valider_pages(pages: list[dict], ids_connus: set) -> list[dict]:
    """Controle la mise en page envoyee par l'ecran ; leve ValueError si elle est incoherente."""
    propres = []
    for pg in pages:
        d = pg.get("disposition")
        if d not in DISPOSITIONS:
            raise ValueError("Découpage de page inconnu.")
        n = len(DISPOSITIONS[d][1])
        cases = list(pg.get("cases") or [])[:n]
        cases += [None] * (n - len(cases))
        cases = [None if c in (None, "") else int(c) for c in cases]
        if any(c is not None and c not in ids_connus for c in cases):
            raise ValueError("Image inconnue dans la mise en page : rechargez la page.")
        propres.append({"disposition": d, "cases": cases})
    return propres


def composer_pages(images: dict, pages: list[dict], largeur: int = PAGE_L, hauteur: int = PAGE_H,
                   ecart: int = 14) -> list[Image.Image]:
    """Une image de page par page non vide. Chaque image est centree dans sa case, sans deformation."""
    sorties = []
    for pg in pages:
        if not any(c is not None for c in pg["cases"]):
            continue
        page = Image.new("RGB", (largeur, hauteur), "black")
        for (fx, fy, fl, fh), ident in zip(DISPOSITIONS[pg["disposition"]][1], pg["cases"]):
            if ident is None or ident not in images:
                continue
            im = images[ident]
            x0, y0 = round(fx * largeur), round(fy * hauteur)
            cl, ch = round(fl * largeur) - ecart, round(fh * hauteur) - ecart
            e = min(cl / im.width, ch / im.height)
            v = im.convert("RGB").resize((max(1, round(im.width * e)), max(1, round(im.height * e))),
                                         Image.Resampling.LANCZOS)
            page.paste(v, (x0 + ecart // 2 + (cl - v.width) // 2, y0 + ecart // 2 + (ch - v.height) // 2))
        sorties.append(page)
    return sorties
