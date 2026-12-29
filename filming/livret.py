"""Livret A3 du patient, sur le modele du livret BMVie.

Pages A4 : 1 couverture, 2 compte rendu, 3.. images (films du scanner), dernier : dos.
Le nombre de pages est complete a un multiple de 4 (pages blanches avant le dos).

Deux sorties :
- lecture : les pages A4 dans l'ordre (apercu, export) ;
- impression : imposition en livret sur A3 paysage, recto-verso bord court
  (feuille pliee au milieu, pages dans le bon ordre une fois pliee).

Les images ne sont jamais retouchees : les films sont places tels quels, a
l'echelle, sans deformation.
"""
from __future__ import annotations

import io
import re
from datetime import date, datetime
import logging
from pathlib import Path

from PIL import Image
from pypdf import PageObject, PdfReader, PdfWriter, Transformation
from reportlab import rl_config
from reportlab.graphics.barcode import code128
from reportlab.lib.colors import HexColor, black, white
from reportlab.lib.pagesizes import A3, A4, landscape
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

RACINE = Path(__file__).resolve().parent.parent
MODELE = RACINE / "config" / "livret"
POLICES = Path("C:/Windows/Fonts")
BLEU = HexColor("#1f5fa8")
L, H = A4
log = logging.getLogger("filming.livret")
rl_config.useA85 = 0  # images en binaire : ce codage en texte prenait 2 s par page et 25 % de place
MARGE_SURE = 17  # 6 mm : rien d'utile dans la zone que l'imprimante ne peut pas imprimer


class ErreurLivret(Exception):
    pass


def _polices() -> dict:
    noms = {"regulier": "arial.ttf", "gras": "arialbd.ttf", "italique_gras": "arialbi.ttf", "italique": "ariali.ttf",
            "titre": "calibrib.ttf", "entete": "timesbd.ttf", "texte_entete": "times.ttf",
            "couverture": "seguisb.ttf"}
    out = {}
    for cle, fichier in noms.items():
        nom = "VF-" + cle
        if nom not in pdfmetrics.getRegisteredFontNames():
            chemin = POLICES / fichier
            if chemin.exists():
                pdfmetrics.registerFont(TTFont(nom, str(chemin)))
            else:
                nom = {"gras": "Helvetica-Bold", "italique_gras": "Helvetica-BoldOblique", "italique": "Helvetica-Oblique",
                       "titre": "Helvetica-Bold", "entete": "Times-Bold",
                       "texte_entete": "Times-Roman"}.get(cle, "Helvetica")
        out[cle] = nom
    from reportlab.lib.fonts import addMapping
    for gras, ital, cle in ((0, 0, "regulier"), (1, 0, "gras"), (0, 1, "italique"), (1, 1, "italique_gras")):
        addMapping(out["regulier"], gras, ital, out[cle])
        addMapping(out["gras"], gras, ital, out["gras" if not ital else "italique_gras"])
    return out


# Signes doubles colles par Word : deux vraies lettres, lisibles dans toutes les polices.
LIGATURES = {0xFB00: "ff", 0xFB01: "fi", 0xFB02: "fl", 0xFB03: "ffi", 0xFB04: "ffl"}


def balises(texte: str) -> str:
    """Mise en forme simple de l'editeur -> balises du PDF :
    **gras**, //italique//, __souligne__ (le reste est echappe)."""
    from xml.sax.saxutils import escape
    t = escape(texte.translate(LIGATURES))
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"//(.+?)//", r"<i>\1</i>", t)
    t = re.sub(r"__(.+?)__", r"<u>\1</u>", t)
    return t


def age(naissance: str | None, le: str | None = None) -> str:
    """'19870607' -> '39 ans' (ou '8 mois' avant 2 ans)."""
    try:
        n = datetime.strptime(naissance, "%Y%m%d").date()
    except (TypeError, ValueError):
        return ""
    try:
        ref = datetime.strptime(le[:8], "%Y%m%d").date() if le else date.today()
    except ValueError:
        ref = date.today()
    mois = (ref.year - n.year) * 12 + ref.month - n.month - (ref.day < n.day)
    return f"{mois // 12} ans" if mois >= 24 else f"{max(mois, 0)} mois"


