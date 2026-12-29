"""Base SQLite : liste des examens, series, journal.

Le journal ne contient jamais de nom de patient (seulement des UID et des actions).
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS examens (
    study_uid     TEXT PRIMARY KEY,
    orthanc_id    TEXT NOT NULL,
    patient_nom   TEXT,
    patient_id    TEXT,
    naissance     TEXT,
    sexe          TEXT,
    age           TEXT,
    date_examen   TEXT,
    heure_examen  TEXT,
    description   TEXT,
    nip           TEXT,
    niv           TEXT,
    nb_images     INTEGER DEFAULT 0,
    reception     TEXT DEFAULT 'en_cours',   -- en_cours | terminee
    completude    TEXT,                      -- complet | incomplet | a_verifier
    certain       INTEGER DEFAULT 0,
    confirme_par  TEXT,
    alertes       TEXT DEFAULT '[]',
    premiere_image TEXT,
    maj           TEXT
);
CREATE TABLE IF NOT EXISTS series (
    series_uid  TEXT PRIMARY KEY,
    study_uid   TEXT NOT NULL REFERENCES examens(study_uid),
    orthanc_id  TEXT NOT NULL,
    numero      INTEGER,
    description TEXT,
    filtre      TEXT,
    epaisseur   REAL,
    nb_images   INTEGER,
    attendu     INTEGER,
    etat        TEXT,
    certain     INTEGER DEFAULT 0,
    motifs      TEXT DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS journal (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    horodatage  TEXT NOT NULL,
    utilisateur TEXT,
    action      TEXT NOT NULL,
    study_uid   TEXT,
    detail      TEXT
);
CREATE TABLE IF NOT EXISTS etat (cle TEXT PRIMARY KEY, valeur TEXT);
CREATE TABLE IF NOT EXISTS images (
    instance_id  TEXT PRIMARY KEY,           -- identifiant Orthanc
    study_uid    TEXT NOT NULL,
    series_uid   TEXT NOT NULL,
    numero       INTEGER,
    pos_x REAL, pos_y REAL, pos_z REAL,
    orientation  TEXT,                       -- 6 valeurs separees par \\
    projection   REAL,                       -- position le long de la normale
    pas_ligne    REAL, pas_colonne REAL,     -- PixelSpacing (mm)
    epaisseur    REAL,
    lignes       INTEGER, colonnes INTEGER,
    photometrie  TEXT,
    pente        REAL, ordonnee REAL,        -- RescaleSlope / RescaleIntercept
    localisation REAL                        -- SliceLocation
);
CREATE INDEX IF NOT EXISTS images_serie ON images(series_uid);
CREATE TABLE IF NOT EXISTS demandes (       -- copie locale du RIS BMVie (scanner)
    id            TEXT PRIMARY KEY,           -- imageRequestId BMVie
    date          TEXT,
    patient_bmvie TEXT,
    nom           TEXT,
    naissance     TEXT,
    sexe          TEXT,
    libelle       TEXT,
    actes         TEXT,                       -- JSON
    maj           TEXT
);
CREATE TABLE IF NOT EXISTS comptes_rendus (
    study_uid    TEXT PRIMARY KEY,
    titre        TEXT,
    technique    TEXT,
    resultats    TEXT,
    conclusion   TEXT,
    medecin      TEXT,
    statut       TEXT NOT NULL DEFAULT 'brouillon',   -- brouillon | valide
    valide_par   TEXT,
    valide_le    TEXT,
    version      INTEGER NOT NULL DEFAULT 1,
    maj          TEXT
);
CREATE TABLE IF NOT EXISTS films (
    id           TEXT PRIMARY KEY,
    recu_le      TEXT NOT NULL,
    appelant     TEXT,
    ip           TEXT,
    format       TEXT,
    taille_film  TEXT,
    orientation  TEXT,
    nb_images    INTEGER,
    fichier      TEXT NOT NULL,
    study_uid    TEXT,                       -- rattache par le manipulateur
    rattache_par TEXT
);
CREATE TABLE IF NOT EXISTS ajouts (          -- images ciblees envoyees par Myrian
    id           INTEGER PRIMARY KEY,
    study_uid    TEXT NOT NULL,
    instance_id  TEXT NOT NULL,              -- instance Orthanc a imprimer
    source       TEXT,                       -- image | image_cle
    recu_le      TEXT NOT NULL,
    rang         REAL,
    exclu        INTEGER NOT NULL DEFAULT 0,
    fenetre      TEXT,                       -- auto | molles | poumon | os | cerveau | foie
    UNIQUE (study_uid, instance_id)
);
CREATE TABLE IF NOT EXISTS planches (
    study_uid    TEXT PRIMARY KEY REFERENCES examens(study_uid),
    contenu      TEXT NOT NULL,              -- JSON
    version      INTEGER NOT NULL DEFAULT 1,
    maj          TEXT
);
"""


