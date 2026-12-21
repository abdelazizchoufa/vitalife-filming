"""Geometrie des images : reperes d'orientation, ordre spatial, champ visible, echelle.

Repere patient DICOM (LPS) : +x = gauche du patient, +y = posterieur, +z = tete.
ImageOrientationPatient = (ligne, colonne) :
  - le vecteur "ligne" pointe vers le bord DROIT de l'image (colonnes croissantes) ;
  - le vecteur "colonne" pointe vers le BAS de l'image (lignes croissantes).

Lettres (francais) : D droite, G gauche, A anterieur, P posterieur, H haut (tete), B bas (pieds).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

_LETTRES = {0: ("G", "D"), 1: ("P", "A"), 2: ("H", "B")}  # (sens +, sens -)
SEUIL_OBLIQUE = 0.25


def lettres(v: tuple[float, float, float], seuil: float = SEUIL_OBLIQUE) -> str:
    """Lettre(s) de la direction patient pointee par le vecteur v.
    Plusieurs lettres pour une coupe oblique, de la plus marquee a la moins marquee."""
    comp = sorted(range(3), key=lambda k: -abs(v[k]))
    out = ""
    for k in comp:
        if abs(v[k]) >= seuil or not out:
            out += _LETTRES[k][0 if v[k] > 0 else 1]
    return out


def _neg(v):
    return tuple(-x for x in v)


def reperes(orientation: tuple[float, ...], retourne_h: bool = False,
            retourne_v: bool = False) -> dict[str, str]:
    """Lettres a afficher sur les 4 bords. Un retournement d'image echange
    les lettres, elles sont donc toujours recalculees ici."""
    ligne = tuple(orientation[:3])
    colonne = tuple(orientation[3:6])
    if retourne_h:
        ligne = _neg(ligne)
    if retourne_v:
        colonne = _neg(colonne)
    return {"droite": lettres(ligne), "gauche": lettres(_neg(ligne)),
            "bas": lettres(colonne), "haut": lettres(_neg(colonne))}


def normale(orientation: tuple[float, ...]) -> tuple[float, float, float]:
    r, c = orientation[:3], orientation[3:6]
    return (r[1] * c[2] - r[2] * c[1], r[2] * c[0] - r[0] * c[2], r[0] * c[1] - r[1] * c[0])


def projection(position: tuple[float, float, float], orientation: tuple[float, ...]) -> float:
    n = normale(orientation)
    return sum(p * k for p, k in zip(position, n))


def est_axiale(orientation: tuple[float, ...]) -> bool:
    n = normale(orientation)
    return abs(n[2]) >= max(abs(n[0]), abs(n[1]))


def cle_tri(orientation: tuple[float, ...]):
    """Ordre de filming : axiales de la tete vers les pieds ; autres plans dans
    le sens croissant de la normale. Toujours selon la position, jamais le numero seul."""
    signe = -1.0 if est_axiale(orientation) else 1.0
    return lambda proj: signe * proj


# --- Champ visible, rapport des pixels, echelle -----------------------------

@dataclass
class Champ:
    """Region de l'image affichee (en pixels source) et sa taille physique (mm)."""
    x0: float
    y0: float
    x1: float
    y1: float
    largeur_mm: float
    hauteur_mm: float


def champ_visible(lignes: int, colonnes: int, pas_ligne_mm: float, pas_colonne_mm: float,
                  zoom: float = 1.0, pan: tuple[float, float] = (0.0, 0.0)) -> Champ:
    """PixelSpacing = (pas entre lignes, pas entre colonnes) en mm.
    zoom >= 1 ; pan en fraction du champ complet, centre = (0, 0)."""
    zoom = max(1.0, float(zoom))
    lw, lh = colonnes / zoom, lignes / zoom
    cx = colonnes * (0.5 + pan[0])
    cy = lignes * (0.5 + pan[1])
    x0 = min(max(cx - lw / 2, 0.0), colonnes - lw)
    y0 = min(max(cy - lh / 2, 0.0), lignes - lh)
    return Champ(x0, y0, x0 + lw, y0 + lh, lw * pas_colonne_mm, lh * pas_ligne_mm)


def ajuster(champ: Champ, cadre_l: float, cadre_h: float) -> tuple[float, float]:
    """Taille d'affichage dans un cadre, en respectant les proportions PHYSIQUES
    (jamais de deformation, meme avec des pixels non carres)."""
    k = min(cadre_l / champ.largeur_mm, cadre_h / champ.hauteur_mm)
    return champ.largeur_mm * k, champ.hauteur_mm * k


def barre_echelle(champ: Champ, largeur_affichee: float, fraction_max: float = 0.35) -> tuple[float, int]:
    """Barre d'echelle : (longueur affichee, longueur reelle en cm).
    Choisit 1, 2, 5 ou 10 cm, la plus grande qui tient dans fraction_max de l'image."""
    par_mm = largeur_affichee / champ.largeur_mm  # unites d'affichage par mm reel
    choix = 1
    for cm in (1, 2, 5, 10):
        if cm * 10 * par_mm <= fraction_max * largeur_affichee:
            choix = cm
    return choix * 10 * par_mm, choix


def proche(a: float, b: float, tol: float = 1e-6) -> bool:
    return math.isclose(a, b, rel_tol=tol, abs_tol=tol)
