"""Rattachement a la main : films -> dossier, examen -> demande BMVie (donnees fictives)."""
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from filming.main import creer_app
from filming.ris import Demande

CR = {"titre": "SCANNER", "resultats": "Texte fictif.", "conclusion": "RAS", "procedure_id": "1"}


@pytest.fixture()
def client(cfg_test):
    app = creer_app(cfg_test, demarrer_suivi=False)
    base = app.state.base
    for t in ("films", "examens", "demandes", "comptes_rendus"):
        base.cx.execute(f"DELETE FROM {t}")
    from datetime import date
    jour = date.today().isoformat()
    for i, nom in (("800001", "TEST FILMING"), ("800002", "AUTRE PERSONNE")):
        base.enregistrer_demande(Demande(id=i, date=jour + "T08:00:00", patient_bmvie="77" + i, nom=nom,
                                         naissance="19900201", sexe="F", actes=[{"id": "1", "nom": "Scanner Lombaire"}]))
    base.upsert_examen({"study_uid": "7.7.1", "orthanc_id": "o", "patient_nom": "TST", "patient_id": "9",
                        "reception": "terminee", "nb_images": 0, "premiere_image": jour + "T09:00:00"})
    dossier = cfg_test.dossier_stockage.parent / "films"
    dossier.mkdir(parents=True, exist_ok=True)
    for i in range(3):
        Image.new("L", (200, 240), 60).save(dossier / f"ra{i}.png")
        base.ajouter_film({"id": f"ra{i}", "recu_le": f"{jour}T09:3{i}:00", "fichier": f"ra{i}.png", "nb_images": 1})
        base.enregistrer_lecture(f"ra{i}", "ILLISIBLE", None, "ok")
    yield TestClient(app), base, app.state.suivi
    for t in ("films", "examens", "demandes", "comptes_rendus"):
        base.cx.execute(f"DELETE FROM {t}")


def test_films_vers_dossier_bmvie_puis_examen(client):
    c, base, suivi = client
    r = c.post("/api/films/rattacher", json={"films": ["ra0", "ra1", "ra2"], "vers": "ris:800001"})
    assert r.status_code == 200 and r.json() == {"vers": "ris:800001", "films": 3}
    suivi._lier_ris(); suivi._classer()  # l'automatique ne defait pas le choix
    assert {f["ris_id"] for f in base.films()} == {"800001"} and not any(f["study_uid"] for f in base.films())
    assert c.get("/api/examens/ris:800001/livret/plan").json()["films"] == 3
    base.ecrire_compte_rendu("ris:800001", {**CR, "resultats": "Tape ici."}, None)

    # l'examen arrive, relie a la main : films et compte rendu le suivent, un seul dossier
    r = c.post("/api/examens/7.7.1/demande", json={"ris_id": "800001"})
    assert r.status_code == 200 and r.json()["films_rattaches"] == 3 and "à vérifier" in r.json()["ris_motif"]
    assert c.get("/api/examens/7.7.1/livret/plan").json()["films"] == 3
    assert c.get("/api/examens/7.7.1/compte-rendu").json()["resultats"] == "Tape ici."
    lignes = [x for x in c.get("/api/tableau").json()["lignes"] if x["uid"] in ("7.7.1", "ris:800001")]
    assert [x["uid"] for x in lignes] == ["7.7.1"]


def test_film_vers_demande_deja_recue_va_dans_l_examen(client):
    c, base, _ = client
    c.post("/api/examens/7.7.1/demande", json={"ris_id": "800001"})
    assert c.post("/api/films/ra0/rattacher", json={"study_uid": "ris:800001"}).json()["study_uid"] == "7.7.1"


def test_detacher_reste_detache(client):
    c, base, suivi = client
    base.enregistrer_lecture("ra0", "TEST FILMING", "19900201", "ok")
    suivi._lier_ris()
    assert base.film("ra0")["ris_id"] == "800001"  # automatique
    c.post("/api/films/rattacher", json={"films": ["ra0"], "vers": None})
    c.post("/api/examens/7.7.1/demande", json={"ris_id": "800001"})
    c.post("/api/examens/7.7.1/demande", json={"ris_id": None})
    suivi._lier_ris(); suivi._classer()
    assert base.film("ra0")["ris_id"] is None and base.examen("7.7.1")["ris_id"] is None


