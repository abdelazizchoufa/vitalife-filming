"""Verifications ajoutees le 16/12/2026 : date de naissance inversee, sauvegarde de la base."""
from filming.db import Base
from filming.ris import date_inversee, demande_pour_examen


def _dem(i, nom, naiss, date="2026-12-16T09:00:00"):
    return {"id": i, "date": date, "patient_bmvie": "123456", "nom": nom, "naissance": naiss}


EXAMEN = {"patient_id": "42", "patient_nom": "PATIENT^FICTIF", "naissance": "19800305",
          "premiere_image": "2026-12-16T10:00:00"}


def test_date_inversee():
    assert date_inversee("19800503", "19800305")
    assert not date_inversee("19800305", "19800305")
    assert not date_inversee("19810503", "19800305")
    assert not date_inversee(None, "19800305")


def test_lien_si_jour_mois_inverses_et_candidat_unique():
    d, motif = demande_pour_examen(EXAMEN, [_dem("1", "PATIENT FICTIF", "19800503")])
    assert d["id"] == "1" and "inversés" in motif


def test_pas_de_lien_si_deux_homonymes_ou_autre_date():
    assert demande_pour_examen(EXAMEN, [_dem("1", "PATIENT FICTIF", "19800503"),
                                        _dem("2", "PATIENT FICTIF", "19700101")])[0] is None
    assert demande_pour_examen(EXAMEN, [_dem("1", "PATIENT FICTIF", "19800612")])[0] is None
    assert demande_pour_examen(EXAMEN, [_dem("1", "AUTRE PERSONNE", "19800503")])[0] is None


def test_sauvegarde_quotidienne(tmp_path):
    b = Base(tmp_path / "f.sqlite")
    b.journaliser("essai", None, "x")
    c = b.sauvegarder(tmp_path / "sauv")
    assert c and c.exists() and c.stat().st_size > 0
    assert b.sauvegarder(tmp_path / "sauv") is None  # une seule par jour
    import sqlite3
    assert sqlite3.connect(c).execute("SELECT count(*) FROM journal").fetchone()[0] >= 1


def test_film_date_inversee():
    from filming.lecture import similarite
    from filming.ris import demande_pour_film
    f = {"nom_lu": "PATIENT FICTIF", "naissance_lu": "19800305", "recu_le": "2026-12-16T10:00:00"}
    assert demande_pour_film(f, [_dem("1", "PATIENT FICTIF", "19800503")], similarite)["id"] == "1"
    assert demande_pour_film(f, [_dem("1", "PATIENT FICTIF", "19800503"), _dem("2", "PATIENT FICTIF", "19800101")], similarite) is None