def _date_fr(iso_ou_dicom: str | None) -> str:
    s = (iso_ou_dicom or "").replace("-", "")[:8]
    return f"{s[6:8]}/{s[4:6]}/{s[0:4]}" if len(s) == 8 and s.isdigit() else ""


def contexte(base, examen: dict, centre: dict) -> dict:
    """Toutes les informations du livret, BMVie en priorite, DICOM sinon."""
    d = base.demande(examen.get("ris_id")) or {}
    naissance = d.get("naissance") or examen.get("naissance")
    nom = d.get("nom") or (examen.get("patient_nom") or "").replace("^", " ").strip()
    le = (examen.get("date_examen") or "") or (d.get("date") or "")[:10].replace("-", "")
    return {
        "centre": centre,
        "titre_examen": examen.get("type_examen") or d.get("libelle") or examen.get("description") or "Scanner",
        "nom": nom,
        "age": age(naissance, le) or (examen.get("age") or ""),
        "naissance": _date_fr(naissance),
        "sexe": d.get("sexe") or examen.get("sexe") or "",
        "demande_le": _date_fr(d.get("date")) or _date_fr(examen.get("date_examen")),
        "date_heure": (datetime.fromisoformat(d["date"][:19]).strftime("%d/%m/%Y %H:%M")
                       if d.get("date") else _date_fr(examen.get("date_examen"))),
        "nip": d.get("patient_bmvie") or examen.get("nip") or examen.get("patient_id") or "",
        "niv": d.get("numero") or examen.get("niv") or "",
        "adresse_par": d.get("adresse_par") or "",
    }


# --- Pages -----------------------------------------------------------------------

def _filigrane(c, texte="APERÇU - NON VALIDÉ"):
    c.saveState()
    c.setFillColor(HexColor("#d32f2f"))
    c.setFillAlpha(0.18)
    c.setFont("Helvetica-Bold", 54)
    c.translate(L / 2, H / 2)
    c.rotate(45)
    c.drawCentredString(0, 0, texte)
    c.restoreState()


# QR code imprime par BMVie sur la couverture : version 1, il ne contient aucune donnee
# (verifie au decodage). Reproduit tel quel pour que la couverture soit identique.
_QR_BMVIE = (
    "111111101111101111111", "100000100101001000001", "101110100110001011101", "101110100111001011101",
    "101110100010101011101", "100000100001101000001", "111111101010101111111", "000000001111100000000",
    "110110100110101000001", "010110010100101010101", "001101100010011010110", "100101000001000001101",
    "100010100010001000100", "000000001011100101011", "111111100100111110010", "100000100001110111001",
    "101110101111101101101", "101110101011100011100", "101110100110001000111", "100000101000011010111",
    "111111101001000001100")


def _texte_semi_gras(c, x, y, texte, police, taille, largeur_max):
    """Comme BMVie : Segoe UI Semibold en remplissage + contour fin (0,36 pt)."""
    while taille > 7 and pdfmetrics.stringWidth(texte, police, taille) > largeur_max:
        taille -= 0.25
    t = c.beginText(x, y)
    t.setFont(police, taille)
    t.setTextRenderMode(2)
    t.textOut(texte)
    c.setLineWidth(0.36)
    c.drawText(t)


def _pleine_page(image: Path) -> tuple[float, float, float, float]:
    """Position pour couvrir toute la page A4 sans deformer l'image, centree."""
    with Image.open(image) as im:
        lp, hp = im.size
    e = max(L / lp, H / hp)
    return (L - lp * e) / 2, (H - hp * e) / 2, lp * e, hp * e


def _fond(c, nom: str) -> tuple[float, float, float, float]:
    """Photo de fond pleine page. Photo absente (droits non cedes, non copiee) : page blanche
    avec un bandeau bleu, le livret reste imprimable au lieu d'echouer."""
    image = MODELE / nom
    if not image.is_file():
        logging.getLogger("filming").warning("Livret : %s absent, fond simple utilise", image)
        c.setFillColor(BLEU)
        c.rect(0, H - 90, L, 90, stroke=0, fill=1)
        return 0.0, 0.0, L, H
    bx, by, bw, bh = _pleine_page(image)
    c.drawImage(ImageReader(str(image)), bx, by, bw, bh)
    return bx, by, bw, bh