def maintenant() -> str:
    return datetime.now().isoformat(timespec="seconds")


CHAMPS_CR = ("titre", "indication", "technique", "resultats", "conclusion", "medecin")


def empreinte_cr(cr: dict) -> str:
    import hashlib
    return hashlib.sha256("\x1f".join((cr.get(c) or "").strip() for c in CHAMPS_CR).encode()).hexdigest()[:20]


class Base:
    def __init__(self, chemin: Path):
        chemin.parent.mkdir(parents=True, exist_ok=True)
        self.chemin = chemin
        # Une connexion par fil d'execution (suivi, requetes web, impression) : une lecture
        # ne voit jamais une ecriture a moitie faite par un autre fil, et aucun curseur n'est partage.
        self._local = threading.local()
        self.verrou = threading.RLock()  # les ecritures restent faites une par une
        self.cx.execute("PRAGMA journal_mode=WAL")
        self.cx.executescript(SCHEMA)
        self._migrer()

    @property
    def cx(self) -> sqlite3.Connection:
        cx = getattr(self._local, "cx", None)
        if cx is None:
            # timeout : attend (au lieu d'echouer) si un autre programme ecrit dans la base
            cx = sqlite3.connect(self.chemin, check_same_thread=False, isolation_level=None, timeout=15)
            cx.row_factory = sqlite3.Row
            self._local.cx = cx
        return cx

    @contextmanager
    def transaction(self):
        """Tout ou rien : en cas d'erreur, rien n'est ecrit et la connexion reste utilisable."""
        with self.verrou:
            cx = self.cx
            cx.execute("BEGIN IMMEDIATE")
            try:
                yield cx
            except BaseException:
                cx.execute("ROLLBACK")
                raise
            cx.execute("COMMIT")

    # -- etat ---------------------------------------------------------------
    def lire_etat(self, cle: str, defaut=None):
        r = self.cx.execute("SELECT valeur FROM etat WHERE cle=?", (cle,)).fetchone()
        return r["valeur"] if r else defaut

    def ecrire_etat(self, cle: str, valeur) -> None:
        with self.verrou:
            self.cx.execute("INSERT OR REPLACE INTO etat VALUES (?,?)", (cle, str(valeur)))

    def supprimer_etat(self, cle: str) -> None:
        with self.verrou:
            self.cx.execute("DELETE FROM etat WHERE cle=?", (cle,))

    # -- journal ------------------------------------------------------------
    def journaliser(self, action: str, study_uid: str | None = None, detail: str = "",
                    utilisateur: str | None = None) -> None:
        with self.verrou:
            self.cx.execute(
                "INSERT INTO journal(horodatage,utilisateur,action,study_uid,detail) VALUES (?,?,?,?,?)",
                (maintenant(), utilisateur, action, study_uid, detail))

    # -- examens ------------------------------------------------------------
    def upsert_examen(self, e: dict) -> None:
        e = {**e, "maj": maintenant()}
        if isinstance(e.get("alertes"), list):
            e["alertes"] = json.dumps(e["alertes"], ensure_ascii=False)
        cols = list(e)
        maj = ",".join(f"{c}=excluded.{c}" for c in cols if c != "study_uid")
        with self.verrou:
            if e.get("nb_images"):  # examen supprime qui recoit de nouvelles images : il revient a l'ecran
                self.cx.execute("UPDATE examens SET corbeille=NULL, corbeille_par=NULL WHERE study_uid=? "
                                "AND corbeille IS NOT NULL AND nb_images < ?", (e["study_uid"], e["nb_images"]))
            self.cx.execute(
                f"INSERT INTO examens({','.join(cols)}) VALUES ({','.join('?' * len(cols))}) "
                f"ON CONFLICT(study_uid) DO UPDATE SET {maj}",
                [e[c] for c in cols])

    def remplacer_series(self, study_uid: str, series: list[dict]) -> None:
        with self.transaction() as cx:
            cx.execute("DELETE FROM series WHERE study_uid=?", (study_uid,))
            for s in series:
                s = {**s, "motifs": json.dumps(s.get("motifs", []), ensure_ascii=False)}
                cols = list(s)
                cx.execute(
                    f"INSERT INTO series({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                    [s[c] for c in cols])

    # -- images -------------------------------------------------------------
    def remplacer_images(self, study_uid: str, images: list[dict]) -> None:
        with self.transaction() as cx:
            cx.execute("DELETE FROM images WHERE study_uid=?", (study_uid,))
            if images:
                cols = list(images[0])
                cx.executemany(
                    f"INSERT INTO images({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                    [[i[c] for c in cols] for i in images])

    def images_serie(self, series_uid: str) -> list[dict]:
        return [dict(r) for r in self.cx.execute(
            "SELECT * FROM images WHERE series_uid=?", (series_uid,))]

    def image(self, instance_id: str) -> dict | None:
        r = self.cx.execute("SELECT * FROM images WHERE instance_id=?", (instance_id,)).fetchone()
        return dict(r) if r else None

    def study_des_images(self, instance_ids: list[str]) -> set[str]:
        """StudyInstanceUID de chaque image (verification avant impression/export)."""
        uids = set()
        for i in range(0, len(instance_ids), 500):
            lot = instance_ids[i:i + 500]
            rs = self.cx.execute(
                f"SELECT DISTINCT study_uid FROM images WHERE instance_id IN ({','.join('?' * len(lot))})", lot)
            uids |= {r["study_uid"] for r in rs}
        return uids

    def nb_images_connues(self, instance_ids: list[str]) -> int:
        n = 0
        for i in range(0, len(instance_ids), 500):
            lot = instance_ids[i:i + 500]
            n += self.cx.execute(
                f"SELECT COUNT(*) FROM images WHERE instance_id IN ({','.join('?' * len(lot))})", lot).fetchone()[0]
        return n

    def _migrer(self) -> None:
        cols = {r["name"] for r in self.cx.execute("PRAGMA table_info(films)")}
        for nom, type_ in [("nom_lu", "TEXT"), ("naissance_lu", "TEXT"), ("lu_le", "TEXT"),
                           ("lecture", "TEXT"), ("classement", "TEXT"), ("propose_uid", "TEXT"),
                           ("propose_niveau", "TEXT"), ("propose_motif", "TEXT"), ("ris_id", "TEXT"),
                           ("livret_exclu", "INTEGER"), ("livret_rang", "REAL"), ("reglages", "TEXT"),
                           ("corbeille", "TEXT"), ("corbeille_par", "TEXT")]:
            if nom not in cols:
                self.cx.execute(f"ALTER TABLE films ADD COLUMN {nom} {type_}")
        cols = {r["name"] for r in self.cx.execute("PRAGMA table_info(ajouts)")}
        for nom in ("reglages", "corbeille", "corbeille_par"):
            if cols and nom not in cols:
                self.cx.execute(f"ALTER TABLE ajouts ADD COLUMN {nom} TEXT")
        cols = {r["name"] for r in self.cx.execute("PRAGMA table_info(demandes)")}
        for nom in ("numero", "adresse_par"):
            if nom not in cols:
                self.cx.execute(f"ALTER TABLE demandes ADD COLUMN {nom} TEXT")
        cols = {r["name"] for r in self.cx.execute("PRAGMA table_info(examens)")}
        for nom in ("ris_id", "type_examen", "ris_motif", "corbeille", "corbeille_par"):
            if nom not in cols:
                self.cx.execute(f"ALTER TABLE examens ADD COLUMN {nom} TEXT")
        cols = {r["name"] for r in self.cx.execute("PRAGMA table_info(comptes_rendus)")}
        for nom in ("indication", "source", "bmvie_procedure", "bmvie_empreinte", "importe_le"):
            if nom not in cols:
                self.cx.execute(f"ALTER TABLE comptes_rendus ADD COLUMN {nom} TEXT")

    # -- comptes rendus ---------------------------------------------------------
    def compte_rendu(self, study_uid: str) -> dict | None:
        r = self.cx.execute("SELECT * FROM comptes_rendus WHERE study_uid=?", (study_uid,)).fetchone()
        return dict(r) if r else None

    def ecrire_compte_rendu(self, study_uid: str, cr: dict, version: int | None) -> dict:
        """Enregistre (verrou optimiste sur la version). Toute modification annule la validation."""
        with self.verrou:
            actuel = self.cx.execute("SELECT version FROM comptes_rendus WHERE study_uid=?",
                                     (study_uid,)).fetchone()
            if actuel and version is not None and actuel["version"] != version:
                raise ValueError("conflit")
            vals = [cr.get(c) or "" for c in CHAMPS_CR]
            if actuel:
                self.cx.execute(
                    "UPDATE comptes_rendus SET " + ",".join(f"{c}=?" for c in CHAMPS_CR) + ","
                    "statut='brouillon',valide_par=NULL,valide_le=NULL,version=version+1,maj=? WHERE study_uid=?",
                    (*vals, maintenant(), study_uid))
            else:
                self.cx.execute(
                    f"INSERT INTO comptes_rendus(study_uid,{','.join(CHAMPS_CR)},maj) "
                    f"VALUES (?,{','.join('?' * len(CHAMPS_CR))},?)", (study_uid, *vals, maintenant()))
        return self.compte_rendu(study_uid)

    def importer_compte_rendu(self, study_uid: str, cr: dict, forcer: bool = False,
                              version: int | None = None) -> str:
        """Copie le compte rendu redige dans BMVie. Automatiquement, il ne remplace jamais
        un texte modifie dans l'application ni un compte rendu deja valide ; il suit
        en revanche les corrections faites ensuite dans BMVie. Retourne cree|maj|inchange|garde."""
        nouveau = empreinte_cr(cr)
        with self.verrou:
            a = self.cx.execute("SELECT * FROM comptes_rendus WHERE study_uid=?", (study_uid,)).fetchone()
            if a and forcer and version is not None and a["version"] != version:
                raise ValueError("conflit")
            if a and not forcer:
                if a["bmvie_empreinte"] == nouveau:
                    return "inchange"
                modifie_ici = a["source"] != "bmvie" or empreinte_cr(dict(a)) != a["bmvie_empreinte"]
                if modifie_ici or a["statut"] == "valide":
                    return "garde"
            vals = [cr.get(c) or "" for c in CHAMPS_CR]
            meta = ("bmvie", str(cr.get("procedure_id") or ""), nouveau, maintenant())
            if a:
                self.cx.execute(
                    "UPDATE comptes_rendus SET " + ",".join(f"{c}=?" for c in CHAMPS_CR) +
                    ",source=?,bmvie_procedure=?,bmvie_empreinte=?,importe_le=?,"
                    "statut='brouillon',valide_par=NULL,valide_le=NULL,version=version+1,maj=? WHERE study_uid=?",
                    (*vals, *meta, maintenant(), study_uid))
                return "maj"
            self.cx.execute(
                f"INSERT INTO comptes_rendus(study_uid,{','.join(CHAMPS_CR)},source,bmvie_procedure,"
                f"bmvie_empreinte,importe_le,maj) VALUES (?,{','.join('?' * len(CHAMPS_CR))},?,?,?,?,?)",
                (study_uid, *vals, *meta, maintenant()))
            return "cree"

    def valider_compte_rendu(self, study_uid: str, par: str, version: int) -> dict:
        with self.verrou:
            n = self.cx.execute(
                "UPDATE comptes_rendus SET statut='valide', valide_par=?, valide_le=?, version=version+1 "
                "WHERE study_uid=? AND version=?", (par, maintenant(), study_uid, version)).rowcount
        if not n:
            raise ValueError("conflit")
        return self.compte_rendu(study_uid)

    def examen_ou_demande(self, uid: str) -> dict | None:
        """Livret d'un examen DICOM (StudyInstanceUID) ou, a defaut d'images DICOM,
        d'une demande BMVie (cle « ris:<id> ») a laquelle les films ont ete ranges."""
        if not uid.startswith("ris:"):
            return self.examen(uid)
        d = self.demande(uid[4:])
        if not d:
            return None
        return {"study_uid": uid, "ris_id": d["id"], "patient_nom": d.get("nom"), "naissance": d.get("naissance"),
                "sexe": d.get("sexe"), "type_examen": d.get("libelle"), "description": d.get("libelle"),
                "date_examen": (d.get("date") or "")[:10].replace("-", ""), "reception": "terminee",
                "source": "bmvie"}

    def demande(self, ident: str | None) -> dict | None:
        if not ident:
            return None
        r = self.cx.execute("SELECT * FROM demandes WHERE id=?", (ident,)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["actes"] = json.loads(d["actes"] or "[]") if isinstance(d["actes"], str) else (d["actes"] or [])
        return d

    # -- demandes du RIS BMVie ------------------------------------------------
    def enregistrer_demande(self, d) -> None:
        with self.verrou:
            self.cx.execute(
                "INSERT INTO demandes(id,date,patient_bmvie,nom,naissance,sexe,libelle,actes,maj,numero,adresse_par) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET date=excluded.date, "
                "numero=excluded.numero, adresse_par=excluded.adresse_par, "
                "patient_bmvie=excluded.patient_bmvie, nom=excluded.nom, naissance=excluded.naissance, "
                "sexe=excluded.sexe, libelle=excluded.libelle, actes=excluded.actes, maj=excluded.maj",
                (d.id, d.date, d.patient_bmvie, d.nom, d.naissance, d.sexe, d.libelle,
                 json.dumps(d.actes, ensure_ascii=False), maintenant(), d.numero, d.adresse_par))

    def sauvegarder(self, dossier: Path, garder: int = 30) -> Path | None:
        """Copie coherente de la base (une par jour), les `garder` plus recentes sont conservees."""
        from datetime import date as _date
        dossier.mkdir(parents=True, exist_ok=True)
        cible = dossier / f"filming_{_date.today():%Y-%m-%d}.sqlite"
        if cible.exists():
            return None
        dest = sqlite3.connect(cible)
        try:
            with self.verrou:
                self.cx.backup(dest)
        finally:
            dest.close()
        for vieux in sorted(dossier.glob("filming_*.sqlite"))[:-garder]:
            vieux.unlink()
        return cible

    def demandes(self, jours: int = 3) -> list[dict]:
        rs = self.cx.execute("SELECT * FROM demandes WHERE date >= date('now', ?) ORDER BY date",
                             (f"-{jours} days",))
        out = []
        for r in rs:
            d = dict(r)
            d["actes"] = json.loads(d["actes"] or "[]")
            out.append(d)
        return out

    def lier_examen_demande(self, study_uid: str, d: dict | None, motif: str) -> None:
        with self.verrou:
            self.cx.execute("UPDATE examens SET ris_id=?, type_examen=?, ris_motif=? WHERE study_uid=?",
                            (d["id"] if d else None, d["libelle"] if d else None, motif or None, study_uid))

    def lier_film_demande(self, ident: str, ris_id: str | None) -> None:
        with self.verrou:
            self.cx.execute("UPDATE films SET ris_id=? WHERE id=?", (ris_id, ident))

    # -- films recus du scanner (impression virtuelle) ----------------------
    def films_a_traiter(self) -> list[dict]:
        return [dict(r) for r in self.cx.execute(
            "SELECT * FROM films WHERE (lu_le IS NULL OR study_uid IS NULL) "
            "AND (corbeille IS NULL OR ris_id IS NOT NULL) ORDER BY recu_le")]  # supprime de « A classer » : on n'y touche plus

    def enregistrer_lecture(self, ident: str, nom: str | None, naissance: str | None, etat: str) -> None:
        with self.verrou:
            self.cx.execute("UPDATE films SET nom_lu=?, naissance_lu=?, lecture=?, lu_le=? WHERE id=?",
                            (nom, naissance, etat, maintenant(), ident))

    def proposer_film(self, ident: str, uid: str | None, niveau: str | None, motif: str) -> None:
        with self.verrou:
            self.cx.execute("UPDATE films SET propose_uid=?, propose_niveau=?, propose_motif=? WHERE id=?",
                            (uid, niveau, motif, ident))

    def ajouter_film(self, f: dict) -> None:
        cols = list(f)
        with self.verrou:
            self.cx.execute(f"INSERT INTO films({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                            [f[c] for c in cols])

    def films(self, limite: int = 200) -> list[dict]:
        return [dict(r) for r in self.cx.execute(
            "SELECT rowid AS ordre, * FROM films ORDER BY rowid DESC LIMIT ?", (limite,))]

    def impressions(self, study_uid: str | None = None, depuis: str | None = None) -> list[dict]:
        """Livrets imprimes (journal), du plus recent au plus ancien."""
        sql = "SELECT horodatage, utilisateur, study_uid, detail FROM journal WHERE action='impression_livret'"
        args = []
        if study_uid:
            sql += " AND study_uid=?"; args.append(study_uid)
        if depuis:
            sql += " AND horodatage>=?"; args.append(depuis)
        return [dict(r) for r in self.cx.execute(sql + " ORDER BY id DESC", args)]

    def regler_films_livret(self, films: list[dict]) -> None:
        """films : [{id, exclu, reglages}] dans l'ordre voulu pour le livret."""
        with self.transaction():
            for rang, f in enumerate(films):
                self.cx.execute("UPDATE films SET livret_rang=?, livret_exclu=?, reglages=? WHERE id=?",
                                (rang, 1 if f.get("exclu") else 0,
                                 json.dumps(f.get("reglages") or {}) if f.get("reglages") else None, f["id"]))

    def regler_film(self, ident: str, reglages: dict | None) -> None:
        with self.verrou:
            self.cx.execute("UPDATE films SET reglages=? WHERE id=?",
                            (json.dumps(reglages) if reglages else None, ident))

    def regler_images(self, images: list[tuple[str, dict | None]]) -> None:
        """images : [(ref, reglages)], ref = "f:<film>" ou "a:<image ajoutee>". Tout ou rien."""
        with self.transaction():
            for ref, reglages in images:
                table, ident = ("films", ref[2:]) if ref.startswith("f:") else ("ajouts", int(ref[2:]))
                self.cx.execute(f"UPDATE {table} SET reglages=? WHERE id=?",
                                (json.dumps(reglages) if reglages else None, ident))

    def corbeille(self, table: str, ident, utilisateur: str | None, restaurer: bool = False) -> None:
        """Met un film, une image Myrian ou un examen a la corbeille (ou l'en sort). Rien n'est efface."""
        if table not in ("films", "ajouts", "examens"):
            raise ValueError(table)
        cle = "study_uid" if table == "examens" else "id"
        with self.verrou:
            self.cx.execute(f"UPDATE {table} SET corbeille=?, corbeille_par=? WHERE {cle}=?",
                            (None if restaurer else datetime.now().isoformat(timespec="seconds"),
                             None if restaurer else (utilisateur or None), ident))

    def regler_ajout(self, ident: int, fenetre: str | None, reglages: dict | None) -> None:
        with self.verrou:
            self.cx.execute("UPDATE ajouts SET fenetre=?, reglages=? WHERE id=?",
                            (fenetre or None, json.dumps(reglages) if reglages else None, ident))

    # -- images ajoutees (Myrian) ----------------------------------------------
    def ajouter_images(self, study_uid: str, images: list[dict]) -> int:
        """Ajoute les nouvelles images (une image deja connue n'est pas dupliquee). Renvoie le nombre ajoute."""
        n = 0
        with self.verrou:
            for im in images:
                c = self.cx.execute(
                    "INSERT OR IGNORE INTO ajouts(study_uid,instance_id,source,recu_le) VALUES (?,?,?,?)",
                    (study_uid, im["instance_id"], im.get("source"), maintenant()))
                n += c.rowcount
            if n:  # examen supprime qui recoit de nouvelles images : il revient a l'ecran
                self.cx.execute("UPDATE examens SET corbeille=NULL, corbeille_par=NULL WHERE study_uid=?", (study_uid,))
        return n

    def ajouts(self, study_uid: str) -> list[dict]:
        return [dict(r) for r in self.cx.execute(
            "SELECT * FROM ajouts WHERE study_uid=? ORDER BY rang IS NULL, rang, id", (study_uid,))]

    def ajouts_recus(self, jour: str) -> list[dict]:
        """Images Myrian recues ce jour (AAAA-MM-JJ), hors corbeille."""
        return [dict(r) for r in self.cx.execute(
            "SELECT * FROM ajouts WHERE substr(recu_le,1,10)=? AND corbeille IS NULL", (jour,))]

    def ajout(self, ident: int) -> dict | None:
        r = self.cx.execute("SELECT * FROM ajouts WHERE id=?", (ident,)).fetchone()
        return dict(r) if r else None

    def regler_ajouts(self, images: list[dict]) -> None:
        """images : [{id, exclu, fenetre, reglages}] dans l'ordre voulu."""
        with self.transaction():
            for rang, im in enumerate(images):
                rg = im.get("reglages")
                self.cx.execute("UPDATE ajouts SET rang=?, exclu=?, fenetre=?, reglages=? WHERE id=?",
                                (rang, 1 if im.get("exclu") else 0, im.get("fenetre") or None,
                                 json.dumps(rg) if rg else None, int(im["id"])))

    def film(self, ident: str) -> dict | None:
        r = self.cx.execute("SELECT * FROM films WHERE id=?", (ident,)).fetchone()
        return dict(r) if r else None

    def rattacher_film(self, ident: str, study_uid: str | None, utilisateur: str,
                       classement: str | None = None) -> None:
        classement = classement or ("manuel" if study_uid else "detache")
        with self.transaction():
            self.cx.execute("UPDATE films SET study_uid=?, rattache_par=?, classement=? WHERE id=?",
                            (study_uid, utilisateur if study_uid else None, classement, ident))
            if not study_uid:  # detache = vraiment libre, pas range dans l'ancien dossier BMVie
                self.cx.execute("UPDATE films SET ris_id=NULL WHERE id=?", (ident,))

    def ranger_film(self, ident: str, ris_id: str, utilisateur: str) -> None:
        """Range un film a la main dans le dossier d'une demande BMVie (examen pas encore recu)."""
        with self.verrou:
            self.cx.execute("UPDATE films SET study_uid=NULL, ris_id=?, rattache_par=?, classement='manuel' "
                            "WHERE id=?", (ris_id, utilisateur, ident))

    def transferer_dossier(self, ris_id: str, study_uid: str) -> None:
        """L'examen d'une demande est arrive : le compte rendu et la composition deja prepares
        dans le dossier BMVie le suivent (jamais par-dessus ceux de l'examen)."""
        de = f"ris:{ris_id}"
        with self.transaction():
            if not self.cx.execute("SELECT 1 FROM comptes_rendus WHERE study_uid=?", (study_uid,)).fetchone():
                self.cx.execute("UPDATE comptes_rendus SET study_uid=? WHERE study_uid=?", (study_uid, de))
            self.cx.execute("INSERT OR IGNORE INTO etat SELECT ?, valeur FROM etat WHERE cle=?",
                            (f"composition:{study_uid}", f"composition:{de}"))
            self.cx.execute("DELETE FROM etat WHERE cle=?", (f"composition:{de}",))

    def retirer_copie_bmvie(self, study_uid: str) -> str:
        """Examen relie a une autre demande : la copie du compte rendu BMVie de l'ancienne ne doit pas
        rester. Un texte modifie ici ou valide est garde. -> aucun | retire | garde"""
        with self.verrou:
            a = self.cx.execute("SELECT * FROM comptes_rendus WHERE study_uid=?", (study_uid,)).fetchone()
            if not a:
                return "aucun"
            if a["source"] != "bmvie" or a["statut"] == "valide" or empreinte_cr(dict(a)) != a["bmvie_empreinte"]:
                return "garde"
            self.cx.execute("DELETE FROM comptes_rendus WHERE study_uid=?", (study_uid,))
            return "retire"

    def nb_ajouts(self) -> dict[str, int]:
        return {r["study_uid"]: r["n"] for r in self.cx.execute(
            "SELECT study_uid, COUNT(*) n FROM ajouts WHERE corbeille IS NULL GROUP BY study_uid")}

    # -- planches -----------------------------------------------------------
    def lire_planches(self, study_uid: str) -> dict | None:
        r = self.cx.execute("SELECT * FROM planches WHERE study_uid=?", (study_uid,)).fetchone()
        if not r:
            return None
        d = json.loads(r["contenu"])
        d["version"] = r["version"]
        return d

    def ecrire_planches(self, study_uid: str, contenu: dict) -> int:
        c = {k: v for k, v in contenu.items() if k != "version"}
        with self.verrou:
            r = self.cx.execute("SELECT version FROM planches WHERE study_uid=?", (study_uid,)).fetchone()
            version = (r["version"] + 1) if r else 1
            self.cx.execute("INSERT OR REPLACE INTO planches VALUES (?,?,?,?)",
                            (study_uid, json.dumps(c, ensure_ascii=False), version, maintenant()))
        return version

    def examen(self, study_uid: str) -> dict | None:
        r = self.cx.execute("SELECT * FROM examens WHERE study_uid=?", (study_uid,)).fetchone()
        return self._examen(r) if r else None

    def examens(self, limite: int = 200) -> list[dict]:
        rs = self.cx.execute(
            "SELECT * FROM examens ORDER BY COALESCE(premiere_image, maj) DESC LIMIT ?", (limite,))
        return [self._examen(r) for r in rs]

    def _examen(self, r: sqlite3.Row) -> dict:
        e = dict(r)
        e["alertes"] = json.loads(e["alertes"] or "[]")
        e["series"] = [
            {**dict(s), "motifs": json.loads(s["motifs"] or "[]")}
            for s in self.cx.execute(
                "SELECT * FROM series WHERE study_uid=? ORDER BY numero", (e["study_uid"],))
        ]
        return e

    def noms_pour_id(self, patient_id: str, sauf_study: str) -> list[str]:
        rs = self.cx.execute(
            "SELECT patient_nom FROM examens WHERE patient_id=? AND study_uid<>?",
            (patient_id, sauf_study))
        return [r["patient_nom"] or "" for r in rs]

    def examens_avec_id(self, patient_id: str) -> list[str]:
        return [r["study_uid"] for r in self.cx.execute(
            "SELECT study_uid FROM examens WHERE patient_id=?", (patient_id,))]
