"""Generation des pages d'images en PDF (A4 ou A3 portrait).

Chaque page : en-tete patient, grille d'images ; sur chaque image : coupe, position,
epaisseur, fenetre, reperes d'orientation, barre d'echelle en cm.
"""
from __future__ import annotations

import io

from reportlab.lib.colors import Color, black, white
from reportlab.lib.pagesizes import A3, A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from . import geometrie, planches
from .db import Base
from .rendu import Rendu

BLEU = Color(0.043, 0.435, 0.682)
GRIS = Color(0.36, 0.42, 0.48)
JAUNE = Color(1.0, 0.86, 0.3)
DPI_IMAGES = 200
MARGE = 8 * mm
ENTETE = 17 * mm
PIED = 7 * mm
ESPACE = 1.2 * mm


def _date(d: str | None) -> str:
    return f"{d[6:8]}/{d[4:6]}/{d[:4]}" if d and len(d) == 8 else ""


def _ligne_patient(e: dict) -> tuple[str, str]:
    nom = e.get("patient_nom") or "Sans nom"
    nip = e.get("nip") or e.get("patient_id") or "-"
    morceaux = [f"Patient : {nip} - {nom}"]
    if e.get("age"):
        morceaux.append(e["age"])
    elif e.get("naissance"):
        morceaux.append(f"né(e) le {_date(e['naissance'])}")
    if e.get("sexe"):
        morceaux.append({"M": "Homme", "F": "Femme"}.get(e["sexe"], e["sexe"]))
    l1 = "   ".join(morceaux)
    l2 = f"Examen du {_date(e.get('date_examen')) or '-'}"
    if e.get("description"):
        l2 += f"  -  {e['description']}"
    if e.get("niv"):
        l2 += f"     N° {e['niv']}"
    return l1, l2


def _texte_ombre(c: Canvas, x: float, y: float, t: str, taille: float, police="Helvetica",
                 aligne="g", couleur=white) -> None:
    c.setFont(police, taille)
    f = {"g": c.drawString, "d": c.drawRightString, "c": c.drawCentredString}[aligne]
    c.setFillColor(black)
    f(x + 0.25, y - 0.25, t)
    c.setFillColor(couleur)
    f(x, y, t)


def _dessiner_case(c: Canvas, rendu: Rendu, base: Base, case: dict, x: float, y: float,
                   l: float, h: float) -> None:
    c.setFillColor(black)
    c.rect(x, y, l, h, stroke=0, fill=1)
    meta = base.image(case["instance"])
    if meta is None:
        return
    a = planches.annotation(meta, case)
    champ = geometrie.champ_visible(meta["lignes"], meta["colonnes"], meta["pas_ligne"] or 1.0,
                                    meta["pas_colonne"] or 1.0, case["zoom"], tuple(case["pan"]))
    il, ih = geometrie.ajuster(champ, l, h)  # proportions physiques respectees
    ix, iy = x + (l - il) / 2, y + (h - ih) / 2
    px_l = max(1, round(il / 72 * DPI_IMAGES))
    px_h = max(1, round(ih / 72 * DPI_IMAGES))
    img = rendu.image(case["instance"], case["fenetre"], case["zoom"], case["pan"],
                      case["retourne"], max_l=px_l, max_h=px_h)
    c.drawImage(ImageReader(img), ix, iy, il, ih)

    t = 5.5
    _texte_ombre(c, x + 1.2 * mm, y + h - 2.6 * mm, f"Coupe {a['coupe'] if a['coupe'] is not None else '-'}", t)
    if a["position_mm"] is not None:
        _texte_ombre(c, x + 1.2 * mm, y + h - 4.8 * mm, f"Pos {a['position_mm']:.1f} mm", t)
    if a["epaisseur_mm"]:
        _texte_ombre(c, x + l - 1.2 * mm, y + h - 2.6 * mm, f"Ép {a['epaisseur_mm']:g} mm", t, aligne="d")
    w, lv = a["fenetre"]
    _texte_ombre(c, x + 1.2 * mm, y + 1.4 * mm, f"F {w:g} / {lv:g}", t)

    r = a["reperes"]
    if r:
        tl = 8
        _texte_ombre(c, ix + 1.0 * mm, iy + ih / 2 - 1 * mm, r["gauche"], tl, "Helvetica-Bold", couleur=JAUNE)
        _texte_ombre(c, ix + il - 1.0 * mm, iy + ih / 2 - 1 * mm, r["droite"], tl, "Helvetica-Bold", "d", JAUNE)
        _texte_ombre(c, ix + il / 2, iy + ih - 3.2 * mm, r["haut"], tl, "Helvetica-Bold", "c", JAUNE)
        _texte_ombre(c, ix + il / 2, iy + 1.2 * mm, r["bas"], tl, "Helvetica-Bold", "c", JAUNE)

    if a["echelle_connue"]:
        lb = a["barre_fraction"] * il
        bx1 = ix + il - 1.5 * mm
        bx0 = bx1 - lb
        by = iy + 2.2 * mm
        c.setStrokeColor(white)
        c.setLineWidth(0.6)
        c.line(bx0, by, bx1, by)
        c.line(bx0, by - 0.8 * mm, bx0, by + 0.8 * mm)
        c.line(bx1, by - 0.8 * mm, bx1, by + 0.8 * mm)
        _texte_ombre(c, (bx0 + bx1) / 2, by + 1.2 * mm, f"{a['barre_cm']} cm", t, aligne="c")