def page_couverture(c, ctx, P):
    """Couverture calquee sur le livret BMVie (memes positions, polices et cadre)."""
    c.setFillColor(white)
    c.rect(0, 0, L, H, stroke=0, fill=1)
    # Fond pleine page, centre, sans deformation (BMVie l'ecrase legerement et laisse
    # des bandes blanches) ; les elements poses dessus suivent la meme correction.
    bx, by, bw, bh = _fond(c, "couverture.jpg")
    X = lambda x: bx + (x - 0.85) / 594.42 * bw
    Y = lambda y: by + (y - 10.23) / 820.42 * bh
    # QR code
    c.setFillColor(black)
    for i, ligne in enumerate(_QR_BMVIE):
        for j, v in enumerate(ligne):
            if v == "1":
                c.rect(X(496.38) + j * 3.19, Y(132.71) - i * 3.19, 3.19, 3.19, stroke=0, fill=1)
    # Titre de l'examen
    titre, taille = ctx["titre_examen"], 20
    while taille > 12 and pdfmetrics.stringWidth(titre, P["titre"], taille) > L - X(194) - 20:
        taille -= 0.5
    c.setFont(P["titre"], taille)
    c.drawString(X(194), Y(159.85), titre)
    # Cadre patient : fond blanc legerement transparent, bord noir arrondi
    c.saveState()
    c.setFillColor(white)
    c.setFillAlpha(0.8902)
    c.rect(X(151.58), Y(67.09), 284.94, 72.0, stroke=0, fill=1)
    c.restoreState()
    c.setStrokeColor(black)
    c.setLineWidth(1.2)
    c.roundRect(X(152.18), Y(67.69), 283.74, 70.8, 4.6, stroke=1, fill=0)
    c.setFillColor(black)
    c.setStrokeColor(black)
    _texte_semi_gras(c, X(158.78), Y(120.15), f"Patient (e) : {ctx['nom']}", P["couverture"], 10.75, 272)
    if ctx["age"]:
        _texte_semi_gras(c, X(158.78), Y(97.36), f"Age : {ctx['age']}", P["couverture"], 10.75, 272)
    if ctx["demande_le"]:
        _texte_semi_gras(c, X(158.78), Y(77.87), f"Demande du : {ctx['demande_le']}", P["couverture"], 10.75, 272)


def _code_barres(c, valeur, x, y, hauteur=16):
    if not valeur:
        return
    b = code128.Code128(str(valeur), barHeight=hauteur, barWidth=0.9, humanReadable=False)
    b.drawOn(c, x, y)


def page_compte_rendu(c, ctx, cr, P, mise):
    ce = ctx["centre"]
    c.setFillColor(black)
    c.setFont(P["entete"], 13.8)
    c.drawCentredString(L / 2, 810, ce.get("nom_long") or "Centre De Diagnostic Médical VITALIFE")
    c.setFont(P["entete"], 9.8)
    y = 778
    for ligne in (ce.get("adresse"), ce.get("telephone"), ce.get("email")):
        if ligne:
            c.drawCentredString(L / 2, y, ligne)
            y -= 17
    c.setStrokeColor(BLEU)
    c.setLineWidth(1)
    c.line(28, 722, L - 28, 722)

    # Bloc patient (gauche) et identifiants (droite)
    c.setFont(P["gras"], 11)
    lignes = [("Patient :", ctx["nom"]), ("Age :", ctx["age"]), ("Adressé(e) Par :", ctx["adresse_par"])]
    y = 701
    for lib, val in lignes:
        c.setFont(P["gras"], 11)
        c.drawString(28, y, lib)
        c.setFont(P["regulier"], 11)
        c.drawString(28 + pdfmetrics.stringWidth(lib, P["gras"], 11) + 6, y, val or "")
        y -= 18
    c.setFont(P["texte_entete"], 9)
    c.drawString(433, 707, f"Le : {ctx['date_heure']}")
    c.setFont(P["gras"], 9)
    c.drawString(361, 688, "NIV :")
    _code_barres(c, ctx["niv"], 395, 682)
    c.setFont(P["entete"], 9)
    c.drawString(433, 672, ctx["niv"])
    c.setFont(P["gras"], 10)
    c.drawString(360, 657, "NIP :")
    _code_barres(c, ctx["nip"], 395, 652)
    c.setFont(P["texte_entete"], 9.8)
    c.drawString(431, 642, ctx["nip"])
    c.line(28, 630, L - 28, 630)

    y = 600
    c.setFont(P["italique_gras"], 18)
    for l in _titre_cr(ctx, cr, P):
        c.drawCentredString(L / 2, y, l)
        y -= 22
    _ecrire_corps(c, ctx, cr, P, mise, 0)


