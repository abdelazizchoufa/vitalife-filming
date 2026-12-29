"""Aucune identite ne doit partir vers l'IA, et le texte doit revenir intact (noms fictifs)."""
import json
import sys
from types import SimpleNamespace

import pytest

from filming import anonyme, ia

NOMS = ["BENFICTIF^AMINA EL", "Dr Exemplaire"]


@pytest.mark.parametrize("texte,interdits", [
    ("Patiente Amina Benfictif, 36 ans, douleur.", ["Amina", "Benfictif"]),
    ("BENFICTIF EL AMINA : contrôle.", ["BENFICTIF", "AMINA", " EL "]),
    ("benfictif amina revue.", ["benfictif", "amina"]),
    ("Adressée par le Dr Inconnu Karim pour bilan.", ["Inconnu", "Karim"]),
    ("Mme Autrenom suivie depuis le 12/03/2026.", ["Autrenom", "12/03/2026"]),
    ("Dossier 7712345, tel 0550 12 34 56.", ["7712345", "0550"]),
    ("Nom : Zfictif Omar\nLombalgie", ["Zfictif", "Omar"]),
])
def test_identite_retiree_puis_remise(texte, interdits):
    m, table = anonyme.masquer({"r": texte}, NOMS, ["7712345", "12"])
    assert not any(x in m["r"] for x in interdits), m["r"]
    assert anonyme.remettre(m["r"], table) == texte


def test_texte_medical_non_touche():
    t = "Hernie discale L4-L5 droite de 12,5 mm. Foie homogène, 1/3 moyen. Élargissement du canal."
    assert anonyme.masquer({"r": t}, NOMS, ["12"]) == ({"r": t}, {})


@pytest.mark.parametrize("avant,apres,raison", [
    ("Nodule hypodense.", "Nodule hyperdense.", "contraire"),
    ("Lobe supérieur.", "Lobe inférieur.", "contraire"),
    ("Kyste du rein.", "Abcès du rein.", "remplacé"),
    ("Aspect de discopathie.", "Aspect probable de discopathie.", "ajouté"),
])
def test_changement_de_sens_ecarte(avant, apres, raison):
    assert raison in (ia.ecart_de_sens(avant, apres) or "")


@pytest.mark.parametrize("avant,apres", [
    ("nodule hipodense du lobe superieur", "Nodule hypodense du lobe supérieur"),
    ("Absence de fracture vertebral visibles.", "Absence de fracture vertébrale visible."),
    ("Discopatie degenerative etagée", "Discopathie dégénérative étagée"),
    ("Il existe des signe de sinusite maxilaire", "Il existe des signes de sinusite maxillaire"),
])
def test_vraies_fautes_acceptees(avant, apres):
    assert ia.ecart_de_sens(avant, apres) is None


def _faux(monkeypatch, repondre):
    envois = []

    class Client:
        def __init__(self, **_):
            self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

        def create(self, **kw):
            envois.append(kw)
            d = json.loads(kw["messages"][0]["content"].split("\n", 1)[1])
            return SimpleNamespace(stop_reason="end_turn", content=[
                SimpleNamespace(type="thinking", thinking=""),
                SimpleNamespace(type="text", text=json.dumps(repondre(d)))])
    monkeypatch.setitem(sys.modules, "anthropic", SimpleNamespace(Anthropic=Client))
    return envois


def test_haiku_sans_identite_de_bout_en_bout(monkeypatch):
    cr = {"indication": "Mme Benfictif Amina, lombalgi.", "resultats": "RAS", "technique": "", "conclusion": ""}
    envois = _faux(monkeypatch, lambda d: {**d, "indication": d["indication"].replace("lombalgi", "lombalgie")})
    r = ia.corriger("cle", cr, noms=NOMS)
    assert r["indication"]["apres"] == "Mme Benfictif Amina, lombalgie." and r["indication"]["alerte"] is None
    k = envois[0]
    assert k["model"] == "claude-haiku-5-5" and "fallbacks" not in k and "betas" not in k
    assert "enfictif" not in str(k) and "mina," not in str(k["messages"])
    ia.corriger("cle", cr, modele="claude-opus-5-5")
    assert envois[1]["fallbacks"] == "default"


def test_repere_perdu_ecarte(monkeypatch):
    _faux(monkeypatch, lambda d: {**d, "indication": "Lombalgie."})
    r = ia.corriger("cle", {"indication": "Mme Benfictif, lombalgie."}, noms=NOMS)
    assert r["indication"]["alerte"] and r["indication"]["apres"] == "Mme Benfictif, lombalgie."
