"""Phrases illogiques : signalees, jamais modifiees, jamais inventees (textes fictifs, IA simulee)."""
import json
import sys
from types import SimpleNamespace

import pytest

from filming import coherence, ia

CR = {"titre": "TDM DU RACHIS LOMBAIRE", "indication": "", "technique": "Scanner MINFOUND 32 barrettes sans injection.",
      "resultats": "Étage L3-L4 :\n- Absence de hernie discale\nÉtage L4-L5 :\n- Hernie discale postéro-latérale droite  de 6 mm",
      "conclusion": "Hernie discale L4-L5 gauche.\nDr FICTIF Untel", "medecin": "Dr FICTIF Untel"}


def simuler(monkeypatch, remarques, arret="end_turn"):
    envoye = {}

    class FauxClient:
        def __init__(self, **_):
            self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

        def create(self, **kw):
            envoye.update(kw)
            return SimpleNamespace(stop_reason=arret, content=[SimpleNamespace(type="text", text=json.dumps({"remarques": remarques}))])

    monkeypatch.setitem(sys.modules, "anthropic", SimpleNamespace(Anthropic=FauxClient, **{n: type(n, (Exception,), {}) for n in (
        "AuthenticationError", "PermissionDeniedError", "RateLimitError", "APIStatusError", "APIConnectionError")}))
    return envoye


def remarque(extrait, autre="", champ="conclusion", probleme="Le côté n'est pas le même."):
    return {"champ": champ, "extrait": extrait, "autre_extrait": autre, "probleme": probleme}


def test_remarque_retrouvee_dans_le_texte(monkeypatch):
    envoye = simuler(monkeypatch, [remarque("hernie discale L4-L5 gauche", "Hernie discale postero-laterale droite de 6 mm")])
    assert coherence.verifier("cle", CR, noms=["FICTIF UNTEL"]) == [{
        "champ": "conclusion", "ligne": 0, "extrait": "Hernie discale L4-L5 gauche.",
        "autre": "- Hernie discale postéro-latérale droite  de 6 mm", "probleme": "Le côté n'est pas le même."}]
    question = envoye["messages"][0]["content"]
    assert "RACHIS LOMBAIRE" in question and "FICTIF" not in question and "Untel" not in question


def test_phrase_inventee_ou_repetee_jetee(monkeypatch):
    simuler(monkeypatch, [remarque("Fracture du bassin."), remarque(""), remarque("Hernie discale L4-L5 gauche."),
                          remarque("Hernie discale L4-L5 gauche."), remarque("Hernie discale L4-L5 gauche.", probleme=" ")])
    assert len(coherence.verifier("cle", CR)) == 1


def test_rien_a_signaler(monkeypatch):
    simuler(monkeypatch, [])
    assert coherence.verifier("cle", CR) == []


def test_refus_et_cle_absente(monkeypatch):
    simuler(monkeypatch, [], arret="refusal")
    with pytest.raises(ia.ErreurIA, match="refusé"):
        coherence.verifier("cle", CR)
    with pytest.raises(ia.ErreurIA, match="clé API"):
        coherence.verifier(None, CR)


@pytest.mark.parametrize("sexe,texte,attendu", [
    ("F", "Prostate de volume normal.", 1), ("M", "Prostate de volume normal.", 0),
    ("M", "Utérus antéversé.\nOvaires sans kyste.", 2), ("F", "Utérus antéversé.", 0),
    (None, "Prostate de volume normal.", 0), ("M", "Vésicule biliaire alithiasique.", 0),
    ("F", "Vésicules séminales symétriques.", 1)])
def test_homme_femme(sexe, texte, attendu):
    assert len(coherence.regles_locales({"resultats": texte}, sexe)) == attendu


