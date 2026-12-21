"""Correcteur francais medical (Grammalecte + lexique radiologique)."""
from filming.correcteur import Correcteur, formes


def test_formes():
    assert dict(formes("foraminal", "adj"))["foraminaux"] == ":A:m:p"
    assert dict(formes("hypodensité", "nf"))["hypodensités"] == ":N:f:p"
    assert dict(formes("kystique", "adj"))["kystiques"] == ":A:e:p"


def test_termes_medicaux(tmp_path):
    c = Correcteur(tmp_path / "ajouts.txt")
    ok = ("Discopathie L4-L5 avec protrusion discale foraminale et uncarthrose C5C6. "
          "Leucoaraïose périventriculaire. Hypodensités du parenchyme. Ostéophytose étagée.")
    assert [e["mot"] for e in c.verifier(ok) if e["type"] == "orthographe"] == []
    fautes = {e["mot"]: e for e in c.verifier("Uncarthose et leucoaraiose periventriculaire.")}
    assert "uncarthrose" in [s.lower() for s in fautes["Uncarthose"]["suggestions"]]
    assert "périventriculaire" in fautes["periventriculaire"]["suggestions"]
    # grammaire
    assert any(e["type"] == "grammaire" for e in c.verifier("Les vertèbres sont normale."))


def test_ajout_dictionnaire(tmp_path):
    c = Correcteur(tmp_path / "ajouts.txt")
    assert c.verifier("Pachyméningite.")
    c.ajouter("pachyméningite", "nf")
    assert not c.verifier("Pachyméningite.")
