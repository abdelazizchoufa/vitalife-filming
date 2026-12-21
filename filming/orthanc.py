"""Client minimal de l'API REST d'Orthanc (instance VITAFILM, locale)."""
from __future__ import annotations

import httpx

from .config import Config


class Orthanc:
    def __init__(self, cfg: Config, timeout: float = 30.0):
        self.http = httpx.Client(
            base_url=cfg.url_orthanc,
            auth=(cfg.orthanc_utilisateur, cfg.orthanc_mot_de_passe),
            timeout=timeout,
        )

    def get(self, chemin: str, **params):
        r = self.http.get(chemin, params=params or None)
        r.raise_for_status()
        return r.json()

    def disponible(self) -> bool:
        try:
            self.get("/system")
            return True
        except httpx.HTTPError:
            return False

    def changements(self, depuis: int, limite: int = 500) -> dict:
        return self.get("/changes", since=depuis, limit=limite)

    def dernier_changement(self) -> int:
        return self.get("/changes", last="")["Last"]

    def examen(self, study_id: str) -> dict:
        return self.get(f"/studies/{study_id}")

    def series_de(self, study_id: str) -> list[dict]:
        return self.get(f"/studies/{study_id}/series")

    def tags_instances(self, series_id: str) -> dict:
        """Tags de toutes les images d'une serie (sans les pixels)."""
        return self.get(f"/series/{series_id}/instances-tags", short="")

    def nb_instances_examen(self, study_id: str) -> int:
        return int(self.get(f"/studies/{study_id}/statistics")["CountInstances"])
