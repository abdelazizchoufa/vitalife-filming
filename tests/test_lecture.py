"""Classement automatique des films : lecture du nom imprime + correspondance."""
import sys

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from filming.db import Base
from filming.lecture import classer_films, correspondance, interpreter, lire_film


def film_synthetique(chemin, nom="TEST FILMING", naissance="01/02/1990"):
    """Film 14x17 comme le MinFound : texte blanc en haut a gauche de chaque case."""
    im = Image.new("L", (3556, 4318), 0)
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype("arialbd.ttf", 22)
    for cx in (0, 711, 1422):
        d.rectangle((cx + 60, 120, cx + 650, 700), fill=90)  # "image" grise
        d.text((cx + 32, 40), nom, fill=255, font=f)
        d.text((cx + 32, 66), naissance, fill=255, font=f)
        d.text((cx + 32, 92), "F/036Y", fill=255, font=f)
        d.text((cx + 520, 40), "CDM VITALIFE", fill=255, font=f)
    im.save(chemin)


def test_interpreter():
    l = [{"texte": "CDM VITALIFE", "x": 1500, "y": 40}, {"texte": "TEST FILMING", "x": 60, "y": 40},
         {"texte": "O1/O2/199O", "x": 60, "y": 90}, {"texte": "F1036Y", "x": 60, "y": 140}]
    lu = interpreter(l, 3200)
    assert lu.nom == "TEST FILMING" and lu.naissance == "19900201"


def _ex(uid, nom, naiss, heure):
    return {"study_uid": uid, "patient_nom": nom, "naissance": naiss,
            "premiere_image": f"2026-12-15T{heure}:00"}


def test_correspondance():
    film = {"recu_le": "2026-12-15T10:30:00", "nom_lu": "TEST FILMING", "naissance_lu": "19900201"}
    exs = [_ex("a", "AUTRE^PATIENT", "19800101", "10:20"), _ex("b", "TEST^FILMING", "19900201", "09:00")]
    assert correspondance(film, exs)[:2] == ("b", "sur")
    # nom inverse (prenom/nom) : toujours reconnu
    assert correspondance(film, [_ex("b", "FILMING TEST", "19900201", "09:00")])[:2] == ("b", "sur")
    # meme nom, date differente : seulement une proposition
    assert correspondance(film, [_ex("c", "TEST FILMING", "19911111", "10:00")])[:2] == ("c", "probable")
    # examen trop eloigne dans le temps : rien
    assert correspondance(film, [_ex("d", "TEST FILMING", "19900201", "")])[0] is None
    # aucun examen : rien
    assert correspondance(film, [])[0] is None


@pytest.mark.skipif(sys.platform != "win32", reason="OCR Windows")
def test_lecture_et_classement(tmp_path):
    dossier = tmp_path / "films"
    dossier.mkdir()
    film_synthetique(dossier / "f1.png")
    lu = lire_film(dossier / "f1.png", tmp_path / "tmp")
    assert lu.nom == "TEST FILMING" and lu.naissance == "19900201"

    base = Base(tmp_path / "b.sqlite")
    base.upsert_examen({"study_uid": "1.2.3", "orthanc_id": "x", "patient_nom": "TEST^FILMING",
                        "patient_id": "123456", "naissance": "19900201", "reception": "terminee",
                        "premiere_image": "2026-12-15T10:00:00", "maj": "2026-12-15T10:05:00"})
    base.ajouter_film({"id": "f1", "recu_le": "2026-12-15T10:30:00", "fichier": "f1.png", "nb_images": 1})
    assert classer_films(base, dossier, tmp_path / "tmp") == 1
    f = base.film("f1")
    assert f["study_uid"] == "1.2.3" and f["classement"] == "auto"
    # detache a la main : n'est plus rattache automatiquement
    base.rattacher_film("f1", None, "manip")
    assert classer_films(base, dossier, tmp_path / "tmp") == 0
    assert base.film("f1")["study_uid"] is None
