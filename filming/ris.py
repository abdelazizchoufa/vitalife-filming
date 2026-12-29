"""Lecture du RIS BMVie (LECTURE SEULE) : demandes d'imagerie du jour.

Sert a :
- connaitre le TYPE d'examen demande (ex. « Scanner Lombaire ») pour proposer le
  bon modele de planches et l'intituler correctement ;
- creer le dossier du patient des que la demande existe, avant meme l'examen ;
- classer les films du scanner par nom + date de naissance.

Seules des adresses de consultation (GET) sont appelees. Jamais Set*, Save*,
Cancel*, Delete*, Update*... Le mot de passe est lu dans un fichier a part et
n'apparait ni dans les journaux ni dans la base.
"""
from __future__ import annotations

import html
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx

from .analyse import normaliser_nom, similarite

log = logging.getLogger("filming.ris")

_ETIQUETTE = re.compile(r"^\s*(?P<nom>.+?)\s*-\s*(?P<j>\d{2})/(?P<m>\d{2})/(?P<a>\d{4})\s*-\s*(?P<sexe>\w)?\s*$")


def lire_identifiants(fichier: Path) -> dict:
    cfg = {}
    for ligne in fichier.read_text(encoding="utf-8-sig").splitlines():
        if re.match(r"^\s*[A-Z_]+\s*=", ligne):
            k, v = ligne.split("=", 1)
            cfg[k.strip()] = v.strip()
    for k in ("BMVIE_URL", "BMVIE_UTILISATEUR", "BMVIE_MOT_DE_PASSE"):
        if not cfg.get(k):
            raise ValueError(f"{fichier.name} : {k} manquant")
    return cfg


def analyser_etiquette(etiquette: str | None) -> tuple[str | None, str | None, str | None]:
    """« NOM PRENOM - 05/08/1962 - F » -> (nom, 19620805, F)."""
    m = _ETIQUETTE.match(etiquette or "")
    if not m:
        return (etiquette or None), None, None
    return m["nom"].strip().upper(), f"{m['a']}{m['m']}{m['j']}", (m["sexe"] or None)


def actes(demande: dict) -> list[dict]:
    """Actes de la demande : [{id, nom, statut}] depuis le champ XML de BMVie."""
    brut = demande.get("procedureTypesString2") or ""
    out = []
    for bloc in re.findall(r"<ProcedureAsStringDateProj>(.*?)</ProcedureAsStringDateProj>", brut, re.S):
        def champ(nom):
            m = re.search(fr"<{nom}>(.*?)</{nom}>", bloc, re.S)
            return html.unescape(m.group(1)).strip() if m else None
        out.append({"id": champ("ProcedureId"), "nom": champ("LongName"), "statut": champ("status")})
    if not out:  # repli sur la chaine lisible « #Acte1, #Acte2 »
        out = [{"id": None, "nom": a.strip(" #"), "statut": None}
               for a in (demande.get("procedureTypesString") or "").split(",") if a.strip(" #")]
    return out


@dataclass
class Demande:
    id: str
    date: str
    patient_bmvie: str
    nom: str | None
    naissance: str | None
    sexe: str | None
    actes: list[dict]
    numero: str = ""          # N° de la demande du jour (imageRequestId2), = NIV du livret
    adresse_par: str = ""     # medecin(s) adressant(s)

    @property
    def libelle(self) -> str:
        return ", ".join(a["nom"] for a in self.actes if a["nom"])


def convertir(d: dict, mots: list[str]) -> Demande | None:
    liste = actes(d)
    mots_n = [m.upper() for m in mots]
    retenus = [a for a in liste if a["nom"] and any(m in a["nom"].upper() for m in mots_n)]
    if mots and not retenus:
        return None
    nom, naiss, sexe = analyser_etiquette(d.get("patientNomPrenomAgeSexe"))
    return Demande(id=str(d["imageRequestId"]), date=str(d.get("requestingDate") or ""),
                   patient_bmvie=str(d.get("patientId") or ""), nom=nom, naissance=naiss, sexe=sexe,
                   actes=retenus or liste, numero=str(d.get("imageRequestId2") or ""),
                   adresse_par=str(d.get("medecinAdressantsString") or "").strip())


