"""Compte rendu recupere de BMVie : decoupage et regles d'import (donnees fictives)."""
from filming.db import Base
from filming.ris import decouper_compte_rendu, rtf_en_texte

TEXTE = (
    "TDM DU RACHIS LOMBAIRE\n\n"
    "Patient fictif adresse pour lombalgies chroniques.\n\n"
    "TECHNIQUE      \n"
    "Acquisition helicoidale sans injection.\n"
    "RESULTATS  \n\n"
    "Alignement conserve.\n"
    "Etage L4-L5:\n"
    " •\tProtrusion discale mediane.\n"
    "CONCLUSION     : \n"
    " \tDiscopathie L4-L5.\n\n"
    "\t\t\t\t\t\t\t\tDr FICTIF\n"
)


def test_decoupage():
    cr = decouper_compte_rendu(TEXTE)
    assert cr["titre"] == "TDM DU RACHIS LOMBAIRE"
    assert cr["indication"] == "Patient fictif adresse pour lombalgies chroniques."
    assert cr["technique"] == "Acquisition helicoidale sans injection."
    assert cr["resultats"].splitlines() == ["Alignement conserve.", "Etage L4-L5:", "- Protrusion discale mediane."]
    assert cr["conclusion"] == "- Discopathie L4-L5."
    assert cr["medecin"] == "Dr FICTIF"


def test_rtf():
    assert "Bonjour" in rtf_en_texte(r"{\rtf1\ansi {\b Bonjour}\par}")
    assert rtf_en_texte("texte simple") == "texte simple"


def test_regles_import(tmp_path):
    b = Base(tmp_path / "t.sqlite")
    cr = decouper_compte_rendu(TEXTE)
    assert b.importer_compte_rendu("9.1", cr) == "cree"
    assert b.importer_compte_rendu("9.1", cr) == "inchange"
    # correction faite ensuite dans BMVie -> suivie automatiquement
    cr2 = dict(cr, conclusion="- Discopathie L4-L5 et L5-S1.")
    assert b.importer_compte_rendu("9.1", cr2) == "maj"
    assert b.compte_rendu("9.1")["conclusion"].endswith("L5-S1.")
    # modifie dans l'application -> jamais ecrase automatiquement
    actuel = b.compte_rendu("9.1")
    b.ecrire_compte_rendu("9.1", dict(actuel, resultats="Texte retouche."), actuel["version"])
    assert b.importer_compte_rendu("9.1", cr) == "garde"
    assert b.compte_rendu("9.1")["resultats"] == "Texte retouche."
    # sauf demande explicite
    assert b.importer_compte_rendu("9.1", cr, forcer=True) == "maj"
    # valide -> garde
    v = b.compte_rendu("9.1")
    b.valider_compte_rendu("9.1", "Dr TEST", v["version"])
    assert b.importer_compte_rendu("9.1", cr2) == "garde"
