"""Ce qui part a l'imprimante : texte deja dessine (aucune police), images a sa finesse exacte."""
import io
import json

import numpy as np
import pypdfium2 as pdfium
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfReader
from reportlab.pdfgen import canvas

from filming import composition, livret
from filming.contours import en_contours
from filming.db import Base
from filming.main import creer_app

TEXTE = "Scanner Cérébral à ç É È œ « ≥ 5 µm² » l’IRM – 12° ± 3 fin-"


def _polices(pdf: bytes) -> int:
    def dans(res):
        res = res.get_object() if res else {}
        polices = res.get("/Font")
        n = len(polices.get_object()) if polices is not None else 0
        for x in (res.get("/XObject") or {}).values():
            x = x.get_object()
            n += dans(x.get("/Resources")) if x.get("/Subtype") == "/Form" else 0
        return n
    return sum(dans(p.get("/Resources")) for p in PdfReader(io.BytesIO(pdf)).pages)


def _gris(pdf: bytes, page: int = 0):
    doc = pdfium.PdfDocument(pdf)
    return np.asarray(doc[page].render(scale=2).to_pil().convert("L"), dtype=int)


def test_accents_dessines_a_l_identique():
    P, t = livret._polices(), io.BytesIO()
    c = canvas.Canvas(t, pagesize=(560, 260))
    for i, police in enumerate(P.values()):
        c.setFont(police, 15)
        c.drawString(12, 230 - i * 28, TEXTE)
    c.save()
    avant, apres = t.getvalue(), en_contours(t.getvalue())
    assert _polices(avant) > 0 and _polices(apres) == 0
    a, b = _gris(avant), _gris(apres)
    assert (a < 128).sum() > 5000  # il y a bien du texte
    assert abs((a < 128).sum() - (b < 128).sum()) < 0.06 * (a < 128).sum()
    assert (abs(a - b) > 200).mean() < 0.001


def test_signe_impossible_a_dessiner_est_signale(monkeypatch):
    t = io.BytesIO()
    c = canvas.Canvas(t)
    c.setFont(livret._polices()["regulier"], 12)
    c.drawString(50, 500, "ABC")
    c.save()
    monkeypatch.setattr("filming.contours._trace", lambda police, code: None)
    with pytest.raises(ValueError):
        en_contours(t.getvalue())


def test_ligatures_word_deviennent_des_lettres():
    assert livret.balises("ﬁne ﬂexion") == "fine flexion"


def test_page_composee_a_la_finesse_de_l_imprimante():
    pg = composition.page_preset("4", ["f:1", "f:2", None, None])
    ims = {"f:1": Image.new("L", (800, 900), 90), "f:2": Image.new("L", (800, 900), 90)}
    ecran, papier = composition.composer(pg, ims), composition.composer(pg, ims, dpi=600)
    assert ecran.size == (1746, 2400) and papier.mode == "L"
    assert papier.width == pytest.approx(198 / 25.4 * 600, abs=8)
    couleur = composition.composer(pg, {**ims, "f:2": Image.new("RGB", (80, 90), "red")}, dpi=600)
    assert couleur.mode == "RGB"


@pytest.fixture()
def dossier(cfg_test, monkeypatch):
    app = creer_app(cfg_test, demarrer_suivi=False)
    base = Base(cfg_test.base_sqlite)
    films = cfg_test.dossier_stockage.parent / "films"
    films.mkdir(parents=True, exist_ok=True)
    base.cx.execute("DELETE FROM films WHERE id LIKE 'fin%'")
    for uid in ("9.8.1", "9.8.2"):
        base.upsert_examen({"study_uid": uid, "orthanc_id": "o" + uid, "patient_nom": "TEST^FILMING",
                            "patient_id": "777002", "naissance": "19900201", "reception": "terminee",
                            "type_examen": "Scanner Cérébral", "date_examen": "20261229",
                            "premiere_image": "2026-12-29T09:00:00"})
    for i in range(3):
        Image.new("L", (889, 1080), 60).save(films / f"fin{i}.png")
        base.ajouter_film({"id": f"fin{i}", "recu_le": f"2026-12-29T09:3{i}:00", "fichier": f"fin{i}.png", "nb_images": 1})
        base.rattacher_film(f"fin{i}", "9.8.1" if i < 2 else "9.8.2", "test")
    with TestClient(app) as c:
        yield c, base


def test_livret_envoye_sans_police_et_a_600_points(dossier, cfg_test, monkeypatch):
    c, base = dossier
    envoyes = []
    cfg_test.finition, cfg_test.imprimante_ip = "livret", "10.0.0.9"
    monkeypatch.setattr("filming.ipp.imprimer", lambda hote, pdf, *a, **k: envoyes.append(pdf) or "")
    r = c.post("/api/examens/9.8.1/livret/imprimer", json={"utilisateur": "test"})
    assert r.status_code == 200 and r.json()["avertissement"] == ""
    assert _polices(envoyes[0]) == 0
    largeurs = [im.width for p in pdfium.PdfDocument(envoyes[0]) for o in p.get_objects()
                if o.type == 3 for im in [o.get_bitmap().to_pil()] if im.mode == "L"]
    assert largeurs and min(largeurs) > 4000  # film de 889 points agrandi sur le PC, avec lissage
    # si un signe ne peut pas etre dessine : le livret sort quand meme, avec un avertissement clair
    monkeypatch.setattr("filming.contours._trace", lambda police, code: None)
    r = c.post("/api/examens/9.8.1/livret/imprimer", json={"utilisateur": "test"})
    assert r.status_code == 200 and "relisez" in r.json()["avertissement"]


def test_livret_trop_lourd_refait_moins_fin(monkeypatch):
    demandes = []
    monkeypatch.setattr(livret, "lecture", lambda *a: demandes.append(a[-1]) or b"x")
    monkeypatch.setattr(livret, "imposer", lambda pdf, marge: b"x" * (100 if demandes[-1] else 10))
    assert len(livret.pour_impression(None, {}, None, [], {}, False, 50)) == 10
    assert demandes == [600, 400, 0]


def test_regler_plusieurs_images_d_un_coup(dossier):
    c, base = dossier
    regle = lambda i: json.loads(base.film(i)["reglages"] or "null")
    url = "/api/examens/9.8.1/reglages"
    clair = {"luminosite": 1.2, "contraste": 1.1}
    r = c.put(url, json={"images": [{"ref": "f:fin0", "reglages": clair},
                                    {"ref": "f:fin1", "reglages": {**clair, "rotation": 90}}]})
    assert r.status_code == 200 and r.json() == {"images": 2}
    assert regle("fin0") == clair and regle("fin1")["rotation"] == 90
    # une image d'un autre dossier dans la liste : tout est refuse, rien ne change
    r = c.put(url, json={"images": [{"ref": "f:fin0", "reglages": None}, {"ref": "f:fin2", "reglages": clair}]})
    assert r.status_code == 404
    assert regle("fin0") == clair and not regle("fin2")
    assert c.put(url, json={"images": [{"ref": "f:fin0", "reglages": None}]}).status_code == 200
    assert not regle("fin0")
