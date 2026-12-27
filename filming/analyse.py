"""Controles sur les examens recus : completude des series, fiabilite des ID.

Fonctions pures (sans reseau ni base) : testables directement.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
import unicodedata
from dataclasses import dataclass, field
from statistics import median

COMPLET = "complet"
INCOMPLET = "incomplet"
A_VERIFIER = "a_verifier"
SCOUT = "scout"
_GRAVITE = {COMPLET: 0, SCOUT: 0, A_VERIFIER: 1, INCOMPLET: 2}


@dataclass
class ImageMeta:
    numero: int | None
    position: tuple[float, float, float] | None
    orientation: tuple[float, ...] | None
    images_in_acquisition: int | None = None
    image_type: str = ""


@dataclass
class SerieMeta:
    uid: str
    description: str
    epaisseur: float | None
    frame_uid: str | None
    images: list[ImageMeta]


@dataclass
class VerdictSerie:
    uid: str
    nb_images: int
    attendu: int | None
    etat: str
    motifs: list[str] = field(default_factory=list)
    # True si le nombre attendu est connu (champ DICOM ou reconstruction jumelle).
    # Sinon "complet" veut seulement dire "aucun trou detecte" : a comparer au scanner.
    certain: bool = False


def _est_scout(s: SerieMeta) -> bool:
    types = [(i.image_type or "").upper() for i in s.images]
    if any("LOCALIZER" in t for t in types):
        return True
    if any(types):  # ImageType renseigne et pas LOCALIZER : coupe axiale
        return False
    return len(s.images) <= 3


def _normale(o: tuple[float, ...]) -> tuple[float, float, float]:
    r, c = o[:3], o[3:6]
    return (r[1] * c[2] - r[2] * c[1], r[2] * c[0] - r[0] * c[2], r[0] * c[1] - r[1] * c[0])


def positions_triees(images: list[ImageMeta]) -> list[float]:
    """Position de chaque coupe le long de la normale, triee (ordre spatial)."""
    pos = []
    for i in images:
        if i.position and i.orientation and len(i.orientation) >= 6:
            n = _normale(i.orientation)
            pos.append(sum(p * k for p, k in zip(i.position, n)))
    return sorted(pos)


def verifier_serie(s: SerieMeta) -> VerdictSerie:
    nb = len(s.images)
    if _est_scout(s):
        return VerdictSerie(s.uid, nb, None, SCOUT)

    motifs: list[str] = []
    etat = COMPLET

    attendus = {i.images_in_acquisition for i in s.images if i.images_in_acquisition}
    attendu = max(attendus) if attendus else None
    if attendu and nb < attendu:
        etat = INCOMPLET
        motifs.append(f"{nb}/{attendu} images reçues (nombre annoncé par le scanner)")

    numeros = sorted({i.numero for i in s.images if i.numero is not None})
    if numeros:
        trous = (numeros[-1] - numeros[0] + 1) - len(numeros)
        if trous > 0:
            etat = INCOMPLET
            motifs.append(f"{trous} numéro(s) de coupe manquant(s) entre {numeros[0]} et {numeros[-1]}")
        if numeros[0] > 1:
            etat = INCOMPLET
            motifs.append(f"la série commence à la coupe {numeros[0]} (coupes 1 à {numeros[0] - 1} absentes)")

    pos = positions_triees(s.images)
    if len(pos) >= 3:
        ecarts = [b - a for a, b in zip(pos, pos[1:])]
        pas = median(ecarts)
        if pas > 0:
            grands = [e for e in ecarts if e > 1.5 * pas]
            if grands:
                etat = INCOMPLET
                motifs.append(f"{len(grands)} trou(s) dans les positions de coupe (pas normal {pas:.2f} mm)")
    return VerdictSerie(s.uid, nb, attendu, etat, motifs, certain=attendu is not None)


def comparer_reconstructions(series: list[SerieMeta], verdicts: dict[str, VerdictSerie]) -> None:
    """Deux reconstructions d'une meme acquisition (ex. SPINE_STND / SPINE_BONE)
    ont normalement le meme nombre de coupes. Une serie nettement plus courte
    que sa jumelle est probablement un envoi coupe."""
    groupes: dict[tuple, list[SerieMeta]] = {}
    for s in series:
        v = verdicts[s.uid]
        if v.etat == SCOUT or s.epaisseur is None:
            continue
        groupes.setdefault((s.frame_uid, round(s.epaisseur, 3)), []).append(s)
    for membres in groupes.values():
        if len(membres) < 2:
            continue
        maxi = max(len(m.images) for m in membres)
        for m in membres:
            n = len(m.images)
            verdicts[m.uid].certain = True
            if n < 0.9 * maxi:
                v = verdicts[m.uid]
                if v.etat == COMPLET:
                    v.etat = INCOMPLET
                v.attendu = v.attendu or maxi
                jumelle = next(x.description for x in membres if len(x.images) == maxi)
                v.motifs.append(f"{n} coupes contre {maxi} pour la reconstruction jumelle « {jumelle} »")


def etat_global(verdicts: list[VerdictSerie]) -> str:
    utiles = [v for v in verdicts if v.etat != SCOUT]
    if not utiles:
        return A_VERIFIER
    pire = max(utiles, key=lambda v: _GRAVITE[v.etat])
    return pire.etat


# --- Identifiants patients ----------------------------------------------------

def normaliser_nom(nom: str | None) -> str:
    if not nom:
        return ""
    s = unicodedata.normalize("NFKD", str(nom)).encode("ascii", "ignore").decode()
    s = re.sub(r"[^A-Za-z]+", " ", s).upper()
    return " ".join(sorted(s.split()))


def similarite(a: str | None, b: str | None) -> float:
    a, b = normaliser_nom(a), normaliser_nom(b)
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def alertes_identite(patient_id: str | None, nom: str | None, longueur_min: int,
                     autres_noms_meme_id: list[str]) -> list[str]:
    """Alertes sur la fiabilite de l'identifiant. Ne fusionne jamais rien."""
    alertes = []
    pid = (patient_id or "").strip()
    if not pid:
        alertes.append("ID patient vide")
    elif len(pid) < longueur_min or set(pid) <= {"0"}:
        alertes.append(f"ID patient « {pid} » trop court : non fiable")
    ref = normaliser_nom(nom)
    differents = {normaliser_nom(n) for n in autres_noms_meme_id} - {ref}
    if pid and differents:
        alertes.append(f"ID « {pid} » déjà utilisé pour {len(differents)} autre(s) patient(s)")
    if not ref:
        alertes.append("Nom du patient vide")
    return alertes