class Ris:
    def __init__(self, fichier_identifiants: Path, mots: list[str]):
        self.cfg = lire_identifiants(fichier_identifiants)
        self.mots = mots
        url = self.cfg["BMVIE_URL"].strip().rstrip("/")
        if "://" not in url:  # « 192.168.1.222 » tape sans http://
            url = "http://" + url
        if url.lower().endswith("/api"):  # adresse saisie avec /api : ne pas le doubler
            url = url[:-4]
        self.http = httpx.Client(base_url=url + "/api", timeout=60)
        self.jeton: str | None = None

    def _connecter(self) -> None:
        r = self.http.post("/Account/login", json={
            "user": self.cfg["BMVIE_UTILISATEUR"], "password": self.cfg["BMVIE_MOT_DE_PASSE"],
            "isSuperUser": True, "emergencyMode": False, "withConfig": True})
        r.raise_for_status()
        self.jeton = r.json().get("token")
        if not self.jeton:
            raise RuntimeError("BMVie : connexion refusee")

    def _get(self, chemin: str, params: dict | None = None):
        if not self.jeton:
            self._connecter()
        for essai in range(2):
            r = self.http.get(chemin, params=params, headers={
                "Authorization": f"Bearer {self.jeton}", "X-App": "X-MyApp"})
            if r.status_code == 401 and essai == 0:
                self._connecter()
                continue
            r.raise_for_status()
            return r.json()

    def demandes(self, debut: date, fin: date) -> list[Demande]:
        brut = self._get("/ImageRequest/GetImageRequestForRadiologyList", {
            "startDate": f"{debut:%Y-%m-%d} 00:00:00", "endDate": f"{fin:%Y-%m-%d} 23:59:59",
            "getArchived": "false"}) or []
        return [x for x in (convertir(d, self.mots) for d in brut) if x]


def synchroniser(base, ris: Ris, jours: int = 1) -> int:
    """Copie locale des demandes scanner d'hier et d'aujourd'hui, et des jours ou ce PC etait
    eteint (15 au plus) : sinon les patients de ces jours-la ne sont jamais relies."""
    aujourdhui = date.today()
    try:
        jours = max(jours, min(15, (aujourdhui - date.fromisoformat(base.lire_etat("ris_jour"))).days + 1))
    except (TypeError, ValueError):
        jours = 15
    l = ris.demandes(aujourdhui - timedelta(days=jours), aujourdhui)
    for d in l:
        base.enregistrer_demande(d)
    base.ecrire_etat("ris_jour", aujourdhui.isoformat())
    return len(l)


# --- Correspondances ------------------------------------------------------------

def _meme_jour(a: str | None, b: str | None, tolerance_h: int = 36) -> bool:
    try:
        return abs((datetime.fromisoformat(a[:19]) - datetime.fromisoformat(b[:19])).total_seconds()) \
            <= tolerance_h * 3600
    except (TypeError, ValueError):
        return False


def _proche(d: dict, examen: dict) -> bool:
    """Demande du meme jour que la reception OU que l'examen lui-meme (images envoyees plus tard)."""
    if _meme_jour(d["date"], examen.get("premiere_image")):
        return True
    j = str(examen.get("date_examen") or "")
    return len(j) == 8 and _meme_jour(d["date"], f"{j[:4]}-{j[4:6]}-{j[6:]}T12:00:00")


def _numeros(d: dict) -> set[str]:
    return {str(x).strip().lstrip("0") for x in (d["id"], *(a.get("id") for a in d.get("actes") or []
                                                            if isinstance(a, dict))) if x}


