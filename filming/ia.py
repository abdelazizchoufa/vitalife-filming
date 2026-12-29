"""Correction du compte rendu par IA (Claude, API Anthropic) : orthographe, grammaire, ponctuation.

Regles de securite :
- seul le texte medical part (indication, technique, resultats, conclusion) ; le nom, l'ID, les dates et
  les telephones ecrits DANS ce texte sont retires avant l'envoi et remis au retour (anonyme.py) ;
- l'IA PROPOSE, le medecin accepte ou refuse : rien n'est enregistre ici ;
- une proposition qui change un chiffre, un cote (droit/gauche), une negation, un contraire
  (hypo/hyper, superieur/inferieur...) ou qui remplace un mot par un autre est ecartee :
  c'est le sens medical, pas l'orthographe.
"""
from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

from . import anonyme
from .correcteur import LEXIQUE, lire_lexique

MODELE = "claude-haiku-5-5"  # modifiable : config/filming.toml, [ia] modele
CHAMPS = ("indication", "technique", "resultats", "conclusion")
LONGUEUR_MAX = 20000

CONSIGNES = """Tu relis des comptes rendus de scanner (TDM) rédigés en français par un radiologue \
d'un centre de diagnostic en Algérie. Corrige UNIQUEMENT :
- l'orthographe (dont les accents et les majuscules en début de phrase),
- la grammaire et les accords (genre, nombre, conjugaison),
- la ponctuation et les espaces.
Un accord se corrige sur tout le groupe : « Arthrose articulaires postérieures bilatérale » devient \
« Arthrose articulaire postérieure bilatérale » ; « épaississement du muqueuse » devient « de la muqueuse ».

Interdictions absolues (le sens médical appartient au radiologue) :
- ne change aucun chiffre, aucune mesure, aucune unité, aucune date ;
- ne change jamais un côté (droit, droite, gauche) ni un niveau (L4-L5, C6, D12...) ;
- n'ajoute ni ne supprime aucune négation (pas, sans, absence, aucun, ni, non) ;
- le nombre de lésions appartient au radiologue : « des » ne devient jamais « un » ou « une », ni l'inverse \
(« des céphalée chronique » devient « des céphalées chroniques ») ;
- n'ajoute, ne supprime et ne reformule aucun résultat ; ne remplace pas un terme médical par un synonyme ;
- garde les retours à la ligne, les tirets et l'ordre des phrases ;
- abréviations et sigles médicaux : laisse-les tels quels ;
- recopie les repères [X1], [X2]... exactement, à la même place.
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
_NEGATIONS = re.compile(r"\b(pas|sans|absence|absences|aucune?|ni|non|ne\b|n['’])")


_CONTRAIRES = [("hypo", "hyper"), ("superieur", "inferieur"), ("anterieur", "posterieur"), ("interne", "externe"),
               ("medial", "lateral"), ("homogene", "heterogene"), ("augment", "diminu"), ("proximal", "distal"),
               ("benin", "malin"), ("benign", "malign"), ("intra", "extra"), ("sus", "sous"), ("majeur", "mineur")]


def _contraire_change(a: str, b: str) -> bool:
    n = lambda t, m: len(re.findall(rf"\b{m}", t))
    return any((n(b, x) - n(a, x)) * (n(b, y) - n(a, y)) < 0 for x, y in _CONTRAIRES)


# Petits mots que la grammaire change sans toucher au sens : « les reins est » -> « sont », « du muqueuse » -> « de la ».
_GRAMMAIRE = {"est", "sont", "du", "de", "des", "la", "le", "les", "au", "aux", "d", "l"}
_UN, _PLUSIEURS = re.compile(r"\bune?\b"), re.compile(r"\b(des|plusieurs|quelques)\b")


def _nombre_change(a: str, b: str) -> bool:
    """« des lesions » devenu « une lesion », ou l'inverse."""
    return (len(_UN.findall(b)) - len(_UN.findall(a))) * (len(_PLUSIEURS.findall(b)) - len(_PLUSIEURS.findall(a))) < 0


def _mot_remplace(a: str, b: str) -> bool:
    """Un mot remplace par un mot different, ajoute ou enleve (une faute corrigee, elle, se ressemble)."""
    ma, mb = re.findall(r"[^\W\d_]+", a), re.findall(r"[^\W\d_]+", b)
    for op, i, j, k, l in SequenceMatcher(None, ma, mb, autojunk=False).get_opcodes():
        x, y = ("".join(m for m in mots if m not in _GRAMMAIRE) for mots in (ma[i:j], mb[k:l]))
        if op != "equal" and max(len(x), len(y)) > 3 and SequenceMatcher(None, x, y).ratio() < 0.65:
            return True
    return False


