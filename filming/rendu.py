"""Rendu d'une image pour l'aperçu et le PDF.

Chaine : valeurs stockees -> HU (RescaleSlope/Intercept) -> fenetre W/L
-> retournement eventuel -> champ visible (zoom/deplacement)
-> redimensionnement aux proportions PHYSIQUES (PixelSpacing).
Les fichiers DICOM d'origine ne sont jamais modifies : tout se fait en memoire.
"""
from __future__ import annotations

import io
import threading
from collections import OrderedDict

import numpy as np
from PIL import Image

from . import fenetrage, geometrie
from .db import Base
from .orthanc import Orthanc


class Rendu:
    def __init__(self, orthanc: Orthanc, base: Base, taille_cache: int = 64):
        self.orthanc, self.base = orthanc, base
        self._cache: OrderedDict[str, np.ndarray] = OrderedDict()
        self._taille = taille_cache
        self._verrou = threading.Lock()

    def brut(self, instance_id: str) -> np.ndarray:
        """Valeurs stockees, sans rescale (on l'applique nous-memes)."""
        with self._verrou:
            if instance_id in self._cache:
                self._cache.move_to_end(instance_id)
                return self._cache[instance_id]
        r = self.orthanc.http.get(f"/instances/{instance_id}/numpy", params={"rescale": "false"})
        r.raise_for_status()
        a = np.load(io.BytesIO(r.content))
        a = np.squeeze(a)
        if a.ndim != 2:
            a = a.reshape(a.shape[-2], a.shape[-1]) if a.ndim > 2 else a
        with self._verrou:
            self._cache[instance_id] = a
            while len(self._cache) > self._taille:
                self._cache.popitem(last=False)
        return a

    def image(self, instance_id: str, fenetre, zoom: float = 1.0, pan=(0.0, 0.0),
              retourne: bool = False, max_l: int = 512, max_h: int = 512) -> Image.Image:
        meta = self.base.image(instance_id)
        if meta is None:
            raise KeyError(instance_id)
        hu = fenetrage.vers_hu(self.brut(instance_id), meta.get("pente"), meta.get("ordonnee"))
        gris = fenetrage.fenetrer(hu, fenetre[0], fenetre[1], meta.get("photometrie") or "MONOCHROME2")
        if retourne:
            gris = np.fliplr(gris)
        lignes, colonnes = gris.shape
        champ = geometrie.champ_visible(lignes, colonnes, meta.get("pas_ligne") or 1.0,
                                        meta.get("pas_colonne") or 1.0, zoom, tuple(pan))
        l, h = geometrie.ajuster(champ, max_l, max_h)
        l, h = max(1, round(l)), max(1, round(h))
        img = Image.fromarray(gris, mode="L")
        return img.resize((l, h), Image.Resampling.LANCZOS,
                          box=(champ.x0, champ.y0, champ.x1, champ.y1))

    def png(self, *args, **kw) -> bytes:
        buf = io.BytesIO()
        self.image(*args, **kw).save(buf, format="PNG", optimize=False, compress_level=3)
        return buf.getvalue()
