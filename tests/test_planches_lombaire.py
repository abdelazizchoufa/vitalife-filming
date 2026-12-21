"""Phase 2 - critere de validation : un lombaire de 2 x 480 coupes donne des
planches correctes, avec reperes D/G et echelle verifies."""
import io

import numpy as np
import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from filming import modeles, planches
from filming.main import creer_app
from outils import envoi, synth

from conftest import PORT_DICOM_TEST, attendre_stable

H = "127.0.0.1"


@pytest.fixture(scope="module")
def lombaire(suivi_test):
    ex = synth.lombaire(nom="TEST^PLANCHES", pid="1249001")
    envoi.envoyer(synth.generer(ex), H, PORT_DICOM_TEST)
    attendre_stable(suivi_test, ex.study_uid)
    return ex.study_uid


@pytest.fixture(scope="module")
def api(cfg_test, orthanc_test):
    return TestClient(creer_app(cfg_test, demarrer_suivi=False))


def test_detection_sans_bodypart():
    ms = modeles.charger()
    assert modeles.detecter(ms, ["", "SPINE_STND", "SPINE_BONE"])[0].id == "rachis_lombaire"
    assert modeles.detecter(ms, ["HEAD_STND"])[0].id == "cerebral"
    assert modeles.detecter(ms, ["C-SPINE STND"])[0].id == "rachis_cervical"
    # "UpperExtremity" (BodyPartExamined faux) n'est jamais lu : rien ne le reconnait
    assert modeles.detecter(ms, ["", None])[0].id == "generique"


def test_proposition_lombaire(api, lombaire):
    r = api.post(f"/api/examens/{lombaire}/planches/proposer", json={})
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["modele_id"] == "rachis_lombaire" and p["modele_confirme"] is False
    assert [b["series_desc"] for b in p["blocs"]] == ["SPINE_STND", "SPINE_BONE"]
    assert [b["fenetre"] for b in p["blocs"]] == [[350, 50], [2000, 500]]
    assert [len(b["cases"]) for b in p["blocs"]] == [24, 24]
    assert p["grille"] == [3, 4] and p["nb_pages"] == 4
    # Ordre spatial : de la tete vers les pieds, extremites de la serie incluses
    for b in p["blocs"]:
        pos = [k["_a"]["position_mm"] for k in b["cases"]]
        assert pos == sorted(pos, reverse=True)
        assert pos[0] == 0.0 and pos[-1] == pytest.approx(-479 * 1.25, abs=0.05)
        a = b["cases"][0]["_a"]
        assert a["reperes"] == {"droite": "G", "gauche": "D", "haut": "A", "bas": "P"}
        assert a["barre_cm"] == 10 and a["barre_fraction"] == pytest.approx(100 / 360)


def test_repere_gauche_du_bon_cote(api, lombaire, cfg_test):
    """Le repere synthetique est du cote GAUCHE du patient. Il doit apparaitre
    du cote ou s'affiche la lettre G, avec ou sans retournement."""
    p = api.get(f"/api/examens/{lombaire}/planches").json()
    case = p["blocs"][1]["cases"][12]
    for retourne in (False, True):
        r = api.get(f"/api/rendu/{case['instance']}.png",
                    params={"w": 200, "c": 1400, "r": int(retourne), "l": 256, "h": 256})
        from PIL import Image
        img = np.asarray(Image.open(io.BytesIO(r.content)))
        cols = np.where(img.max(axis=0) > 200)[0]
        cote_repere = "droite" if cols.mean() > img.shape[1] / 2 else "gauche"
        meta = api.app.state.base.image(case["instance"])
        lettres = planches.annotation(meta, {**case, "retourne": retourne})["reperes"]
        assert lettres[cote_repere] == "G", (retourne, cote_repere, lettres)


