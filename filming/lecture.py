"""Classement automatique des films du scanner.

Le MinFound n'envoie aucune identite avec le film : le nom et la date de naissance
sont seulement imprimes dans l'image (coin haut gauche de chaque case). On les lit
avec la reconnaissance de texte integree a Windows (locale, hors ligne), puis on
cherche l'examen correspondant. Rien n'est jamais modifie dans l'image.

Regles :
- rattachement AUTOMATIQUE seulement si nom ET date de naissance concordent avec
  un seul examen proche dans le temps ;
- sinon, demande BMVie du jour (ris.chercher_demande) : nom et date a une faute de frappe pres ;
- sinon simple PROPOSITION, a confirmer par le manipulateur ;
- un film detache a la main n'est plus jamais rattache automatiquement.
La validation humaine du livret reste obligatoire avant toute impression.
"""
from __future__ import annotations

import json
import logging
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageOps

from .analyse import similarite

log = logging.getLogger("filming.lecture")

SCRIPT_OCR = Path(__file__).resolve().parent.parent / "outils" / "ocr.ps1"
ZONE = (0.0, 0.0, 1.0, 0.045)      # bandeau du haut : en-tete de chaque case de la 1re ligne
FENETRE_H = 12                      # ecart max film / examen pour un rattachement automatique par le nom
FENETRE_PROPOSITION_J = 15          # au-dela de 12 h : proposition a confirmer, jamais automatique
SEUIL_SUR = 0.90                    # similarite des noms pour l'automatique
SEUIL_PROBABLE = 0.75
JOURS_BMVIE = 4                     # demandes BMVie comparees au film
MOTS_IGNORES = {"CDM VITALIFE", "VITALIFE", "CDM"}

_DATE = re.compile(r"(\d{2})[/.\-](\d{2})[/.\-](\d{4})")


@dataclass
class Lecture:
    nom: str | None
    naissance: str | None   # AAAAMMJJ
    lignes: list[str]


def ocr(image: Path) -> list[dict]:
    """Lignes de texte {texte, x, y} lues par l'OCR Windows."""
    drapeaux = 0x08000000 if sys.platform == "win32" else 0  # pas de fenetre
    r = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT_OCR), str(image)],
        capture_output=True, timeout=60, creationflags=drapeaux)
    if r.returncode != 0:
        raise RuntimeError("OCR indisponible")
    sortie = r.stdout.decode("utf-8", "replace").strip()
    return json.loads(sortie) if sortie else []


