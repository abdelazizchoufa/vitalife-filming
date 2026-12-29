"""Impression du livret par le protocole standard IPP, directement sur la Konica.

Le pilote Windows ne permet pas a un programme de demander le pliage et l'agrafage (reglage prive
de Konica). L'imprimante, elle, les accepte par IPP avec des mots standard :
- finition 8  = saddle-stitch : agrafes au centre et pliage (a partir de 2 feuilles) ;
- finition 93 = fold-half : pliage seul (une seule feuille : rien a agrafer).

Le PDF est deja impose (livret.imposer) : aucune mise a l'echelle n'est demandee. Avec
ipp-attribute-fidelity, l'imprimante REFUSE le travail si elle ne peut pas plier/agrafer
(module absent, retire...) au lieu de sortir des feuilles a plat.
Le nom du patient n'apparait ni dans le nom du travail, ni dans l'utilisateur.
"""
from __future__ import annotations

import logging
import struct
import time

import httpx

from .imprimante import ErreurImpression

log = logging.getLogger("filming.ipp")

PORT = 631
AGRAFE_CENTRE, PLI = 8, 93
FEUILLES_MAX = 20  # agrafage au centre du module SD-511 (documentation Konica)
TAILLE_MAX = 64 * 1024 * 1024  # pdf-k-octets-supported de la bizhub C251i
IMPRIMER, ETAT_TRAVAIL, ETAT_IMPRIMANTE = 0x0002, 0x0009, 0x000B
ANNULE, ABANDONNE, FINI = 7, 8, 9
RAISONS = {"media-empty": "plus de papier", "media-needed": "papier A3 à mettre", "media-jam": "bourrage papier",
           "toner-empty": "toner vide", "cover-open": "capot ouvert", "door-open": "porte ouverte",
           "output-area-full": "bac de sortie plein", "output-tray-missing": "bac de sortie absent",
           "stapler": "agrafes à vérifier", "paused": "imprimante en pause"}


def _attribut(balise: int, nom: str, valeur) -> bytes:
    v = struct.pack(">i", valeur) if isinstance(valeur, int) and balise in (0x21, 0x23) else \
        bytes([valeur]) if balise == 0x22 else str(valeur).encode()
    return struct.pack(">BH", balise, len(nom)) + nom.encode() + struct.pack(">H", len(v)) + v


def _requete(operation: int, hote: str, operation_attrs: list[bytes], travail: list[bytes] = ()) -> bytes:
    return (struct.pack(">BBHI", 2, 0, operation, 1) + b"\x01"
            + _attribut(0x47, "attributes-charset", "utf-8") + _attribut(0x48, "attributes-natural-language", "en")
            + _attribut(0x45, "printer-uri", f"ipp://{hote}/ipp") + b"".join(operation_attrs)
            + (b"\x02" + b"".join(travail) if travail else b"") + b"\x03")


def lire_reponse(r: bytes) -> tuple[int, dict[str, list]]:
    """(code IPP, attributs). Toute reponse tronquee est une erreur, jamais un succes."""
    try:
        code, attrs, i, nom = struct.unpack(">H", r[2:4])[0], {}, 8, ""
        while r[i] != 0x03:
            balise = r[i]
            i += 1
            if balise < 0x10:
                continue
            n = struct.unpack(">H", r[i:i + 2])[0]
            nom = r[i + 2:i + 2 + n].decode("utf-8", "replace") if n else nom
            i += 2 + n
            t = struct.unpack(">H", r[i:i + 2])[0]
            v = r[i + 2:i + 2 + t]
            i += 2 + t
            attrs.setdefault(nom, []).append(
                struct.unpack(">i", v)[0] if balise in (0x21, 0x23) and t == 4 else v.decode("utf-8", "replace"))
        return code, attrs
    except (IndexError, struct.error) as exc:
        raise ErreurImpression("Réponse de la Konica illisible.") from exc


def _envoyer(hote: str, corps: bytes, delai: float) -> tuple[int, dict]:
    try:
        r = httpx.post(f"http://{hote}:{PORT}/ipp", content=corps, headers={"Content-Type": "application/ipp"},
                       timeout=httpx.Timeout(delai, connect=5.0), trust_env=False)
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        raise ErreurImpression(f"La Konica ({hote}) ne répond pas : vérifiez qu'elle est allumée et branchée "
                               "au réseau.") from exc
    except httpx.HTTPError as exc:
        raise ErreurImpression("La liaison avec la Konica a été coupée pendant l'envoi : regardez si le livret "
                               "sort avant de relancer.") from exc
    if r.status_code != 200:
        raise ErreurImpression(f"La Konica a refusé la connexion (code {r.status_code}).")
    return lire_reponse(r.content)


