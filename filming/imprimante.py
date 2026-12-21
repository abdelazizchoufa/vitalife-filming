"""Impression directe du livret A3 sur la Konica, sans passer par Chrome ni par les
reglages manuels du pilote.

- Format, orientation, recto-verso (bord court) et resolution sont imposes ici.
- Chaque feuille A3 est rendue par PDFium a la resolution native de l'imprimante
  (600 dpi), par bandes pour economiser la memoire du PC.
- Le placement tient compte de la zone non imprimable reelle de l'imprimante
  (PHYSICALOFFSET) : la feuille est posee sur la page physique, donc centree au pixel.

Le nom du patient n'apparait pas dans le nom du travail d'impression.
"""
from __future__ import annotations

import logging

log = logging.getLogger("filming.imprimante")

DMPAPER_A3 = 8
DMORIENT_PAYSAGE = 2
DMDUP_BORD_COURT = 3
DPI_MAX = 600
BANDES_PX = 1200  # hauteur d'une bande de rendu (pixels) : ~36 Mo en couleur a 600 dpi


class ErreurImpression(Exception):
    pass


def etat(file_windows: str) -> dict:
    import win32print
    try:
        h = win32print.OpenPrinter(file_windows)
    except Exception as exc:
        raise ErreurImpression(f"Imprimante « {file_windows} » introuvable sur ce PC.") from exc
    try:
        i = win32print.GetPrinter(h, 2)
        return {"statut": i["Status"], "travaux": i["cJobs"], "pilote": i["pDriverName"]}
    finally:
        win32print.ClosePrinter(h)


def imprimer_pdf_a3(pdf_a3: bytes, file_windows: str, nom_travail: str = "Livret CT",
                    copies: int = 1) -> int:
    """Imprime un PDF deja impose en A3 paysage. Retourne le nombre de feuilles (faces)."""
    import pypdfium2 as pdfium
    import win32con
    import win32gui
    import win32print
    import win32ui
    from PIL import ImageWin

    h = win32print.OpenPrinter(file_windows)
    try:
        dm = win32print.GetPrinter(h, 2)["pDevMode"]
    finally:
        win32print.ClosePrinter(h)
    dm.PaperSize = DMPAPER_A3
    dm.Orientation = DMORIENT_PAYSAGE
    dm.Duplex = DMDUP_BORD_COURT
    dm.PrintQuality = DPI_MAX
    dm.YResolution = DPI_MAX
    dm.Copies = max(1, int(copies))
    dm.Fields |= (win32con.DM_PAPERSIZE | win32con.DM_ORIENTATION | win32con.DM_DUPLEX
                  | win32con.DM_PRINTQUALITY | win32con.DM_YRESOLUTION | win32con.DM_COPIES)

    hdc = win32gui.CreateDC("WINSPOOL", file_windows, dm)
    dc = win32ui.CreateDCFromHandle(hdc)
    try:
        dpi_x, dpi_y = dc.GetDeviceCaps(88), dc.GetDeviceCaps(90)
        larg_phys, haut_phys = dc.GetDeviceCaps(110), dc.GetDeviceCaps(111)
        dec_x, dec_y = dc.GetDeviceCaps(112), dc.GetDeviceCaps(113)
        if larg_phys < haut_phys:
            raise ErreurImpression("Le pilote n'a pas accepté l'orientation paysage A3.")
        doc = pdfium.PdfDocument(pdf_a3)
        n = len(doc)
        dc.StartDoc(nom_travail)
        for i in range(n):
            page = doc[i]
            lp, hp = page.get_size()  # points
            ex, ey = larg_phys / lp, haut_phys / hp  # page PDF -> page physique entiere
            dc.StartPage()
            y = 0
            while y < haut_phys:
                y2 = min(haut_phys, y + BANDES_PX)
                haut_pt, bas_pt = y / ey, hp - y2 / ey
                bande = page.render(scale=ex, crop=(0, bas_pt, 0, haut_pt),
                                    may_draw_forms=False, optimize_mode="print").to_pil()
                if bande.mode != "RGB":
                    bande = bande.convert("RGB")
                ImageWin.Dib(bande).draw(dc.GetHandleOutput(),
                                         (-dec_x, y - dec_y, larg_phys - dec_x, y2 - dec_y))
                del bande
                y = y2
            dc.EndPage()
            page.close()
        dc.EndDoc()
        doc.close()
        log.info("Livret envoye a %s : %d faces, %d dpi, decalage %d,%d px",
                 file_windows, n, dpi_x, dec_x, dec_y)
        return n
    except Exception:
        try:
            dc.AbortDoc()
        except Exception:
            pass
        raise
    finally:
        dc.DeleteDC()
