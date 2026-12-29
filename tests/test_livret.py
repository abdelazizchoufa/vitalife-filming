"""Livret A3 : pages, imposition, compte rendu, regle d'un seul examen (donnees fictives)."""
import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfReader
from reportlab.lib.pagesizes import A3, A4, landscape

from filming import livret
from filming.db import Base
from filming.main import creer_app


def test_ordre_imposition():
    # 4 pages : recto [4|1], verso [2|3] ; 8 pages : 2 feuilles imbriquees
    assert livret.ordre_imposition(4) == [(4, 1), (2, 3)]
    assert livret.ordre_imposition(8) == [(8, 1), (2, 7), (6, 3), (4, 5)]
    with pytest.raises(ValueError):
        livret.ordre_imposition(6)


def test_plan_multiple_de_4():
    for n in range(1, 7):
        plan = livret.pages_livret([f"f{i}" for i in range(n)])
        assert len(plan) % 4 == 0 and plan[0][0] == "couverture" and plan[-1][0] == "dos"


def test_age():
    assert livret.age("19870607", "20261215") == "39 ans"
    assert livret.age("20250901", "20261215") == "15 mois"


@pytest.fixture()
def client(cfg_test, tmp_path):
    app = creer_app(cfg_test, demarrer_suivi=False)
    base = Base(cfg_test.base_sqlite)
    dossier = cfg_test.dossier_stockage.parent / "films"
    dossier.mkdir(parents=True, exist_ok=True)
    base.cx.execute("DELETE FROM films WHERE id LIKE 'lv%'")
    import shutil; shutil.rmtree(dossier / "vignettes", ignore_errors=True)
    base.cx.execute("DELETE FROM comptes_rendus WHERE study_uid LIKE '9.9.%'")
    for uid in ("9.9.1", "9.9.2"):
        base.upsert_examen({"study_uid": uid, "orthanc_id": "o" + uid, "patient_nom": "TEST^FILMING",
                            "patient_id": "777001", "naissance": "19900201", "reception": "terminee",
                            "type_examen": "Scanner Lombaire", "date_examen": "20261215",
                            "premiere_image": "2026-12-15T09:00:00"})
    for i in range(3):
        Image.new("L", (3556, 4318), 60).save(dossier / f"lv{i}.png")
        base.ajouter_film({"id": f"lv{i}", "recu_le": f"2026-12-15T09:3{i}:00", "fichier": f"lv{i}.png",
                           "nb_images": 1})
        base.rattacher_film(f"lv{i}", "9.9.1", "test")
    with TestClient(app) as c:
        yield c, base


def test_livret_complet(client):
    c, base = client
    r = c.get("/api/examens/9.9.1/livret.pdf?mode=lecture")
    assert r.status_code == 200
    pdf = PdfReader(io.BytesIO(r.content))
    assert len(pdf.pages) == 8  # couverture + CR + 3 films + 2 blanches + dos
    assert abs(float(pdf.pages[0].mediabox.width) - A4[0]) < 1
    assert "APERÇU" not in pdf.pages[1].extract_text()  # plus de filigrane
    texte_cr = pdf.pages[1].extract_text()
    assert "TEST FILMING" in texte_cr and "39" not in texte_cr.split("Age")[0]

    r = c.get("/api/examens/9.9.1/livret.pdf?mode=impression")
    a3 = PdfReader(io.BytesIO(r.content))
    assert len(a3.pages) == 4  # 2 feuilles A3 recto-verso
    assert abs(float(a3.pages[0].mediabox.width) - landscape(A3)[0]) < 1


def test_compte_rendu_validation(client):
    c, base = client
    r = c.put("/api/examens/9.9.1/compte-rendu", json={"titre": "Scanner lombaire", "resultats": "- Normal",
                                                     "conclusion": "Examen normal.", "medecin": "Dr Test"})
    assert r.status_code == 200 and r.json()["statut"] == "brouillon"
    v = r.json()["version"]
    assert c.post("/api/examens/9.9.1/compte-rendu/valider", json={"utilisateur": "", "version": v}).status_code == 400
    r = c.post("/api/examens/9.9.1/compte-rendu/valider", json={"utilisateur": "Dr Test", "version": v})
    assert r.json()["statut"] == "valide"
    pdf = PdfReader(io.BytesIO(c.get("/api/examens/9.9.1/livret.pdf").content))
    assert "APERÇU" not in pdf.pages[1].extract_text()
    assert "Examen normal." in pdf.pages[1].extract_text()
    # une modification annule la validation ; ancienne version refusee
    r2 = c.put("/api/examens/9.9.1/compte-rendu", json={"conclusion": "x", "version": r.json()["version"]})
    assert r2.json()["statut"] == "brouillon"
    assert c.put("/api/examens/9.9.1/compte-rendu", json={"conclusion": "y", "version": v}).status_code == 409


