"""Mise a jour du programme sur le PC manip (appele par installation/mettre_a_jour.ps1).

    python outils/maj.py controler  <source> <cible>              ne modifie rien ; code 1 = ne pas mettre a jour
    python outils/maj.py appliquer  <source> <cible>              sauvegarde, copie, complete la configuration
    python outils/maj.py restaurer  <cible>                       remet la derniere sauvegarde du programme
    python outils/maj.py marquer    <dossier>                     ecrit VERSION.json (paquet d'installation)
    python outils/maj.py empreinte  <dossier>                     version et empreinte

Ne touche JAMAIS a : data/, runtime/, config/secret.toml, config/bmvie.ini, config/livret/,
vendor/, python/, orthanc/. config/filming.toml est complete (cles manquantes), jamais remplace.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sqlite3
import sys
import tempfile
import tomllib
from datetime import datetime
from pathlib import Path

DOSSIERS = ("filming", "outils", "scripts", "installation")
FICHIERS = ("METTRE_A_JOUR.cmd", "VERIFIER.cmd", "README.md", "pyproject.toml")
# Fichiers que le radiologue / le manipulateur peut avoir modifies sur ce PC.
PERSONNALISABLES = ("config/modeles.toml", "config/lexique_medical.txt")
INDISPENSABLES = (
    "filming/__init__.py", "filming/main.py", "filming/db.py", "filming/composition.py", "filming/impression.py",
    "filming/static/index.html", "filming/static/commun.js", "filming/static/compte_rendu.js", "scripts/lancer_app.ps1",
    "scripts/lancer_orthanc.ps1", "scripts/lancer_impression.ps1", "outils/ocr.ps1", "outils/essai.py",
    "installation/mettre_a_jour.ps1", "installation/services.ps1", "config/filming.toml", *PERSONNALISABLES)
SAUVEGARDES = "sauvegardes_programme"
NB_SAUVEGARDES = 5
# Valeurs propres au PC de developpement : remplacees si jamais la cle manque sur le PC manip.
PROPRES_AU_PC = {("orthanc", "executable"): '"orthanc/Orthanc.exe"',
                 ("bmvie", "fichier_identifiants"): '"config/bmvie.ini"'}


# ---------------------------------------------------------------- fichiers et empreinte
def fichiers_programme(racine: Path) -> list[str]:
    r = [f for f in FICHIERS if (racine / f).is_file()]
    for d in DOSSIERS:
        for f in (racine / d).rglob("*"):
            if f.is_file() and "__pycache__" not in f.parts and f.suffix not in (".pyc", ".ico"):
                r.append(f.relative_to(racine).as_posix())
    return sorted(r)


def _somme(f: Path) -> str:
    """Independante des fins de ligne (GitHub et Windows ne les ecrivent pas pareil)."""
    return hashlib.sha256(f.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def sommes(racine: Path) -> dict[str, str]:
    return {f: _somme(racine / f) for f in fichiers_programme(racine)}


def empreinte(s: dict[str, str]) -> str:
    return hashlib.sha256("\n".join(f"{k} {v}" for k, v in sorted(s.items())).encode()).hexdigest()[:10]


def version_de(racine: Path) -> str:
    try:
        m = re.search(r'^VERSION = "(.+?)"', (racine / "filming/__init__.py").read_text(encoding="utf-8"), re.M)
    except OSError:
        m = None
    return m.group(1) if m else "ancienne (sans numero)"


# ---------------------------------------------------------------- configuration
def _sections(texte: str) -> list[tuple[str | None, list[str]]]:
    """[(nom de section, lignes)] ; la premiere partie (avant toute section) a pour nom None."""
    parts: list[tuple[str | None, list[str]]] = [(None, [])]
    for l in texte.splitlines():
        m = re.match(r"^\s*\[([^\[\]]+)\]\s*(#.*)?$", l)
        if m:
            parts.append((m.group(1).strip(), [l]))
        else:
            parts[-1][1].append(l)
    return parts


def _vide(v) -> bool:
    return isinstance(v, str) and v.strip().upper() in ("", "A_RELEVER")


def fusionner_config(ancien: str, nouveau: str) -> tuple[str, list[str]]:
    """Complete la configuration de ce PC avec les cles qui n'existaient pas encore.

    Une valeur deja reglee sur ce PC n'est jamais changee. Une valeur vide ou A_RELEVER est
    remplie si la nouvelle version la connait. Renvoie (texte, cles ajoutees)."""
    a, n = tomllib.loads(ancien), tomllib.loads(nouveau)
    parts, neuves, ajouts = _sections(ancien), dict(_sections(nouveau)[1:]), []

    def ligne_de(section: str, cle: str) -> str:
        if (section, cle) in PROPRES_AU_PC:
            return f"{cle} = {PROPRES_AU_PC[section, cle]}"
        return next(l for l in neuves[section] if re.match(rf"^\s*{re.escape(cle)}\s*=", l))

    for section, valeurs in n.items():
        if not isinstance(valeurs, dict):
            continue
        if section not in a:
            bloc = list(neuves[section])
            for i, l in enumerate(bloc):
                m = re.match(r"^\s*(\w+)\s*=", l)
                if m:
                    bloc[i] = ligne_de(section, m.group(1))
            while bloc and not bloc[-1].strip():
                bloc.pop()
            if parts[-1][1] and parts[-1][1][-1].strip():
                parts[-1][1].append("")
            parts.append((section, bloc))
            ajouts.append(f"[{section}]")
            continue
        lignes = next(ls for nom, ls in parts if nom == section)
        for cle, v in valeurs.items():
            if cle not in a[section]:
                fin = len(lignes)
                while fin > 1 and not lignes[fin - 1].strip():
                    fin -= 1
                lignes.insert(fin, ligne_de(section, cle))
                ajouts.append(f"{section}.{cle}")
            elif _vide(a[section][cle]) and not _vide(v) and (section, cle) not in PROPRES_AU_PC:
                i = next(i for i, l in enumerate(lignes) if re.match(rf"^\s*{re.escape(cle)}\s*=", l))
                lignes[i] = ligne_de(section, cle)
                ajouts.append(f"{section}.{cle}")
    texte = "\n".join(l for _, ls in parts for l in ls).rstrip("\n") + "\n"
    f = tomllib.loads(texte)  # leve une erreur si le resultat est invalide
    for section, valeurs in a.items():  # garantie : aucune valeur reglee n'a change
        for cle, v in (valeurs.items() if isinstance(valeurs, dict) else ()):
            if not _vide(v) and f[section][cle] != v:
                raise ValueError(f"fusion de la configuration : {section}.{cle} aurait change")
    return texte, ajouts


def _lire(f: Path) -> str:
    return f.read_text(encoding="utf-8-sig")


# ---------------------------------------------------------------- controle avant mise a jour
def controler(source: Path, cible: Path) -> int:
    ko = 0

    def res(ok: bool, texte: str, detail: str = ""):
        nonlocal ko
        print(f"  [{' OK ' if ok else ' KO '}] {texte}" + (f"\n         -> {detail}" if detail and not ok else ""))
        ko += not ok

    manquants = [f for f in INDISPENSABLES if not (source / f).is_file()]
    res(not manquants, "Nouvelle version complete", "absents : " + ", ".join(manquants[:5]))
    absents = [f for f in ("python/python.exe", "config/filming.toml", "vendor/grammalecte/__init__.py",
                           "config/livret/couverture.jpg", "config/livret/dos.jpg") if not (cible / f).is_file()]
    res(not absents, "Installation actuelle utilisable",
        "absents : " + ", ".join(absents) + " : refaire l'installation complete (INSTALLER.cmd, cle USB)")
    if ko:
        return 1

    erreurs = []
    for f in [*source.glob("filming/*.py"), *source.glob("outils/*.py"), *source.glob("installation/*.py")]:
        try:
            compile(f.read_text(encoding="utf-8"), str(f), "exec")
        except (SyntaxError, UnicodeError) as exc:
            erreurs.append(f"{f.name} : {exc}")
    res(not erreurs, "Programme lisible", "; ".join(erreurs))
    libre = shutil.disk_usage(cible).free / 1e9
    res(libre > 2, f"Espace disque ({libre:.0f} Go libres)", "liberer au moins 2 Go")

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        try:
            texte, ajouts = fusionner_config(_lire(cible / "config/filming.toml"), _lire(source / "config/filming.toml"))
            (tmp / "filming.toml").write_text(texte, encoding="utf-8")
            res(True, "Configuration compatible" + (f" (sera completee : {', '.join(ajouts)})" if ajouts else ""))
        except Exception as exc:
            res(False, "Configuration compatible", f"config/filming.toml illisible : {exc}")
            return 1
        try:
            base = cible / "data/filming.sqlite"
            if base.exists():
                copier_base(base, tmp / "essai.sqlite")
            sys.path[:0] = [str(source), str(cible / "vendor")]
            from outils.essai import essai_complet
            essai_complet(tmp / "filming.toml", tmp, cible / "config/livret")
            res(True, "Essai de la nouvelle version sur une COPIE des donnees (base, compte rendu, livret A3)")
        except ModuleNotFoundError as exc:
            res(False, "Essai de la nouvelle version", f"module Python absent sur ce PC : {exc.name} "
                "(faire la mise a jour complete avec INSTALLER.cmd)")
        except Exception as exc:
            res(False, "Essai de la nouvelle version", f"{type(exc).__name__} : {exc}")
    return 1 if ko else 0


def copier_base(de: Path, vers: Path) -> None:
    """Copie coherente meme si le programme ecrit dedans."""
    s, d = sqlite3.connect(de, timeout=20), sqlite3.connect(vers)
    try:
        s.backup(d)
        if d.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("base de donnees endommagee")
    finally:
        s.close(), d.close()


# ---------------------------------------------------------------- application et retour arriere
def _copier(de: Path, vers: Path) -> None:
    vers.parent.mkdir(parents=True, exist_ok=True)
    prov = vers.with_name(vers.name + ".maj")
    shutil.copyfile(de, prov)
    prov.replace(vers)  # jamais de fichier a moitie ecrit


def appliquer(source: Path, cible: Path) -> int:
    precedent = {}
    if (cible / "VERSION.json").is_file():
        precedent = json.loads(_lire(cible / "VERSION.json"))

    sauvegarde = cible / SAUVEGARDES / datetime.now().strftime("%Y-%m-%d_%Hh%Mm%S")
    sauvegarde.mkdir(parents=True)
    # Ni bmvie.ini ni secret.toml : la mise a jour n'y touche pas, inutile de les recopier.
    for f in [*fichiers_programme(cible), "config/filming.toml", *PERSONNALISABLES, "VERSION.json"]:
        if (cible / f).is_file():
            (sauvegarde / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(cible / f, sauvegarde / f)
    if (cible / "data/filming.sqlite").exists():
        copier_base(cible / "data/filming.sqlite", sauvegarde / "filming.sqlite")
    (sauvegarde / "COMPLETE").write_text("ok", encoding="ascii")
    print(f"  Sauvegarde : {sauvegarde}")

    texte, ajouts = fusionner_config(_lire(cible / "config/filming.toml"), _lire(source / "config/filming.toml"))
    neufs = sommes(source)
    for f in neufs:
        _copier(source / f, cible / f)
    _retirer_en_trop(cible, set(neufs))

    perso = {}
    for f in PERSONNALISABLES:
        neuf, local = _somme(source / f), _somme(cible / f) if (cible / f).is_file() else None
        perso[f] = neuf
        if local in (None, neuf, precedent.get("personnalisables", {}).get(f)):
            _copier(source / f, cible / f)  # jamais modifie sur ce PC
        else:
            _copier(source / f, cible / (f + ".nouveau"))
            print(f"  {f} a ete modifie sur ce PC : votre version est gardee (la nouvelle : {f}.nouveau)")
    prov = cible / "config/filming.toml.maj"
    prov.write_text(texte, encoding="utf-8")
    prov.replace(cible / "config/filming.toml")
    print("  Configuration : " + (f"ajoute {', '.join(ajouts)}" if ajouts else "inchangee"))

    ecarts = [f for f, s in neufs.items() if _somme(cible / f) != s]
    if ecarts:
        print("  ERREUR de copie : " + ", ".join(ecarts))
        return 1
    ecrire_version(source, cible, neufs, perso)
    for vieille in sorted(p for p in (cible / SAUVEGARDES).iterdir() if p.is_dir())[:-NB_SAUVEGARDES]:
        shutil.rmtree(vieille, ignore_errors=True)
    print(f"  {len(neufs)} fichiers installes, verifies un par un.")
    return 0


def ecrire_version(source: Path, cible: Path, fichiers: dict, perso: dict) -> None:
    (cible / "VERSION.json").write_text(json.dumps(
        {"version": version_de(source), "empreinte": empreinte(fichiers),
         "date": datetime.now().isoformat(timespec="minutes"),
         "fichiers": fichiers, "personnalisables": perso}, indent=1), encoding="utf-8")


def _retirer_en_trop(cible: Path, voulus: set[str]) -> None:
    """Dans filming/ seulement : retire les fichiers d'une autre version et les caches Python."""
    for c in list((cible / "filming").rglob("__pycache__")):
        shutil.rmtree(c, ignore_errors=True)
    for f in fichiers_programme(cible):
        if f.startswith("filming/") and f not in voulus:
            (cible / f).unlink()


