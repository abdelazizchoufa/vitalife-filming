"""Planches : proposition depuis un modele, selection des coupes, pagination,
annotations, verifications avant export.

Structure d'une planche (JSON stocke en base) :
{
  "modele_id", "modele_nom", "modele_confirme": bool, "mots_detectes": [...],
  "grille": [colonnes, lignes], "format": "A4",
  "blocs": [{
      "titre", "series_uid", "series_desc", "fenetre": [largeur, centre],
      "selection": {"mode": "nombre"|"toutes"|"une_sur"|"plage"|"manuel",
                    "valeur": int|None, "debut": int|None, "fin": int|None},
      "cases": [{"instance", "fenetre": [l, c], "zoom", "pan": [x, y], "retourne": bool}]
  }],
  "validation": {"par", "le"} | None
}
"""
from __future__ import annotations

import math
from datetime import datetime

from . import geometrie, modeles as modeles_mod
from .db import Base

MODES = ("toutes", "une_sur", "plage", "nombre", "manuel")
GRILLES_PROPOSEES = [(3, 4), (4, 5), (4, 6), (5, 6)]


class ErreurPlanche(ValueError):
    pass


# --- Images d'une serie, dans l'ordre spatial -------------------------------

def _orientation(img: dict) -> tuple[float, ...] | None:
    o = img.get("orientation")
    if not o:
        return None
    try:
        v = tuple(float(x) for x in str(o).split("\\"))
        return v if len(v) >= 6 else None
    except ValueError:
        return None


def images_triees(base: Base, series_uid: str) -> list[dict]:
    """Tri selon la position dans l'espace (pas selon InstanceNumber seul).
    InstanceNumber ne sert qu'a departager deux positions identiques."""
    imgs = base.images_serie(series_uid)
    avec_pos = [i for i in imgs if i.get("projection") is not None and _orientation(i)]
    if len(avec_pos) == len(imgs) and imgs:
        cle = geometrie.cle_tri(_orientation(imgs[0]))
        return sorted(imgs, key=lambda i: (cle(i["projection"]), i.get("numero") or 0))
    return sorted(imgs, key=lambda i: (i.get("numero") or 0))


# --- Selection ----------------------------------------------------------------

