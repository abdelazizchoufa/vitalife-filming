"""Chargement de la configuration (config/filming.toml + config/secret.toml)."""
from __future__ import annotations

import secrets
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
A_RELEVER = "A_RELEVER"


def _valeur(v):
    """Renvoie None pour une valeur non renseignee."""
    if v is None or (isinstance(v, str) and (v.strip() == "" or v.strip().upper() == A_RELEVER)):
        return None
    return v


@dataclass
class Config:
    centre_nom: str
    centre: dict
    orthanc_exe: Path
    aet: str
    port_dicom: int
    port_impression: int
    port_http: int
    dossier_stockage: Path
    age_stable_s: int
    orthanc_utilisateur: str
    orthanc_mot_de_passe: str
    scanner_aet: str | None
    scanner_ip: str | None
    scanner_nom: str | None
    alerte_go: float
    refus_go: float
    champ_nip: str
    champ_niv: str
    longueur_min_id: int
    port_web: int
    hote: str
    imprimante: str
    imprimante_ip: str | None
    finition: str
    dossier_runtime: Path
    base_sqlite: Path
    bmvie_identifiants: Path | None = None
    bmvie_mots: list[str] = field(default_factory=list)
    bmvie_periode_s: int = 120
    # Myrian (poste du radiologue) : images ciblees envoyees vers VITAFILM pour le livret.
    myrian_ip: str | None = None
    myrian_aet: str | None = None
    a_relever: list[str] = field(default_factory=list)
    # Correction des comptes rendus par IA (Claude) : cle API dans config/secret.toml, [anthropic] cle_api.
    cle_ia: str | None = None
    modele_ia: str | None = None

    @property
    def url_orthanc(self) -> str:
        return f"http://127.0.0.1:{self.port_http}"

    @property
    def fichier_refus(self) -> Path:
        """Present = Orthanc refuse les nouvelles images (disque presque plein)."""
        return self.dossier_runtime / "refus_disque.flag"


def _cle_ia(chemin: Path) -> str | None:
    """Cle API Anthropic (facultative). Jamais dans filming.toml : seulement dans secret.toml."""
    try:
        cle = tomllib.loads(chemin.read_text(encoding="utf-8")).get("anthropic", {}).get("cle_api", "")
    except (OSError, tomllib.TOMLDecodeError):
        return None
    return cle.strip() or None


def _secret(chemin: Path) -> str:
    if chemin.exists():
        return tomllib.loads(chemin.read_text(encoding="utf-8"))["orthanc"]["mot_de_passe"]
    mdp = secrets.token_urlsafe(18)
    chemin.write_text(
        "# Genere automatiquement. Ne pas partager.\n[orthanc]\nmot_de_passe = \"%s\"\n" % mdp,
        encoding="utf-8",
    )
    return mdp


def charger(fichier: Path | None = None, surcharges: dict | None = None) -> Config:
    fichier = fichier or RACINE / "config" / "filming.toml"
    d = tomllib.loads(fichier.read_text(encoding="utf-8-sig"))
    for section, valeurs in (surcharges or {}).items():
        d.setdefault(section, {}).update(valeurs)

    a_relever = [
        f"{s}.{k}" for s, sec in d.items() if isinstance(sec, dict)
        for k, v in sec.items() if isinstance(v, str) and v.strip().upper() == A_RELEVER
    ]

    def chemin(p: str) -> Path:
        p = Path(p)
        return p if p.is_absolute() else RACINE / p

    o = d["orthanc"]
    runtime = chemin(d.get("runtime", {}).get("dossier", "runtime"))
    runtime.mkdir(parents=True, exist_ok=True)
    secret = chemin(d.get("runtime", {}).get("secret", "config/secret.toml"))
    return Config(
        centre_nom=d["centre"]["nom"],
        centre=dict(d["centre"]),
        orthanc_exe=chemin(o["executable"]),
        aet=o["aet"],
        port_dicom=int(o["port_dicom"]),
        port_impression=int(d.get("impression", {}).get("port", 11120)),
        port_http=int(o["port_http"]),
        dossier_stockage=chemin(o["dossier_stockage"]),
        age_stable_s=int(o["age_stable_s"]),
        orthanc_utilisateur=o["utilisateur"],
        orthanc_mot_de_passe=_secret(secret),
        scanner_aet=_valeur(d["scanner"].get("aet")),
        scanner_ip=_valeur(d["scanner"].get("ip")),
        scanner_nom=_valeur(d["scanner"].get("nom")),
        alerte_go=float(d["disque"]["alerte_go"]),
        refus_go=float(d["disque"]["refus_go"]),
        champ_nip=d["identifiants"]["champ_nip"],
        champ_niv=d["identifiants"]["champ_niv"],
        longueur_min_id=int(d["identifiants"]["longueur_min_id"]),
        port_web=int(d["application"]["port_web"]),
        hote=d["application"]["hote"],
        imprimante=d["imprimante"]["file_windows"],
        imprimante_ip=_valeur(d["imprimante"].get("ip")),
        finition=str(d["imprimante"].get("finition", "aucune")).strip().lower(),
        dossier_runtime=runtime,
        base_sqlite=chemin(d.get("runtime", {}).get("base", "data/filming.sqlite")),
        bmvie_identifiants=(chemin(d["bmvie"]["fichier_identifiants"])
                            if _valeur(d.get("bmvie", {}).get("fichier_identifiants")) else None),
        bmvie_mots=list(d.get("bmvie", {}).get("mots_actes", [])),
        bmvie_periode_s=int(d.get("bmvie", {}).get("periode_s", 120)),
        myrian_ip=_valeur(d.get("myrian", {}).get("ip")),
        myrian_aet=_valeur(d.get("myrian", {}).get("aet")),
        a_relever=a_relever,
        cle_ia=_cle_ia(secret),
        modele_ia=_valeur(d.get("ia", {}).get("modele")),
    )
