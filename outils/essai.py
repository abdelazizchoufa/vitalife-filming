"""Essai complet du programme avec un patient FICTIF, dans un dossier temporaire.

Ne lit aucun examen, n'imprime rien, ne contacte ni le scanner, ni BMVie, ni Orthanc.
"""
from __future__ import annotations

import io
import logging
import warnings
from pathlib import Path

UID = "9.9.9.1"


def essai_complet(fichier_config: Path, tmp: Path, visuels: Path | None = None) -> int:
    """Base (migration comprise), pages web, compte rendu, livret A4 et A3. Renvoie le nombre de pages.
    tmp/essai.sqlite peut contenir une copie de la vraie base : seul l'examen fictif est lu."""
    logging.disable(logging.INFO)
    warnings.filterwarnings("ignore")
    from fastapi.testclient import TestClient
    from PIL import Image, ImageDraw
    from pypdf import PdfReader

    import filming.impression  # noqa: F401  (serveur des films : doit au moins se charger)
    import filming.imprimante  # noqa: F401
    import win32print  # noqa: F401
    import pypdfium2  # noqa: F401
    from filming import config, livret
    from filming.db import Base
    from filming.main import creer_app

    tmp = Path(tmp)
    cfg = config.charger(fichier_config, surcharges={
        "bmvie": {"fichier_identifiants": ""},
        "orthanc": {"dossier_stockage": str(tmp / "essai_data" / "orthanc"), "port_http": 1},
        "runtime": {"dossier": str(tmp / "essai_runtime"), "secret": str(tmp / "essai_secret.toml"),
                    "base": str(tmp / "essai.sqlite")}})
    films = tmp / "essai_data" / "films"
    films.mkdir(parents=True, exist_ok=True)
    ancien_modele = livret.MODELE
    if visuels:
        livret.MODELE = Path(visuels)
    app = creer_app(cfg, demarrer_suivi=False)
    base: Base = app.state.base
    try:
        base.upsert_examen({"study_uid": UID, "orthanc_id": "essai", "patient_nom": "TEST^FILMING",
                            "patient_id": "000000", "naissance": "19900101", "reception": "terminee",
                            "type_examen": "Scanner Lombaire", "date_examen": "20260101",
                            "premiere_image": "2026-01-01T09:00:00"})
        for i in range(2):
            im = Image.new("L", (889, 1080), 40)
            ImageDraw.Draw(im).ellipse((200, 300, 700, 800), fill=170)
            im.save(films / f"essai{i}.png")
            base.ajouter_film({"id": f"essai{i}", "recu_le": f"2026-01-01T09:0{i}:00", "fichier": f"essai{i}.png",
                               "nb_images": 1})
            base.rattacher_film(f"essai{i}", UID, "essai")
        c = TestClient(app)

        def lire(url):
            r = c.get(url)
            if r.status_code != 200:
                raise RuntimeError(f"{url.replace(UID, 'essai')} : code {r.status_code}")
            return r

        for url in ("/", "/static/compte_rendu.html", "/static/planches.html", "/static/commun.js", "/static/logo.png", "/api/etat", "/api/tableau", f"/api/examens/{UID}/composition",
                    f"/api/examens/{UID}/compte-rendu", f"/api/examens/{UID}/livret/plan"):
            lire(url)
        a4 = PdfReader(io.BytesIO(lire(f"/api/examens/{UID}/livret.pdf?mode=lecture").content))
        a3 = PdfReader(io.BytesIO(lire(f"/api/examens/{UID}/livret.pdf?mode=impression").content))
        if len(a4.pages) % 4 or len(a3.pages) * 2 != len(a4.pages):
            raise RuntimeError(f"livret incorrect ({len(a4.pages)} pages A4, {len(a3.pages)} faces A3)")
        return len(a4.pages)
    finally:
        logging.disable(logging.NOTSET)
        livret.MODELE = ancien_modele
        base.cx.close()
