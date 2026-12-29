"""Suivi de la reception : lit le journal des changements d'Orthanc et met a jour
la liste des examens.

Regle : un examen = un StudyInstanceUID. Jamais de regroupement par PatientID
ou par nom (Orthanc regroupe les "patients" par PatientID : on ne s'en sert pas,
on lit l'identite dans les images de l'examen lui-meme).
"""
from __future__ import annotations

import logging
import threading
from datetime import date, datetime, timedelta

import httpx

from . import ajouts as ajouts_mod
from . import analyse, geometrie
from .config import Config
from .db import Base
from .disque import controler_disque
from .orthanc import Orthanc

JOURS_DEMANDES = 45            # demandes BMVie gardees sous la main pour relier et chercher
DETACHE = "détaché à la main"  # examen que l'automatique ne doit plus relier


def maintenant_iso() -> str:
    from datetime import datetime, timedelta
    return datetime.now().isoformat(timespec="seconds")


log = logging.getLogger("filming.suivi")

T_NUMERO = "0020,0013"
T_POSITION = "0020,0032"
T_ORIENTATION = "0020,0037"
T_IMAGES_ACQ = "0020,1002"
T_IMAGE_TYPE = "0008,0008"
T_EPAISSEUR = "0018,0050"
T_FILTRE = "0018,1210"
T_FRAME = "0020,0052"
T_NUM_SERIE = "0020,0011"
T_DESC_SERIE = "0008,103e"
T_SERIES_UID = "0020,000e"
T_PAS = "0028,0030"
T_LIGNES = "0028,0010"
T_COLONNES = "0028,0011"
T_PHOTO = "0028,0004"
T_PENTE = "0028,1053"
T_ORDONNEE = "0028,1052"
T_LOCALISATION = "0020,1041"
T_MODALITE = "0008,0060"


def _nombres(v) -> tuple[float, ...] | None:
    if not v:
        return None
    try:
        return tuple(float(x) for x in str(v).split("\\"))
    except ValueError:
        return None


def _entier(v) -> int | None:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def _tag(tags: dict, cle: str):
    return tags.get(cle) or tags.get(cle.upper())


def _age(age_dicom: str | None, naissance: str | None, date_examen: str | None) -> str | None:
    if age_dicom:
        a = age_dicom.strip()
        if len(a) == 4 and a[:3].isdigit():
            unite = {"Y": "ans", "M": "mois", "W": "semaines", "D": "jours"}.get(a[3].upper(), "")
            return f"{int(a[:3])} {unite}".strip()
    if naissance and date_examen and len(naissance) == 8 and len(date_examen) == 8:
        try:
            n = date(int(naissance[:4]), int(naissance[4:6]), int(naissance[6:]))
            e = date(int(date_examen[:4]), int(date_examen[4:6]), int(date_examen[6:]))
            ans = e.year - n.year - ((e.month, e.day) < (n.month, n.day))
            return f"{ans} ans"
        except ValueError:
            return None
    return None


