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


def composer(images: list[Image.Image], par_page: int, largeur: int = 1700, hauteur: int = 2400) -> list[Image.Image]:
    """Regroupe les images en pages : 1 par page (inchangees) ou 4 par page (grille 2 x 2 sur fond noir)."""
    if par_page <= 1:
        return list(images)
    pages = []
    cl, ch, ecart = largeur // 2, hauteur // 2, 12
    for i in range(0, len(images), 4):
        page = Image.new("RGB", (largeur, hauteur), "black")
        for k, im in enumerate(images[i:i + 4]):
            x0, y0 = (k % 2) * cl, (k // 2) * ch
            e = min((cl - ecart) / im.width, (ch - ecart) / im.height)
            v = im.convert("RGB").resize((max(1, round(im.width * e)), max(1, round(im.height * e))),
                                         Image.Resampling.LANCZOS)
            page.paste(v, (x0 + (cl - v.width) // 2, y0 + (ch - v.height) // 2))
        pages.append(page)
    return pages