def generer(base: Base, rendu: Rendu, examen: dict, p: dict, centre: str,
            apercu: bool = False) -> bytes:
    """apercu : conserve pour compatibilite, plus de filigrane (demande de l'utilisateur, 15/12/2026)."""
    taille = A3 if p.get("format") == "A3" else A4
    largeur, hauteur = taille
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=taille)
    c.setTitle("Planches")
    c.setCreator(centre)
    pages = planches.paginer(p)
    cols, lignes = p["grille"]
    l1, l2 = _ligne_patient(examen)

    for n, page in enumerate(pages, start=1):
        # en-tete
        c.setFillColor(BLEU)
        c.setFont("Helvetica-Bold", 11)
        c.drawString(MARGE, hauteur - MARGE - 3 * mm, centre)
        c.setFillColor(GRIS)
        c.setFont("Helvetica", 8)
        c.drawRightString(largeur - MARGE, hauteur - MARGE - 3 * mm,
                          f"Planche {n}/{len(pages)}  -  {page['titre']}")
        c.setFillColor(black)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(MARGE, hauteur - MARGE - 8.5 * mm, l1)
        c.setFont("Helvetica", 8)
        c.drawString(MARGE, hauteur - MARGE - 12.5 * mm, l2)
        c.setStrokeColor(GRIS)
        c.setLineWidth(0.4)
        c.line(MARGE, hauteur - MARGE - ENTETE + 2 * mm, largeur - MARGE, hauteur - MARGE - ENTETE + 2 * mm)

        # grille
        zone_l = largeur - 2 * MARGE
        zone_h = hauteur - 2 * MARGE - ENTETE - PIED
        cl = (zone_l - (cols - 1) * ESPACE) / cols
        ch = (zone_h - (lignes - 1) * ESPACE) / lignes
        haut = hauteur - MARGE - ENTETE
        for k, case in enumerate(page["cases"]):
            col, lig = k % cols, k // cols
            x = MARGE + col * (cl + ESPACE)
            y = haut - (lig + 1) * ch - lig * ESPACE
            _dessiner_case(c, rendu, base, case, x, y, cl, ch)

        c.setFillColor(GRIS)
        c.setFont("Helvetica", 8)
        c.drawCentredString(largeur / 2, MARGE, f"{n}/{len(pages)}")
        c.showPage()
    c.save()
    return buf.getvalue()