def page_suite_cr(c, ctx, cr, P, mise, n: int):
    """Suite d'un compte rendu qui ne tient pas sur une page : le patient est rappele en haut."""
    c.setFillColor(black)
    c.setFont(P["gras"], 11)
    c.drawString(36, 806, " - ".join(x for x in (ctx["nom"], ctx["age"]) if x))
    c.drawRightString(L - 36, 806, f"NIV : {ctx['niv']}" if ctx["niv"] else "")
    c.setFont(P["italique_gras"], 10.9)
    c.drawString(36, 788, " ".join(_titre_cr(ctx, cr, P)) + f" (suite, page {n + 1}/{len(mise[1])})")
    c.setStrokeColor(BLEU)
    c.setLineWidth(1)
    c.line(28, 778, L - 28, 778)
    _ecrire_corps(c, ctx, cr, P, mise, n)


# --- Corps du compte rendu : une page si possible, sinon une suite ---------------------

TAILLES_CR = (10.9, 10.4, 9.9, 9.5)  # du plus grand au plus petit encore confortable a lire
BAS_CR, HAUT_SUITE = 90, 752


def _titre_cr(ctx, cr, P) -> list[str]:
    return simpleSplit(cr.get("titre") or ctx["titre_examen"], P["italique_gras"], 18, L - 72)


def _lignes_cr(cr, P, taille: float) -> list[dict]:
    """Morceaux du texte, dans l'ordre, avec leur hauteur : titre de partie, paragraphe, espace."""
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph
    k, out = taille / TAILLES_CR[0], []

    def paragraphe(texte, police):
        style = ParagraphStyle("cr", fontName=police, fontSize=taille, leading=14 * k)
        for para in texte.strip().splitlines():
            puce = para.lstrip().startswith(("- ", "• ", "–")) or para.strip() in ("-", "•")
            contenu = para.lstrip()[1:].lstrip() if puce else para
            dx = 14 if puce else 0
            reste = [Paragraph(balises(contenu) or "&nbsp;", style)]
            while reste:
                pa = reste.pop(0)
                _, h = pa.wrap(L - 72 - dx, 5000)
                if h > 400 and (coupe := pa.split(L - 72 - dx, 400)) and len(coupe) == 2:
                    reste = coupe + reste  # paragraphe enorme : il peut continuer sur la page suivante
                    continue
                out.append({"type": "texte", "h": h, "pa": pa, "dx": dx, "puce": police if puce else None})
                puce = False
        out.append({"type": "espace", "h": 10 * k})

    if (cr.get("indication") or "").strip():
        paragraphe(cr["indication"], P["regulier"])
    for titre, cle, police in (("Technique d'examen", "technique", "regulier"), ("Résultats", "resultats", "regulier"),
                               ("Conclusion", "conclusion", "gras")):
        if (cr.get(cle) or "").strip():
            out.append({"type": "titre", "h": 18 * k, "texte": titre})
            paragraphe(cr[cle], P[police])
    return out


def mise_en_page_cr(ctx, cr, P) -> tuple[float, list[list[tuple[float, dict]]]]:
    """(taille des caracteres, pages [(hauteur sur la page, morceau)]). Le texte est d'abord un peu reduit ;
    s'il ne tient toujours pas, il garde sa taille normale et continue sur une autre page. Rien n'est coupe."""
    depart = 600 - 22 * len(_titre_cr(ctx, cr, P)) - 10
    toutes = {}
    for taille in TAILLES_CR:
        pas, y, pages, l = 14 * taille / TAILLES_CR[0], depart, [[]], _lignes_cr(cr, P, taille)
        for n, x in enumerate(l):
            besoin = x["h"] + (l[n + 1]["h"] if x["type"] == "titre" else 0)  # un titre ne reste pas seul en bas
            if x["type"] != "espace" and pages[-1] and y - besoin + pas < BAS_CR:
                pages.append([])
                y = HAUT_SUITE
            if x["type"] != "espace":
                pages[-1].append((y, x))
            y -= x["h"]
        toutes[taille] = pages
        if len(pages) == 1:
            return taille, pages
    return TAILLES_CR[0], toutes[TAILLES_CR[0]]


