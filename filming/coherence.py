"""Phrases qui ne vont pas ensemble dans un compte rendu : l'IA SIGNALE, elle ne change rien.

- Le medecin lit la remarque et corrige lui-meme s'il le veut : aucune version n'est proposee.
- Une remarque dont la phrase citee n'existe pas dans le texte est jetee (l'IA ne peut rien inventer).
- Meme anonymisation que la correction. Le titre de l'examen est envoye (sans lui, pas de contexte),
  jamais le sexe ni l'age : homme / femme et nom du scanner sont verifies ici, sur ce PC (regles_locales).
"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor

from . import anonyme
from .ia import CHAMPS, ErreurIA, _sans_accents, appeler

MAX_REMARQUES = 8
PASSES = 2  # l'IA ne voit pas toujours la meme chose : deux lectures en meme temps, remarques reunies

CONSIGNES = """Tu relis un compte rendu de scanner (TDM) déjà rédigé par un radiologue, avant son impression pour le patient.
Tu ne corriges rien et tu ne donnes jamais d'avis médical : tu signales au radiologue les phrases qui ne sont pas \
logiques dans ce compte rendu, pour qu'il les relise lui-même. Compare chaque phrase avec le titre de l'examen, la \
technique, les résultats et la conclusion.

À signaler, seulement si le texte lui-même le montre :
- deux passages qui se contredisent : une anomalie présente puis absente, un côté droit puis gauche, un étage ou un \
siège différent, une mesure ou un nombre différent pour la même lésion ;
- deux constatations qui ne peuvent pas être vraies ensemble chez le même patient (un engagement ou une déviation de \
la ligne médiane, puis des structures médianes en place) ;
- une phrase toute faite « normal », « absence de » ou « respecté » laissée dans le texte alors qu'une autre phrase décrit \
une anomalie de ce même élément (canal dit normal puis rétréci, disques dits normaux puis abîmés au même niveau) ;
- une conclusion qui affirme une anomalie que les résultats ne décrivent pas ou excluent, ou une conclusion \
« sans anomalie » alors que les résultats en décrivent une ;
- une phrase qui parle d'un organe, d'une région ou d'un côté étranger à l'examen annoncé par le titre \
(reste d'un autre compte rendu) ;
- la technique contredite par le reste : « sans injection » puis une prise de contraste ;
- une valeur impossible (nodule de 45 cm, vertèbre qui n'existe pas), une phrase coupée ou qui n'a pas de sens.

À ne pas signaler : l'orthographe, les accords, la ponctuation, le style ; les formules de politesse ; ce qui manque ; \
un mot approximatif dont le sens reste clair ; une précision donnée à un seul endroit ; une anomalie mineure des \
résultats non reprise dans la conclusion ; un doute ou une hypothèse du radiologue ; deux lésions différentes \
(un hématome sous-galéal n'est ni sous-dural ni extradural) ; des structures voisines visibles sur la même \
acquisition ou découvertes par hasard, surtout après « NB » (le foie sur un thorax, les bases pulmonaires sur un \
abdomen) ; deux mots qui peuvent désigner le même endroit ; le nom ou la marque du scanner ; un choix médical que \
tu ne ferais pas.
La plupart des comptes rendus sont cohérents : la liste est alors vide. Dans le doute, ne signale rien.

Pour chaque remarque : « champ » (où se trouve la phrase), « extrait » (la phrase recopiée mot à mot, avec ses fautes), \
« autre_extrait » (l'autre passage recopié mot à mot s'il y en a un, sinon vide), « probleme » (une phrase simple et \
courte, sans dire quelle version est la bonne et sans proposer de diagnostic)."""

SCHEMA = {
    "type": "object",
    "properties": {"remarques": {"type": "array", "items": {
        "type": "object",
        "properties": {"champ": {"type": "string", "enum": ["titre", *CHAMPS]}, "extrait": {"type": "string"},
                       "autre_extrait": {"type": "string"}, "probleme": {"type": "string"}},
        "required": ["champ", "extrait", "autre_extrait", "probleme"], "additionalProperties": False}}},
    "required": ["remarques"], "additionalProperties": False,
}

_FEMME = re.compile(r"\b(uter(us|in\w*)|ovair\w*|ovarien\w*|endometr\w*|vagin\w*|myometr\w*)\b")
_MARQUES = re.compile(r"canon|toshiba|siemens|somatom|philips|general electric|\bge\b|optima|revolution|minfound|neusoft|hitachi")
_HOMME = re.compile(r"\b(prostat\w*|vesicules? seminales?|testicul\w*|scrot\w*|penis|penien\w*)\b")


def _plat(t: str) -> str:
    return re.sub(r"\s+", " ", _sans_accents(t).replace("’", "'")).strip(" .-•")


def _retrouver(extrait: str, textes: dict[str, str], prefere: str) -> tuple[str, int, str] | None:
    """(champ, numero de ligne, ligne exacte) qui contient l'extrait cite, ou None s'il n'existe pas."""
    for morceau in (m for m in extrait.split("\n") if len(_plat(m)) >= 3):
        for champ in sorted(textes, key=lambda c: c != prefere):
            for n, ligne in enumerate(textes[champ].split("\n")):
                if _plat(morceau) in _plat(ligne):
                    return champ, n, ligne.strip()
    return None


def regles_locales(cr: dict, sexe: str | None = None, scanner: str | None = None) -> list[dict]:
    """Sans IA, rien ne quitte ce PC : organe d'un homme chez une femme (ou l'inverse), autre scanner que celui du centre."""
    motif, mot = {"F": (_HOMME, "une femme"), "M": (_FEMME, "un homme")}.get((sexe or "").upper()[:1], (None, ""))
    out = []
    for c in CHAMPS:
        for n, ligne in enumerate((cr.get(c) or "").split("\n")):
            plat = _sans_accents(ligne)
            if motif and motif.search(plat):
                out.append({"champ": c, "ligne": n, "extrait": ligne.strip(), "autre": "",
                            "probleme": f"Le patient est enregistré comme {mot}."})
            if scanner and c == "technique" and _MARQUES.search(plat) and _sans_accents(scanner) not in plat:
                out.append({"champ": c, "ligne": n, "extrait": ligne.strip(), "autre": "",
                            "probleme": f"Le scanner cité n'est pas celui du centre ({scanner})."})
    return out


def verifier(cle_api: str | None, cr: dict, modele: str | None = None, noms: list[str] = (), numeros: list[str] = (),
             effort: str = "high", passes: int = PASSES) -> list[dict]:
    """[{champ, ligne, extrait, autre, probleme}] : phrases a relire. Liste vide = rien d'illogique trouve."""
    textes = {c: (cr.get(c) or "") for c in ("titre", *CHAMPS)}
    if not cle_api:
        raise ErreurIA("La correction par IA n'est pas configurée sur ce PC (clé API Anthropic absente).")
    if not any(textes[c].strip() for c in CHAMPS):
        return []  # rien a comparer : pas d'appel paye pour rien
    envoyes, table = anonyme.masquer(textes, list(noms), list(numeros))
    contenu = "Compte rendu à vérifier (JSON) :\n" + json.dumps(envoyes, ensure_ascii=False, indent=1)
    lues, erreur = [], None
    with ThreadPoolExecutor(passes) as fil:
        for f in [fil.submit(appeler, cle_api, modele, CONSIGNES, contenu, SCHEMA, effort) for _ in range(passes)]:
            try:
                lues += f.result().get("remarques") or []
            except ErreurIA as exc:
                erreur = exc
    if erreur and not lues:
        raise erreur
    out, vus = [], set()
    for r in lues:
        lu = _retrouver(anonyme.remettre(r.get("extrait") or "", table), textes, r.get("champ") or "")
        probleme = anonyme.remettre(r.get("probleme") or "", table).strip()
        if not lu or not probleme or lu[:2] in vus:
            continue
        autre = _retrouver(anonyme.remettre(r.get("autre_extrait") or "", table), textes, "conclusion")
        paire = frozenset({lu[:2], autre[:2]}) if autre else None
        if paire and paire in vus:  # la meme contradiction, citee dans l'autre sens
            continue
        vus |= {lu[:2], paire}
        out.append({"champ": lu[0], "ligne": lu[1], "extrait": lu[2],
                    "autre": autre[2] if autre and autre != lu else "", "probleme": probleme})
    return out[:MAX_REMARQUES]