class Suivi:
    def __init__(self, cfg: Config, orthanc: Orthanc, base: Base):
        self.cfg, self.orthanc, self.base = cfg, orthanc, base
        self._arret = threading.Event()
        self.derniere_erreur: str | None = None

    # -- identite lue dans l'examen lui-meme -------------------------------
    def _identite(self, study_id: str) -> dict:
        instances = self.orthanc.get(f"/studies/{study_id}/instances")
        if not instances:
            return {}
        t = self.orthanc.get(f"/instances/{instances[0]['ID']}/simplified-tags")
        naissance = t.get("PatientBirthDate") or None
        date_ex = t.get("StudyDate") or None
        return {
            "patient_nom": (t.get("PatientName") or "").replace("^", " ").strip(),
            "patient_id": (t.get("PatientID") or "").strip(),
            "naissance": naissance,
            "sexe": t.get("PatientSex") or None,
            "age": _age(t.get("PatientAge"), naissance, date_ex),
            "date_examen": date_ex,
            "heure_examen": t.get("StudyTime") or None,
            "description": t.get("StudyDescription") or None,
            "nip": (t.get(self.cfg.champ_nip) or "").strip() or None,
            "niv": (t.get(self.cfg.champ_niv) or "").strip() or None,
            "_study_uid": t.get("StudyInstanceUID"),
        }

    def _alertes(self, study_uid: str, ident: dict) -> list[str]:
        autres = self.base.noms_pour_id(ident.get("patient_id") or "", study_uid)
        return analyse.alertes_identite(ident.get("patient_id"), ident.get("patient_nom"),
                                        self.cfg.longueur_min_id, autres)

    def _rafraichir_alertes_meme_id(self, patient_id: str, sauf: str) -> None:
        """Un nouvel examen peut rendre ambigu un ID deja present : on reevalue les autres."""
        for uid in self.base.examens_avec_id(patient_id):
            if uid == sauf:
                continue
            e = self.base.examen(uid)
            al = analyse.alertes_identite(e["patient_id"], e["patient_nom"], self.cfg.longueur_min_id,
                                          self.base.noms_pour_id(patient_id, uid))
            if al != e["alertes"]:
                self.base.upsert_examen({"study_uid": uid, "orthanc_id": e["orthanc_id"], "alertes": al})

    # -- evenements ----------------------------------------------------------
    def nouvel_examen(self, study_id: str) -> None:
        ident = self._identite(study_id)
        uid = ident.pop("_study_uid", None)
        if not uid:
            return
        deja = self.base.examen(uid)
        e = {"study_uid": uid, "orthanc_id": study_id, **ident,
             "reception": "en_cours", "alertes": self._alertes(uid, ident)}
        if not deja:
            from .db import maintenant
            e["premiere_image"] = maintenant()
            self.base.journaliser("reception_debut", uid)
        self.base.upsert_examen(e)
        if ident.get("patient_id"):
            self._rafraichir_alertes_meme_id(ident["patient_id"], uid)

    def examen_stable(self, study_id: str) -> None:
        """Fin de reception : analyse complete de l'examen."""
        ident = self._identite(study_id)
        uid = ident.pop("_study_uid", None)
        if not uid:
            return
        metas, lignes, lignes_images, ajoutees = [], [], [], []
        for s in self.orthanc.series_de(study_id):
            tags = self.orthanc.tags_instances(s["ID"])
            if tags and self._serie_ajoutee(next(iter(tags)), next(iter(tags.values()))):
                # Images ciblees de Myrian : pages du livret, pas une reconstruction du scanner.
                ajoutees += ajouts_mod.extraire(self.orthanc, s["ID"], uid)
                continue
            images, premier = [], None
            serie_uid = None
            for inst_id, t in tags.items():
                premier = premier or t
                serie_uid = serie_uid or _tag(t, T_SERIES_UID)
                lignes_images.append(self._meta_image(inst_id, uid, _tag(t, T_SERIES_UID) or s["ID"], t))
                images.append(analyse.ImageMeta(
                    numero=_entier(_tag(t, T_NUMERO)),
                    position=_nombres(_tag(t, T_POSITION)),
                    orientation=_nombres(_tag(t, T_ORIENTATION)),
                    images_in_acquisition=_entier(_tag(t, T_IMAGES_ACQ)),
                    image_type=str(_tag(t, T_IMAGE_TYPE) or ""),
                ))
            premier = premier or {}
            epaisseur = _nombres(_tag(premier, T_EPAISSEUR))
            meta = analyse.SerieMeta(
                uid=_tag(premier, T_SERIES_UID) or s["ID"],
                description=_tag(premier, T_DESC_SERIE) or "",
                epaisseur=epaisseur[0] if epaisseur else None,
                frame_uid=_tag(premier, T_FRAME),
                images=images,
            )
            metas.append(meta)
            lignes.append({"series_uid": meta.uid, "study_uid": uid, "orthanc_id": s["ID"],
                           "numero": _entier(_tag(premier, T_NUM_SERIE)),
                           "description": meta.description,
                           "filtre": _tag(premier, T_FILTRE), "epaisseur": meta.epaisseur})

        verdicts = {m.uid: analyse.verifier_serie(m) for m in metas}
        analyse.comparer_reconstructions(metas, verdicts)
        for l in lignes:
            v = verdicts[l["series_uid"]]
            l.update(nb_images=v.nb_images, attendu=v.attendu, etat=v.etat,
                     certain=int(v.certain), motifs=v.motifs)
        utiles = [v for v in verdicts.values() if v.etat != analyse.SCOUT]
        globale = analyse.etat_global(list(verdicts.values()))
        precedent = self.base.examen(uid)

        self.base.upsert_examen({
            "study_uid": uid, "orthanc_id": study_id, **ident,
            "nb_images": sum(v.nb_images for v in verdicts.values()),
            "reception": "terminee", "completude": globale,
            "certain": int(bool(utiles) and all(v.certain for v in utiles)),
            "alertes": self._alertes(uid, ident),
        })
        self.base.remplacer_series(uid, lignes)
        self.base.remplacer_images(uid, lignes_images)
        if ajoutees:
            n = self.base.ajouter_images(uid, ajoutees)
            if n:
                self.base.journaliser("images_ajoutees", uid, f"{n} image(s) recue(s) de Myrian")
        if precedent is None or precedent.get("completude") != globale:
            self.base.journaliser("reception_terminee", uid, f"completude={globale}")
        log.info("Examen %s analyse : %s", uid, globale)

    def _serie_ajoutee(self, instance_id: str, tags: dict) -> bool:
        try:
            meta = self.orthanc.get(f"/instances/{instance_id}/metadata", expand="")
        except Exception:
            meta = {}
        return ajouts_mod.origine(self.cfg, meta, _tag(tags, T_MODALITE)) == "ajout"

    @staticmethod
    def _meta_image(inst_id: str, study_uid: str, series_uid: str, t: dict) -> dict:
        pos = _nombres(_tag(t, T_POSITION))
        ori = _nombres(_tag(t, T_ORIENTATION))
        pas = _nombres(_tag(t, T_PAS))
        loc = _nombres(_tag(t, T_LOCALISATION))
        ep = _nombres(_tag(t, T_EPAISSEUR))
        pente = _nombres(_tag(t, T_PENTE))
        ordo = _nombres(_tag(t, T_ORDONNEE))
        return {
            "instance_id": inst_id, "study_uid": study_uid, "series_uid": series_uid,
            "numero": _entier(_tag(t, T_NUMERO)),
            "pos_x": pos[0] if pos else None, "pos_y": pos[1] if pos else None,
            "pos_z": pos[2] if pos else None,
            "orientation": _tag(t, T_ORIENTATION),
            "projection": geometrie.projection(pos, ori) if pos and ori and len(ori) >= 6 else None,
            "pas_ligne": pas[0] if pas else None,
            "pas_colonne": pas[1] if pas and len(pas) > 1 else (pas[0] if pas else None),
            "epaisseur": ep[0] if ep else None,
            "lignes": _entier(_tag(t, T_LIGNES)), "colonnes": _entier(_tag(t, T_COLONNES)),
            "photometrie": _tag(t, T_PHOTO),
            "pente": pente[0] if pente else None, "ordonnee": ordo[0] if ordo else None,
            "localisation": loc[0] if loc else None,
        }

    def _rafraichir_en_cours(self) -> None:
        for e in self.base.examens():
            if e["reception"] == "en_cours":
                try:
                    n = self.orthanc.nb_instances_examen(e["orthanc_id"])
                    self.base.upsert_examen({"study_uid": e["study_uid"],
                                             "orthanc_id": e["orthanc_id"], "nb_images": n})
                except Exception:  # examen supprime entre-temps, etc.
                    pass

    # -- boucle --------------------------------------------------------------
    def tick(self) -> int:
        """Traite les changements en attente. Renvoie le nombre d'evenements traites."""
        seq = int(self.base.lire_etat("derniere_seq", 0))
        traites = 0
        while True:
            ch = self.orthanc.changements(seq)
            for c in ch["Changes"]:
                self._traiter_changement(c)
                traites += 1
                if "Seq" in c:  # avance changement par changement : rien n'est refait apres une erreur
                    self.base.ecrire_etat("derniere_seq", c["Seq"])
            seq = ch["Last"]
            self.base.ecrire_etat("derniere_seq", seq)
            if ch["Done"]:
                break
        self._rafraichir_en_cours()
        return traites

    ESSAIS_MAX = 3

    def _traiter_changement(self, c: dict) -> None:
        """Un examen qui fait echouer l'analyse (image abimee, examen supprime...) ne doit pas
        bloquer la reception de tous les suivants : apres ESSAIS_MAX echecs, il est passe et note
        au journal. Orthanc injoignable : on reessaie plus tard, sans compter d'echec."""
        if c.get("ResourceType") != "Study" or c.get("ChangeType") not in ("NewStudy", "StableStudy"):
            return
        cle = f"echecs_changement:{c.get('Seq')}"
        try:
            if c["ChangeType"] == "NewStudy":
                self.nouvel_examen(c["ID"])
            else:
                self.examen_stable(c["ID"])
        except httpx.TransportError:
            raise
        except Exception as exc:
            n = int(self.base.lire_etat(cle, 0) or 0) + 1
            if n < self.ESSAIS_MAX:
                self.base.ecrire_etat(cle, n)
                raise
            self.base.supprimer_etat(cle)
            log.error("Examen Orthanc %s : %s abandonne apres %d essais (%s)",
                      c["ID"], c["ChangeType"], n, type(exc).__name__)
            self.base.journaliser("analyse_abandonnee", None,
                                  f"orthanc={c['ID']} {c['ChangeType']} : {type(exc).__name__}")
            return
        if self.base.lire_etat(cle) is not None:
            self.base.supprimer_etat(cle)

    def boucle(self, periode_s: float = 2.0, periode_disque_s: float = 30.0) -> None:
        import time
        dernier_disque = 0.0
        dernier_ris = -1e9
        while not self._arret.is_set():
            try:
                if time.monotonic() - dernier_disque >= periode_disque_s:
                    controler_disque(self.cfg, self.base)
                    if self.base.sauvegarder(self.cfg.base_sqlite.parent / "sauvegardes"):
                        self.base.journaliser("sauvegarde_base", None, "copie du jour")
                    dernier_disque = time.monotonic()
                try:
                    self.tick()
                    self.derniere_erreur = None
                except Exception as exc:  # Orthanc arrete : on continue a classer ce qui est deja la
                    self.derniere_erreur = f"{type(exc).__name__}"
                    log.warning("Reception : %s", type(exc).__name__)
                if time.monotonic() - dernier_ris >= self.cfg.bmvie_periode_s:
                    dernier_ris = time.monotonic()
                    self._lire_ris()
                self._lier_ris()
                self._classer()
            except Exception as exc:  # Orthanc arrete, etc. : on reessaie
                self.derniere_erreur = f"{type(exc).__name__}"
                log.warning("Suivi : %s", type(exc).__name__)
            self._arret.wait(periode_s)

    def _lire_ris(self) -> None:
        """Demandes scanner du RIS BMVie (lecture seule). Une panne de BMVie ne bloque rien."""
        if not self.cfg.bmvie_identifiants:
            return
        from .ris import Ris, synchroniser
        try:
            if getattr(self, "_ris", None) is None:
                self._ris = Ris(self.cfg.bmvie_identifiants, self.cfg.bmvie_mots)
            n = synchroniser(self.base, self._ris)
            self.ris_etat = {"ok": True, "le": maintenant_iso(), "nb": n}
            self._lier_ris()
            self._importer_comptes_rendus()
        except Exception as exc:
            self._ris = None
            self.ris_etat = {"ok": False, "le": maintenant_iso(), "erreur": type(exc).__name__}
            log.warning("RIS BMVie injoignable : %s", type(exc).__name__)

    def _lier_ris(self) -> None:
        from .lecture import similarite
        from .ris import demande_pour_examen, demande_pour_film
        demandes = self.base.demandes(JOURS_DEMANDES)
        if not demandes:
            return
        for e in self.base.examens(500):
            if (e.get("ris_id") and e.get("type_examen")) or e.get("ris_motif") == DETACHE or e.get("corbeille"):
                continue
            d, motif = demande_pour_examen(e, demandes)
            if d:
                self.base.transferer_dossier(d["id"], e["study_uid"])
                self.base.lier_examen_demande(e["study_uid"], d, motif)
                self.base.journaliser("examen_lie_ris", e["study_uid"], f"demande={d['id']}")
        for f in self.base.films_a_traiter():
            if f.get("ris_id") or f.get("classement") == "detache":
                continue
            d = demande_pour_film(f, demandes, similarite)
            if d:
                self.base.lier_film_demande(f["id"], d["id"])

    def importer_compte_rendu(self, examen: dict, forcer: bool = False, version: int | None = None) -> str:
        """Compte rendu BMVie de l'examen -> application. aucun|cree|maj|inchange|garde."""
        from .ris import Ris, lire_compte_rendu
        if not examen.get("ris_id") or not self.cfg.bmvie_identifiants:
            return "aucun"
        d = self.base.demande(examen["ris_id"])
        if not d:
            return "aucun"
        if getattr(self, "_ris", None) is None:
            self._ris = Ris(self.cfg.bmvie_identifiants, self.cfg.bmvie_mots)
        for acte in d.get("actes") or []:
            if not acte.get("id"):
                continue
            cr = lire_compte_rendu(self._ris, acte["id"])
            if cr:
                r = self.base.importer_compte_rendu(examen["study_uid"], cr, forcer=forcer, version=version)
                if r in ("cree", "maj"):
                    self.base.journaliser("compte_rendu_bmvie", examen["study_uid"],
                                          f"{r} depuis l'acte BMVie {acte['id']}")
                return r
        return "aucun"

    def _importer_comptes_rendus(self) -> None:
        """Recupere automatiquement les comptes rendus rediges dans BMVie (examens des 3 derniers jours)."""
        limite = (datetime.now() - timedelta(days=3)).strftime("%Y%m%d")
        cibles = [e for e in self.base.examens(200) if e.get("ris_id") and (e.get("date_examen") or "") >= limite]
        avec_examen = {e["ris_id"] for e in cibles}
        cibles += [self.base.examen_ou_demande("ris:" + d["id"]) for d in self.base.demandes(3)
                   if d["id"] not in avec_examen]
        for e in cibles:
            cr = self.base.compte_rendu(e["study_uid"])
            if cr and (cr.get("statut") == "valide" or cr.get("source") != "bmvie"):
                continue
            try:
                self.importer_compte_rendu(e)
            except Exception as exc:
                log.warning("Compte rendu BMVie non lu : %s", type(exc).__name__)
                return

    def _classer(self) -> None:
        from .lecture import classer_films
        dossier = self.cfg.dossier_stockage.parent / "films"
        if dossier.exists():
            classer_films(self.base, dossier, self.cfg.fichier_refus.parent / "tmp")

    def arreter(self) -> None:
        self._arret.set()
