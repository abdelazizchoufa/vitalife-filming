"""Impression directe : rien n'est envoye a une vraie imprimante (pilote simule)."""
import io
import sys
import types

from PIL import Image, ImageWin
from reportlab.lib.pagesizes import A3, A4, landscape
from reportlab.pdfgen import canvas

from filming import imprimante, livret


class FauxDC:
    caps = {88: 600, 90: 600, 110: 9920, 111: 7014, 112: 100, 113: 100}

    def __init__(self):
        self.pages, self.feuille, self.doc = [], None, None

    def GetDeviceCaps(self, i): return self.caps[i]
    def StartDoc(self, nom): self.doc = nom
    def StartPage(self): self.feuille = Image.new("RGB", (9920 - 200, 7014 - 200), "white")
    def EndPage(self): self.pages.append(self.feuille)
    def EndDoc(self): pass
    def AbortDoc(self): pass
    def DeleteDC(self): pass
    def GetHandleOutput(self): return self


def test_impression_centree(monkeypatch):
    dc = FauxDC()
    dm = types.SimpleNamespace(Fields=0)
    win32print = types.SimpleNamespace(OpenPrinter=lambda n: 1, ClosePrinter=lambda h: None,
                                       GetPrinter=lambda h, n: {"pDevMode": dm})
    win32con = types.SimpleNamespace(DM_PAPERSIZE=1, DM_ORIENTATION=2, DM_DUPLEX=4, DM_PRINTQUALITY=8,
                                     DM_YRESOLUTION=16, DM_COPIES=32)
    monkeypatch.setitem(sys.modules, "win32print", win32print)
    monkeypatch.setitem(sys.modules, "win32con", win32con)
    monkeypatch.setitem(sys.modules, "win32gui", types.SimpleNamespace(CreateDC=lambda *a: 1))
    monkeypatch.setitem(sys.modules, "win32ui", types.SimpleNamespace(CreateDCFromHandle=lambda h: dc))

    def dessiner(self, hdc, box):  # colle la bande dans la zone imprimable simulee
        x0, y0, x1, y1 = box
        hdc.feuille.paste(self.image.resize((x1 - x0, y1 - y0)), (x0, y0))
    monkeypatch.setattr(ImageWin.Dib, "__init__", lambda self, im: setattr(self, "image", im))
    monkeypatch.setattr(ImageWin.Dib, "draw", dessiner)

    # 4 pages A4 noires -> livret A3 avec marge de 4,5 mm
    t = io.BytesIO(); c = canvas.Canvas(t, pagesize=A4)
    for _ in range(4):
        c.rect(0, 0, A4[0], A4[1], fill=1); c.showPage()
    c.save()
    faces = imprimante.imprimer_pdf_a3(livret.imposer(t.getvalue(), 4.5), "Konica TEST")
    assert faces == 2 and dc.doc == "Livret CT"
    assert dm.PaperSize == 8 and dm.Orientation == 2 and dm.Duplex == 3 and dm.PrintQuality == 600

    import numpy as np
    a = np.asarray(dc.pages[0].convert("L")) < 128
    ys, xs = np.where(a)
    # marges blanches egales a gauche/droite et en haut/bas sur la page physique (+100 px de decalage)
    g, d = xs.min() + 100, 9920 - (xs.max() + 100) - 1
    h, b = ys.min() + 100, 7014 - (ys.max() + 100) - 1
    assert abs(g - d) <= 2 and abs(h - b) <= 2
    assert 100 <= h <= 112  # 4,5 mm a 600 dpi = 106 px (cote limitant : la hauteur)