def restaurer(cible: Path) -> int:
    dossiers = sorted(p for p in (cible / SAUVEGARDES).glob("*") if (p / "COMPLETE").is_file())
    if not dossiers:
        print("  Aucune sauvegarde du programme.")
        return 1
    s = dossiers[-1]
    # La base n'est PAS remise : elle reste lisible par l'ancienne version et peut contenir du nouveau.
    voulus = [f.relative_to(s).as_posix() for f in s.rglob("*") if f.is_file()
              and f.name not in ("COMPLETE", "filming.sqlite")]
    for f in voulus:
        _copier(s / f, cible / f)
    _retirer_en_trop(cible, set(voulus))
    if "VERSION.json" not in voulus:
        (cible / "VERSION.json").unlink(missing_ok=True)
    print(f"  Version precedente remise ({s.name}).")
    return 0


def main(a: list[str]) -> int:
    if len(a) == 3 and a[0] in ("controler", "appliquer"):
        return {"controler": controler, "appliquer": appliquer}[a[0]](Path(a[1]).resolve(), Path(a[2]).resolve())
    if len(a) == 2 and a[0] == "restaurer":
        return restaurer(Path(a[1]).resolve())
    if len(a) == 2 and a[0] == "marquer":
        r = Path(a[1]).resolve()
        ecrire_version(r, r, sommes(r), {f: _somme(r / f) for f in PERSONNALISABLES})
        return 0
    if len(a) == 2 and a[0] == "empreinte":
        r = Path(a[1]).resolve()
        print(version_de(r), empreinte(sommes(r)))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