def test_sans_film_refuse(client):
    c, _ = client
    r = c.get("/api/examens/9.9.2/livret.pdf")
    assert r.status_code == 400 and "Aucun film" in r.json()["detail"]


def test_films_dans_ordre_d_arrivee(client, monkeypatch):
    """Meme seconde d'arrivee : l'ordre d'enregistrement fait foi, une page par film."""
    c, base = client
    vus = []
    from filming import livret as lv
    vrai = lv.page_image
    monkeypatch.setattr(lv, "page_image", lambda cv, ctx, image, n, total, P: (vus.append((image[0].name, n)), vrai(cv, ctx, image, n, total, P)))
    base.cx.execute("UPDATE films SET recu_le='2026-12-15T09:30:00' WHERE id LIKE 'lv%'")
    assert c.get("/api/examens/9.9.1/livret.pdf").status_code == 200
    assert vus == [("lv0.png", 3), ("lv1.png", 4), ("lv2.png", 5)]


def test_livret_depuis_demande_bmvie(client):
    """Films de l'impression virtuelle ranges a une demande BMVie, sans images DICOM."""
    from filming.ris import Demande
    c, base = client
    base.cx.execute("DELETE FROM films WHERE id LIKE 'lr%'")
    base.cx.execute("DELETE FROM comptes_rendus WHERE study_uid LIKE 'ris:9%'")
    base.enregistrer_demande(Demande(id="990001", date="2026-12-15T08:46:00", patient_bmvie="555",
                                     nom="TEST FILMING", naissance="19900201", sexe="F",
                                     actes=[{"id": "880001", "nom": "Scanner Cérébral", "statut": "3"}],
                                     numero="12", adresse_par=""))

    from pathlib import Path
    for i in range(2):
        f = f"lr{i}.png"
        Image.new("L", (3556, 4318), 90).save(Path(c.app.state.cfg.dossier_stockage.parent / "films" / f))
        base.ajouter_film({"id": f"lr{i}", "recu_le": f"2026-12-15T09:4{i}:00", "fichier": f, "nb_images": 1})
        base.lier_film_demande(f"lr{i}", "990001")
    # un film d'un autre patient ne doit jamais s'y glisser
    base.ajouter_film({"id": "lrX", "recu_le": "2026-12-15T09:45:00", "fichier": "lr0.png", "nb_images": 1})
    base.lier_film_demande("lrX", "990002")

    e = c.get("/api/examens/ris:990001").json()
    assert e["type_examen"] == "Scanner Cérébral"
    r = c.put("/api/examens/ris:990001/compte-rendu", json={"indication": "Céphalées.", "resultats": "Normal."})
    assert r.status_code == 200
    r = c.get("/api/examens/ris:990001/livret.pdf?mode=lecture")
    assert r.status_code == 200
    pdf = PdfReader(io.BytesIO(r.content))
    assert len(pdf.pages) == 8  # couverture + CR + 2 films + 3 blanches + dos
    assert "Céphalées." in pdf.pages[1].extract_text()
    assert c.get("/api/examens/ris:999999/livret.pdf").status_code == 404


def test_marge_impression_centree():
    from filming.livret import imposer
    from reportlab.pdfgen import canvas
    t = io.BytesIO(); c = canvas.Canvas(t, pagesize=A4)
    for _ in range(4):
        c.rect(0, 0, A4[0], A4[1], fill=1); c.showPage()
    c.save()
    a3 = PdfReader(io.BytesIO(imposer(t.getvalue(), 4.5)))
    assert len(a3.pages) == 2 and abs(float(a3.pages[0].mediabox.width) - landscape(A3)[0]) < 1