@pytest.mark.parametrize("technique,attendu", [
    ("Scanner MINFOUND 32 barrettes.", 0), ("Scanner MinFound 32 barrettes.", 0), ("Acquisition volumique sans injection.", 0),
    ("Scanner CanonToshiba Aquilion Lightning16 barrettes.", 1), ("Scanner 32 coupes GE Optima.", 1),
    ("Scanner Toshiba 16 barrettes.\nScanner Canon 16 barrettes.", 2)])
def test_autre_scanner(technique, attendu):
    assert len(coherence.regles_locales({"technique": technique}, None, "MINFOUND")) == attendu
    assert coherence.regles_locales({"technique": technique}, None, None) == []


def test_le_serveur_signale_sans_rien_modifier(cfg_test, monkeypatch):
    from dataclasses import replace

    from fastapi.testclient import TestClient

    from filming.main import creer_app
    from filming.ris import Demande

    app = creer_app(replace(cfg_test, cle_ia="cle", scanner_nom="MINFOUND"), demarrer_suivi=False)
    app.state.base.enregistrer_demande(Demande(id="9901", date="2026-01-05T10:00:00", patient_bmvie="779901", nom="TEST LOGIQUE",
                                               naissance="19900201", sexe="F", actes=[{"id": "1", "nom": "Scanner"}]))
    monkeypatch.setattr(ia, "corriger", lambda cle, cr, *a: {c: {"avant": cr[c], "apres": cr[c], "modifie": False, "alerte": None, "gardees": []}
                                                             for c in ia.CHAMPS})
    monkeypatch.setattr(coherence, "verifier", lambda *a, **k: [
        {"champ": "resultats", "ligne": 0, "extrait": "Prostate normale.", "autre": "", "probleme": "Doublon de la règle locale."},
        {"champ": "conclusion", "ligne": 0, "extrait": "RAS", "autre": "", "probleme": "Autre."}])
    c = TestClient(app)
    corps = {"titre": "TDM", "technique": "Scanner Canon.", "resultats": "Prostate normale.", "conclusion": "RAS"}
    r = c.post("/api/examens/ris:9901/compte-rendu/ia", json=corps).json()
    assert [(x["champ"], x["probleme"][:10]) for x in r["remarques"]] == [("resultats", "Le patient"), ("conclusion", "Autre."), ("technique", "Le scanner")]
    assert r["coherence_panne"] is None and app.state.base.compte_rendu("ris:9901") is None
    journal = app.state.base.cx.execute("SELECT * FROM journal WHERE action='compte_rendu_ia' ORDER BY rowid DESC LIMIT 1").fetchone()
    assert "3 phrase(s) a relire" in str(dict(journal)) and "Prostate" not in str(dict(journal))

    def panne(*a, **k):
        raise ia.ErreurIA("Trop de demandes")
    monkeypatch.setattr(coherence, "verifier", panne)
    r = c.post("/api/examens/ris:9901/compte-rendu/ia", json=corps).json()
    assert r["coherence_panne"] == "Trop de demandes" and len(r["remarques"]) == 2 and r["resultats"]["modifie"] is False


def test_texte_vide_aucun_appel(monkeypatch):
    envoye = simuler(monkeypatch, [])
    assert coherence.verifier("cle", {"titre": "TDM", "resultats": " \n"}) == [] and not envoye


def test_meme_contradiction_citee_dans_les_deux_sens(monkeypatch):
    a, b = "Hernie discale L4-L5 gauche.", "Hernie discale postéro-latérale droite de 6 mm"
    simuler(monkeypatch, [remarque(a, b), remarque(b, a, champ="resultats")])
    assert len(coherence.verifier("cle", CR)) == 1


def test_une_lecture_en_panne_n_efface_pas_l_autre(monkeypatch):
    appels = []

    def appeler(*a, **k):
        appels.append(1)
        if len(appels) == 1:
            raise ia.ErreurIA("Trop de demandes")
        return {"remarques": [remarque("Hernie discale L4-L5 gauche.")]}
    monkeypatch.setattr(coherence, "appeler", appeler)
    assert len(coherence.verifier("cle", CR)) == 1 and len(appels) == 2