def test_changer_de_demande_retire_le_mauvais_compte_rendu(client):
    c, base, _ = client
    c.post("/api/examens/7.7.1/demande", json={"ris_id": "800002"})
    base.importer_compte_rendu("7.7.1", CR)
    r = c.post("/api/examens/7.7.1/demande", json={"ris_id": "800001"}).json()
    assert base.compte_rendu("7.7.1") is None and not r["compte_rendu_garde"]
    base.ecrire_compte_rendu("7.7.1", CR, None)  # ecrit ici : jamais efface
    assert c.post("/api/examens/7.7.1/demande", json={"ris_id": "800002"}).json()["compte_rendu_garde"]
    assert base.compte_rendu("7.7.1")


def test_erreurs_claires(client):
    c, *_ = client
    assert c.post("/api/films/rattacher", json={"films": ["ra0"], "vers": "ris:0"}).status_code == 404
    assert c.post("/api/films/rattacher", json={"films": ["absent"], "vers": None}).status_code == 404
    assert c.post("/api/examens/7.7.1/demande", json={"ris_id": "0"}).status_code == 404
    assert c.post("/api/demandes/chercher", json={"jour": "2026-12-15"}).status_code == 400  # BMVie non configure


def test_supprimer_de_a_classer(client):
    c, base, suivi = client
    url = "/api/a-classer/supprimer"
    assert c.post(url, json={"films": ["ra0", "ra1"], "examens": ["7.7.1"]}).status_code == 200
    assert {f["id"] for f in c.get("/api/films").json() if f["corbeille"]} == {"ra0", "ra1"}
    assert c.get("/api/examens").json()[0]["corbeille"]
    from datetime import date
    assert "7.7.1" not in [x["uid"] for x in c.get("/api/tableau").json()["lignes"]]
    # l'automatique ne ressort ni ne range un element supprime, meme s'il ressemble a un patient du jour
    base.enregistrer_lecture("ra0", "TEST FILMING", "19900201", "ok")
    base.upsert_examen({"study_uid": "7.7.1", "orthanc_id": "o", "patient_nom": "TEST^FILMING", "naissance": "19900201"})
    suivi._lier_ris()
    suivi._classer()
    assert base.film("ra0")["ris_id"] is None and base.examen("7.7.1")["ris_id"] is None
    # remis : de nouveau pris en charge
    assert c.post(url, json={"films": ["ra0"], "examens": ["7.7.1"], "restaurer": True}).status_code == 200
    suivi._lier_ris()
    assert base.film("ra0")["ris_id"] == "800001" and base.examen("7.7.1")["ris_id"] == "800001"
    # deja range : refuse, rien n'est supprime
    assert c.post(url, json={"films": ["ra0", "ra2"]}).status_code == 409
    assert not base.film("ra2")["corbeille"] and not base.film("ra0")["corbeille"]
    assert c.post(url, json={"films": ["inconnu"]}).status_code == 404 and c.post(url, json={}).status_code == 404


def test_examen_supprime_revient_si_nouvelles_images(client):
    c, base, _ = client
    ex = {"study_uid": "7.7.1", "orthanc_id": "o"}
    base.upsert_examen({**ex, "nb_images": 10})
    c.post("/api/a-classer/supprimer", json={"examens": ["7.7.1"]})
    base.upsert_examen({**ex, "nb_images": 10})
    assert base.examen("7.7.1")["corbeille"]
    base.upsert_examen({**ex, "nb_images": 12})
    assert not base.examen("7.7.1")["corbeille"]
    c.post("/api/a-classer/supprimer", json={"examens": ["7.7.1"]})
    base.ajouter_images("7.7.1", [{"instance_id": "im-nouvelle", "source": "image"}])
    assert not base.examen("7.7.1")["corbeille"]
    base.cx.execute("DELETE FROM ajouts WHERE instance_id='im-nouvelle'")