def _ecrire_corps(c, ctx, cr, P, mise, n: int):
    taille, pages = mise
    c.setFillColor(black)
    for y, x in pages[n]:
        if x["type"] == "titre":
            c.setFont(P["italique_gras"], taille)
            c.drawString(36, y, x["texte"])
            continue
        if x["puce"]:
            c.setFont(x["puce"], taille)
            c.drawString(36, y, "•")
        x["pa"].drawOn(c, 36 + x["dx"], y + taille - x["h"])  # 1re ligne de base = haut - corps
    if n < len(pages) - 1:
        c.setFont(P["italique_gras"], 10)
        c.drawRightString(L - 36, 66, "Suite du compte rendu à la page suivante")
    elif cr.get("medecin"):
        c.setFont(P["gras"], 11)
        c.drawRightString(L - 40, 70, cr["medecin"])


def page_image(c, ctx, image: Path, n: int, total: int, P):
    c.setFont(P["regulier"], 9.8)
    c.setFillColor(black)
    c.drawString(MARGE_SURE, 815, "Patient :")
    c.drawString(MARGE_SURE + 44, 815, " - ".join(x for x in (ctx["nip"], ctx["nom"], ctx["age"]) if x))
    if ctx["niv"]:
        c.drawRightString(L - MARGE_SURE, 815, f"N° {ctx['niv']}")
    c.drawCentredString(L / 2, 19, f"{n}/{total}")
    # Film a l'echelle, centre, sans deformation, sur fond noir
    zx, zy, zl, zh = MARGE_SURE, 34, L - 2 * MARGE_SURE, H - 34 - 36
    if callable(image):  # page composee : calculee ici, a la finesse voulue, une seule a la fois en memoire
        image = image(ctx.get("dpi", 0))
    image, reglages = (image if isinstance(image, tuple) else (image, None))
    if isinstance(image, Image.Image):  # page d'images ajoutees (Myrian), deja rendue en memoire
        _dessiner_page(c, ctx, image, zx, zy, zl, zh)
        return
    with Image.open(image) as im0:
        _dessiner_page(c, ctx, appliquer_reglages(im0, reglages), zx, zy, zl, zh)


def _dessiner_page(c, ctx, im, zx, zy, zl, zh):
    """Image a l'echelle, centree, sans deformation, sur fond noir."""
    lp, hp = im.size
    e = min(zl / lp, zh / hp)
    w, h = lp * e, hp * e
    c.setFillColor(black)
    c.rect(zx + (zl - w) / 2, zy + (zh - h) / 2, w, h, stroke=0, fill=1)
    img = im.convert("L") if im.mode not in ("L", "RGB") else im
    img = courbe_papier(img, float(ctx["centre"].get("gamma_films", 1.0)))
    if ctx.get("dpi"):
        img = image_impression(img, w, h, ctx["dpi"])
    c.drawImage(ImageReader(img), zx + (zl - w) / 2, zy + (zh - h) / 2, w, h)


def image_impression(im, w: float, h: float, dpi: float) -> io.BytesIO:
    """Copie a la finesse exacte de l'imprimante (w, h en points). Sinon c'est elle qui agrandit
    l'image, sans lissage. JPEG tres peu compresse : un livret entier doit tenir dans sa limite."""
    cible = (max(1, round(w * dpi / 72)), max(1, round(h * dpi / 72)))
    if im.size != cible:
        im = im.resize(cible, Image.Resampling.LANCZOS)
    tampon = io.BytesIO()
    im.save(tampon, "JPEG", quality=95, subsampling=0)
    tampon.seek(0)
    return tampon


