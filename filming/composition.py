"""Composition libre des pages d'images du livret.

Une page = des lignes (hauteur en fraction de page), chaque ligne = des cases (largeur en
fraction de ligne). Une case contient une reference "f:<id film>" (film du scanner) ou
"a:<id image>" (image Myrian), ou rien. Mode "entier" : image entiere centree dans la case ;
"remplir" : la case est remplie, l'image est coupee au centre. Les fichiers recus ne sont
jamais modifies : tout est calcule sur la copie imprimee.
"""
from __future__ import annotations

from PIL import Image

from .ajouts import DISPOSITIONS, PAGE_H, PAGE_L

MODES = ("entier", "remplir")
MAX_LIGNES, MAX_CASES, MAX_PAGES = 6, 6, 300
MIN_FRAC = 0.08  # aucune case plus petite que 8 % de la page


def _lignes_preset(cle: str) -> list[dict]:
    """Decoupage tout fait (DISPOSITIONS) traduit en lignes de cases."""
    lignes: dict[tuple, list] = {}
    for x, y, w, h in DISPOSITIONS[cle][1]:
        lignes.setdefault((round(y, 4), round(h, 4)), []).append((x, w))
    return [{"h": h, "cases": [{"w": w, "ref": None, "mode": "entier"} for _, w in sorted(cs)]}
            for (_, h), cs in sorted(lignes.items())]


PRESETS = {k: {"libelle": v[0], "lignes": _lignes_preset(k)} for k, v in DISPOSITIONS.items()}


def page_preset(cle: str, refs: list[str | None] = ()) -> dict:
    """Page au decoupage `cle`, remplie dans l'ordre avec `refs`."""
    lignes = [{"h": l["h"], "cases": [dict(c) for c in l["cases"]]} for l in PRESETS[cle]["lignes"]]
    it = iter(refs)
    for l in lignes:
        for c in l["cases"]:
            c["ref"] = next(it, None)
    return {"lignes": lignes}


def page_simple(ref: str) -> dict:
    return page_preset("1", [ref])


def _normaliser(vals: list[float]) -> list[float]:
    vals = [max(MIN_FRAC, min(1.0, float(v))) for v in vals]
    s = sum(vals)
    return [v / s for v in vals]


def valider(pages, refs_connus: set[str], tolerer_inconnus: bool = False) -> list[dict]:
    """Controle et normalise une composition. Leve ValueError (message lisible) si elle est invalide.
    tolerer_inconnus : une reference disparue (mise a la corbeille) devient une case vide."""
    if not isinstance(pages, list) or len(pages) > MAX_PAGES:
        raise ValueError("Composition illisible.")
    out = []
    for pg in pages:
        lignes = pg.get("lignes") if isinstance(pg, dict) else None
        if not isinstance(lignes, list) or not 1 <= len(lignes) <= MAX_LIGNES:
            raise ValueError(f"Une page doit avoir de 1 à {MAX_LIGNES} lignes.")
        hs = _normaliser([l.get("h", 1) for l in lignes])
        nl = []
        for l, h in zip(lignes, hs):
            cases = l.get("cases")
            if not isinstance(cases, list) or not 1 <= len(cases) <= MAX_CASES:
                raise ValueError(f"Une ligne doit avoir de 1 à {MAX_CASES} cases.")
            ws = _normaliser([c.get("w", 1) for c in cases])
            nc = []
            for c, w in zip(cases, ws):
                ref = c.get("ref")
                if ref is not None and ref not in refs_connus:
                    if not tolerer_inconnus:
                        raise ValueError("Image inconnue dans la composition : rechargez la page.")
                    ref = None
                mode = c.get("mode") or "entier"
                if mode not in MODES:
                    raise ValueError("Mode de case inconnu.")
                nc.append({"w": round(w, 5), "ref": ref, "mode": mode})
            nl.append({"h": round(h, 5), "cases": nc})
        out.append({"lignes": nl})
    return out


DPI_PAGE = PAGE_L / ((210 - 12) / 25.4)  # finesse d'une page composee pour l'ecran (zone imprimee de 198 mm)


def refs(pages: list[dict]) -> list[str]:
    """References placees, dans l'ordre de lecture (avec repetitions eventuelles)."""
    return [c["ref"] for pg in pages for l in pg["lignes"] for c in l["cases"] if c["ref"]]


def pages_remplies(pages: list[dict]) -> list[dict]:
    return [pg for pg in pages if any(c["ref"] for l in pg["lignes"] for c in l["cases"])]


def seule_case(pg: dict) -> dict | None:
    """La case unique d'une page a une seule case occupee, sinon None."""
    cs = [c for l in pg["lignes"] for c in l["cases"]]
    return cs[0] if len(cs) == 1 and cs[0]["ref"] else None


def cases(pg: dict):
    """(case, x, y, w, h) en fractions de page."""
    y = 0.0
    for l in pg["lignes"]:
        x = 0.0
        for c in l["cases"]:
            yield c, x, y, c["w"], l["h"]
            x += c["w"]
        y += l["h"]


def _placer(im: Image.Image, cl: int, ch: int, mode: str, couleurs: str = "RGB") -> Image.Image:
    im = im if im.mode == couleurs else im.convert(couleurs)
    if mode == "remplir":
        e = max(cl / im.width, ch / im.height)
        im = im.resize((max(1, round(im.width * e)), max(1, round(im.height * e))), Image.LANCZOS)
        g, h = (im.width - cl) // 2, (im.height - ch) // 2
        return im.crop((g, h, g + cl, h + ch))
    e = min(cl / im.width, ch / im.height)
    return im.resize((max(1, round(im.width * e)), max(1, round(im.height * e))), Image.LANCZOS)


def composer(pg: dict, images: dict, largeur: int = PAGE_L, hauteur: int = PAGE_H, ecart: int = 14,
             dpi: float = 0) -> Image.Image:
    """Une page noire ; chaque image centree dans sa case (entiere ou remplissant la case).
    dpi : finesse voulue sur le papier (0 : ecran)."""
    k = max(1.0, dpi / DPI_PAGE)
    largeur, hauteur, ecart = round(largeur * k), round(hauteur * k), ecart * k
    couleurs = "L" if images and all(i.mode == "L" for i in images.values()) else "RGB"
    page = Image.new(couleurs, (largeur, hauteur))
    for c, x, y, w, h in cases(pg):
        im = images.get(c["ref"]) if c["ref"] else None
        if im is None:
            continue
        x0, y0 = round(x * largeur + ecart / 2), round(y * hauteur + ecart / 2)
        cl, ch = round(w * largeur - ecart), round(h * hauteur - ecart)
        if cl < 4 or ch < 4:
            continue
        p = _placer(im, cl, ch, c["mode"], couleurs)
        page.paste(p, (x0 + (cl - p.width) // 2, y0 + (ch - p.height) // 2))
    return page


def completer(pages: list[dict], nouveaux_films: list[str], nouveaux_ajouts: list[str]) -> list[dict]:
    """Elements arrives depuis le dernier enregistrement : ajoutes a la fin (un film par page,
    les images Myrian par 4 au plus) pour que rien ne manque sans le savoir."""
    from .ajouts import disposition_auto
    pages = list(pages) + [page_simple(r) for r in nouveaux_films]
    if nouveaux_ajouts:
        idx = list(range(len(nouveaux_ajouts)))
        for p in disposition_auto(idx):
            pages.append(page_preset(p["disposition"], [nouveaux_ajouts[i] if i is not None else None for i in p["cases"]]))
    return pages