def test_pixels_non_carres_rendu_sans_deformation(api, suivi_test):
    ex = synth.ExamenSynth(nom="TEST^PIXELS", patient_id="1249002", taille=128, pas_mm=(1.0, 0.5),
                           series=[synth.SerieSynth("BODY_STND", 5, 1.25, "STND")])
    envoi.envoyer(synth.generer(ex), H, PORT_DICOM_TEST)
    attendre_stable(suivi_test, ex.study_uid)
    p = api.post(f"/api/examens/{ex.study_uid}/planches/proposer", json={"modele_id": "generique"}).json()
    case = p["blocs"][0]["cases"][0]
    assert case["_a"]["rapport"] == pytest.approx(0.5)  # 64 mm de large pour 128 mm de haut
    r = api.get(f"/api/rendu/{case['instance']}.png", params={"w": 400, "c": 40, "l": 300, "h": 300})
    from PIL import Image
    l, h = Image.open(io.BytesIO(r.content)).size
    assert (l, h) == (150, 300)


def test_examen_unique_verifie_cote_serveur(api, lombaire, suivi_test):
    autre = synth.cerebral(nom="TEST^AUTRE", pid="1249003")
    envoi.envoyer(synth.generer(autre), H, PORT_DICOM_TEST)
    e = attendre_stable(suivi_test, autre.study_uid)
    intrus = next(s for s in e["series"] if s["etat"] != "scout")
    intrus_id = api.get(f"/api/series/{intrus['series_uid']}/images").json()[0]["instance"]

    p = api.get(f"/api/examens/{lombaire}/planches").json()
    p["blocs"][0]["cases"][0]["instance"] = intrus_id
    r = api.put(f"/api/examens/{lombaire}/planches", json=p)
    assert r.status_code == 409 and "autre examen" in r.json()["detail"]


def test_edition_selection_validation_pdf(api, lombaire):
    p = api.get(f"/api/examens/{lombaire}/planches").json()
    # Selection : une coupe sur 40 dans le bloc BONE
    r = api.post(f"/api/examens/{lombaire}/planches/blocs/1/selection",
                 json={"mode": "une_sur", "valeur": 40, "version": p["version"]})
    assert r.status_code == 200 and len(r.json()["blocs"][1]["cases"]) == 12
    p = r.json()

    # Zoom et retournement d'une image : reperes recalcules, echelle suit le zoom
    k = p["blocs"][0]["cases"][0]
    k.update(zoom=4.0, retourne=True)
    r = api.put(f"/api/examens/{lombaire}/planches", json=p)
    assert r.status_code == 200
    p = r.json()
    a = p["blocs"][0]["cases"][0]["_a"]
    assert a["reperes"]["droite"] == "D" and a["barre_cm"] == 2

    # Validation refusee tant que le type d'examen n'est pas confirme
    r = api.post(f"/api/examens/{lombaire}/planches/valider",
                 json={"utilisateur": "test", "version": p["version"]})
    assert r.status_code == 409

    # Apercu PDF non valide : filigrane
    pdf = PdfReader(io.BytesIO(api.get(f"/api/examens/{lombaire}/planches.pdf").content))
    assert len(pdf.pages) == 2 + 1
    assert "APERÇU" not in pdf.pages[0].extract_text()

    p["modele_confirme"] = True
    p = api.put(f"/api/examens/{lombaire}/planches", json=p).json()
    r = api.post(f"/api/examens/{lombaire}/planches/valider",
                 json={"utilisateur": "test", "version": p["version"]})
    assert r.status_code == 200 and r.json()["validation"]["par"] == "test"

    pdf = PdfReader(io.BytesIO(api.get(f"/api/examens/{lombaire}/planches.pdf").content))
    texte = pdf.pages[0].extract_text()
    assert len(pdf.pages) == 3 and "APERÇU" not in texte
    assert "Planche 1/3" in texte and "TEST PLANCHES" in texte and "Coupe" in texte
    assert "cm" in texte and "F 350 / 50" in texte

    # Toute modification apres validation annule la validation
    p = api.get(f"/api/examens/{lombaire}/planches").json()
    p["blocs"][0]["cases"].pop()
    p = api.put(f"/api/examens/{lombaire}/planches", json=p).json()
    assert p["validation"] is None


def test_version_concurrente_refusee(api, lombaire):
    p = api.get(f"/api/examens/{lombaire}/planches").json()
    assert api.put(f"/api/examens/{lombaire}/planches", json=p).status_code == 200
    assert api.put(f"/api/examens/{lombaire}/planches", json=p).status_code == 409
