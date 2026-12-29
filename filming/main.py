"""Application web locale de filming : reception, liste des examens, planches et PDF."""
from __future__ import annotations

import io
import json
import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel

from . import config as config_mod
from . import modeles as modeles_mod
from . import pdf as pdf_mod
from . import planches as pl
from . import version_installee
from .db import Base
from .disque import etat_disque
from .orthanc import Orthanc
from .rendu import Rendu
from .analyse import similarite
from .suivi import DETACHE, JOURS_DEMANDES, Suivi

STATIQUE = Path(__file__).parent / "static"


class Confirmation(BaseModel):
    utilisateur: str = "manipulateur"

class Proposition(BaseModel):
    modele_id: str | None = None

class Selection(BaseModel):
    mode: str
    valeur: int | None = None
    debut: int | None = None
    fin: int | None = None
    version: int

class Rattachement(BaseModel):
    study_uid: str | None = None
    utilisateur: str = "manipulateur"

class RattachementGroupe(BaseModel):
    films: list[str]
    vers: str | None = None      # StudyInstanceUID, « ris:<demande> » ou rien (detacher)
    utilisateur: str = "manipulateur"

class Suppression(BaseModel):
    films: list[str] = []
    examens: list[str] = []
    restaurer: bool = False
    utilisateur: str = "manipulateur"


class LienDemande(BaseModel):
    ris_id: str | None = None
    utilisateur: str = "manipulateur"

class JourDemandes(BaseModel):
    jour: str

class CompteRendu(BaseModel):
    titre: str = ""
    indication: str = ""
    technique: str = ""
    resultats: str = ""
    conclusion: str = ""
    medecin: str = ""
    version: int | None = None
    utilisateur: str = ""

class ReglageImage(BaseModel):
    ref: str
    reglages: dict | None = None

class ReglagesImages(BaseModel):
    images: list[ReglageImage]

class ImportCR(BaseModel):
    version: int | None = None
    utilisateur: str = ""

class Texte(BaseModel):
    texte: str

class Mot(BaseModel):
    mot: str
    categorie: str = "inv"
    utilisateur: str = ""

class ValidationCR(BaseModel):
    utilisateur: str
    version: int

class Validation(BaseModel):
    utilisateur: str = "manipulateur"
    version: int


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s : %(message)s")