def ecart_de_sens(avant: str, apres: str) -> str | None:
    """Raison pour laquelle la correction toucherait au sens medical, ou None."""
    a, b = _sans_accents(avant), _sans_accents(apres)
    if Counter(x.replace(",", ".") for x in _CHIFFRES.findall(a)) != \
            Counter(x.replace(",", ".") for x in _CHIFFRES.findall(b)):
        return "un chiffre ou une mesure changerait"
    if Counter(m[0] for m in _COTES.findall(a)) != Counter(m[0] for m in _COTES.findall(b)):  # d ou g : « droite » -> « droit » reste a droite
        return "un côté (droit/gauche) changerait"
    if len(_NEGATIONS.findall(a)) != len(_NEGATIONS.findall(b)):
        return "une négation changerait"
    if _nombre_change(a, b):
        return "« un » et « des » seraient échangés (nombre de lésions)"
    if avant.strip() and len(apres) < 0.7 * len(avant):
        return "du texte disparaîtrait"
    if _contraire_change(a, b):
        return "un terme deviendrait son contraire"
    if _mot_remplace(a, b):
        return "un mot serait remplacé, ajouté ou enlevé"
    return None


def _garder_le_sur(avant: str, apres: str, envoye: str, recu: str) -> tuple[str, list[dict]]:
    """Ligne par ligne : une phrase douteuse reste telle quelle, les bonnes corrections des autres sont gardees."""
    la, lp, le, lr = (t.split("\n") for t in (avant, apres, envoye, recu))
    if len({len(x) for x in (la, lp, le, lr)}) > 1:  # lignes ajoutees ou fusionnees : tout ou rien
        la, lp, le, lr = [avant], [apres], [envoye], [recu]
    out, gardees = [], []
    for a, p, e, r in zip(la, lp, le, lr):
        raison = None if p == a else "un nom ou une date serait déplacé" if anonyme.reperes(r) != anonyme.reperes(e) \
            else ecart_de_sens(a, p)
        out.append(a if raison else p)
        if raison:
            gardees.append({"texte": a, "raison": raison})
    return "\n".join(out), gardees


def _lexique(*ajouts: Path) -> str:
    # Mots ajoutes sur ce PC : ceux avec une majuscule peuvent etre des noms de personnes, ils ne partent pas.
    return ", ".join(sorted({m for m, _ in lire_lexique(LEXIQUE)}
                            | {m for m, _ in lire_lexique(*ajouts) if m == m.lower()}))


def appeler(cle_api: str, modele: str | None, consignes: str, contenu: str, schema: dict, effort: str = "medium") -> dict:
    """Une question a Claude, une reponse JSON conforme a schema. Toute panne devient une phrase claire (ErreurIA)."""
    try:
        import anthropic
    except ImportError:
        raise ErreurIA("Module IA absent sur ce PC : relancez « Mettre à jour Filming » avec Internet.")

    modele = modele or MODELE
    # Reprise par un autre modele en cas de refus : existe pour Opus et Sonnet, pas pour Haiku.
    reprise = {} if "haiku" in modele else {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
    client = anthropic.Anthropic(api_key=cle_api, timeout=90.0)
    try:
        rep = client.beta.messages.create(
            model=modele,
            max_tokens=16000,
            **reprise,
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
            system=[{"type": "text", "text": consignes, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": contenu}],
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
        rendu = json.loads(texte)
    except ValueError:
        raise ErreurIA("Réponse de l'IA illisible : réessayez.")
    if not isinstance(rendu, dict):
        raise ErreurIA("Réponse de l'IA illisible : réessayez.")
    return rendu


_H_ASPIRE = re.compile(r"\b([dl])['’](?=(hernie|hanche|hauteur)s?\b)", re.I)


def _h_aspire(t: str) -> str:
    """« d'hernie » -> « de hernie », « l'hanche » -> « la hanche » : l'IA laisse souvent passer cette faute."""
    return _H_ASPIRE.sub(lambda m: m[1] + ("e " if m[1] in "dD" else "a "), t)


def corriger(cle_api: str | None, cr: dict, lexique_ajouts: Path | None = None, modele: str | None = None,
             noms: list[str] = (), numeros: list[str] = ()) -> dict:
    """{champ: {avant, apres, modifie, alerte, gardees}} pour les champs du compte rendu.
    gardees : phrases laissees telles quelles parce que la proposition touchait au sens.
    noms, numeros : identite du patient et des medecins, retiree du texte avant l'envoi."""
    textes = {c: (cr.get(c) or "") for c in CHAMPS}
    if not any(t.strip() for t in textes.values()):
        raise ErreurIA("Le compte rendu est vide.")
    if sum(len(t) for t in textes.values()) > LONGUEUR_MAX:
        raise ErreurIA("Compte rendu trop long pour la correction automatique.")
    if not cle_api:
        raise ErreurIA("La correction par IA n'est pas configurée sur ce PC (clé API Anthropic absente).")
    envoyes, table = anonyme.masquer(textes, list(noms), list(numeros))
    propose = appeler(cle_api, modele, CONSIGNES.format(lexique=_lexique(*([lexique_ajouts] if lexique_ajouts else []))),
                      "Compte rendu à relire (JSON) :\n" + json.dumps(envoyes, ensure_ascii=False, indent=1), SCHEMA)

    out = {}
    for c in CHAMPS:
        avant = textes[c]
        recu = propose.get(c) if isinstance(propose.get(c), str) else envoyes[c]
        apres, gardees = _garder_le_sur(avant, _h_aspire(anonyme.remettre(recu, table)), envoyes[c], recu)
        alerte = ", ".join(dict.fromkeys(g["raison"] for g in gardees)) or None
        out[c] = {"avant": avant, "apres": apres, "modifie": apres != avant, "alerte": alerte, "gardees": gardees}
    return out
