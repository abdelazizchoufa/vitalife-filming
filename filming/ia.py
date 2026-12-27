"""Correction du compte rendu par IA (Claude, API Anthropic) : orthographe, grammaire, ponctuation.

Regles de securite :
- seul le texte medical part (indication, technique, resultats, conclusion) : jamais le nom,
  la date de naissance, l'ID ou l'examen du patient ;
- l'IA PROPOSE, le medecin accepte ou refuse : rien n'est enregistre ici ;
- une proposition qui change un chiffre, un cote (droit/gauche) ou une negation est ecartee :
  c'est le sens medical, pas l'orthographe.
"""
from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from pathlib import Path

from .correcteur import LEXIQUE, lire_lexique

MODELE = "claude-opus-5-5"
CHAMPS = ("indication", "technique", "resultats", "conclusion")
LONGUEUR_MAX = 20000

CONSIGNES = """Tu relis des comptes rendus de scanner (TDM) rédigés en français par un radiologue \
d'un centre de diagnostic en Algérie. Corrige UNIQUEMENT :
- l'orthographe (dont les accents et les majuscules en début de phrase),
- la grammaire et les accords (genre, nombre, conjugaison),
- la ponctuation et les espaces.

Interdictions absolues (le sens médical appartient au radiologue) :
- ne change aucun chiffre, aucune mesure, aucune unité, aucune date ;
- ne change jamais un côté (droit, droite, gauche) ni un niveau (L4-L5, C6, D12...) ;
- n'ajoute ni ne supprime aucune négation (pas, sans, absence, aucun, ni, non) ;
- n'ajoute, ne supprime et ne reformule aucun résultat ; ne remplace pas un terme médical par un synonyme ;
- garde les retours à la ligne, les tirets et l'ordre des phrases ;
- abréviations et sigles médicaux : laisse-les tels quels.
En cas de doute, laisse le texte tel qu'il est. Un champ vide reste vide.

Termes médicaux corrects (ne pas les « corriger ») :
{lexique}"""

SCHEMA = {
    "type": "object",
    "properties": {c: {"type": "string"} for c in CHAMPS},
    "required": list(CHAMPS),
    "additionalProperties": False,
}


class ErreurIA(Exception):
    pass


def _sans_accents(t: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(ch) != "Mn")


_CHIFFRES = re.compile(r"\d+(?:[.,]\d+)?")
_COTES = re.compile(r"\b(droite?s?|gauches?)\b")
_NEGATIONS = re.compile(r"\b(pas|sans|absence|absences|aucune?|ni|non|n')")


def ecart_de_sens(avant: str, apres: str) -> str | None:
    """Raison pour laquelle la correction toucherait au sens medical, ou None."""
    a, b = _sans_accents(avant), _sans_accents(apres)
    if Counter(x.replace(",", ".") for x in _CHIFFRES.findall(a)) != \
            Counter(x.replace(",", ".") for x in _CHIFFRES.findall(b)):
        return "un chiffre ou une mesure changerait"
    if Counter(_COTES.findall(a)) != Counter(_COTES.findall(b)):
        return "un côté (droit/gauche) changerait"
    if len(_NEGATIONS.findall(a)) != len(_NEGATIONS.findall(b)):
        return "une négation changerait"
    if avant.strip() and len(apres) < 0.7 * len(avant):
        return "du texte disparaîtrait"
    return None


def _lexique(*ajouts: Path) -> str:
    return ", ".join(sorted({m for m, _ in lire_lexique(LEXIQUE, *ajouts)}))


def corriger(cle_api: str | None, cr: dict, lexique_ajouts: Path | None = None) -> dict:
    """{champ: {avant, apres, modifie, alerte}} pour les champs du compte rendu."""
    textes = {c: (cr.get(c) or "") for c in CHAMPS}
    if not any(t.strip() for t in textes.values()):
        raise ErreurIA("Le compte rendu est vide.")
    if sum(len(t) for t in textes.values()) > LONGUEUR_MAX:
        raise ErreurIA("Compte rendu trop long pour la correction automatique.")
    if not cle_api:
        raise ErreurIA("La correction par IA n'est pas configurée sur ce PC (clé API Anthropic absente).")
    try:
        import anthropic
    except ImportError:
        raise ErreurIA("Module IA absent sur ce PC : relancez « Mettre à jour Filming » avec Internet.")

    client = anthropic.Anthropic(api_key=cle_api, timeout=90.0)
    try:
        rep = client.beta.messages.create(
            model=MODELE,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",  # si le modele refuse, l'API essaie un autre modele dans le meme appel
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            system=[{"type": "text", "text": CONSIGNES.format(lexique=_lexique(*([lexique_ajouts] if lexique_ajouts else []))),
                     "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": "Compte rendu à relire (JSON) :\n"
                       + json.dumps(textes, ensure_ascii=False, indent=1)}],
        )
    except anthropic.AuthenticationError:
        raise ErreurIA("Clé API Anthropic refusée : vérifiez config/secret.toml.")
    except anthropic.PermissionDeniedError:
        raise ErreurIA("Le compte Anthropic n'a pas accès à ce service (crédits ou droits).")
    except anthropic.RateLimitError:
        raise ErreurIA("Trop de demandes à l'IA : réessayez dans une minute.")
    except anthropic.APIStatusError as exc:
        if "credit" in str(exc).lower():
            raise ErreurIA("Crédit Anthropic épuisé : rechargez le compte (Console Anthropic, Billing).")
        raise ErreurIA(f"L'IA a renvoyé une erreur ({exc.status_code}).")
    except anthropic.APIConnectionError:
        raise ErreurIA("Pas de connexion Internet vers l'IA.")

    if rep.stop_reason == "refusal":
        raise ErreurIA("L'IA a refusé de traiter ce texte.")
    if rep.stop_reason == "max_tokens":
        raise ErreurIA("Réponse de l'IA incomplète : réessayez.")
    texte = next((b.text for b in rep.content if b.type == "text"), "")
    try:
        propose = json.loads(texte)
    except ValueError:
        raise ErreurIA("Réponse de l'IA illisible : réessayez.")

    out = {}
    for c in CHAMPS:
        avant = textes[c]
        apres = propose.get(c) if isinstance(propose.get(c), str) else avant
        alerte = ecart_de_sens(avant, apres) if apres != avant else None
        if alerte:
            apres = avant  # proposition ecartee : le sens medical ne se corrige pas ici
        out[c] = {"avant": avant, "apres": apres, "modifie": apres != avant, "alerte": alerte}
    return out