def demande_pour_examen(examen: dict, demandes: list[dict]) -> tuple[dict | None, str]:
    """Du plus sur au moins sur : 1) numero de demande transmis par la worklist ; 2) ID patient BMVie ;
    3) nom + date de naissance ; 4) nom seul s'il est unique (a verifier). Toujours le meme jour."""
    nom, naiss = examen.get("patient_nom"), examen.get("naissance") or ""
    proches = [d for d in demandes if _proche(d, examen)]

    def coherent(d) -> bool:  # un numero ne suffit jamais si le nom est celui de quelqu'un d'autre
        return not nom or not d["nom"] or similarite(d["nom"], nom) >= 0.6

    niv = str(examen.get("niv") or "").strip().lstrip("0")
    if niv:
        l = [d for d in demandes if niv in _numeros(d) and coherent(d)]
        l = l or [d for d in proches if niv == str(d.get("numero") or "").lstrip("0") and coherent(d)]
        if len(l) == 1:
            return l[0], "numéro de demande de la worklist"
    pid = str(examen.get("patient_id") or "").strip()
    # ID court (« 1 », « 12 ») : souvent tape au hasard sur le scanner, il faut aussi le nom.
    par_id = [d for d in proches if pid and d["patient_bmvie"] == pid and (len(pid) >= 4 or
              (nom and similarite(d["nom"], nom) >= 0.9))]
    if par_id:
        return par_id[-1], "même numéro patient BMVie"
    meme_nom = [d for d in proches if similarite(d["nom"], nom) >= 0.9]
    par_nom = [d for d in meme_nom if d["naissance"] and d["naissance"] == naiss]
    if len(par_nom) == 1:
        return par_nom[0], "même nom et date de naissance"
    if naiss and not par_nom:  # meme nom ecrit autrement (MOHAMED / MOHAMMED, BEN ALI / BENALI)
        voisins = [d for d in proches if d["naissance"] == naiss and ressemblance_large(d["nom"], nom) >= 0.75]
        if len(voisins) == 1:
            return voisins[0], "même date de naissance, nom écrit autrement (à vérifier)"
    if len(meme_nom) == 1 and similarite(meme_nom[0]["nom"], nom) == 1:
        # Console du scanner saisie au format mois/jour : meme nom, date avec jour et mois inverses.
        # Seulement s'il n'existe AUCUN autre candidat du meme nom ce jour-la.
        if date_inversee(meme_nom[0]["naissance"], naiss):
            return meme_nom[0], "même nom ; date de naissance jour/mois inversés sur le scanner (à vérifier)"
        if not naiss or not meme_nom[0]["naissance"]:
            return meme_nom[0], "même nom, date de naissance absente (à vérifier)"
    return None, ""


def date_inversee(a: str | None, b: str | None) -> bool:
    """AAAAMMJJ identiques a l'inversion jour/mois pres (et differentes)."""
    if not a or not b or len(a) != 8 or len(b) != 8 or a == b:
        return False
    return a[:4] == b[:4] and a[4:6] == b[6:8] and a[6:8] == b[4:6]


def date_presque(a: str | None, b: str | None) -> bool:
    """Une seule faute de frappe (ou de lecture sur le film) : un chiffre faux, ou deux chiffres voisins inverses."""
    if not a or not b or len(a) != 8 or len(b) != 8 or a == b:
        return False
    a, b = a[6:] + a[4:6] + a[:4], b[6:] + b[4:6] + b[:4]  # JJMMAAAA, comme on la tape
    ecarts = [i for i in range(8) if a[i] != b[i]]
    return len(ecarts) == 1 or (len(ecarts) == 2 and ecarts[1] == ecarts[0] + 1
                                and a[ecarts[0]] == b[ecarts[1]] and a[ecarts[1]] == b[ecarts[0]])


def ressemblance_large(a: str | None, b: str | None) -> float:
    """Comme similarite, sans tenir compte des espaces ni de l'ordre des mots (BEN ALI / BENALI).
    Reservee aux cas ou la date de naissance est deja la meme."""
    from difflib import SequenceMatcher
    from itertools import permutations
    ma, mb = normaliser_nom(a).split(), normaliser_nom(b).split()
    if not ma or not mb or len(ma) > 5 or len(mb) > 5:
        return similarite(a, b)
    if len(ma) < len(mb):
        ma, mb = mb, ma
    cibles = {"".join(mb), "".join(reversed(mb))}
    return max([similarite(a, b)] + [SequenceMatcher(None, "".join(p), c).ratio()
                                     for p in permutations(ma) for c in cibles])


