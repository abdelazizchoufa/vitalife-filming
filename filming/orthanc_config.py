"""Genere la configuration de l'instance Orthanc VITAFILM.

Cette instance est separee de toute autre installation d'Orthanc sur le PC :
son propre fichier de configuration, son propre dossier, ses propres ports.
"""
from __future__ import annotations

import json
from pathlib import Path

from .config import Config

LUA = r'''-- Filtre de reception VITAFILM (genere automatiquement, ne pas modifier a la main)
-- Renvoie au scanner un vrai code d'echec DICOM : il sait que l'image n'est pas stockee.
local FICHIER_REFUS = [[{refus}]]
local STATUT_ACCEPTE = 0
local STATUT_MANQUE_RESSOURCES = 0xA700  -- "Refused: Out of Resources"

function ReceivedCStoreInstanceFilter(dicom, origin, info)
  local f = io.open(FICHIER_REFUS, "r")
  if f ~= nil then
    f:close()
    print("VITAFILM refus : espace disque insuffisant")
    return STATUT_MANQUE_RESSOURCES
  end
  return STATUT_ACCEPTE
end
'''


def _modalites(cfg: Config) -> dict:
    """Expediteurs autorises quand le filtrage par AET est actif : le scanner, et Myrian s'il est connu."""
    if not cfg.scanner_aet:
        return {}
    droits = {"AllowStore": True, "AllowEcho": True, "AllowFind": False, "AllowMove": False, "AllowGet": False}
    m = {"scanner": {"AET": cfg.scanner_aet, "Host": cfg.scanner_ip or "0.0.0.0", "Port": 104, **droits}}
    if cfg.myrian_aet:
        m["myrian"] = {"AET": cfg.myrian_aet, "Host": cfg.myrian_ip or "0.0.0.0", "Port": 104, **droits}
    return m


def ecrire(cfg: Config) -> Path:
    dossier = cfg.dossier_runtime / "orthanc"
    dossier.mkdir(parents=True, exist_ok=True)
    cfg.dossier_stockage.mkdir(parents=True, exist_ok=True)

    lua = dossier / "filtre_reception.lua"
    lua.write_text(
        LUA.format(refus=str(cfg.fichier_refus)),
        encoding="utf-8",
    )

    conf = {
        "Name": cfg.aet,
        "StorageDirectory": str(cfg.dossier_stockage),
        "IndexDirectory": str(cfg.dossier_stockage),
        "StorageCompression": False,
        "MaximumStorageSize": 0,
        "MaximumPatientCount": 0,
        # Ecriture forcee sur le disque avant de repondre au scanner.
        "SyncStorageArea": True,
        "Plugins": [],
        "LuaScripts": [str(lua)],
        "HttpServerEnabled": True,
        "HttpPort": cfg.port_http,
        "RemoteAccessAllowed": False,
        "AuthenticationEnabled": True,
        "RegisteredUsers": {cfg.orthanc_utilisateur: cfg.orthanc_mot_de_passe},
        "ExecuteLuaEnabled": False,
        "DicomServerEnabled": True,
        "DicomAet": cfg.aet,
        "DicomCheckCalledAet": True,
        "DicomPort": cfg.port_dicom,
        # Scanner connu : seul son AET (et son IP) peut envoyer des images.
        "DicomAlwaysAllowStore": not cfg.scanner_aet,
        "DicomAlwaysAllowEcho": not cfg.scanner_aet,
        "DicomCheckModalityHost": bool(cfg.scanner_aet and cfg.scanner_ip),
        "DicomModalities": _modalites(cfg),
        "UnknownSopClassAccepted": False,
        # Un renvoi d'une image deja recue (meme SOPInstanceUID) ne cree pas de doublon.
        "OverwriteInstances": "Never",
        "StableAge": cfg.age_stable_s,
        "SaveJobs": False,
        "DeidentifyLogs": True,
        "LogExportedResources": False,
        "HttpDescribeErrors": True,
        "DefaultEncoding": "Latin1",
    }
    fichier = dossier / "orthanc.json"
    fichier.write_text(json.dumps(conf, indent=2, ensure_ascii=False), encoding="utf-8")
    return fichier
