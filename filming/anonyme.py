"""Retire l'identite du patient d'un texte avant tout envoi hors du centre, puis la remet au retour.

Chaque morceau retire est remplace par un repere neutre ([X1], [X2]...) : le nom, meme sans accent,
en minuscules ou a l'envers, l'ID, les dates completes, les telephones, et ce qui suit M., Mme, Dr...
Limite connue : un nom mal orthographie ET ecrit sans civilite ne peut pas etre reconnu.
"""
from __future__ import annotations

import re
import unicodedata

REPERE = re.compile(r"\[X\d+\]")
_MAJ = r"[A-ZÀ-ÖØ-Þ][\w'’-]*"
_MOTIFS = [
    re.compile(r"\b\d{1,2}[/.-]\d{1,2}[/.-](?:\d{4}|\d{2})\b|\b\d{4}-\d{2}-\d{2}\b"),       # dates completes
    re.compile(r"(?<!\d)(?:\+?213[ .-]?|0)[2-7](?:[ .-]?\d){7,8}(?!\d)"),                    # telephones
    re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b"),
    re.compile(rf"\b(?:[Mm]r\.?|M\.|[Mm]me\.?|[Mm]lle\.?|[Mm]onsieur|[Mm]adame|[Mm]ademoiselle|"
               rf"[Dd]r\.?|[Dd]octeur|[Pp]r\.?|[Pp]rofesseur|[Nn]om(?: du patient)?\s*:|[Pp]atiente?\s*:)"
               rf"\s*({_MAJ}(?:[ \t]+{_MAJ})*)"),
]


def _plat(t: str) -> str:
    """Sans accents ni majuscules, MEME longueur que t (les positions restent valables)."""
    return "".join((unicodedata.normalize("NFD", ch)[0].lower() or ch)[:1] for ch in t)


def _zones_nom(plat: str, noms: list[str]) -> list[tuple[int, int]]:
    mots = {m for n in noms for m in re.findall(r"[^\W\d_]+", _plat(n or ""))}
    if not any(len(m) >= 3 for m in mots):
        return []
    un = "(?:" + "|".join(sorted(map(re.escape, mots), key=len, reverse=True)) + ")"
    return [m.span() for m in re.finditer(rf"\b{un}(?:[\s^,'’-]+{un})*\b", plat)
            if any(len(x) >= 3 for x in re.findall(r"[^\W\d_]+", m.group()))]


def masquer(textes: dict[str, str], noms: list[str], numeros: list[str]) -> tuple[dict[str, str], dict[str, str]]:
    """(textes sans identite, {repere: texte d'origine})."""
    table: dict[str, str] = {}
    sortie = {}
    nums = [re.compile(rf"(?<!\w){re.escape(str(n))}(?!\w)", re.I) for n in numeros if n and len(str(n)) >= 4]
    for champ, t in textes.items():
        zones = _zones_nom(_plat(t), noms)
        for motif in (*_MOTIFS, *nums):
            zones += [m.span(m.lastindex or 0) for m in motif.finditer(t)]
        zones += [m.span() for m in REPERE.finditer(t)]
        fusion: list[list[int]] = []
        for a, b in sorted(zones):
            if fusion and a <= fusion[-1][1]:
                fusion[-1][1] = max(fusion[-1][1], b)
            else:
                fusion.append([a, b])
        morceaux, pos = [], 0
        for a, b in fusion:
            repere = f"[X{len(table) + 1}]"
            table[repere] = t[a:b]
            morceaux += [t[pos:a], repere]
            pos = b
        sortie[champ] = "".join(morceaux) + t[pos:]
    return sortie, table


def remettre(texte: str, table: dict[str, str]) -> str:
    return REPERE.sub(lambda m: table.get(m.group(), m.group()), texte)


def reperes(texte: str) -> list[str]:
    return REPERE.findall(texte)