def _date_examen(jour: str, recu_le: str | None) -> bool:
    """Date du jour de reception ou des 3 jours d'avant."""
    try:
        return 0 <= (datetime.fromisoformat(recu_le[:10]) - datetime.strptime(jour, "%Y%m%d")).days <= 3
    except (TypeError, ValueError):
        return False


def _personne(d: dict) -> tuple:
    return str(d.get("patient_bmvie") or ""), normaliser_nom(d.get("nom")), d.get("naissance") or ""


def _jma(d: str | None) -> str:
    return f"{d[6:]}/{d[4:6]}/{d[:4]}" if d and len(d) == 8 else "date absente"


def chercher_demande(film: dict, demandes: list[dict], similarite=similarite) -> tuple[dict | None, bool, str]:
    """-> (demande, sure, motif). Sure : le film y est range tout seul. Sinon simple proposition.

    Sure si un SEUL patient du jour convient, avec :
    - la meme date de naissance et un nom ressemblant (orthographes differentes d'un meme nom) ;
    - ou le meme nom, et une date a une faute de frappe pres, ou jour et mois inverses ;
    - ou le meme nom, quand le film ne porte pas de date de naissance.
    Date vraiment differente : jamais range tout seul."""
    nom, lue = film.get("nom_lu"), film.get("naissance_lu")
    if not nom:
        return None, False, "nom illisible sur le film"
    proches = [d for d in demandes if _meme_jour(d["date"], film.get("recu_le"))]
    if lue and _date_examen(lue, film.get("recu_le")) and not any(d["naissance"] == lue for d in proches):
        lue = None  # date de l'examen imprimee sur le film, pas une date de naissance
    notes = sorted(((similarite(d["nom"], nom), d) for d in proches), key=lambda x: -x[0])

    def patients(l) -> int:
        return len({_personne(d) for _, d in l})

    if lue:
        memes = sorted(((ressemblance_large(d["nom"], nom), d) for d in proches if d["naissance"] == lue),
                       key=lambda x: -x[0])
        bons = [x for x in memes if x[0] >= 0.75]
        if patients(bons) == 1:
            return bons[0][1], True, "nom et date de naissance concordent"
        if bons:  # jumeaux : seulement si un des deux noms est exactement celui du film
            exacts = [x for x in bons if similarite(x[1]["nom"], nom) == 1]
            return (exacts or bons)[0][1], patients(exacts) == 1, "plusieurs patients nés le même jour, noms proches"
        meme_nom = [x for x in notes if x[0] >= 0.9]
        if patients(meme_nom) == 1:
            d = meme_nom[0][1]
            if date_inversee(d["naissance"], lue):
                return d, True, "même nom ; jour et mois de naissance inversés sur le scanner"
            if date_presque(d["naissance"], lue):
                return d, True, "même nom ; un chiffre différent dans la date de naissance"
        if memes and (not notes or notes[0][0] < 0.75):
            return memes[0][1], False, "même date de naissance, mais nom différent"
        if notes and notes[0][0] >= 0.75:
            d = notes[0][1]
            return d, False, (f"nom proche, mais né(e) le {_jma(lue)} sur le film et le {_jma(d['naissance'])} "
                              "dans BMVie")
    elif notes and notes[0][0] >= 0.75:
        seul = patients([x for x in notes if x[0] >= 0.75]) == 1
        return notes[0][1], seul and notes[0][0] >= 0.9, "pas de date de naissance sur le film"
    return None, False, "aucune demande BMVie du jour ne correspond au nom lu"


def demande_pour_film(film: dict, demandes: list[dict], similarite=similarite) -> dict | None:
    """Demande ou ranger le film tout seul, ou None."""
    d, sure, _ = chercher_demande(film, demandes, similarite)
    return d if sure else None


