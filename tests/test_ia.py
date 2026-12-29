"""Correction par IA : garde-fous sur le sens medical et messages clairs (sans appel reel a l'API)."""
import json
import sys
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


@pytest.mark.parametrize("avant,apres", [
    ("Les disques est normaux.", "Les disques sont normaux."),
    ("Le foie sont normal.", "Le foie est normal."),
    ("Epaississement du muqueuse.", "Épaississement de la muqueuse."),
    ("Comblement de le sinus.", "Comblement du sinus."),
    ("Verre dépoli centrale apico lobaire supérieur droite", "Verre dépoli central apico-lobaire supérieur droit"),
    ("Les voies biliaires n'est pas dilaté.", "Les voies biliaires ne sont pas dilatées."),
    ("On note des lésion hypodense.", "On note des lésions hypodenses."),
    ("Arthrose articulaires postérieures bilatérale.", "Arthrose articulaire postérieure bilatérale."),
])
def test_grammaire_acceptee(avant, apres):
    assert ia.ecart_de_sens(avant, apres) is None


@pytest.mark.parametrize("avant,apres,raison", [
    ("Présence des lésion hépatique.", "Présence d'une lésion hépatique.", "nombre"),
    ("Il existe un nodules.", "Il existe des nodules.", "nombre"),
    ("Les reins est petits.", "Les reins sont normaux.", "mot"),
    ("Kyste du rein.", "Kyste de la rate.", "mot"),
    ("Le rein est normal.", "Le rein n'est pas normal.", "négation"),
    ("Les voies biliaires ne sont pas dilatées.", "Les voies biliaires sont dilatées.", "négation"),
    ("Lésion du foie.", "Lésion suspecte du foie.", "mot"),
])
def test_grammaire_ne_laisse_pas_passer_le_sens(avant, apres, raison):
    assert raison in (ia.ecart_de_sens(avant, apres) or "")


def test_une_phrase_douteuse_n_annule_pas_les_autres():
    avant = "Les reins est normaux.\nHernie L4-L5 droite.\nLe foi est homogène."
    apres = "Les reins sont normaux.\nHernie L4-L5 gauche.\nLe foie est homogène."
    texte, gardees = ia._garder_le_sur(avant, apres, avant, apres)
    assert texte == "Les reins sont normaux.\nHernie L4-L5 droite.\nLe foie est homogène."
    assert [g["texte"] for g in gardees] == ["Hernie L4-L5 droite."] and "côté" in gardees[0]["raison"]
    # ligne ajoutee : on ne sait plus quoi comparer, tout ou rien
    assert ia._garder_le_sur(avant, apres + "\nFin.", avant, apres + "\nFin.")[0] == avant
    # un nom masque qui change de phrase : les deux phrases restent telles quelles
    assert ia._garder_le_sur("Vu par A.\nRAS.", "Vu.\nRAS A.", "Vu par [X1].\nRAS.", "Vu.\nRAS [X1].")[0] == "Vu par A.\nRAS."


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

    # module factice : le test passe aussi sur un PC ou anthropic n'est pas installe
    monkeypatch.setitem(sys.modules, "anthropic", SimpleNamespace(Anthropic=FauxClient))
    cr = {"titre": "TDM rachis", "indication": "Douleur lombair.", "technique": "",
          "resultats": "Hernie discale L4-L5 droite.", "conclusion": "Hernie discale.",
          "medecin": "Dr X", "patient_nom": "NOM^PRENOM"}
    r = ia.corriger("cle", cr)
    assert r["indication"] == {"avant": "Douleur lombair.", "apres": "Douleur lombaire.", "modifie": True, "alerte": None, "gardees": []}
    assert r["resultats"]["modifie"] is False and "côté" in r["resultats"]["alerte"]
    assert r["resultats"]["apres"] == "Hernie discale L4-L5 droite."
    assert r["conclusion"]["modifie"] is False
    question = envoye["messages"][0]["content"]
    for interdit in ("NOM", "PRENOM", "Dr X", "TDM rachis"):
        assert interdit not in question


@pytest.mark.parametrize("avant,apres", [
    ("- Absence d’hernie discale.", "- Absence de hernie discale."), ("L'hernie comprime la racine.", "La hernie comprime la racine."),
    ("Perte d'hauteur de L1.", "Perte de hauteur de L1."), ("L'hématome, pas d'hémorragie.", "L'hématome, pas d'hémorragie.")])
def test_h_aspire(avant, apres):
    assert ia._h_aspire(avant) == apres
    assert ia._garder_le_sur(avant, apres, avant, apres) == (apres, [])