def test_composition_libre_des_films(client, monkeypatch):
    c, base = client
    vus = []
    from filming import livret as lv
    vrai = lv.page_image
    monkeypatch.setattr(lv, "page_image", lambda cv, ctx, image, n, total, P: (
        vus.append((image[0].name if isinstance(image, tuple) else "compo", image[1] if isinstance(image, tuple) else None, n)),
        vrai(cv, ctx, image, n, total, P)))
    j = c.get("/api/examens/9.9.1/composition").json()
    assert [f["id"] for f in j["films"]] == ["lv0", "lv1", "lv2"]
    # par defaut : un film par page, dans l'ordre d'arrivee
    assert [pg["lignes"][0]["cases"][0]["ref"] for pg in j["pages"]] == ["f:lv0", "f:lv1", "f:lv2"]
    # lv2 seul en premier ; puis lv0 et lv1 cote a cote (cases de largeur libre, lv1 remplit sa case)
    assert c.put("/api/films/lv0/reglages", json={"reglages": {"rotation": 90, "contraste": 1.3}}).status_code == 200
    pages = [{"lignes": [{"h": 1, "cases": [{"w": 1, "ref": "f:lv2"}]}]},
             {"lignes": [{"h": 1, "cases": [{"w": 0.7, "ref": "f:lv0"}, {"w": 0.3, "ref": "f:lv1", "mode": "remplir"}]}]},
             {"lignes": [{"h": 1, "cases": [{"w": 1, "ref": None}]}]}]
    r = c.put("/api/examens/9.9.1/composition", json={"pages": pages})
    assert r.status_code == 200 and r.json()["pages"][1]["lignes"][0]["cases"][1]["mode"] == "remplir"
    plan = c.get("/api/examens/9.9.1/livret/plan").json()
    assert plan["films"] == 3 and plan["pages_images"] == 2 and plan["pages"] == 8 and plan["blanches"] == 3
    assert c.get("/api/examens/9.9.1/livret.pdf").status_code == 200
    assert [(v[0], v[2]) for v in vus] == [("lv2.png", 3), ("compo", 4)]
    # reference inconnue, mode inconnu, reglages invalides : refus
    pages[0]["lignes"][0]["cases"][0]["ref"] = "f:inconnu"
    assert c.put("/api/examens/9.9.1/composition", json={"pages": pages}).status_code == 400
    pages[0]["lignes"][0]["cases"][0].update(ref="f:lv2", mode="etirer")
    assert c.put("/api/examens/9.9.1/composition", json={"pages": pages}).status_code == 400
    assert c.put("/api/films/lv0/reglages", json={"reglages": {"rotation": 45}}).status_code == 400
    # corbeille : le film disparait du livret et de la palette, rien n'est efface ; restaure, il revient a la fin
    assert c.post("/api/films/lv1/corbeille", json={"utilisateur": "test"}).status_code == 200
    j = c.get("/api/examens/9.9.1/composition").json()
    assert [f["id"] for f in j["films"]] == ["lv0", "lv2"] and [f["id"] for f in j["corbeille"]] == ["lv1"]
    assert "f:lv1" not in str(j["pages"])
    assert c.get("/api/examens/9.9.1/livret/plan").json()["films"] == 2
    # restaure sans rien avoir touche : il reprend sa place, sans doublon
    assert c.post("/api/films/lv1/corbeille", json={"restaurer": True}).status_code == 200
    j = c.get("/api/examens/9.9.1/composition").json()
    assert not j["corbeille"] and str(j["pages"]).count("f:lv1") == 1 and len(j["pages"]) == 3
    # retire, composition modifiee entre-temps (sa case enregistree vide), puis restaure : ajoute a la fin
    c.post("/api/films/lv1/corbeille", json={})
    assert c.put("/api/examens/9.9.1/composition", json={"pages": c.get("/api/examens/9.9.1/composition").json()["pages"]}).status_code == 200
    c.post("/api/films/lv1/corbeille", json={"restaurer": True})
    j = c.get("/api/examens/9.9.1/composition").json()
    assert str(j["pages"]).count("f:lv1") == 1 and j["pages"][-1]["lignes"][0]["cases"][0]["ref"] == "f:lv1"
    # tout vider : plus d'images, le livret est refuse
    vide = [{"lignes": [{"h": 1, "cases": [{"w": 1, "ref": None}]}]}]
    assert c.put("/api/examens/9.9.1/composition", json={"pages": vide}).status_code == 200
    assert c.get("/api/examens/9.9.1/livret/plan").status_code == 400
    assert c.get("/api/films/lv0/vignette.png").status_code == 200
    r = c.get('/api/films/lv0/rendu.png?r={"rotation":90,"recadrage":[0,0,0.5,0.5]}')
    assert r.status_code == 200