def appliquer_reglages(im, r: dict | None):
    """Reglages GLOBAUX de la copie imprimee d'un film (jamais de retouche locale) :
    rotation par quart de tour, recadrage, luminosite, contraste. Le fichier recu
    n'est pas modifie. r = {rotation: 0|90|180|270, recadrage: [x0,y0,x1,y1] en
    fractions de l'image tournee, luminosite: 1.0, contraste: 1.0}."""
    im = im.convert("L") if im.mode not in ("L", "RGB") else im
    if not r:
        return im
    rot = int(r.get("rotation") or 0) % 360
    if rot:
        im = im.rotate(-rot, expand=True)  # sens horaire
    rc = r.get("recadrage")
    if rc and len(rc) == 4:
        x0, y0, x1, y1 = (min(1.0, max(0.0, float(v))) for v in rc)
        if x1 - x0 > 0.02 and y1 - y0 > 0.02:
            lp, hp = im.size
            im = im.crop((round(x0 * lp), round(y0 * hp), round(x1 * lp), round(y1 * hp)))
    b = min(2.0, max(0.3, float(r.get("luminosite") or 1.0)))
    c = min(3.0, max(0.3, float(r.get("contraste") or 1.0)))
    if abs(b - 1) > 1e-3 or abs(c - 1) > 1e-3:  # meme formule que le filtre CSS brightness() contrast()
        lut = [min(255, max(0, round((v * b - 127.5) * c + 127.5))) for v in range(256)]
        im = im.point(lut * (3 if im.mode == "RGB" else 1))
    return im


def courbe_papier(im, gamma: float):
    """Courbe de contraste pour le papier (copie imprimee uniquement : le film recu
    et les images DICOM ne sont jamais modifies). gamma > 1 assombrit les gris moyens,
    noir et blanc restent noir et blanc."""
    if abs(gamma - 1.0) < 1e-3:
        return im
    lut = [round(255 * (v / 255) ** gamma) for v in range(256)]
    return im.point(lut * (3 if im.mode == "RGB" else 1))


GAMMAS_MIRE = (1.0, 1.25, 1.5, 1.75, 2.0, 2.4)


def mire_contraste(image: Path, gammas=GAMMAS_MIRE) -> bytes:
    """Feuille A3 paysage : la meme zone d'un film avec plusieurs courbes, numerotees."""
    LA3, HA3 = landscape(A3)
    tampon = io.BytesIO()
    c = canvas.Canvas(tampon, pagesize=(LA3, HA3))
    c.setTitle("Mire de contraste")
    P = _polices()
    with Image.open(image) as im:
        im = im.convert("L")
        lp, hp = im.size
        # zone centrale du film (une vignette representative), proportion 4:3
        cw, ch = int(lp * 0.5), int(lp * 0.5 * 3 / 4)
        x0, y0 = (lp - cw) // 2, (hp - ch) // 2
        zone = im.crop((x0, y0, x0 + cw, y0 + ch))
    cols, lignes, m, ent = 3, 2, 30, 26
    cl = (LA3 - 2 * m - (cols - 1) * 12) / cols
    hl = (HA3 - 2 * m - lignes * ent - (lignes - 1) * 12) / lignes
    e = min(cl / cw, hl / ch)
    for k, g in enumerate(gammas[: cols * lignes]):
        col, lig = k % cols, k // cols
        x = m + col * (cl + 12)
        y = HA3 - m - (lig + 1) * (hl + ent) - lig * 12
        c.setFont(P["gras"], 16)
        c.setFillColor(black)
        c.drawString(x, y + hl + 8, f"{k + 1}" + ("   (actuel)" if abs(g - 1.0) < 1e-3 else ""))
        c.drawImage(ImageReader(courbe_papier(zone, g)), x + (cl - cw * e) / 2, y + (hl - ch * e) / 2,
                    cw * e, ch * e)
    c.showPage()
    c.save()
    return tampon.getvalue()


def page_dos(c, ctx, P):
    c.setFillColor(white)
    c.rect(0, 0, L, H, stroke=0, fill=1)
    _fond(c, "dos.jpg")


# --- Livret ------------------------------------------------------------------------

def pages_livret(images: list[Path], pages_cr: int = 1) -> list[tuple]:
    """Plan des pages, complete a un multiple de 4 (blanches avant le dos)."""
    plan = [("couverture",), ("compte_rendu",)] + [("suite", n) for n in range(1, pages_cr)] + [("image", p) for p in images]
    while (len(plan) + 1) % 4:
        plan.append(("blanche",))
    plan.append(("dos",))
    return plan


def nb_pages_cr(base, examen: dict, cr: dict | None, centre: dict) -> int:
    return len(mise_en_page_cr(contexte(base, examen, centre), cr or {}, _polices())[1])