def _raisons(valeurs: list) -> str:
    return ", ".join(dict.fromkeys(t for v in valeurs for cle, t in RAISONS.items()
                                   if str(v).startswith(cle) and not str(v).endswith("-warning")))


def etat(hote: str) -> dict:
    """Ce que l'imprimante sait faire et son etat (lecture seule)."""
    code, a = _envoyer(hote, _requete(ETAT_IMPRIMANTE, hote, [
        _attribut(0x44, "requested-attributes", "all")]), 10)
    if code >= 0x0400:
        raise ErreurImpression(f"La Konica ne donne pas son état (code {code:#06x}).")
    return {"agrafe_centre": AGRAFE_CENTRE in a.get("finishings-supported", []),
            "pli": PLI in a.get("finishings-supported", []),
            "a3": any("a3" in str(m) for m in a.get("media-ready", [])),
            "modele": (a.get("printer-make-and-model") or [""])[0],
            "raisons": _raisons(a.get("printer-state-reasons", []))}


def imprimer(hote: str, pdf_a3: bytes, faces: int, nom_travail: str = "Livret CT", plier: bool = True,
             attente_s: float = 8.0) -> str:
    """Envoie un PDF A3 deja impose. Renvoie un avertissement ('' si tout va bien)."""
    if len(pdf_a3) > TAILLE_MAX:
        raise ErreurImpression(f"Livret trop lourd pour la Konica ({len(pdf_a3) // 2**20} Mo, maximum 64).")
    if plier and (faces + 1) // 2 > FEUILLES_MAX:
        raise ErreurImpression(f"Livret de {(faces + 1) // 2} feuilles : la Konica en agrafe {FEUILLES_MAX} au maximum. "
                               "Retirez des pages d'images.")
    travail = [_attribut(0x21, "copies", 1), _attribut(0x44, "sides", "two-sided-short-edge"),
               _attribut(0x44, "media", "iso_a3_297x420mm"), _attribut(0x44, "print-scaling", "none")]
    if plier:
        travail.append(_attribut(0x23, "finishings", AGRAFE_CENTRE if faces > 2 else PLI))
    code, a = _envoyer(hote, _requete(IMPRIMER, hote, [
        _attribut(0x42, "requesting-user-name", "filming"), _attribut(0x42, "job-name", nom_travail),
        _attribut(0x22, "ipp-attribute-fidelity", 1),
        _attribut(0x49, "document-format", "application/pdf")], travail) + pdf_a3, 180)
    if code == 0x040B:
        raise ErreurImpression("La Konica ne peut pas plier et agrafer ce livret en A3 : vérifiez le module de "
                               "finition. Rien n'a été imprimé.")
    if code in (0x0506, 0x0507):
        raise ErreurImpression("La Konica est occupée ou n'accepte pas de travail : réessayez dans un instant.")
    if code >= 0x0400:
        raise ErreurImpression(f"La Konica a refusé le livret (code {code:#06x}). Rien n'a été imprimé.")
    travail_id = (a.get("job-id") or [None])[0]
    log.info("Livret envoye a %s : travail %s, %d faces, plie=%s", hote, travail_id, faces, plier)
    return _suivre(hote, travail_id, attente_s) if isinstance(travail_id, int) else ""


def _suivre(hote: str, travail_id: int, attente_s: float) -> str:
    """Quelques secondes de surveillance : un travail abandonne ou bloque ne doit pas passer pour imprime."""
    fin = time.monotonic() + attente_s
    while time.monotonic() < fin:
        time.sleep(1)
        try:
            code, a = _envoyer(hote, _requete(ETAT_TRAVAIL, hote, [
                _attribut(0x21, "job-id", travail_id), _attribut(0x42, "requesting-user-name", "filming")]), 5)
        except ErreurImpression:
            return ""  # le livret est parti ; on ne sait simplement pas ou il en est
        etat_travail = (a.get("job-state") or [None])[0]
        if code >= 0x0400 or etat_travail == FINI:
            return ""
        if etat_travail in (ANNULE, ABANDONNE):
            raise ErreurImpression("La Konica a annulé le livret : regardez le message sur son écran.")
    try:
        raisons = etat(hote)["raisons"]
    except ErreurImpression:
        return ""
    return f"La Konica signale : {raisons}." if raisons else ""
