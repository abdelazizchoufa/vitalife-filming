"""Correction par IA : garde-fous sur le sens medical et messages clairs (sans appel reel a l'API)."""
import json
from types import SimpleNamespace

import pytest

from filming import ia


@pytest.mark.parametrize("avant,apres,raison", [
    ("Nodule de 12 mm du lobe droit.", "Nodule de 21 mm du lobe droit.", "chiffre"),
    ("Hernie discale L4-L5 droite.", "Hernie discale L4-L5 gauche.", "côté"),
    ("Pas d'épanchement pleural.", "Épanchement pleural.", "négation"),
    ("Absence de lésion. Foie homogène. Rate normale.", "Absence de lésion.", "disparaîtrait"),
])
def test_ecart_de_sens_detecte(avant, apres, raison):
    assert raison in (ia.ecart_de_sens(avant, apres) or "")


def test_vraie_correction_acceptee():
    avant = "Pas d'epanchement pleurale. Nodule de 12,5 mm du lobe inferieur droit."
    apres = "Pas d'épanchement pleural. Nodule de 12,5 mm du lobe inférieur droit."
    assert ia.ecart_de_sens(avant, apres) is None


def test_sans_cle_message_clair():
    with pytest.raises(ia.ErreurIA, match="clé API"):
        ia.corriger(None, {"resultats": "texte"})


def test_compte_rendu_vide():
    with pytest.raises(ia.ErreurIA, match="vide"):
        ia.corriger("cle", {"resultats": "  "})


def test_propositions_filtrees_et_identite_jamais_envoyee(monkeypatch):
    envoye = {}

    class FauxClient:
        def __init__(self, **_):
            self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

        def create(self, **kw):
            envoye.update(kw)
            texte = json.dumps({"indication": "Douleur lombaire.", "technique": "",
                                "resultats": "Hernie discale L4-L5 gauche.",   # cote change : ecarte
                                "conclusion": "Hernie discale."})
            return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=texte)])

    import anthropic
    monkeypatch.setattr(anthropic, "Anthropic", FauxClient)
    cr = {"titre": "TDM rachis", "indication": "Douleur lombair.", "technique": "",
          "resultats": "Hernie discale L4-L5 droite.", "conclusion": "Hernie discale.",
          "medecin": "Dr X", "patient_nom": "NOM^PRENOM"}
    r = ia.corriger("cle", cr)
    assert r["indication"] == {"avant": "Douleur lombair.", "apres": "Douleur lombaire.", "modifie": True, "alerte": None}
    assert r["resultats"]["modifie"] is False and "côté" in r["resultats"]["alerte"]
    assert r["resultats"]["apres"] == "Hernie discale L4-L5 droite."
    assert r["conclusion"]["modifie"] is False
    question = envoye["messages"][0]["content"]
    for interdit in ("NOM", "PRENOM", "Dr X", "TDM rachis"):
        assert interdit not in question