def creer_app(cfg: config_mod.Config | None = None, demarrer_suivi: bool = True) -> FastAPI:
    cfg = cfg or config_mod.charger()
    version = version_installee()  # lue au demarrage : dit quelle version tourne vraiment
    base = Base(cfg.base_sqlite)
    orthanc = Orthanc(cfg)
    suivi = Suivi(cfg, orthanc, base)
    rendu = Rendu(orthanc, base)

    @asynccontextmanager
    async def cycle(app: FastAPI):
        t = None
        if demarrer_suivi:
            t = threading.Thread(target=suivi.boucle, name="suivi", daemon=True)
            t.start()
        yield
        suivi.arreter()

    app = FastAPI(title="Filming CDM Vitalife", lifespan=cycle, docs_url=None, redoc_url=None)
    app.state.cfg, app.state.base, app.state.suivi, app.state.rendu = cfg, base, suivi, rendu
    app.mount("/static", StaticFiles(directory=STATIQUE), name="static")

    @app.middleware("http")
    async def sans_cache(request, call_next):
        # Pages et scripts toujours relus : une mise a jour apparait sans vider le cache.
        rep = await call_next(request)
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            rep.headers["Cache-Control"] = "no-cache"
        return rep

    @app.get("/")
    def accueil():
        return FileResponse(STATIQUE / "index.html")

    @app.get("/api/etat")
    def etat():
        return {
            "centre": cfg.centre_nom,
            "version": version,
            "aet": cfg.aet,
            "port_dicom": cfg.port_dicom,
            "orthanc_disponible": orthanc.disponible(),
            "suivi_erreur": suivi.derniere_erreur,
            "disque": etat_disque(cfg),
            "a_relever": cfg.a_relever,
            "ris": getattr(suivi, "ris_etat", None) if cfg.bmvie_identifiants else {"ok": False, "erreur": "désactivé"},
        }

    @app.get("/api/examens")
    def examens():
        nb = base.nb_ajouts()
        return [{**e, "nb_ajouts": nb.get(e["study_uid"], 0)} for e in base.examens()]

    @app.get("/api/examens/{study_uid}")
    def examen(study_uid: str):
        e = base.examen_ou_demande(study_uid)
        if not e:
            raise HTTPException(404, "Examen inconnu")
        return e


    @app.post("/api/examens/{study_uid}/confirmer")
    def confirmer(study_uid: str, c: Confirmation):
        """Le manipulateur confirme avoir compare le nombre d'images avec le scanner."""
        e = base.examen(study_uid)
        if not e:
            raise HTTPException(404, "Examen inconnu")
        if e["completude"] == "incomplet":
            raise HTTPException(409, "Examen incomplet : renvoyez-le depuis le scanner")
        base.upsert_examen({"study_uid": study_uid, "orthanc_id": e["orthanc_id"],
                            "confirme_par": c.utilisateur})
        base.journaliser("completude_confirmee", study_uid, utilisateur=c.utilisateur)
        return base.examen(study_uid)

    # --- Correcteur francais medical (local) ----------------------------------------
    from .correcteur import Correcteur
    correcteur = Correcteur(cfg.dossier_runtime / "lexique_ajouts.txt")
    threading.Thread(target=correcteur.verifier, args=("Préchargement.",), daemon=True).start()

    fichier_phrases = cfg.dossier_runtime / "phrases.json"

    @app.get("/api/phrases")
    def lire_phrases():
        if fichier_phrases.exists():
            return json.loads(fichier_phrases.read_text(encoding="utf-8"))
        return []

    @app.put("/api/phrases")
    def ecrire_phrases(liste: list[str]):
        propres = [x.strip() for x in liste if isinstance(x, str) and x.strip()][:300]
        fichier_phrases.write_text(json.dumps(propres, ensure_ascii=False, indent=1), encoding="utf-8")
        return propres

    @app.post("/api/corriger")
    def corriger(t: Texte):
        if len(t.texte) > 20000:
            raise HTTPException(413, "Texte trop long")
        return correcteur.verifier(t.texte)

    @app.post("/api/lexique")
    def ajouter_mot(m: Mot):
        try:
            correcteur.ajouter(m.mot, m.categorie)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        base.journaliser("lexique_ajout", None, f"mot={m.mot} ({m.categorie})", utilisateur=m.utilisateur or None)
        return {"ok": True}

    # --- Compte rendu et livret ----------------------------------------------------
    from . import livret as livret_mod

    def _dossier_ou_404(uid: str) -> dict:
        e = base.examen_ou_demande(uid)
        if not e:
            raise HTTPException(404, "Examen inconnu")
        return e

    @app.get("/api/examens/{study_uid}/compte-rendu")
    def lire_cr(study_uid: str):
        e = _dossier_ou_404(study_uid)
        cr = base.compte_rendu(study_uid)
        if cr:
            return cr
        return {"study_uid": study_uid, "titre": e.get("type_examen") or e.get("description") or "",
                "indication": "", "technique": "", "resultats": "", "conclusion": "", "medecin": "",
                "statut": "brouillon", "version": None}

    @app.put("/api/examens/{study_uid}/compte-rendu")
    def ecrire_cr(study_uid: str, cr: CompteRendu):
        _dossier_ou_404(study_uid)
        try:
            r = base.ecrire_compte_rendu(study_uid, cr.model_dump(), cr.version)
        except ValueError:
            raise HTTPException(409, "Le compte rendu a été modifié par quelqu'un d'autre : rechargez la page.")
        base.journaliser("compte_rendu_modifie", study_uid, f"version={r['version']}", utilisateur=cr.utilisateur or None)
        return r

    @app.post("/api/examens/{study_uid}/compte-rendu/bmvie")
    def importer_cr(study_uid: str, demande: ImportCR):
        e = _dossier_ou_404(study_uid)
        if not cfg.bmvie_identifiants:
            raise HTTPException(400, "La liaison avec BMVie n'est pas configurée.")
        if not e.get("ris_id"):
            raise HTTPException(400, "Cet examen n'est relié à aucune demande BMVie.")
        try:
            r = suivi.importer_compte_rendu(e, forcer=True, version=demande.version)
        except ValueError:
            raise HTTPException(409, "Le compte rendu a été modifié entre-temps : rechargez la page.")
        except Exception as exc:
            raise HTTPException(502, f"BMVie ne répond pas ({type(exc).__name__}).")
        if r == "aucun":
            raise HTTPException(404, "Aucun compte rendu n'a encore été tapé dans BMVie pour cet examen.")
        base.journaliser("compte_rendu_bmvie_manuel", study_uid, r, utilisateur=demande.utilisateur or None)
        return base.compte_rendu(study_uid)

    @app.get("/api/ia")
    def etat_ia():
        return {"disponible": bool(cfg.cle_ia)}

    @app.post("/api/examens/{study_uid}/compte-rendu/ia")
    def corriger_ia(study_uid: str, cr: CompteRendu):
        """Propositions de l'IA pour le texte en cours (non enregistrees : le medecin accepte ou non),
        et phrases qui ne vont pas ensemble (signalees, jamais modifiees).
        Seul le texte medical est envoye, jamais l'identite du patient."""
        from concurrent.futures import ThreadPoolExecutor

        from . import coherence, ia
        e = _dossier_ou_404(study_uid)
        d = base.demande(e.get("ris_id")) or {}
        noms = [e.get("patient_nom"), d.get("nom"), d.get("adresse_par"), cr.medecin,
                *(f.get("nom_lu") for f in _films_dossier(study_uid))]
        numeros = [e.get("patient_id"), e.get("niv"), d.get("patient_bmvie"), d.get("id"), e.get("naissance")]
        noms, numeros, texte = [n for n in noms if n], [str(n) for n in numeros if n], cr.model_dump()
        with ThreadPoolExecutor(1) as fil:  # les deux relectures en meme temps : le medecin n'attend pas plus
            relecture = fil.submit(coherence.verifier, cfg.cle_ia, texte, cfg.modele_ia, noms, numeros)
            try:
                r = ia.corriger(cfg.cle_ia, texte, cfg.dossier_runtime / "lexique_ajouts.txt", cfg.modele_ia, noms, numeros)
            except ia.ErreurIA as exc:
                raise HTTPException(400, str(exc))
            remarques, panne = coherence.regles_locales(texte, e.get("sexe") or d.get("sexe"), cfg.scanner_nom), None
            try:
                deja = {(x["champ"], x["ligne"]) for x in remarques}
                remarques += [x for x in relecture.result() if (x["champ"], x["ligne"]) not in deja]
            except Exception as exc:  # la correction reste utilisable : le medecin sait que la logique n'a pas ete relue
                panne = str(exc) if isinstance(exc, ia.ErreurIA) else "vérification impossible"
                logging.getLogger("filming").warning("Coherence du compte rendu non verifiee : %s", type(exc).__name__)
        remarques.sort(key=lambda x: x["champ"] == "technique")  # le plus important d'abord, le nom du scanner a la fin
        n = sum(1 for v in r.values() if v["modifie"])
        ecartees = sum(1 for v in r.values() if v["alerte"])
        base.journaliser("compte_rendu_ia", study_uid,
                         f"{n} champ(s) corrige(s), {ecartees} ecarte(s), {len(remarques)} phrase(s) a relire",
                         utilisateur=cr.utilisateur or None)
        return {**r, "remarques": remarques, "coherence_panne": panne}

    @app.post("/api/examens/{study_uid}/compte-rendu/valider")
    def valider_cr(study_uid: str, v: ValidationCR):
        _dossier_ou_404(study_uid)
        cr = base.compte_rendu(study_uid)
        if not cr:
            raise HTTPException(400, "Enregistrez d'abord le compte rendu.")
        if not v.utilisateur.strip():
            raise HTTPException(400, "Indiquez votre nom pour valider.")
        if not (cr.get("resultats") or "").strip() and not (cr.get("conclusion") or "").strip():
            raise HTTPException(400, "Le compte rendu est vide.")
        try:
            r = base.valider_compte_rendu(study_uid, v.utilisateur.strip(), v.version)
        except ValueError:
            raise HTTPException(409, "Le compte rendu a changé : rechargez la page.")
        base.journaliser("compte_rendu_valide", study_uid, f"version={r['version']}", utilisateur=v.utilisateur.strip())
        return r

    def _films_dossier(uid: str, corbeille: bool = False) -> list[dict]:
        """Tous les films du dossier, dans l'ordre du livret : ordre choisi s'il existe,
        sinon ordre exact d'arrivee depuis le scanner (1er film recu = page 3)."""
        if uid.startswith("ris:"):
            # Pas d'images DICOM : films ranges a cette demande BMVie (nom lu sur le film).
            fs = [f for f in base.films(5000) if f.get("ris_id") == uid[4:] and not f.get("study_uid")]
            if any(f["ris_id"] != uid[4:] or f.get("study_uid") for f in fs):
                raise HTTPException(409, "Film d'un autre examen détecté : livret refusé.")
        else:
            fs = [f for f in base.films(5000) if f.get("study_uid") == uid]
            # Regle : un livret ne contient que des images d'un seul examen (verifie cote serveur).
            if any(f["study_uid"] != uid for f in fs):
                raise HTTPException(409, "Film d'un autre examen détecté : livret refusé.")
        fs = [f for f in fs if bool(f.get("corbeille")) == corbeille]
        fs.sort(key=lambda f: (f.get("livret_rang") is None, f.get("livret_rang") or 0, f["ordre"]))
        for f in fs:
            f["reglages"] = json.loads(f["reglages"]) if f.get("reglages") else None
        return fs

    # --- Composition libre du livret : films du scanner + images Myrian ---------------
    from . import ajouts as ajouts_mod
    from . import composition as compo_mod

    def _ajouts_dossier(uid: str, corbeille: bool = False) -> list[dict]:
        if uid.startswith("ris:"):
            return []
        return [a for a in base.ajouts(uid) if bool(a.get("corbeille")) == corbeille]

    def _reglages_ajout(a: dict) -> dict | None:
        try:
            return json.loads(a["reglages"]) if a.get("reglages") else None
        except ValueError:
            return None

    def _composition_ancienne(uid: str, films: list[dict], ajs: list[dict]) -> list[dict]:
        """Avant la composition libre : ordre et choix des films, pages Myrian avant/apres."""
        pf = [compo_mod.page_simple("f:" + f["id"]) for f in films if not f.get("livret_exclu")]
        m = json.loads(base.lire_etat(f"ajouts_mise:{uid}", "{}") or "{}")
        ids = {a["id"] for a in ajs}
        try:
            mise = ajouts_mod.valider_pages(m["pages"], ids) if m.get("pages") is not None else None
        except (ValueError, KeyError):
            mise = None
        if mise is None:
            mise = ajouts_mod.disposition_auto([a["id"] for a in ajs])
        pa = [compo_mod.page_preset(p["disposition"], [f"a:{c}" if c is not None else None for c in p["cases"]])
              for p in mise]
        return pa + pf if m.get("placement", "avant") == "avant" else pf + pa

    def _composition(uid: str) -> list[dict]:
        """Pages d'images du livret. Ce qui est arrive depuis le dernier enregistrement est ajoute a la fin."""
        films, ajs = _films_dossier(uid), _ajouts_dossier(uid)
        refs_f = ["f:" + f["id"] for f in films]
        refs_a = [f"a:{a['id']}" for a in ajs]
        connus = set(refs_f + refs_a)
        sauve = json.loads(base.lire_etat(f"composition:{uid}", "") or "null")
        if not sauve:
            return _composition_ancienne(uid, films, ajs)
        pages = compo_mod.valider(sauve.get("pages") or [], connus, tolerer_inconnus=True)
        vus = set(sauve.get("connus") or [])
        return compo_mod.completer(pages, [r for r in refs_f if r not in vus], [r for r in refs_a if r not in vus])

    def _films_examen(uid: str) -> list[tuple[Path, dict | None]]:
        """Films places dans le livret (ordre de lecture, sans doublon)."""
        par_id = {f["id"]: f for f in _films_dossier(uid)}
        vus, out = set(), []
        for r in compo_mod.refs(_composition(uid)):
            if r.startswith("f:") and r not in vus and r[2:] in par_id:
                vus.add(r)
                f = par_id[r[2:]]
                out.append((dossier_films / f["fichier"], f["reglages"]))
        return out

    def _ajouts_gardes(uid: str) -> list[dict]:
        places = {r for r in compo_mod.refs(_composition(uid)) if r.startswith("a:")}
        return [a for a in _ajouts_dossier(uid) if f"a:{a['id']}" in places]

    def _pages_livret(uid: str) -> list:
        """Pages d'images du livret, un seul examen (verifie cote serveur avant chaque rendu)."""
        films = {f["id"]: f for f in _films_dossier(uid)}
        ajs = {a["id"]: a for a in _ajouts_dossier(uid)}
        cache: dict = {}

        def image(ref: str):
            if ref in cache:
                return cache[ref]
            if ref.startswith("f:"):
                f = films[ref[2:]]
                with Image.open(dossier_films / f["fichier"]) as im:
                    out = livret_mod.appliquer_reglages(im.convert("L") if im.mode not in ("L", "RGB") else im.copy(),
                                                        f["reglages"])
            else:
                a = ajs[int(ref[2:])]
                t = orthanc.get(f"/instances/{a['instance_id']}/simplified-tags")
                if (t.get("StudyInstanceUID") or "") != uid:
                    raise HTTPException(409, "Image ajoutée d'un autre examen détectée : livret refusé.")
                out = livret_mod.appliquer_reglages(ajouts_mod.rendre(orthanc, a["instance_id"], a.get("fenetre")),
                                                    _reglages_ajout(a))
            cache[ref] = out
            return out

        pages = []
        for pg in compo_mod.pages_remplies(_composition(uid)):
            seule = compo_mod.seule_case(pg)
            if seule and seule["ref"].startswith("f:") and seule["mode"] == "entier":
                f = films[seule["ref"][2:]]  # film seul sur sa page : pleine resolution, comme avant
                pages.append((dossier_films / f["fichier"], f["reglages"]))
            else:
                refs_page = {c["ref"] for l in pg["lignes"] for c in l["cases"] if c["ref"]}
                pages.append(lambda dpi, pg=pg, ims={r: image(r) for r in refs_page}: compo_mod.composer(pg, ims, dpi=dpi))
        return pages

    def _valider_reglages(r) -> dict | None:
        """Reglages globaux de la copie imprimee (luminosite, contraste, rotation, recadrage)."""
        if not r:
            return None
        if not isinstance(r, dict) or set(r) - {"luminosite", "contraste", "rotation", "recadrage"}:
            raise HTTPException(400, "Réglages illisibles.")
        try:
            out = {}
            if r.get("luminosite") is not None:
                out["luminosite"] = min(2.0, max(0.3, float(r["luminosite"])))
            if r.get("contraste") is not None:
                out["contraste"] = min(3.0, max(0.3, float(r["contraste"])))
            if r.get("rotation"):
                out["rotation"] = int(r["rotation"]) % 360
                if out["rotation"] % 90:
                    raise ValueError
            if r.get("recadrage"):
                rc = [min(1.0, max(0.0, float(v))) for v in r["recadrage"]]
                if len(rc) != 4:
                    raise ValueError
                out["recadrage"] = rc
        except (TypeError, ValueError):
            raise HTTPException(400, "Réglages illisibles.")
        return out or None

    def _desc_film(f: dict) -> dict:
        return {"ref": "f:" + f["id"], "id": f["id"], "recu_le": f["recu_le"], "reglages": f["reglages"],
                "corbeille": f.get("corbeille"), "corbeille_par": f.get("corbeille_par")}

    def _desc_ajout(a: dict) -> dict:
        return {"ref": f"a:{a['id']}", "id": a["id"], "source": a["source"], "recu_le": a["recu_le"],
                "fenetre": a["fenetre"] or "auto", "reglages": _reglages_ajout(a),
                "corbeille": a.get("corbeille"), "corbeille_par": a.get("corbeille_par")}

    @app.get("/api/examens/{study_uid}/composition")
    def lire_composition(study_uid: str):
        _dossier_ou_404(study_uid)
        return {"pages": _composition(study_uid), "presets": compo_mod.PRESETS,
                "page": [ajouts_mod.PAGE_L, ajouts_mod.PAGE_H], "fenetres": list(ajouts_mod.FENETRES),
                "films": [_desc_film(f) for f in _films_dossier(study_uid)],
                "ajouts": [_desc_ajout(a) for a in _ajouts_dossier(study_uid)],
                "corbeille": [_desc_film(f) for f in _films_dossier(study_uid, corbeille=True)]
                + [_desc_ajout(a) for a in _ajouts_dossier(study_uid, corbeille=True)]}

    @app.put("/api/examens/{study_uid}/composition")
    def regler_composition(study_uid: str, corps: dict):
        _dossier_ou_404(study_uid)
        connus = {"f:" + f["id"] for f in _films_dossier(study_uid)} | {f"a:{a['id']}" for a in _ajouts_dossier(study_uid)}
        try:
            pages = compo_mod.valider(corps.get("pages"), connus)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        base.ecrire_etat(f"composition:{study_uid}", json.dumps({"pages": pages, "connus": sorted(connus)}))
        remplies = compo_mod.pages_remplies(pages)
        base.journaliser("livret_composition", study_uid,
                         f"{len(remplies)} page(s) d'images, {len(set(compo_mod.refs(pages)))} image(s) placee(s)",
                         utilisateur=corps.get("utilisateur") or None)
        return lire_composition(study_uid)

    def _oublier(study_uid: str, ref: str) -> None:
        """Element restaure : il reprend sa place s'il en a encore une, sinon il est ajoute a la fin du livret."""
        sauve = json.loads(base.lire_etat(f"composition:{study_uid}", "") or "null")
        if sauve and ref in (sauve.get("connus") or []) and ref not in compo_mod.refs(sauve.get("pages") or []):
            sauve["connus"].remove(ref)
            base.ecrire_etat(f"composition:{study_uid}", json.dumps(sauve))

    @app.post("/api/films/{ident}/corbeille")
    def corbeille_film(ident: str, corps: dict):
        f = base.film(ident)
        if not f:
            raise HTTPException(404, "Film inconnu")
        restaurer = bool(corps.get("restaurer"))
        base.corbeille("films", ident, corps.get("utilisateur"), restaurer)
        uid = f.get("study_uid") or (f"ris:{f['ris_id']}" if f.get("ris_id") else None)
        if restaurer and uid:
            _oublier(uid, "f:" + ident)
        base.journaliser("film_restaure" if restaurer else "film_corbeille", f.get("study_uid"),
                         f"film={ident}", utilisateur=corps.get("utilisateur") or None)
        return {"ok": True}

    @app.post("/api/a-classer/supprimer")
    def supprimer_a_classer(s: Suppression):
        """Retire de « A classer » des films ou des examens qui ne sont dans AUCUN dossier (ou les remet).
        Rien n'est efface du disque, et l'original reste sur le scanner et dans BMPACS."""
        fs, es = [base.film(i) for i in s.films], [base.examen(u) for u in s.examens]
        if not all(fs) or not all(es) or not (fs or es):
            raise HTTPException(404, "Film ou examen inconnu")
        if not s.restaurer and (any(f.get("study_uid") or f.get("ris_id") for f in fs) or any(e.get("ris_id") for e in es)):
            raise HTTPException(409, "Déjà rangé dans un dossier : rien n'a été supprimé.")
        for table, idents in (("films", s.films), ("examens", s.examens)):
            for i in idents:
                base.corbeille(table, i, s.utilisateur, s.restaurer)
                base.journaliser(f"{table[:-1]}_{'restaure' if s.restaurer else 'supprime'}",
                                 i if table == "examens" else None, f"{table[:-1]}={i}", utilisateur=s.utilisateur)
        return {"films": len(fs), "examens": len(es)}

    @app.post("/api/ajouts/{ident}/corbeille")
    def corbeille_ajout(ident: int, corps: dict):
        a = base.ajout(ident)
        if not a:
            raise HTTPException(404, "Image inconnue")
        restaurer = bool(corps.get("restaurer"))
        base.corbeille("ajouts", ident, corps.get("utilisateur"), restaurer)
        if restaurer:
            _oublier(a["study_uid"], f"a:{ident}")
        base.journaliser("image_restauree" if restaurer else "image_corbeille", a["study_uid"],
                         f"image Myrian={ident}", utilisateur=corps.get("utilisateur") or None)
        return {"ok": True}

    @app.put("/api/examens/{study_uid}/reglages")
    def reglages_images(study_uid: str, corps: ReglagesImages):
        """Regle une ou plusieurs images du dossier d'un coup (tout ou rien)."""
        _dossier_ou_404(study_uid)
        connues = {"f:" + f["id"] for f in _films_dossier(study_uid)} | {f"a:{a['id']}" for a in _ajouts_dossier(study_uid)}
        if not corps.images or any(i.ref not in connues for i in corps.images):
            raise HTTPException(404, "Image inconnue dans ce dossier.")
        base.regler_images([(i.ref, _valider_reglages(i.reglages)) for i in corps.images])
        return {"images": len(corps.images)}

    @app.put("/api/films/{ident}/reglages")
    def reglages_film(ident: str, corps: dict):
        if not base.film(ident):
            raise HTTPException(404, "Film inconnu")
        base.regler_film(ident, _valider_reglages(corps.get("reglages")))
        return {"ok": True}

    @app.put("/api/ajouts/{ident}/reglages")
    def reglages_ajout(ident: int, corps: dict):
        if not base.ajout(ident):
            raise HTTPException(404, "Image inconnue")
        fenetre = corps.get("fenetre") or "auto"
        if fenetre not in ajouts_mod.FENETRES:
            raise HTTPException(400, "Fenêtre inconnue.")
        base.regler_ajout(ident, None if fenetre == "auto" else fenetre, _valider_reglages(corps.get("reglages")))
        return {"ok": True}

    @app.get("/api/ajouts/{ident}/vignette.png")
    def vignette_ajout(ident: int, fenetre: str = "", r: str = "", taille: int = 360, sans_recadrage: bool = False):
        """Vignette ou apercu (memes calculs que le livret). Sans parametres : reglages enregistres."""
        a = base.ajout(ident)
        if not a:
            raise HTTPException(404, "Image inconnue")
        fenetre = fenetre or a.get("fenetre") or "auto"
        if fenetre not in ajouts_mod.FENETRES:
            raise HTTPException(400, "Fenêtre inconnue.")
        try:
            reglages = _valider_reglages(json.loads(r)) if r else _reglages_ajout(a)
        except ValueError:
            raise HTTPException(400, "Réglages illisibles.")
        if reglages and sans_recadrage:
            reglages = {k: v for k, v in reglages.items() if k != "recadrage"} or None
        im = ajouts_mod.rendre(orthanc, a["instance_id"], fenetre, max_px=max(120, min(taille, 2000)))
        im = livret_mod.appliquer_reglages(im, reglages)
        if taille > 360:
            im = livret_mod.courbe_papier(im, float(cfg.centre.get("gamma_films", 1.0)))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        return Response(buf.getvalue(), media_type="image/png", headers={"Cache-Control": "no-store"})

    def _alerte_identite(uid: str) -> str | None:
        """Rattachement BMVie fait sur une identite approchante : a verifier avant impression."""
        if uid.startswith("ris:"):
            return None
        motif = (base.examen(uid) or {}).get("ris_motif") or ""
        return motif if "vérifier" in motif else None

    @app.get("/api/tableau")
    def tableau(jour: str = ""):
        """Tous les scanners du jour et ce qu'il reste a faire pour chacun.
        anciens : livrets prets des 7 jours precedents, jamais imprimes (sinon personne ne les voit plus)."""
        from datetime import date as _date
        try:
            j = (_date.fromisoformat(jour) if jour else _date.today()).isoformat()
        except ValueError:
            raise HTTPException(400, "Date illisible.")
        lignes = _lignes_jour(j)
        vus = {x["uid"] for x in lignes}
        return {"jour": j, "lignes": lignes,
                "anciens": [x for x in _livrets_oublies() if x["uid"] not in vus] if j == _date.today().isoformat() else []}

    oublies: dict = {"cle": None, "lignes": []}

    def _livrets_oublies() -> list[dict]:
        """Relu au plus une fois par minute : la page interroge le tableau toutes les 3 secondes."""
        import time
        from datetime import date as _date, timedelta
        auj = _date.today()
        cle = (auj, int(time.monotonic() // 60))
        if oublies["cle"] != cle:
            par_uid: dict = {}
            for i in range(1, 8):
                for x in _lignes_jour((auj - timedelta(days=i)).isoformat()):
                    par_uid.setdefault(x["uid"], x)
            oublies["lignes"] = [x for x in par_uid.values() if x["niveau"] == "a_faire"]
            oublies["cle"] = cle
        return [x for x in oublies["lignes"] if not base.impressions(x["uid"])]  # imprime a l'instant : disparait

    def _lignes_jour(j: str) -> list[dict]:
        jd = j.replace("-", "")
        examens = [e for e in base.examens(500) if not e.get("corbeille")]
        par_ris: dict = {}
        for e in examens:
            if e.get("ris_id"):
                par_ris.setdefault(e["ris_id"], []).append(e)
        lignes = []
        vus = set()
        demandes = [d for d in base.demandes(30) if (d.get("date") or "")[:10] == j]
        for d in demandes:
            for e in par_ris.get(d["id"]) or [None]:
                uid = e["study_uid"] if e else "ris:" + d["id"]
                vus.add(uid)
                lignes.append((uid, e, d))
        for e in examens:
            if (e.get("date_examen") or "") == jd and e["study_uid"] not in vus:
                lignes.append((e["study_uid"], e, None))
                vus.add(e["study_uid"])
        # Examen d'un autre jour qui recoit des films ou des images aujourd'hui : il est a traiter aujourd'hui.
        par_uid = {e["study_uid"]: e for e in examens}
        demandes_par_id = {d["id"]: d for d in base.demandes(500)}  # lues une fois, pas a chaque ligne
        actifs = [f.get("study_uid") or (f"ris:{f['ris_id']}" if f.get("ris_id") else None)
                  for f in base.films(500) if (f.get("recu_le") or "")[:10] == j and not f.get("corbeille")]
        actifs += [a["study_uid"] for a in base.ajouts_recus(j)]
        for u in dict.fromkeys(x for x in actifs if x):
            if u in vus:
                continue
            vus.add(u)
            if u.startswith("ris:"):
                d = demandes_par_id.get(u[4:])
                if d:
                    lignes.append((u, None, d))
            elif u in par_uid:
                e = par_uid[u]
                d = demandes_par_id.get(e.get("ris_id")) if e.get("ris_id") else None
                lignes.append((u, e, d))
        out = []
        for uid, e, d in lignes:
            try:
                fs = _films_examen(uid)
            except HTTPException:
                fs = []
            cr = base.compte_rendu(uid) or {}
            imp = base.impressions(uid)
            if not imp and e and e.get("ris_id"):  # imprime avant l'arrivee de l'examen
                imp = base.impressions("ris:" + e["ris_id"])
            a_cr = bool((cr.get("resultats") or "").strip() or (cr.get("conclusion") or "").strip())
            attend = depuis = None
            if not fs and not _ajouts_gardes(uid):
                etape, niveau, attend = "En attente des films du scanner", "attente", "films"
                depuis = (d or {}).get("date") or (e or {}).get("premiere_image")
            elif not a_cr:
                etape, niveau, attend = "En attente du compte rendu", "attente", "compte_rendu"
                depuis = max((x["recu_le"] for x in _films_dossier(uid) + _ajouts_dossier(uid) if x.get("recu_le")), default=None)
            elif not imp:
                etape, niveau = "Prêt : livret à imprimer", "a_faire"
            else:
                etape, niveau = "Livret imprimé", "fait"
            out.append({
                "uid": uid, "date": (d or {}).get("date", "")[:10] or _iso((e or {}).get("date_examen")),
                "numero": " ".join(str(n) for n in ((d or {}).get("patient_bmvie"), (e or {}).get("patient_id"), (e or {}).get("niv")) if n),
                "attend": attend, "depuis": depuis,
                "heure": (d or {}).get("date", "")[11:16] or (e or {}).get("heure_examen", "")[:4],
                "nom": (d or {}).get("nom") or ((e or {}).get("patient_nom") or "").replace("^", " "),
                "examen": (d or {}).get("libelle") or (e or {}).get("type_examen") or (e or {}).get("description") or "",
                "images": (e or {}).get("nb_images"), "films": len(fs),
                "compte_rendu": "validé" if cr.get("statut") == "valide" else ("BMVie" if cr.get("source") == "bmvie" else ("saisi" if a_cr else "")),
                "signature": bool((cr.get("medecin") or "").strip()),
                "imprime_le": imp[0]["horodatage"] if imp else None, "nb_impressions": len(imp),
                "etape": etape, "niveau": niveau})
        out.sort(key=lambda x: (x["heure"] or "").replace(":", ""))
        return out

    def _iso(d: str | None) -> str:
        return f"{d[:4]}-{d[4:6]}-{d[6:]}" if d and len(d) == 8 else ""

    konica: dict = {"lu": None, "rep": None}
    verrou_konica = threading.Lock()

    @app.get("/api/imprimante")
    def imprimante():
        """La Konica est-elle prete ? Lecture seule, au plus une fois par minute, rien n'est imprime."""
        import time
        from . import ipp
        if not cfg.imprimante_ip:
            return {"configuree": False}
        with verrou_konica:
            if konica["lu"] is None or time.monotonic() - konica["lu"] > 55:
                try:
                    x = ipp.etat(cfg.imprimante_ip)
                    soucis = [x["raisons"]] if x["raisons"] else []
                    if not x["a3"]:
                        soucis.append("pas de papier A3")
                    if cfg.finition == "livret" and not (x["agrafe_centre"] and x["pli"]):
                        soucis.append("pliage et agrafage indisponibles")
                    konica["rep"] = {"configuree": True, "joignable": True, "soucis": ", ".join(soucis)}
                except ipp.ErreurImpression:
                    konica["rep"] = {"configuree": True, "joignable": False, "soucis": "ne répond pas"}
                konica["lu"] = time.monotonic()
            return konica["rep"]

    @app.get("/api/examens/{study_uid}/impressions")
    def impressions(study_uid: str):
        return base.impressions(study_uid)

    @app.get("/api/examens/{study_uid}/livret.pdf")
    def livret_pdf(study_uid: str, mode: str = Query("lecture", pattern="^(lecture|impression)$"),
                   utilisateur: str = ""):
        e = _dossier_ou_404(study_uid)
        cr = base.compte_rendu(study_uid)
        valide = bool(cr and cr["statut"] == "valide")
        try:
            pdf = livret_mod.lecture(base, e, cr, _pages_livret(study_uid), cfg.centre, valide)
            if mode == "impression":
                pdf = livret_mod.imposer(pdf, float(cfg.centre.get("marge_impression_mm", 0)))
        except livret_mod.ErreurLivret as exc:
            raise HTTPException(400, str(exc))
        base.journaliser("export_livret" if valide else "export_livret_apercu", study_uid,
                         f"mode={mode}", utilisateur=utilisateur or None)
        nom = f"livret-{'A3' if mode == 'impression' else 'A4'}.pdf"
        return Response(pdf, media_type="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="{nom}"'})

    verrou_impression = threading.Lock()

    def _imprimer(pdf: bytes, nom_travail: str, plier: bool = False) -> tuple[int, str]:
        """(faces, avertissement). Une seule impression a la fois ; une erreur d'imprimante devient
        un message clair. Finition « livret » : envoi direct a la Konica, plie et agrafe."""
        from . import contours, imprimante, ipp
        if not verrou_impression.acquire(blocking=False):
            raise HTTPException(409, "Une impression est déjà en cours, patientez.")
        try:
            relire = ""
            try:  # la Konica perdait des lettres accentuees : le texte part deja dessine
                pdf = contours.en_contours(pdf)
            except Exception as exc:
                logging.getLogger("filming").warning("Texte non converti en traces (%s) : %s", type(exc).__name__, exc)
                relire = "Un signe du texte n'a pas pu être dessiné : relisez le papier avant de le donner."
            if cfg.finition == "livret" and cfg.imprimante_ip:
                faces = livret_mod.nb_pages(pdf)
                avis = ipp.imprimer(cfg.imprimante_ip, pdf, faces, nom_travail, plier)
                return faces, " ".join(x for x in (avis, relire) if x)
            return imprimante.imprimer_pdf_a3(pdf, cfg.imprimante, nom_travail=nom_travail), relire
        except imprimante.ErreurImpression as exc:
            raise HTTPException(400, str(exc))
        except Exception as exc:
            raise HTTPException(502, f"L'imprimante n'a pas accepté le travail : vérifiez qu'elle est allumée, puis réessayez ({type(exc).__name__}).")
        finally:
            verrou_impression.release()

    @app.get("/api/examens/{study_uid}/livret/plan")
    def plan_livret(study_uid: str):
        """Ce que contiendra le livret, avant de l'imprimer."""
        e = _dossier_ou_404(study_uid)
        compo = _composition(study_uid)
        remplies = compo_mod.pages_remplies(compo)
        if not remplies:
            raise HTTPException(400, "Aucun film ni image ajoutée : le livret n'aurait pas d'images.")
        places = set(compo_mod.refs(compo))
        n_films = sum(1 for r in places if r.startswith("f:"))
        n_ajouts = sum(1 for r in places if r.startswith("a:"))
        cr = base.compte_rendu(study_uid) or {}
        pages_cr = livret_mod.nb_pages_cr(base, e, cr, cfg.centre)
        plan = livret_mod.pages_livret([None] * len(remplies), pages_cr)
        return {"pages": len(plan), "pages_cr": pages_cr, "pages_images": len(remplies), "films": n_films, "ajouts": n_ajouts,
                "films_total": len(_films_dossier(study_uid)), "ajouts_total": len(_ajouts_dossier(study_uid)),
                "blanches": sum(1 for x in plan if x[0] == "blanche"), "feuilles": len(plan) // 4,
                "plie": cfg.finition == "livret" and bool(cfg.imprimante_ip),
                "compte_rendu": bool((cr.get("resultats") or "").strip() or (cr.get("conclusion") or "").strip()),
                "signature": bool((cr.get("medecin") or "").strip()), "valide": cr.get("statut") == "valide",
                "alerte_identite": _alerte_identite(study_uid)}

    @app.post("/api/examens/{study_uid}/livret/imprimer")
    def imprimer_livret(study_uid: str, demande: ImportCR):
        """Impression directe sur la Konica (A3, recto-verso bord court, plie et agrafe au centre)."""
        e = _dossier_ou_404(study_uid)
        cr = base.compte_rendu(study_uid)
        try:
            from .ipp import TAILLE_MAX
            pdf = livret_mod.pour_impression(base, e, cr, _pages_livret(study_uid), cfg.centre,
                                             bool(cr and cr["statut"] == "valide"), TAILLE_MAX * 95 // 100)
        except livret_mod.ErreurLivret as exc:
            raise HTTPException(400, str(exc))
        faces, avertissement = _imprimer(pdf, "Livret CT", plier=True)
        plie = cfg.finition == "livret" and bool(cfg.imprimante_ip)
        base.journaliser("impression_livret", study_uid, f"{cfg.imprimante} : {faces} faces A3{', plie et agrafe' if plie else ''}",
                         utilisateur=demande.utilisateur or None)
        return {"ok": True, "faces": faces, "feuilles": (faces + 1) // 2, "plie": plie,
                "avertissement": avertissement}

    @app.post("/api/examens/{study_uid}/mire-contraste/imprimer")
    def imprimer_mire(study_uid: str):
        """Une feuille A3 : le meme morceau de film avec 6 courbes de contraste numerotees."""
        _dossier_ou_404(study_uid)
        films = _films_examen(study_uid)
        if not films:
            raise HTTPException(400, "Aucun film pour cet examen.")
        pdf = livret_mod.mire_contraste(films[len(films) // 2][0])
        _imprimer(pdf, "Mire contraste")
        base.journaliser("impression_mire", study_uid, "mire de contraste A3")
        return {"ok": True, "gammas": list(livret_mod.GAMMAS_MIRE)}

    # --- Films recus du scanner (impression virtuelle) ----------------------------
    dossier_films = cfg.dossier_stockage.parent / "films"

    @app.get("/api/demandes")
    def demandes():
        return base.demandes(JOURS_DEMANDES)

    @app.post("/api/demandes/chercher")
    def chercher_demandes(j: JourDemandes):
        """Scanners enregistres dans BMVie un jour donne (lecture seule), pour rattacher a la main."""
        from datetime import date as _date
        from .ris import Ris
        try:
            jour = _date.fromisoformat(j.jour)
        except ValueError:
            raise HTTPException(400, "Date invalide.")
        if not cfg.bmvie_identifiants:
            raise HTTPException(400, "BMVie n'est pas configuré sur ce PC.")
        try:
            l = Ris(cfg.bmvie_identifiants, cfg.bmvie_mots).demandes(jour, jour)
        except Exception as exc:
            raise HTTPException(502, f"BMVie ne répond pas ({type(exc).__name__}).")
        for d in l:
            base.enregistrer_demande(d)
        return [base.demande(d.id) for d in l]

    @app.post("/api/examens/{study_uid}/demande")
    def lier_demande(study_uid: str, l: LienDemande):
        """Relie a la main un examen recu (serie du scanner ou images Myrian) a sa demande BMVie."""
        e = base.examen(study_uid)
        if not e:
            raise HTTPException(404, "Examen inconnu")
        d = base.demande(l.ris_id) if l.ris_id else None
        if l.ris_id and not d:
            raise HTTPException(404, "Demande BMVie inconnue")
        cr = "aucun"
        if e.get("ris_id") and e["ris_id"] != l.ris_id:
            cr = base.retirer_copie_bmvie(study_uid)
        if not d:
            base.lier_examen_demande(study_uid, None, DETACHE)
            base.journaliser("examen_detache_ris", study_uid, "", utilisateur=l.utilisateur)
            return {**base.examen(study_uid), "compte_rendu_garde": cr == "garde"}
        base.transferer_dossier(d["id"], study_uid)
        meme = similarite(d["nom"], e.get("patient_nom")) >= 0.75
        base.lier_examen_demande(study_uid, d, "relié à la main" if meme
                                 else "relié à la main, nom différent sur le scanner (à vérifier)")
        n = 0
        for f in base.films_a_traiter():  # films deja ranges dans le dossier de cette demande
            if f.get("ris_id") == d["id"]:
                base.rattacher_film(f["id"], study_uid, l.utilisateur, "auto")
                n += 1
        base.journaliser("examen_lie_ris", study_uid, f"demande={d['id']} a la main, {n} film(s)",
                         utilisateur=l.utilisateur)
        try:
            suivi.importer_compte_rendu(base.examen(study_uid))
        except Exception as exc:
            logging.getLogger("filming").warning("Compte rendu BMVie non lu : %s", type(exc).__name__)
        return {**base.examen(study_uid), "films_rattaches": n, "compte_rendu_garde": cr == "garde"}

    @app.get("/api/films")
    def films():
        return base.films()

    @app.get("/api/films/{ident}.png")
    def film_png(ident: str):
        return FileResponse(_chemin_film(ident), media_type="image/png")

    def _chemin_film(ident: str) -> Path:
        f = base.film(ident)
        if not f:
            raise HTTPException(404, "Film inconnu")
        chemin = (dossier_films / f["fichier"]).resolve()
        if chemin.parent != dossier_films.resolve() or not chemin.exists():
            raise HTTPException(404, "Fichier absent")
        return chemin

    @app.get("/api/films/{ident}/vignette.png")
    def film_vignette(ident: str):
        chemin = _chemin_film(ident)
        dossier_v = dossier_films / "vignettes"
        dossier_v.mkdir(exist_ok=True)
        v = dossier_v / chemin.name
        if not v.exists():
            with Image.open(chemin) as im:
                im = im.convert("L")
                im.thumbnail((360, 440))
                im.save(v)
        return FileResponse(v, media_type="image/png")

    @app.get("/api/films/{ident}/rendu.png")
    def film_rendu(ident: str, r: str = "", sans_recadrage: bool = False, taille: int = 1100):
        """Apercu exact des reglages (memes calculs que le livret), pour l'editeur."""
        chemin = _chemin_film(ident)
        try:
            reglages = _valider_reglages(json.loads(r)) if r else None
        except ValueError:
            raise HTTPException(400, "Réglages illisibles")
        if reglages and sans_recadrage:
            reglages = {k: v for k, v in reglages.items() if k != "recadrage"}
        with Image.open(chemin) as im:
            im.thumbnail((max(300, min(taille, 2000)),) * 2)
            out = livret_mod.appliquer_reglages(im, reglages)
            out = livret_mod.courbe_papier(out, float(cfg.centre.get("gamma_films", 1.0)))
        buf = io.BytesIO()
        out.save(buf, format="PNG")
        return Response(buf.getvalue(), media_type="image/png", headers={"Cache-Control": "no-store"})

    def _rattacher(idents: list[str], vers: str | None, utilisateur: str) -> str | None:
        """Rattache des films a un examen, a un dossier BMVie (« ris: ») ou les detache."""
        if any(not base.film(i) for i in idents):
            raise HTTPException(404, "Film inconnu")
        if vers and vers.startswith("ris:"):
            if not base.demande(vers[4:]):
                raise HTTPException(404, "Demande BMVie inconnue")
            recus = [e for e in base.examens(500) if e.get("ris_id") == vers[4:]]
            if recus:  # l'examen de cette demande est deja la : directement dedans
                vers = max(recus, key=lambda e: (e.get("nb_images") or 0, e.get("premiere_image") or ""))["study_uid"]
        elif vers and not base.examen(vers):
            raise HTTPException(404, "Examen inconnu")
        for i in idents:
            if vers and vers.startswith("ris:"):
                base.ranger_film(i, vers[4:], utilisateur)
            else:
                base.rattacher_film(i, vers, utilisateur)
            base.journaliser("film_rattache" if vers else "film_detache", vers, f"film={i}", utilisateur=utilisateur)
        return vers

    @app.post("/api/films/rattacher")
    def rattacher_groupe(r: RattachementGroupe):
        return {"vers": _rattacher(r.films, r.vers, r.utilisateur), "films": len(r.films)}

    @app.post("/api/films/{ident}/rattacher")
    def rattacher(ident: str, r: Rattachement):
        _rattacher([ident], r.study_uid, r.utilisateur)
        return base.film(ident)

    # --- Planches ---------------------------------------------------------------
    def _examen_ou_404(study_uid: str) -> dict:
        e = base.examen(study_uid)
        if not e:
            raise HTTPException(404, "Examen inconnu")
        return e

    def _erreur(exc: pl.ErreurPlanche):
        return HTTPException(409, str(exc))

    @app.get("/api/modeles")
    def liste_modeles():
        return [{"id": m.id, "nom": m.nom, "grille": list(m.grille)} for m in modeles_mod.charger()]

    @app.get("/api/series/{series_uid}/images")
    def images_serie(series_uid: str):
        return [{"instance": i["instance_id"], "numero": i["numero"],
                 "position": i["localisation"] if i["localisation"] is not None else i["projection"]}
                for i in pl.images_triees(base, series_uid)]

    @app.get("/api/rendu/{instance_id}.png")
    def rendu_png(instance_id: str, w: float, c: float, zoom: float = 1.0, px: float = 0.0,
                  py: float = 0.0, r: int = 0, l: int = Query(400, le=2000), h: int = Query(400, le=2000)):
        try:
            data = rendu.png(instance_id, (w, c), min(8.0, max(1.0, zoom)),
                             (min(.5, max(-.5, px)), min(.5, max(-.5, py))), bool(r), l, h)
        except KeyError:
            raise HTTPException(404, "Image inconnue")
        return Response(data, media_type="image/png", headers={"Cache-Control": "max-age=3600"})

    @app.get("/api/examens/{study_uid}/planches")
    def lire_planches(study_uid: str):
        _examen_ou_404(study_uid)
        p = base.lire_planches(study_uid)
        if p is None:
            raise HTTPException(404, "Pas encore de planches")
        return pl.annoter(base, p)


    @app.post("/api/examens/{study_uid}/planches/proposer")
    def proposer(study_uid: str, prop: Proposition):
        e = _examen_ou_404(study_uid)
        if e["reception"] != "terminee":
            raise HTTPException(409, "Réception encore en cours")
        try:
            p = pl.proposer(base, e, modeles_mod.charger(), prop.modele_id)
            pl.verifier_examen_unique(base, study_uid, p)
        except pl.ErreurPlanche as exc:
            raise _erreur(exc)
        v = base.ecrire_planches(study_uid, p)
        base.journaliser("planches_proposees", study_uid, f"modele={p['modele_id']}")
        return pl.annoter(base, {**p, "version": v})

    @app.put("/api/examens/{study_uid}/planches")
    def enregistrer(study_uid: str, contenu: dict):
        _examen_ou_404(study_uid)
        actuel = base.lire_planches(study_uid)
        if actuel and contenu.get("version") != actuel["version"]:
            raise HTTPException(409, "Les planches ont été modifiées ailleurs : rechargez la page")
        try:
            p = pl.normaliser(contenu)
            pl.verifier_examen_unique(base, study_uid, p)
        except (pl.ErreurPlanche, KeyError, TypeError, ValueError) as exc:
            raise HTTPException(409, str(exc) or "Planche invalide")
        p["validation"] = None  # toute modification annule la validation
        v = base.ecrire_planches(study_uid, p)
        return pl.annoter(base, {**p, "version": v})


    @app.post("/api/examens/{study_uid}/planches/blocs/{indice}/selection")
    def selection(study_uid: str, indice: int, s: Selection):
        _examen_ou_404(study_uid)
        p = base.lire_planches(study_uid)
        if p is None or not 0 <= indice < len(p["blocs"]):
            raise HTTPException(404, "Bloc inconnu")
        if s.version != p["version"]:
            raise HTTPException(409, "Les planches ont été modifiées ailleurs : rechargez la page")
        try:
            p["blocs"][indice] = pl.appliquer_selection(base, p["blocs"][indice], s.model_dump())
            pl.verifier_examen_unique(base, study_uid, p)
        except pl.ErreurPlanche as exc:
            raise _erreur(exc)
        p["validation"] = None
        v = base.ecrire_planches(study_uid, p)
        return pl.annoter(base, {**p, "version": v})


    @app.post("/api/examens/{study_uid}/planches/valider")
    def valider(study_uid: str, val: Validation):
        e = _examen_ou_404(study_uid)
        p = base.lire_planches(study_uid)
        if p is None:
            raise HTTPException(404, "Pas de planches")
        if val.version != p["version"]:
            raise HTTPException(409, "Les planches ont été modifiées ailleurs : rechargez la page")
        try:
            pl.verifier_examen_unique(base, study_uid, p)
            p = pl.valider(p, e, val.utilisateur)
        except pl.ErreurPlanche as exc:
            raise _erreur(exc)
        v = base.ecrire_planches(study_uid, p)
        base.journaliser("planches_validees", study_uid, f"version={v}", utilisateur=val.utilisateur)
        return pl.annoter(base, {**p, "version": v})

    @app.get("/api/examens/{study_uid}/planches.pdf")
    def exporter_pdf(study_uid: str):
        e = _examen_ou_404(study_uid)
        p = base.lire_planches(study_uid)
        if p is None or not pl.instances(p):
            raise HTTPException(404, "Pas de planches")
        try:
            pl.verifier_examen_unique(base, study_uid, p)
        except pl.ErreurPlanche as exc:
            raise _erreur(exc)
        apercu = not p.get("validation")
        data = pdf_mod.generer(base, rendu, e, p, cfg.centre_nom, apercu=apercu)
        base.journaliser("export_pdf_apercu" if apercu else "export_pdf", study_uid,
                         f"pages={len(pl.paginer(p))}")
        return Response(data, media_type="application/pdf",
                        headers={"Content-Disposition": "inline; filename=planches.pdf"})

    return app

