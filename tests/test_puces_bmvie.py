"""Puces des comptes rendus BMVie : le 0 cache derriere la puce ne doit pas arriver dans le livret (texte fictif)."""
from filming.ris import decouper_compte_rendu, rtf_en_texte

PUCE = r"\par{\listtext\pard\plain \u-3913\'ef0}\pard\plain\ilvl0\ls1\ql{\f5\fs22\cf0 %s}"


def lire(*lignes: str) -> str:
    rtf = r"{\rtf1\deff0{\fonttbl{\f0 Calibri;}{\f5 Arial;}}{\f5 TDM FICTIF}\par{\f5 R\'c9SULTATS :}" + "".join(PUCE % x for x in lignes) + r"\par}"
    return decouper_compte_rendu(rtf_en_texte(rtf).strip())["resultats"]


def test_zero_de_la_puce_retire():
    assert lire("Absence de hernie discale", "Canal lombaire de calibre normal.") == \
        "- Absence de hernie discale\n- Canal lombaire de calibre normal."


def test_un_vrai_zero_du_medecin_reste():
    assert lire("0,5 mm de recul", "0 fragment", "Lame de 10 mm") == "- 0,5 mm de recul\n- 0 fragment\n- Lame de 10 mm"
