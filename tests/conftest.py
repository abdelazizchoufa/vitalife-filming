"""Instance Orthanc de test, isolee (ports 11113/8044, dossier temporaire)."""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))

from filming import config, orthanc_config  # noqa: E402
from filming.db import Base  # noqa: E402
from filming.orthanc import Orthanc  # noqa: E402
from filming.suivi import Suivi  # noqa: E402

# FILMING_TEST_DECALAGE : pour lancer plusieurs groupes de tests en meme temps (un Orthanc chacun)
_DECALAGE = int(os.environ.get("FILMING_TEST_DECALAGE", 0))
PORT_DICOM_TEST = 11113 + _DECALAGE
PORT_HTTP_TEST = 8044 + _DECALAGE


@pytest.fixture(scope="session")
def cfg_test(tmp_path_factory):
    d = tmp_path_factory.mktemp("vitafilm")
    return config.charger(surcharges={
        "imprimante": {"ip": "", "finition": "aucune"},  # jamais la vraie Konica pendant les tests
        "bmvie": {"fichier_identifiants": ""},  # jamais le vrai BMVie pendant les tests
        "orthanc": {"port_dicom": PORT_DICOM_TEST, "port_http": PORT_HTTP_TEST,
                    "dossier_stockage": str(d / "stockage"), "age_stable_s": 2},
        "runtime": {"dossier": str(d / "runtime"), "secret": str(d / "secret.toml"),
                    "base": str(d / "test.sqlite")},
        "scanner": {"aet": "A_RELEVER", "ip": "A_RELEVER"},
    })


@pytest.fixture(scope="session")
def orthanc_test(cfg_test):
    fichier = orthanc_config.ecrire(cfg_test)
    logdir = cfg_test.dossier_runtime / "logs"
    logdir.mkdir(exist_ok=True)
    proc = subprocess.Popen([str(cfg_test.orthanc_exe), str(fichier), f"--logdir={logdir}"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    client = Orthanc(cfg_test)
    for _ in range(60):
        if client.disponible():
            break
        time.sleep(0.25)
    else:
        proc.kill()
        pytest.fail("L'instance Orthanc de test n'a pas demarre")
    yield client
    proc.terminate()
    try:
        proc.wait(10)
    except subprocess.TimeoutExpired:
        proc.kill()


@pytest.fixture(scope="session")
def suivi_test(cfg_test, orthanc_test):
    base = Base(cfg_test.base_sqlite)
    return Suivi(cfg_test, orthanc_test, base)


def attendre_stable(suivi: Suivi, study_uid: str, delai: float = 30.0) -> dict:
    """Fait tourner le suivi jusqu'a la fin de reception de l'examen."""
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        suivi.tick()
        e = suivi.base.examen(study_uid)
        if e and e["reception"] == "terminee":
            return e
        time.sleep(0.5)
    raise AssertionError(f"Examen {study_uid} jamais termine")


def attendre_reanalyse(suivi: Suivi, study_uid: str, avant: str, delai: float = 30.0) -> dict:
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        suivi.tick()
        e = suivi.base.examen(study_uid)
        if e and e["maj"] != avant and e["reception"] == "terminee" and e["completude"] == "complet":
            return e
        time.sleep(0.5)
    return suivi.base.examen(study_uid)
