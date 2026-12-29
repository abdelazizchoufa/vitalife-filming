"""Rangement automatique des films dans la demande BMVie : tolerant aux fautes, jamais au mauvais patient."""
import pytest

from filming import lecture
from filming.db import Base
from filming.ris import chercher_demande, date_presque, demande_pour_examen

JOUR = "2026-12-15"


def dem(id_, nom, naissance, patient=None, date=f"{JOUR}T09:40:00"):
    return {"id": id_, "date": date, "patient_bmvie": patient or "P" + id_, "nom": nom, "naissance": naissance,
            "libelle": "Scanner Cérébral", "numero": None, "sexe": None, "adresse_par": None, "actes": []}


def film(nom, naissance, recu=f"{JOUR}T14:40:00"):
    return {"nom_lu": nom, "naissance_lu": naissance, "recu_le": recu}


AUTRES = [dem("8", "KHELIFI SOUAD", "19750610"), dem("9", "BRAHIMI NOUR", "20010130")]


@pytest.mark.parametrize("nom,naissance", [
    ("FICTIVE MERIEMA", "19900215"),    # tout pareil
    ("FICTIV MERIEM", "19900215"),      # nom ecrit autrement, meme date
    ("MERIEMA FIKTIVE", "19900215"),    # prenom d'abord, et ecrit autrement
    ("FIC TIVE MERIEMA", "19900215"),   # nom coupe en deux
    ("FICTIVE MERIEMA", "19901502"),    # jour et mois inverses (console au format americain)
    ("FICTIVE MERIEMA", "19900216"),    # un chiffre faux
    ("FICTIVE MERIEMA", "19900251"),    # deux chiffres voisins inverses
    ("FICTIVE MERIEMA", None),          # pas de date sur le film
    ("FICTIVE MERIEMA", "20261215"),    # c'est la date de l'examen qui est imprimee
])
def test_range_tout_seul(nom, naissance):
    d, sure, motif = chercher_demande(film(nom, naissance), [dem("1", "FICTIVE MERIEMA", "19900215"), *AUTRES])
    assert d["id"] == "1" and sure, motif


def test_date_vraiment_differente_jamais_tout_seul():
    d, sure, motif = chercher_demande(film("FICTIVE MERIEMA", "19680704"), [dem("1", "FICTIVE MERIEMA", "19900215"), *AUTRES])
    assert d["id"] == "1" and not sure and "04/07/1968" in motif and "15/02/1990" in motif


def test_autre_patient_jamais_tout_seul():
    assert chercher_demande(film("ZERROUKI ADEL", "19550303"), AUTRES)[:2] == (None, False)
    # meme date de naissance par hasard, nom sans rapport
    assert chercher_demande(film("ZERROUKI ADEL", "19750610"), AUTRES)[1] is False
    # nom un peu ressemblant et date a un chiffre pres : pas assez
    assert chercher_demande(film("KHALFI SOUMIA", "19750611"), AUTRES)[1] is False


def test_jumeaux_et_homonymes():
    a, b = dem("1", "FICTIF AMINE", "20150302"), dem("2", "FICTIF AMINA", "20150302")
    assert chercher_demande(film("FICTIF AMINA", "20150302"), [a, b])[:2] == (b, True)   # nom exact
    assert chercher_demande(film("FICTIF AMIN", "20150302"), [a, b])[1] is False         # on ne devine pas
    assert chercher_demande(film("FICTIF AMINE", "20150303"), [a, b])[1] is False        # date fausse : non plus
    h = dem("3", "FICTIVE MERIEMA", "19700101")
    assert chercher_demande(film("FICTIVE MERIEMA", None), [dem("1", "FICTIVE MERIEMA", "19900215"), h])[1] is False


def test_deux_scanners_du_meme_patient():
    a = dem("1", "FICTIVE MERIEMA", "19900215", "77")
    b = dem("2", "FICTIVE MERIEMA", "19900215", "77", f"{JOUR}T09:50:00")
    assert chercher_demande(film("FICTIV MERIEMA", "19900215"), [a, b])[1] is True


def test_demande_d_un_autre_jour_ignoree():
    vieux = dem("1", "FICTIVE MERIEMA", "19900215", date="2026-12-10T09:00:00")
    assert chercher_demande(film("FICTIVE MERIEMA", "19900215"), [vieux])[:2] == (None, False)


def test_date_presque():
    assert date_presque("19900215", "19900216") and date_presque("19900215", "19090215")
    assert not date_presque("19900215", "19900215") and not date_presque("19900215", "19910216")
    assert not date_presque(None, "19900215")


def test_examen_nom_ecrit_autrement():
    ex = {"patient_id": "", "patient_nom": "FIKTIV^MERIEM", "naissance": "19900215", "premiere_image": f"{JOUR}T10:00:00"}
    d, motif = demande_pour_examen(ex, [dem("1", "FICTIVE MERIEMA", "19900215"), *AUTRES])
    assert d["id"] == "1" and "à vérifier" in motif
    jumeau = dem("2", "FICTIVE MERIAM", "19900215")
    assert demande_pour_examen(ex, [dem("1", "FICTIVE MERIEMA", "19900215"), jumeau])[0] is None
    assert demande_pour_examen({**ex, "naissance": "19900216"}, [dem("1", "FICTIVE MERIEMA", "19900215")])[0] is None


def test_classement_complet(tmp_path, monkeypatch):
    """Film recu -> range dans le dossier BMVie des sa lecture ; sinon proposition d'un clic avec la raison."""
    base = Base(tmp_path / "b.sqlite")
    lus = {"a.png": ("FICTIV MERIEMA", "19900215"), "b.png": ("KHELIFI SOUAD", "19520101")}
    monkeypatch.setattr(lecture, "lire_film", lambda png, tmp: lecture.Lecture(*lus[png.name], []))
    monkeypatch.setattr(base, "demandes", lambda jours=3: [dem("1", "FICTIVE MERIEMA", "19900215"), *AUTRES])
    for f in lus:
        base.ajouter_film({"id": f[0], "recu_le": f"{JOUR}T14:40:00", "appelant": "", "ip": "", "format": "STANDARD\\1,1",
                           "taille_film": "14INX17IN", "orientation": "PORTRAIT", "nb_images": 1, "fichier": f})
    lecture.classer_films(base, tmp_path, tmp_path)
    a, b = base.film("a"), base.film("b")
    assert a["ris_id"] == "1"
    assert b["ris_id"] is None and b["propose_uid"] == "ris:8" and "01/01/1952" in b["propose_motif"]
    # detache a la main : l'automatique n'y touche plus
    base.cx.execute("UPDATE films SET classement='detache' WHERE id='b'")
    lus["b.png"] = ("KHELIFI SOUAD", "19750610")
    lecture.classer_films(base, tmp_path, tmp_path)
    assert base.film("b")["ris_id"] is None
