"""Filming CT - CDM Vitalife."""
from __future__ import annotations

import json
from pathlib import Path

# A changer a chaque publication (affiche en bas de l'accueil et dans la verification).
VERSION = "2026.12.27-4"


def version_installee() -> dict:
    """Version + empreinte ecrite par la mise a jour (VERSION.json). Sans ce fichier : poste de developpement."""
    try:
        d = json.loads((Path(__file__).resolve().parent.parent / "VERSION.json").read_text(encoding="utf-8"))
        return {"version": d["version"], "empreinte": d["empreinte"], "date": d.get("date")}
    except (OSError, ValueError, KeyError):
        return {"version": VERSION, "empreinte": None, "date": None}
