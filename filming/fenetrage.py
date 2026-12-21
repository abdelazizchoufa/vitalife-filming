"""Conversion des pixels : valeurs stockees -> unites Hounsfield -> niveaux de gris."""
from __future__ import annotations

import numpy as np


def vers_hu(brut: np.ndarray, pente: float | None, ordonnee: float | None) -> np.ndarray:
    """Applique RescaleSlope / RescaleIntercept (avant tout fenetrage)."""
    pente = 1.0 if pente in (None, 0) else float(pente)
    ordonnee = 0.0 if ordonnee is None else float(ordonnee)
    return brut.astype(np.float32) * pente + ordonnee


def fenetrer(hu: np.ndarray, largeur: float, centre: float, photometrie: str = "MONOCHROME2") -> np.ndarray:
    """Fenetre W/L lineaire -> 0..255. MONOCHROME1 : le blanc et le noir sont inverses."""
    largeur = max(float(largeur), 1.0)
    bas = centre - largeur / 2.0
    gris = np.clip((hu - bas) / largeur, 0.0, 1.0)
    if (photometrie or "").upper() == "MONOCHROME1":
        gris = 1.0 - gris
    return np.round(gris * 255.0).astype(np.uint8)