def _corriger_chiffres(t: str) -> str:
    return t.translate(str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1", "|": "1", "S": "5", "B": "8"}))


def interpreter(lignes: list[dict], largeur: int | None = None) -> Lecture:
    """Le nom et la date sont repetes dans chaque case : on retient ce qui revient le plus."""
    from collections import Counter
    noms, dates = Counter(), Counter()
    for l in sorted(lignes, key=lambda l: (l["y"], l["x"])):
        t = l["texte"].strip()
        compact = t.replace(" ", "")
        m = _DATE.search(_corriger_chiffres(compact))
        if m:
            j, mo, a = m.groups()
            if 1 <= int(j) <= 31 and 1 <= int(mo) <= 12 and 1880 <= int(a) <= datetime.now().year:
                dates[f"{a}{mo}{j}"] += 1
            continue
        lettres = re.sub(r"[^A-Za-zÀ-ÿ' \-]", "", t).strip()
        n = len(lettres.replace(" ", ""))
        if n >= 3 and n >= 0.8 * len(compact) and " ".join(lettres.upper().split()) not in MOTS_IGNORES:
            if re.fullmatch(r"[MF]\s*/?\s*\d*[YMD]?", t, flags=re.I):  # sexe/age
                continue
            noms[" ".join(lettres.upper().split())] += 1
    nom = max(noms.items(), key=lambda kv: (kv[1], len(kv[0])))[0] if noms else None
    naissance = dates.most_common(1)[0][0] if dates else None
    return Lecture(nom, naissance, [l["texte"] for l in lignes])


def lire_film(png: Path, dossier_tmp: Path) -> Lecture:
    im = Image.open(png)
    L, H = im.size
    zone = im.crop((int(ZONE[0] * L), int(ZONE[1] * H), int(ZONE[2] * L), int(ZONE[3] * H)))
    # Petit texte blanc sur noir : agrandir et inverser (texte noir sur blanc) aide l'OCR.
    k = min(2.5, 9500 / zone.width)
    zone = zone.resize((int(zone.width * k), int(zone.height * k)), Image.Resampling.LANCZOS)
    zone = ImageOps.invert(zone.convert("L"))
    dossier_tmp.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(suffix=".png", dir=dossier_tmp, delete=False) as f:
        chemin = Path(f.name)
    try:
        zone.convert("L").save(chemin)
        return interpreter(ocr(chemin), zone.width)
    finally:
        chemin.unlink(missing_ok=True)


def _instant(iso: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(iso) if iso else None
    except ValueError:
        return None


def correspondance(film: dict, examens: list[dict]) -> tuple[str | None, str | None, str]:
    """-> (study_uid, niveau 'sur'|'probable'|None, motif)."""
    t = _instant(film["recu_le"])
    # Film et examen de la meme demande BMVie : c'est le meme patient, meme si le film
    # est envoye le lendemain. Deux examens pour une demande : celui qui a les images du scanner.
    if film.get("ris_id"):
        memes = [e for e in examens if e.get("ris_id") == film["ris_id"]]
        if memes:
            e = max(memes, key=lambda e: (e.get("nb_images") or 0, e.get("premiere_image") or ""))
            return e["study_uid"], "sur", "même demande BMVie que l'examen"
    if film.get("classement") == "manuel":
        return None, None, "rangé à la main, en attente de l'examen"
    proches, anciens = [], []
    for e in examens:
        d = _instant(e.get("premiere_image"))
        if t and d and abs((t - d).total_seconds()) <= FENETRE_H * 3600:
            proches.append(e)
        elif t and d and abs((t - d).days) <= FENETRE_PROPOSITION_J:
            anciens.append(e)
    nom, naiss = film.get("nom_lu"), film.get("naissance_lu")
    if not nom and not naiss:
        return None, None, "nom illisible sur le film"
    notes = []
    for e in proches:
        s = similarite(nom, e.get("patient_nom"))
        date_ok = bool(naiss) and naiss == (e.get("naissance") or "")
        notes.append((date_ok, s, e))
    surs = [e for ok, s, e in notes if ok and s >= SEUIL_SUR]
    if len(surs) == 1:
        return surs[0]["study_uid"], "sur", "nom et date de naissance identiques"
    if len(surs) > 1:  # meme patient, plusieurs examens : le plus proche, a confirmer
        e = min(surs, key=lambda e: abs((t - _instant(e["premiere_image"])).total_seconds()))
        return e["study_uid"], "probable", "plusieurs examens de ce patient : le plus proche est proposé"
    probables = sorted(((s + (0.2 if ok else 0), e) for ok, s, e in notes if s >= SEUIL_PROBABLE or ok),
                       key=lambda x: -x[0])
    if probables:
        return probables[0][1]["study_uid"], "probable", "nom ou date proche : à vérifier"
    vieux = [e for e in anciens if similarite(nom, e.get("patient_nom")) >= SEUIL_SUR
             and (not naiss or not e.get("naissance") or naiss == e["naissance"])]
    if vieux:
        e = max(vieux, key=lambda e: e["premiere_image"])
        return e["study_uid"], "probable", "même nom, mais examen reçu un autre jour : à confirmer"
    return None, None, "aucun examen reçu ne correspond au nom lu"


def classer_films(base, dossier_films: Path, dossier_tmp: Path) -> int:
    """Lit les films non encore lus, puis rattache ceux qui concordent. Renvoie le nb de rattachements."""
    from .ris import chercher_demande
    n, demandes = 0, None
    for f in base.films_a_traiter():
        if not f.get("lu_le"):
            try:
                lu = lire_film(dossier_films / f["fichier"], dossier_tmp)
            except Exception as exc:
                log.warning("Lecture du film %s impossible : %s", f["id"], type(exc).__name__)
                base.enregistrer_lecture(f["id"], None, None, "echec")
                continue
            base.enregistrer_lecture(f["id"], lu.nom, lu.naissance, "ok" if lu.nom else "illisible")
            f = base.film(f["id"])
        if f.get("classement") == "detache":
            continue
        uid, niveau, motif = correspondance(f, [e for e in base.examens(500) if not e.get("corbeille")])
        if not uid and not f.get("ris_id") and f.get("classement") != "manuel":
            demandes = base.demandes(JOURS_BMVIE) if demandes is None else demandes
            if demandes:
                d, sure, motif = chercher_demande(f, demandes)
                if sure:
                    base.lier_film_demande(f["id"], d["id"])
                uid, niveau = (f"ris:{d['id']}", "probable") if d else (None, None)
        if (f.get("propose_uid"), f.get("propose_niveau"), f.get("propose_motif")) != (uid, niveau, motif):
            base.proposer_film(f["id"], uid, niveau, motif)
        if niveau == "sur":
            base.rattacher_film(f["id"], uid, "automatique", "auto")
            base.journaliser("film_rattache_auto", uid, f"film={f['id']}")
            n += 1
    return n