# --- Compte rendu redige dans BMVie (lecture seule) -------------------------------

_TITRES = {
    "technique": r"techniques?( d.examen)?|protocole",
    "resultats": r"r[ée]sultats?",
    "conclusion": r"conclusions?",
    "indication": r"indications?|renseignements?( cliniques)?|motif",
}
_RE_TITRE = re.compile(
    r"^\s*(?P<titre>" + "|".join(f"(?P<{k}>{v})" for k, v in _TITRES.items()) + r")\s*:?\s*(?P<reste>.*)$",
    re.I)


# BMVie ecrit certaines puces « {\listtext ... \u-3913\'ef0} » : sans ce nettoyage, le 0 se colle au texte
# (« 0Absence de hernie »). Seul le 0 qui suit une puce, DANS le groupe de la puce, est retire.
_PUCE_ZERO = re.compile(r"(\{\\listtext[^{}]*\\u-\d+ ?\\'[0-9a-fA-F]{2})0\}")


def rtf_en_texte(rtf: str) -> str:
    from striprtf.striprtf import rtf_to_text
    rtf = _PUCE_ZERO.sub(r"\1}", rtf)
    return rtf_to_text(rtf) if rtf.lstrip().startswith("{\\rtf") else rtf


def decouper_compte_rendu(texte: str) -> dict:
    """Range le texte du compte rendu BMVie dans les champs du livret, sans rien reformuler :
    titre (1re ligne), indication (avant la technique), technique, resultats, conclusion,
    medecin (ligne de signature tres decalee a droite, en fin de texte)."""
    lignes = []
    for brute in texte.replace("\r", "").split("\n"):
        decalage = len(brute) - len(brute.lstrip("\t"))
        l = re.sub(r"[\u2000-\u200b\u00a0]", " ", brute)
        l = re.sub(r"^\s*[\u2022\u25cf\u25aa\u2023\u2043\ue000-\uf8ff]+\s*", "- ", l)  # puces Word / Wingdings
        lignes.append((decalage, re.sub(r"[ \t]+", " ", l).strip()))
    while lignes and not lignes[-1][1]:
        lignes.pop()

    medecin = ""
    for i in range(len(lignes) - 1, max(-1, len(lignes) - 4), -1):
        decalage, l = lignes[i]
        if l and (decalage >= 3 or re.match(r"(?i)^(dr|docteur|pr)\b\.?", l)):
            medecin = l
            del lignes[i:]
            break
        if l:
            break

    cr = {"titre": "", "indication": "", "technique": "", "resultats": "", "conclusion": "", "medecin": medecin}
    courant = None
    contenu = {k: [] for k in cr}
    for _, l in lignes:
        m = _RE_TITRE.match(l) if len(l) < 60 or ":" in l[:40] else None
        if m and len(m.group("titre")) >= 5 and (not m.group("reste") or ":" in l[:40]):
            courant = next(k for k in _TITRES if m.group(k))
            if m.group("reste").strip(" :"):
                contenu[courant].append(m.group("reste").strip(" :"))
            continue
        if courant is None:
            if not cr["titre"]:
                if l:
                    cr["titre"] = l
                continue
            courant = "indication"
        contenu[courant].append(l)
    for k, v in contenu.items():
        if k in ("titre", "medecin"):
            continue
        txt = "\n".join(v).strip("\n")
        cr[k] = re.sub(r"\n{3,}", "\n\n", txt)
    return cr


def lire_compte_rendu(ris: "Ris", procedure_id: str) -> dict | None:
    """Compte rendu d'un acte BMVie, decoupe ; None si rien n'a encore ete redige."""
    brut = ris._get("/ImageRequest/GetProcedureInterpretation", {"procedureID": procedure_id})
    if not isinstance(brut, str) or not brut.strip():
        return None
    texte = rtf_en_texte(brut).strip()
    if len(re.sub(r"\s", "", texte)) < 20:
        return None
    cr = decouper_compte_rendu(texte)
    cr["procedure_id"] = str(procedure_id)
    return cr
