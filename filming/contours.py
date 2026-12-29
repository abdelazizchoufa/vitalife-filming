"""Texte du livret dessine sur ce PC avant l'envoi a l'imprimante.

L'imprimante dessinait elle-meme les lettres a partir des polices du PDF et en perdait
(« Scanner C?r?bral »). Ici chaque lettre devient un trace : l'imprimante n'a plus de police a
interpreter, le papier montre ce que montre l'ecran. Le PDF affiche a l'ecran, lui, garde son texte.
"""
from __future__ import annotations

import ctypes
import io

import pypdfium2 as pdfium
import pypdfium2.raw as c


def _trace(police, code: int) -> list[tuple] | None:
    """Segments (type, x, y, ferme) d'une lettre, ou None si elle n'a pas de dessin (espace)."""
    chemin = c.FPDFFont_GetGlyphPath(police, code, 1.0)  # contours rendus pour un corps de 1, quelle que soit la taille demandee
    if not chemin:
        return None
    x, y, out = ctypes.c_float(), ctypes.c_float(), []
    for i in range(c.FPDFGlyphPath_CountGlyphSegments(chemin)):
        s = c.FPDFGlyphPath_GetGlyphPathSegment(chemin, i)
        c.FPDFPathSegment_GetPoint(s, x, y)
        out.append((c.FPDFPathSegment_GetType(s), x.value, y.value,
                    bool(c.FPDFPathSegment_GetClose(s))))
    return out or None


def _tracer_lettre(page, segments, a, b, cc, d, e, f, couleur) -> None:
    pt = lambda s: (a * s[1] + cc * s[2] + e, b * s[1] + d * s[2] + f)
    objet = c.FPDFPageObj_CreateNewPath(*pt(segments[0]))
    i = 1
    while i < len(segments):
        s = segments[i]
        if s[0] == c.FPDF_SEGMENT_MOVETO:
            c.FPDFPath_MoveTo(objet, *pt(s))
        elif s[0] == c.FPDF_SEGMENT_LINETO:
            c.FPDFPath_LineTo(objet, *pt(s))
        else:
            s2, s3 = segments[i + 1], segments[i + 2]
            c.FPDFPath_BezierTo(objet, *pt(s), *pt(s2), *pt(s3))
            i, s = i + 2, s3
        if s[3]:
            c.FPDFPath_Close(objet)
        i += 1
    c.FPDFPath_SetDrawMode(objet, c.FPDF_FILLMODE_WINDING, 0)
    c.FPDFPageObj_SetFillColor(objet, *couleur)
    c.FPDFPage_InsertObject(page, objet)


def _convertir_page(page, cache: dict) -> int:
    """Remplace le texte de la page par des traces. Renvoie le nombre de lettres sans dessin (hors espaces)."""
    texte = c.FPDFText_LoadPage(page)
    perdues, lettres, objets, precedente = 0, [], {}, None
    try:
        m, x, y = c.FS_MATRIX(), ctypes.c_double(), ctypes.c_double()
        r, v, b, al = (ctypes.c_uint() for _ in range(4))
        for i in range(c.FPDFText_CountChars(texte)):
            if c.FPDFText_IsGenerated(texte, i):
                continue
            # un tiret en fin de ligne est annonce comme une cesure (code 2) : c'est toujours un tiret
            code = 0x2D if c.FPDFText_IsHyphen(texte, i) == 1 else c.FPDFText_GetUnicode(texte, i)
            objet = c.FPDFText_GetTextObject(texte, i)
            if not objet:
                continue
            objets[ctypes.addressof(objet.contents)] = objet
            police = c.FPDFTextObj_GetFont(objet)
            cle = (ctypes.addressof(police.contents), code)
            if cle not in cache:
                cache[cle] = _trace(police, code)
            if cache[cle] is None:
                perdues += not chr(code).isspace()
                continue
            c.FPDFText_GetMatrix(texte, i, m)
            c.FPDFText_GetCharOrigin(texte, i, x, y)
            c.FPDFText_GetFillColor(texte, i, r, v, b, al)
            ici = (x.value, y.value)
            if ici == precedente:  # deux lettres au meme point : signe double (ligature) mal decoupe
                perdues += 1
            precedente = ici
            t = c.FPDFText_GetFontSize(texte, i)
            lettres.append((cache[cle], m.a * t, m.b * t, m.c * t, m.d * t, x.value, y.value,
                            (r.value, v.value, b.value, al.value)))
    finally:
        c.FPDFText_ClosePage(texte)
    if perdues:
        return perdues
    for l in lettres:
        _tracer_lettre(page, *l)
    for o in objets.values():
        c.FPDFPage_RemoveObject(page, o)
        c.FPDFPageObj_Destroy(o)
    c.FPDFPage_GenerateContent(page)
    return 0


def en_contours(pdf: bytes) -> bytes:
    """Le meme PDF, sans aucune police. Leve ValueError si une lettre ne peut pas etre dessinee."""
    doc = pdfium.PdfDocument(pdf)
    try:
        for n in range(len(doc)):
            page = doc[n]
            perdues = _convertir_page(page.raw, {})
            page.close()
            if perdues:
                raise ValueError(f"{perdues} lettre(s) sans dessin, page {n + 1}")
        tampon = io.BytesIO()
        doc.save(tampon)
        return tampon.getvalue()
    finally:
        doc.close()
