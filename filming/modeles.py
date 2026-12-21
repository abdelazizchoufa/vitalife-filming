"""Modeles de planches (config/modeles.toml) et detection du type d'examen."""
from __future__ import annotations

import re
import tomllib
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from .config import RACINE


@dataclass
class Bloc:
    titre: str
    series: list[str]
    fenetre: tuple[float, float]  # (largeur, centre)
    nombre: int
    repli: bool = False


@dataclass
class Modele:
    id: str
    nom: str
    mots: list[str]
    grille: tuple[int, int]  # (colonnes, lignes)
    blocs: list[Bloc]


def _norm(s: str | None) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().upper()
    return s


def lire_grille(g: str) -> tuple[int, int]:
    c, l = re.split(r"[xX×]", g.strip())
    return int(c), int(l)


def charger(fichier: Path | None = None) -> list[Modele]:
    d = tomllib.loads((fichier or RACINE / "config" / "modeles.toml").read_text(encoding="utf-8"))
    return [
        Modele(
            id=m["id"], nom=m["nom"], mots=[_norm(x) for x in m.get("mots", [])],
            grille=lire_grille(m.get("grille", "3x4")),
            blocs=[Bloc(b["titre"], [_norm(x) for x in b.get("series", [])],
                        (float(b["fenetre"][0]), float(b["fenetre"][1])),
                        int(b.get("nombre", 24)), bool(b.get("repli", False)))
                   for b in m.get("bloc", [])],
        )
        for m in d["modele"]
    ]


def _mots_du_texte(texte: str) -> set[str]:
    return set(re.split(r"[^A-Z0-9-]+", texte))


def detecter(modeles: list[Modele], textes: list[str | None]) -> tuple[Modele, list[str]]:
    """Choisit le modele dont les mots-cles apparaissent le plus dans les textes
    de l'examen. Renvoie (modele, mots trouves). Sans correspondance : "generique".
    Le resultat est une PROPOSITION a confirmer par le manipulateur."""
    texte = " ".join(_norm(t) for t in textes if t)
    meilleur, trouves_meilleur, score_max = None, [], 0
    for m in modeles:
        trouves = [w for w in m.mots if w and w in texte]
        # un mot entier compte double (ex. "SPINE" isole vs contenu dans "C-SPINE")
        entiers = _mots_du_texte(texte)
        score = sum(2 if w in entiers else 1 for w in trouves)
        if score > score_max:
            meilleur, trouves_meilleur, score_max = m, trouves, score
    if meilleur is None:
        meilleur = next(m for m in modeles if m.id == "generique")
    return meilleur, trouves_meilleur


def choisir_serie(bloc: Bloc, series: list[dict], deja: list[dict]) -> dict | None:
    """Serie correspondant au bloc (filtre de reconstruction puis description)."""
    candidates = [s for s in series if s.get("etat") != "scout"]
    for s in candidates:
        champ = _norm((s.get("filtre") or "") + " " + (s.get("description") or ""))
        if any(w in champ for w in bloc.series):
            return s
    if bloc.repli and deja:
        return deja[0]
    if bloc.repli and candidates:
        return max(candidates, key=lambda s: s.get("nb_images") or 0)
    return None