def lecture(base, examen: dict, cr: dict | None, images: list[Path], centre: dict,
            valide: bool, dpi: float = 0) -> bytes:
    """PDF A4, pages dans l'ordre de lecture. dpi : finesse des images pour le papier (0 : ecran)."""
    if not images:
        raise ErreurLivret("Aucun film ni image ajoutée pour cet examen : le livret n'aurait pas d'images.")
    P = _polices()
    ctx = {**contexte(base, examen, centre), "dpi": dpi}
    mise = mise_en_page_cr(ctx, cr or {}, P)
    plan = pages_livret(images, len(mise[1]))
    tampon = io.BytesIO()
    c = canvas.Canvas(tampon, pagesize=A4)
    c.setTitle(f"Livret - {ctx['titre_examen']}")
    total = len(plan)
    for n, page in enumerate(plan, start=1):
        if page[0] == "couverture":
            page_couverture(c, ctx, P)
        elif page[0] == "compte_rendu":
            page_compte_rendu(c, ctx, cr or {}, P, mise)
        elif page[0] == "suite":
            page_suite_cr(c, ctx, cr or {}, P, mise, page[1])
        elif page[0] == "image":
            page_image(c, ctx, page[1], n, total, P)
        elif page[0] == "dos":
            page_dos(c, ctx, P)
        c.showPage()
    c.save()
    return tampon.getvalue()


def pour_impression(base, examen: dict, cr: dict | None, images: list, centre: dict, valide: bool,
                    taille_max: int) -> bytes:
    """Livret A3 impose, images a la finesse de l'imprimante (600 points par pouce) ; un livret
    trop lourd pour elle est refait un peu moins fin plutot que refuse."""
    marge = float(centre.get("marge_impression_mm", 0))
    for finesse in (600, 400, 0):
        pdf = imposer(lecture(base, examen, cr, images, centre, valide, finesse * echelle_imposition(marge)), marge)
        if len(pdf) < taille_max:
            break
        log.info("Livret de %d Mo a %d points par pouce : trop lourd", len(pdf) // 2**20, finesse)
    return pdf


def ordre_imposition(n: int) -> list[tuple[int, int]]:
    """Livret pique a cheval : pour chaque face A3, (page gauche, page droite), 1-indexe.
    Feuille s : recto (n-2s, 2s+1), verso (2s+2, n-2s-1)."""
    if n % 4:
        raise ValueError("Le nombre de pages doit être un multiple de 4")
    faces = []
    for s in range(n // 4):
        faces.append((n - 2 * s, 2 * s + 1))
        faces.append((2 * s + 2, n - 2 * s - 1))
    return faces


def nb_pages(pdf: bytes) -> int:
    return len(PdfReader(io.BytesIO(pdf)).pages)


def echelle_imposition(marge_mm: float = 0.0) -> float:
    LA3, HA3 = landscape(A3)
    m = max(0.0, marge_mm) * 72 / 25.4
    return min((LA3 - 2 * m) / LA3, (HA3 - 2 * m) / HA3)


def imposer(pdf_a4: bytes, marge_mm: float = 0.0) -> bytes:
    """2 pages A4 cote a cote sur A3 paysage, dans l'ordre du livret plie.
    marge_mm : reduit la feuille entiere de facon uniforme et la centre, pour que
    l'imprimante ne coupe rien sur les bords ; le pli reste exactement au milieu."""
    lecteur = PdfReader(io.BytesIO(pdf_a4))
    pages = lecteur.pages
    LA3, HA3 = landscape(A3)
    e = echelle_imposition(marge_mm)
    ox, oy = (LA3 - LA3 * e) / 2, (HA3 - HA3 * e) / 2
    sortie = PdfWriter()
    for gauche, droite in ordre_imposition(len(pages)):
        feuille = PageObject.create_blank_page(width=LA3, height=HA3)
        for num, dx in ((gauche, 0), (droite, LA3 / 2)):
            feuille.merge_transformed_page(pages[num - 1],
                                           Transformation().scale(e, e).translate(ox + dx * e, oy))
        sortie.add_page(feuille)
    tampon = io.BytesIO()
    sortie.write(tampon)
    return tampon.getvalue()
