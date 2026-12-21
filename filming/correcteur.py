"""Correcteur francais (orthographe + grammaire) avec lexique medical et radiologique.

Moteur : Grammalecte (libre, 100 % local, aucun envoi sur le reseau), installe
dans vendor/grammalecte. On lui ajoute un dictionnaire construit a partir de
config/lexique_medical.txt et des mots ajoutes par le radiologue
(runtime/lexique_ajouts.txt). Les mots medicaux sont alors reconnus ET proposes
en suggestion quand ils sont mal ecrits.

Le correcteur ne modifie jamais le texte : il signale et propose ; l'utilisateur choisit.
"""
from __future__ import annotations

import contextlib
import io
import re
import sys
import threading
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "vendor"))

LEXIQUE = RACINE / "config" / "lexique_medical.txt"
CATEGORIES = {"nf", "nm", "adj", "inv"}

# Jetons a ne jamais signaler : niveaux vertebraux, mesures, references.
_IGNORER = re.compile(
    r"^(?:[CDTLS]\d{1,2}(?:[-/][CDTLS]?\d{1,2})?|[CDTLS]\d{1,2}[CDTLS]\d{1,2}|\d+(?:[.,]\d+)?(?:mm|cm|ml|UH|HU|mSv|mGy|%)?"
    r"|\d+(?:[.,]\d+)?x\d+(?:[.,]\d+)?(?:x\d+(?:[.,]\d+)?)?(?:mm|cm)?)$", re.I)

_IRREGULIERS_ADJ = {
    "bénin": ("bénigne", "bénins", "bénignes"),
    "malin": ("maligne", "malins", "malignes"),
}


def formes(mot: str, cat: str) -> list[tuple[str, str]]:
    """(forme, etiquette Grammalecte) pour un mot du lexique."""
    if cat == "inv":
        return [(mot, ":N:e:i")]
    if cat in ("nf", "nm"):
        g = cat[1]
        if re.search(r"[sxz]$", mot):
            pl = mot
        elif mot.endswith("al") and g == "m":
            pl = mot[:-2] + "aux"
        elif mot.endswith(("eau", "au")):
            pl = mot + "x"
        else:
            pl = mot + "s"
        return [(mot, f":N:{g}:s"), (pl, f":N:{g}:p")]
    # adjectifs
    if mot in _IRREGULIERS_ADJ:
        f, mp, fp = _IRREGULIERS_ADJ[mot]
    elif mot.endswith("e") and not mot.endswith("é"):
        return [(mot, ":A:e:s"), (mot + "s", ":A:e:p")]
    elif mot.endswith("al"):
        f, mp, fp = mot + "e", mot[:-2] + "aux", mot + "es"
    elif mot.endswith("eux"):
        f, mp, fp = mot[:-1] + "se", mot, mot[:-1] + "ses"
    elif mot.endswith("if"):
        f, mp, fp = mot[:-1] + "ve", mot + "s", mot[:-1] + "ves"
    elif mot.endswith(("ien", "éen")):
        f, mp, fp = mot + "ne", mot + "s", mot + "nes"
    elif mot.endswith("el"):
        f, mp, fp = mot + "le", mot + "s", mot + "les"
    elif mot.endswith("ateur"):
        f, mp, fp = mot[:-3] + "rice", mot + "s", mot[:-3] + "rices"
    elif mot.endswith(("us", "x", "s")):
        f, mp, fp = mot + "e", mot, mot + "es"
    else:
        f, mp, fp = mot + "e", mot + "s", mot + "es"
    return [(mot, ":A:m:s"), (f, ":A:f:s"), (mp, ":A:m:p"), (fp, ":A:f:p")]


def lire_lexique(*fichiers: Path) -> list[tuple[str, str]]:
    entrees = []
    for f in fichiers:
        if not f.exists():
            continue
        for ligne in f.read_text(encoding="utf-8").splitlines():
            ligne = ligne.strip()
            if not ligne or ligne.startswith("#") or ";" not in ligne:
                continue
            mot, cat = (x.strip() for x in ligne.split(";", 1))
            if mot and " " not in mot and cat in CATEGORIES:
                entrees.append((mot, cat))
    return entrees