def test_reglages_globaux():
    from PIL import Image as Im
    from filming.livret import appliquer_reglages
    im = Im.new("L", (400, 300), 100)
    assert appliquer_reglages(im, {"rotation": 90}).size == (300, 400)
    assert appliquer_reglages(im, {"recadrage": [0, 0, 0.5, 0.5]}).size == (200, 150)
    assert appliquer_reglages(im, {"luminosite": 1.2}).getpixel((0, 0)) == 120
    assert appliquer_reglages(im, None) is im or appliquer_reglages(im, None).getpixel((0, 0)) == 100


# --- Compte rendu long : jamais refuse, jamais coupe ---------------------------------------

def _cr(lignes: int) -> dict:
    return {"titre": "TDM FICTIVE", "technique": "Technique fictive.", "medecin": "Dr Exemplaire",
            "resultats": "\n".join(f"- Ligne{n:03d} sans anomalie." for n in range(lignes)), "conclusion": "Conclusion fictive."}


def _texte(pdf: bytes) -> list[str]:
    return [p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages]


@pytest.mark.parametrize("lignes,pages,taille", [(10, 1, 10.9), (28, 1, 10.4), (60, 2, 10.9), (150, 4, 10.9)])
def test_compte_rendu_long(client, lignes, pages, taille):
    c, base = client
    e, cr = base.examen("9.9.1"), _cr(lignes)
    ctx = livret.contexte(base, e, {})
    assert livret.mise_en_page_cr(ctx, cr, livret._polices())[0] == taille
    t = _texte(livret.lecture(base, e, cr, [Image.new("L", (90, 120))] * 3, {}, False))
    assert len(t) % 4 == 0 and livret.nb_pages_cr(base, e, cr, {}) == pages
    corps = t[1:1 + pages]
    assert [n for n in range(lignes) if f"Ligne{n:03d}" not in "".join(corps)] == []
    assert ["Dr Exemplaire" in x for x in corps] == [False] * (pages - 1) + [True]
    assert ["Suite du compte rendu" in x for x in corps] == [True] * (pages - 1) + [False]
    assert all("TEST FILMING" in x for x in corps)  # le patient est ecrit sur chaque page


def test_titre_de_partie_jamais_seul_en_bas(client):
    c, base = client
    ctx = livret.contexte(base, base.examen("9.9.1"), {})
    for n in range(20, 70):
        for page in livret.mise_en_page_cr(ctx, _cr(n), livret._polices())[1]:
            assert page[-1][1]["type"] != "titre" and all(y - x["h"] + 14 >= livret.BAS_CR - 1 for y, x in page)


def test_un_seul_paragraphe_enorme(client):
    c, base = client
    e = base.examen("9.9.1")
    cr = {"titre": "TDM", "resultats": " ".join(f"Mot{n:04d}" for n in range(1500))}
    corps = "".join(_texte(livret.lecture(base, e, cr, [Image.new("L", (90, 120))], {}, False)))
    assert [n for n in range(1500) if f"Mot{n:04d}" not in corps] == []


def test_plan_compte_les_pages_du_compte_rendu(client):
    c, base = client
    base.cx.execute("DELETE FROM etat WHERE cle='composition:9.9.1'")
    r = c.get("/api/examens/9.9.1/livret/plan").json()
    assert r.get("pages_cr") == 1, r
    base.ecrire_compte_rendu("9.9.1", _cr(60), None)
    p = c.get("/api/examens/9.9.1/livret/plan").json()
    r = c.get("/api/examens/9.9.1/livret.pdf?mode=lecture")
    assert (p["pages_cr"], p["pages"], r.status_code, len(_texte(r.content))) == (2, 8, 200, 8)
