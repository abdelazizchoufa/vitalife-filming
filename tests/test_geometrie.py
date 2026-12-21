"""Reperes D/G, A/P, H/B ; ordre spatial ; rapport des pixels ; echelle ; fenetrage."""
import numpy as np
import pytest

from filming import fenetrage, geometrie
from filming.planches import selectionner

AXIALE = (1, 0, 0, 0, 1, 0)
CORONALE = (1, 0, 0, 0, 0, -1)
SAGITTALE = (0, 1, 0, 0, 0, -1)


# --- Reperes d'orientation ------------------------------------------------------

def test_axiale_convention_radiologique():
    r = geometrie.reperes(AXIALE)
    # Le cote gauche du patient s'affiche a droite de l'image
    assert r == {"droite": "G", "gauche": "D", "haut": "A", "bas": "P"}


def test_retournement_recalcule_les_reperes():
    r = geometrie.reperes(AXIALE, retourne_h=True)
    assert r["droite"] == "D" and r["gauche"] == "G"
    assert r["haut"] == "A" and r["bas"] == "P"


def test_coronale():
    assert geometrie.reperes(CORONALE) == {"droite": "G", "gauche": "D", "haut": "H", "bas": "B"}


def test_sagittale():
    assert geometrie.reperes(SAGITTALE) == {"droite": "P", "gauche": "A", "haut": "H", "bas": "B"}


def test_oblique_deux_lettres():
    import math
    a = math.radians(25)
    ori = (math.cos(a), math.sin(a), 0, -math.sin(a), math.cos(a), 0)
    r = geometrie.reperes(ori)
    assert r["droite"] == "GP" and r["gauche"] == "DA"


def test_patient_en_decubitus_ventral():
    # Patient sur le ventre : la gauche du patient est a gauche de l'image
    r = geometrie.reperes((-1, 0, 0, 0, -1, 0))
    assert r["droite"] == "D" and r["gauche"] == "G" and r["haut"] == "P"


# --- Ordre spatial ----------------------------------------------------------------

def test_axiales_de_la_tete_vers_les_pieds():
    cle = geometrie.cle_tri(AXIALE)
    z = [-30.0, 0.0, -10.0, -20.0]
    assert sorted(z, key=cle) == [0.0, -10.0, -20.0, -30.0]


def test_projection_suit_la_normale():
    assert geometrie.projection((5, 7, -12.5), AXIALE) == -12.5
    assert geometrie.projection((5, 7, -12.5), SAGITTALE) == pytest.approx(-5)


# --- Rapport des pixels et echelle --------------------------------------------------

def test_pixels_non_carres_pas_de_deformation():
    # 512 x 512 pixels, 1.0 mm entre lignes, 0.5 mm entre colonnes : 256 x 512 mm
    ch = geometrie.champ_visible(512, 512, 1.0, 0.5)
    assert (ch.largeur_mm, ch.hauteur_mm) == (256.0, 512.0)
    l, h = geometrie.ajuster(ch, 100, 100)
    assert l / h == pytest.approx(256 / 512)
    assert max(l, h) == pytest.approx(100)


def test_barre_echelle_exacte():
    ch = geometrie.champ_visible(512, 512, 360 / 512, 360 / 512)  # champ 360 mm
    longueur, cm = geometrie.barre_echelle(ch, 100.0)
    assert cm == 10
    # 10 cm sur 360 mm affiches sur 100 unites
    assert longueur == pytest.approx(100.0 * 100 / 360)


def test_barre_echelle_suit_le_zoom():
    ch = geometrie.champ_visible(512, 512, 360 / 512, 360 / 512, zoom=4)  # champ 90 mm
    longueur, cm = geometrie.barre_echelle(ch, 100.0)
    assert cm == 2
    assert longueur == pytest.approx(100.0 * 20 / 90)


def test_zoom_et_deplacement_restent_dans_l_image():
    ch = geometrie.champ_visible(100, 100, 1, 1, zoom=2, pan=(0.5, 0.5))
    assert (ch.x0, ch.y0, ch.x1, ch.y1) == (50, 50, 100, 100)


# --- Fenetrage ----------------------------------------------------------------------

def test_rescale_avant_fenetrage():
    brut = np.array([[0, 1024, 1064, 2024]], dtype=np.uint16)
    hu = fenetrage.vers_hu(brut, 1, -1024)
    assert hu.tolist() == [[-1024, 0, 40, 1000]]
    assert fenetrage.vers_hu(brut, 2, -1024).tolist() == [[-1024, 1024, 1104, 3024]]


def test_fenetre_cerebrale():
    hu = np.array([[-10, 0, 40, 80, 500]], dtype=np.float32)
    g = fenetrage.fenetrer(hu, 80, 40)
    assert g.tolist() == [[0, 0, 128, 255, 255]]


def test_monochrome1_inverse():
    hu = np.array([[0, 80]], dtype=np.float32)
    assert fenetrage.fenetrer(hu, 80, 40, "MONOCHROME1").tolist() == [[255, 0]]


# --- Selection des coupes ------------------------------------------------------------

def test_nombre_cible_reparti():
    idx = selectionner(480, "nombre", 24)
    assert len(idx) == 24 and idx[0] == 0 and idx[-1] == 479
    ecarts = {b - a for a, b in zip(idx, idx[1:])}
    assert ecarts <= {20, 21}


def test_une_sur_n_et_plage():
    assert len(selectionner(480, "une_sur", 10)) == 48
    assert selectionner(480, "plage", debut=100, fin=105) == [99, 100, 101, 102, 103, 104]
    assert selectionner(480, "nombre", 3, debut=101, fin=201) == [100, 150, 200]
    assert len(selectionner(480, "toutes")) == 480