class Correcteur:
    def __init__(self, fichier_ajouts: Path):
        self.ajouts = fichier_ajouts
        self.verrou = threading.Lock()
        self._gc = None

    def _charger(self):
        import grammalecte
        from grammalecte.graphspell.dawg import DAWG
        gc = grammalecte.GrammarChecker("fr")
        # Pas de remarques purement typographiques (apostrophe courbe, espaces insecables,
        # unites, ecriture des nombres, epicene) : inutiles dans un compte rendu.
        for opt in ("apos", "nbsp", "unit", "num", "eepi", "latex", "md", "typo"):
            gc.getGCEngine().setOption(opt, False)
        lignes = []
        self._formes_medicales = set()
        for mot, cat in lire_lexique(LEXIQUE, self.ajouts):
            for forme, etiquette in formes(mot, cat):
                lignes.append((forme, mot, etiquette))
                self._formes_medicales.add(forme.lower())
                if forme[:1].islower():  # en debut de phrase
                    lignes.append((forme[:1].upper() + forme[1:], mot, etiquette))
        with contextlib.redirect_stdout(io.StringIO()):  # DAWG ecrit sur la sortie standard
            dico = DAWG(lignes, "S", "fr", "Français", "Lexique médical Vitalife",
                        "Termes médicaux et radiologiques").getBinaryAsJSON()
        gc.getSpellChecker().setPersonalDictionary(dico)
        self._gc = gc

    def recharger(self):
        with self.verrou:
            self._charger()

    def verifier(self, texte: str) -> list[dict]:
        with self.verrou:
            if self._gc is None:
                self._charger()
            erreurs = []
            # Grammalecte travaille par paragraphe : on garde les positions dans le texte complet.
            debut = 0
            for para in texte.split("\n"):
                if para.strip():
                    gram, ortho = self._gc.getParagraphErrors(para, bSpellSugg=True)
                    for e in ortho:
                        if _IGNORER.match(e["sValue"]):
                            continue
                        erreurs.append({"debut": debut + e["nStart"], "fin": debut + e["nEnd"],
                                        "type": "orthographe", "mot": e["sValue"],
                                        "message": "Mot inconnu",
                                        "suggestions": self._classer(e["sValue"], e.get("aSuggestions") or [])})
                    for e in gram:
                        mot = para[e["nStart"]:e["nEnd"]]
                        erreurs.append({"debut": debut + e["nStart"], "fin": debut + e["nEnd"],
                                        "type": "grammaire", "mot": mot,
                                        "message": e.get("sMessage") or "",
                                        "suggestions": list(e.get("aSuggestions") or [])[:6]})
                debut += len(para) + 1
            return sorted(erreurs, key=lambda e: e["debut"])

    def _classer(self, mot: str, suggestions) -> list[str]:
        """Suggestions utiles en premier : termes medicaux, puis les plus proches du mot
        tape (sans tenir compte des accents) ; une seule casse, celle du mot tape."""
        import unicodedata
        from difflib import SequenceMatcher

        def sans_accents(t):
            return unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()

        majuscule = mot[:1].isupper()
        vues, out = set(), []
        for sg in suggestions:
            sg = (sg[:1].upper() + sg[1:]) if majuscule else (sg[:1].lower() + sg[1:] if not sg.isupper() else sg)
            if sg.lower() not in vues:
                vues.add(sg.lower())
                out.append(sg)
        cible = sans_accents(mot)
        out.sort(key=lambda sg: (sg.lower() not in self._formes_medicales,
                                 -SequenceMatcher(None, cible, sans_accents(sg)).ratio()))
        return out[:6]

    def ajouter(self, mot: str, categorie: str = "inv") -> None:
        mot = mot.strip()
        if not mot or " " in mot or len(mot) > 60 or not re.fullmatch(r"[\wÀ-ÿœŒ'’\-]+", mot):
            raise ValueError("Mot invalide")
        if categorie not in CATEGORIES:
            raise ValueError("Catégorie invalide")
        self.ajouts.parent.mkdir(parents=True, exist_ok=True)
        with self.ajouts.open("a", encoding="utf-8") as f:
            f.write(f"{mot} ; {categorie}\n")
        self.recharger()