def selectionner(n: int, mode: str, valeur: int | None = None,
                 debut: int | None = None, fin: int | None = None) -> list[int]:
    """Indices (0-based) des coupes retenues parmi n coupes triees.
    debut / fin : positions 1-based dans l'ordre spatial, bornes incluses."""
    if n <= 0:
        return []
    if mode not in MODES or mode == "manuel":
        raise ErreurPlanche(f"Mode de selection inconnu : {mode}")
    a = max(1, debut or 1) - 1
    b = min(n, fin or n) - 1
    if a > b:
        raise ErreurPlanche("Plage vide : la coupe de debut est apres la coupe de fin")
    if mode in ("toutes", "plage"):
        return list(range(a, b + 1))
    if mode == "une_sur":
        pas = max(1, int(valeur or 1))
        return list(range(a, b + 1, pas))
    # nombre cible reparti regulierement, extremites incluses
    m = max(1, int(valeur or 1))
    if m >= b - a + 1:
        return list(range(a, b + 1))
    if m == 1:
        return [(a + b) // 2]
    return sorted({a + round(k * (b - a) / (m - 1)) for k in range(m)})


def nouvelle_case(instance_id: str, fenetre) -> dict:
    return {"instance": instance_id, "fenetre": [float(fenetre[0]), float(fenetre[1])],
            "zoom": 1.0, "pan": [0.0, 0.0], "retourne": False}


def appliquer_selection(base: Base, bloc: dict, selection: dict) -> dict:
    triees = images_triees(base, bloc["series_uid"])
    idx = selectionner(len(triees), selection.get("mode", "nombre"), selection.get("valeur"),
                       selection.get("debut"), selection.get("fin"))
    bloc = {**bloc, "selection": {"mode": selection.get("mode", "nombre"),
                                  "valeur": selection.get("valeur"),
                                  "debut": selection.get("debut"), "fin": selection.get("fin")}}
    bloc["cases"] = [nouvelle_case(triees[i]["instance_id"], bloc["fenetre"]) for i in idx]
    return bloc


# --- Proposition --------------------------------------------------------------

def proposer(base: Base, examen: dict, liste_modeles: list[modeles_mod.Modele],
             modele_id: str | None = None) -> dict:
    series = examen.get("series") or []
    if modele_id:
        modele = next((m for m in liste_modeles if m.id == modele_id), None)
        if modele is None:
            raise ErreurPlanche(f"Modele inconnu : {modele_id}")
        mots = []
    else:
        # Le type demande dans BMVie (ex. « Scanner Lombaire ») passe en premier.
        textes = [examen.get("type_examen"), examen.get("description")] + [s.get("description") for s in series] \
            + [s.get("filtre") for s in series]
        modele, mots = modeles_mod.detecter(liste_modeles, textes)

    blocs, utilisees = [], []
    for b in modele.blocs:
        s = modeles_mod.choisir_serie(b, series, utilisees)
        if s is None:
            continue
        utilisees.append(s)
        bloc = {"titre": b.titre, "series_uid": s["series_uid"],
                "series_desc": s.get("description") or "",
                "fenetre": [b.fenetre[0], b.fenetre[1]], "cases": []}
        blocs.append(appliquer_selection(base, bloc, {"mode": "nombre", "valeur": b.nombre}))
    return {
        "modele_id": modele.id, "modele_nom": modele.nom,
        # un modele choisi explicitement par le manipulateur vaut confirmation
        "modele_confirme": bool(modele_id), "mots_detectes": mots,
        "grille": list(modele.grille), "format": "A4", "blocs": blocs, "validation": None,
    }


# --- Controles ------------------------------------------------------------------

def normaliser(p: dict) -> dict:
    """Verifie la structure envoyee par l'interface et borne les valeurs."""
    try:
        c, l = (int(x) for x in p["grille"])
    except Exception as exc:
        raise ErreurPlanche("Grille invalide") from exc
    if not (1 <= c <= 8 and 1 <= l <= 10):
        raise ErreurPlanche("Grille hors limites (1 a 8 colonnes, 1 a 10 lignes)")
    blocs = []
    for b in p.get("blocs", []):
        cases = []
        for k in b.get("cases", []):
            if not k.get("instance"):
                raise ErreurPlanche("Case sans image")
            f = k.get("fenetre") or b["fenetre"]
            cases.append({
                "instance": str(k["instance"]),
                "fenetre": [max(1.0, float(f[0])), float(f[1])],
                "zoom": min(8.0, max(1.0, float(k.get("zoom", 1.0)))),
                "pan": [min(0.5, max(-0.5, float(k.get("pan", [0, 0])[0]))),
                        min(0.5, max(-0.5, float(k.get("pan", [0, 0])[1])))],
                "retourne": bool(k.get("retourne", False)),
            })
        blocs.append({"titre": str(b.get("titre", ""))[:60], "series_uid": b["series_uid"],
                      "series_desc": b.get("series_desc", ""),
                      "fenetre": [max(1.0, float(b["fenetre"][0])), float(b["fenetre"][1])],
                      "selection": b.get("selection") or {"mode": "manuel"},
                      "cases": cases})
    return {"modele_id": p.get("modele_id"), "modele_nom": p.get("modele_nom"),
            "modele_confirme": bool(p.get("modele_confirme")),
            "mots_detectes": p.get("mots_detectes", []), "grille": [c, l],
            "format": p.get("format", "A4") if p.get("format") in ("A4", "A3") else "A4",
            "blocs": blocs, "validation": p.get("validation")}


def instances(p: dict) -> list[str]:
    return [k["instance"] for b in p["blocs"] for k in b["cases"]]


def verifier_examen_unique(base: Base, study_uid: str, p: dict) -> None:
    """Une planche ne contient que des images d'un seul StudyInstanceUID.
    Verifie cote serveur avant chaque enregistrement, validation, impression ou export."""
    ids = instances(p)
    if not ids:
        return
    uniques = list(dict.fromkeys(ids))
    if base.nb_images_connues(uniques) != len(uniques):
        raise ErreurPlanche("Image inconnue dans la planche")
    uids = base.study_des_images(uniques)
    if uids != {study_uid}:
        raise ErreurPlanche("La planche contient des images d'un autre examen : refus")


# --- Pagination et annotations ---------------------------------------------------

def paginer(p: dict) -> list[dict]:
    """Chaque bloc commence sur une nouvelle page."""
    c, l = p["grille"]
    par_page = c * l
    pages = []
    for ib, b in enumerate(p["blocs"]):
        for d in range(0, len(b["cases"]), par_page):
            pages.append({"bloc": ib, "titre": b["titre"], "cases": b["cases"][d:d + par_page]})
    return pages


def annotation(img: dict, case: dict) -> dict:
    """Tout ce qui s'affiche sur une image (aperçu ET PDF utilisent ceci)."""
    ori = _orientation(img)
    champ = geometrie.champ_visible(img["lignes"] or 1, img["colonnes"] or 1,
                                    img["pas_ligne"] or 1.0, img["pas_colonne"] or 1.0,
                                    case["zoom"], tuple(case["pan"]))
    frac, cm = geometrie.barre_echelle(champ, 1.0)
    pos = img.get("localisation")
    if pos is None:
        pos = img.get("projection")
    return {
        "reperes": geometrie.reperes(ori, retourne_h=case["retourne"]) if ori else None,
        "coupe": img.get("numero"),
        "position_mm": None if pos is None else round(pos, 1),
        "epaisseur_mm": img.get("epaisseur"),
        "fenetre": case["fenetre"],
        "barre_fraction": frac, "barre_cm": cm,
        "rapport": champ.largeur_mm / champ.hauteur_mm,  # largeur / hauteur PHYSIQUES
        "echelle_connue": bool(img.get("pas_ligne") and img.get("pas_colonne")),
    }


def annoter(base: Base, p: dict) -> dict:
    out = {**p, "blocs": []}
    for b in p["blocs"]:
        cases = []
        for k in b["cases"]:
            img = base.image(k["instance"])
            cases.append({**k, "_a": annotation(img, k) if img else None})
        out["blocs"].append({**b, "cases": cases})
    out["nb_pages"] = len(paginer(p))
    return out


def valider(p: dict, examen: dict, utilisateur: str) -> dict:
    if not p.get("modele_confirme"):
        raise ErreurPlanche("Confirmez d'abord le type d'examen")
    if examen.get("reception") != "terminee":
        raise ErreurPlanche("Reception encore en cours")
    if examen.get("completude") == "incomplet":
        raise ErreurPlanche("Examen incomplet : renvoyez-le depuis le scanner")
    if not instances(p):
        raise ErreurPlanche("Planche vide")
    return {**p, "validation": {"par": utilisateur,
                                "le": datetime.now().isoformat(timespec="seconds")}}


def nb_pages_estime(nb_images: int, grille) -> int:
    return math.ceil(nb_images / (grille[0] * grille[1]))
