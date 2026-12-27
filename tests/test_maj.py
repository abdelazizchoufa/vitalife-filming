"""Mise a jour du PC manip : ne jamais perdre un reglage, une donnee ou une personnalisation."""
import shutil
import sqlite3
import tomllib
from pathlib import Path

import pytest

from outils import maj

RACINE = Path(__file__).resolve().parent.parent
NOUVEAU = (RACINE / "config/filming.toml").read_text(encoding="utf-8")


def test_fusion_ajoute_myrian_sans_toucher_au_reste():
    ancien = NOUVEAU[:NOUVEAU.index("[myrian]")] + NOUVEAU[NOUVEAU.index("[disque]"):]
    ancien = ancien.replace('ip = "192.168.1.213"', 'ip = "192.168.1.99"').replace("gamma_films = 1.5", "gamma_films = 1.8")
    ancien = ancien.replace('ip = "A_RELEVER"', 'ip = "192.168.1.148"')
    texte, ajouts = maj.fusionner_config(ancien, NOUVEAU)
    d = tomllib.loads(texte)
    assert ajouts == ["[myrian]"] and d["myrian"] == tomllib.loads(NOUVEAU)["myrian"]
    assert d["scanner"]["ip"] == "192.168.1.99" and d["centre"]["gamma_films"] == 1.8
    assert d["pc_manip"]["ip"] == "192.168.1.148"
    assert maj.fusionner_config(texte, NOUVEAU) == (texte, [])  # deuxieme fois : rien a faire


def test_fusion_valeur_a_relever_et_cle_manquante():
    ancien = NOUVEAU.replace('ip = "192.168.1.200"', 'ip = "A_RELEVER"').replace('aet = "DBMS"', 'aet = ""')
    ancien = ancien.replace("age_stable_s = 60\n", "").replace('executable = "C:/Program Files/Orthanc Server/Orthanc.exe"\n', "")
    d = tomllib.loads(maj.fusionner_config(ancien, NOUVEAU)[0])
    assert d["myrian"] == {"ip": "192.168.1.200", "aet": "DBMS"} and d["orthanc"]["age_stable_s"] == 60
    assert d["orthanc"]["executable"] == "orthanc/Orthanc.exe"  # jamais le chemin du PC de developpement


@pytest.fixture()
def deux(tmp_path):
    source, cible = tmp_path / "source", tmp_path / "cible"
    for d in (source, cible):
        for x in (*maj.DOSSIERS, "config"):
            shutil.copytree(RACINE / x, d / x, ignore=shutil.ignore_patterns("__pycache__", "secret.toml", "livret"))
        for f in ("METTRE_A_JOUR.cmd", "VERIFIER.cmd", "README.md", "pyproject.toml"):
            shutil.copy(RACINE / f, d / f)
    (cible / "data").mkdir()
    cx = sqlite3.connect(cible / "data/filming.sqlite"); cx.execute("CREATE TABLE t(a)"); cx.commit(); cx.close()
    (cible / "config/secret.toml").write_text("secret")
    (cible / "config/bmvie.ini").write_text("identifiants")
    (cible / "filming/disparu.py").write_text("x = 1")
    (cible / "filming/main.py").write_text("ancien = True")
    (cible / "config/modeles.toml").write_text("# modifie par le radiologue")
    return source, cible


def test_appliquer_puis_restaurer(deux):
    source, cible = deux
    assert maj.appliquer(source, cible) == 0
    assert maj.sommes(cible) == maj.sommes(source)
    assert not (cible / "filming/disparu.py").exists()
    assert (cible / "config/modeles.toml").read_text() == "# modifie par le radiologue"
    assert (cible / "config/modeles.toml.nouveau").exists()
    assert (cible / "config/secret.toml").read_text() == "secret" and (cible / "config/bmvie.ini").read_text() == "identifiants"
    s = next((cible / maj.SAUVEGARDES).iterdir())
    assert not list(s.rglob("bmvie.ini")) and not list(s.rglob("secret.toml"))  # pas de copie des secrets
    assert (s / "filming.sqlite").exists()

    assert maj.restaurer(cible) == 0
    assert (cible / "filming/main.py").read_text() == "ancien = True" and (cible / "filming/disparu.py").exists()
    assert not (cible / "VERSION.json").exists() and (cible / "data/filming.sqlite").exists()


def test_controle_refuse_une_version_incomplete(deux, capsys):
    source, cible = deux
    (source / "filming/composition.py").unlink()
    assert maj.controler(source, cible) == 1
    assert "composition.py" in capsys.readouterr().out
