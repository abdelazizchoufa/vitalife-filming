"""Surveillance de l'espace disque du dossier de stockage des images."""
from __future__ import annotations

import shutil

from .config import Config

GO = 1024 ** 3


def etat_disque(cfg: Config, libre_octets: int | None = None) -> dict:
    cfg.dossier_stockage.mkdir(parents=True, exist_ok=True)
    u = shutil.disk_usage(cfg.dossier_stockage)
    libre = u.free if libre_octets is None else libre_octets
    libre_go = libre / GO
    if libre_go < cfg.refus_go:
        niveau = "refus"
    elif libre_go < cfg.alerte_go:
        niveau = "alerte"
    else:
        niveau = "ok"
    return {"libre_go": round(libre_go, 1), "total_go": round(u.total / GO, 1),
            "alerte_go": cfg.alerte_go, "refus_go": cfg.refus_go, "niveau": niveau,
            "reception_bloquee": cfg.fichier_refus.exists()}


def controler_disque(cfg: Config, base=None, libre_octets: int | None = None) -> dict:
    """Active ou leve le refus des nouvelles images selon l'espace libre."""
    e = etat_disque(cfg, libre_octets)
    bloquer = e["niveau"] == "refus"
    if bloquer and not cfg.fichier_refus.exists():
        cfg.fichier_refus.write_text("refus : espace disque insuffisant\n", encoding="utf-8")
        if base:
            base.journaliser("reception_bloquee", detail=f"libre={e['libre_go']} Go")
    elif not bloquer and cfg.fichier_refus.exists():
        cfg.fichier_refus.unlink()
        if base:
            base.journaliser("reception_reprise", detail=f"libre={e['libre_go']} Go")
    e["reception_bloquee"] = bloquer
    return e
