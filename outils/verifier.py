"""Verification complete du poste. Ne modifie rien, n'imprime rien, n'envoie rien au scanner.

    python outils/verifier.py [--rapport fichier.txt]

Le rapport ne contient ni nom de patient ni mot de passe : il peut etre envoye pour aide.
Code de sortie = nombre de points a corriger.
"""
from __future__ import annotations

import json
import logging
import os
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))

COULEURS = {" OK ": "\033[92m", " KO ": "\033[91m", " !! ": "\033[93m"}
lignes: list[str] = []
compte = {" OK ": 0, " KO ": 0, " !! ": 0}


def dire(t: str = "") -> None:
    lignes.append(t)
    print(t, flush=True)


def titre(t: str) -> None:
    dire(f"\n--- {t} ---")


def res(ok, texte: str, aide: str = "", grave: bool = True) -> bool:
    e = " OK " if ok else (" KO " if grave else " !! ")
    compte[e] += 1
    ligne = f"[{e}] {texte}"
    lignes.append(ligne)
    print(f"{COULEURS[e]}{ligne}\033[0m" if sys.stdout.isatty() else ligne, flush=True)
    if not ok and aide:
        dire(f"         -> {aide}")
    return bool(ok)


def essayer(texte: str, f, aide: str = "", grave: bool = True):
    """Lance un controle : une erreur imprevue devient un [ KO ], jamais un arret de la verification."""
    try:
        r = f()
        res(True, texte + (f" ({r})" if isinstance(r, str) else ""))
        return r
    except Exception as exc:
        res(False, texte, f"{type(exc).__name__} : {str(exc)[:200]}" + (f". {aide}" if aide else ""), grave)
        return None


def ouvert(ip: str, port: int, delai: float = 2.0) -> bool:
    try:
        with socket.create_connection((ip, port), delai):
            return True
    except OSError:
        return False


def ping(ip: str) -> bool:
    r = subprocess.run(["ping", "-n", "2", "-w", "1000", ip], capture_output=True)
    return b"TTL=" in r.stdout.upper()


def ps(commande: str):
    """Resultat JSON d'une commande PowerShell (toujours une liste)."""
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                        "[Console]::OutputEncoding=[Text.Encoding]::UTF8; $ErrorActionPreference='SilentlyContinue'; "
                        f"ConvertTo-Json -Compress -Depth 3 -InputObject @({commande})"],
                       capture_output=True, timeout=60)
    t = r.stdout.decode("utf-8", "replace").strip()
    return json.loads(t) if t else []


def main() -> int:
    if sys.platform == "win32":
        os.system("")  # active les couleurs de la console
    try:
        from filming import version_installee
    except ImportError:  # version d'avant decembre 2026 (apres un retour arriere)
        def version_installee():
            return {"version": "ancienne (sans numero)", "empreinte": None, "date": None}
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("pynetdicom").setLevel(logging.ERROR)
    v = version_installee()
    dire("=== VERIFICATION FILMING CT VITALIFE ===")
    dire(f"Date    : {datetime.now():%d/%m/%Y %H:%M}   Ordinateur : {socket.gethostname()}")
    dire(f"Dossier : {RACINE}")
    dire(f"Version : {v['version']}" + (f" ({v['empreinte']}, installee le {v['date']})" if v["empreinte"] else ""))

    titre("Programme")
    if v["empreinte"]:
        from outils.maj import _somme
        attendu = json.loads((RACINE / "VERSION.json").read_text(encoding="utf-8"))["fichiers"]
        abimes = [f for f, s in attendu.items() if not (RACINE / f).is_file() or _somme(RACINE / f) != s]
        res(not abimes, f"Fichiers du programme intacts ({len(attendu)})",
            "modifies ou absents : " + ", ".join(abimes[:6]) + ". Relancer METTRE_A_JOUR.cmd")
    from filming import config
    cfg = essayer("Configuration lisible", config.charger, "Corriger config\\filming.toml")
    if cfg is None:
        return fin()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        def essai():
            from outils.essai import essai_complet
            return f"{essai_complet(RACINE / 'config' / 'filming.toml', Path(tmp))} pages"
        essayer("Essai complet avec un patient fictif : compte rendu + livret A3", essai)

        def ocr():
            from PIL import Image, ImageDraw, ImageFont
            from filming import lecture
            im = Image.new("RGB", (900, 160), "black")
            ImageDraw.Draw(im).text((30, 40), "TEST FILMING 01/02/1990", fill="white",
                                    font=ImageFont.truetype("arial.ttf", 48))
            f = Path(tmp) / "ocr.png"
            im.save(f)
            lu = " ".join(l["texte"] for l in lecture.ocr(f)).upper()
            if "FILMING" not in lu:
                raise RuntimeError("texte non reconnu")
        essayer("Lecture du nom sur les films (OCR Windows)", ocr,
                "Parametres Windows > Heure et langue > Langue : ajouter Francais avec reconnaissance de texte")

        def correcteur():
            from filming.correcteur import Correcteur
            if not Correcteur(Path(tmp) / "aucun.txt").verifier("Les images montre une hernie."):
                raise RuntimeError("aucune faute signalee")
        essayer("Correcteur du compte rendu", correcteur, "dossier vendor absent : installation complete", grave=False)

    titre("Donnees")

    def base():
        cx = sqlite3.connect(f"file:{cfg.base_sqlite.as_posix()}?mode=ro", uri=True, timeout=10)
        try:
            if cx.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise RuntimeError("base endommagee : restaurer data\\sauvegardes")
            n = [cx.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("examens", "films", "ajouts")]
        finally:
            cx.close()
        return f"{n[0]} examens, {n[1]} films, {n[2]} images Myrian"
    essayer("Base de donnees", base)

    def ecriture():
        f = cfg.base_sqlite.parent / "essai_ecriture.tmp"
        f.write_text("ok")
        f.unlink()
    essayer("Ecriture dans le dossier des donnees", ecriture)
    from filming.disque import etat_disque
    d = etat_disque(cfg)
    res(d["niveau"] not in ("alerte", "refus"), f"Espace disque : {d['libre_go']} Go libres",
        "liberer de la place : sous le seuil, les images du scanner sont refusees", grave=d["niveau"] == "refus")

    titre("Services")
    from filming.orthanc import Orthanc
    res(Orthanc(cfg, timeout=8).disponible(), f"Reception des images (port {cfg.port_dicom})",
        "Double-clic sur « Demarrer Filming »")

    def echo():
        from pynetdicom import AE
        ae = AE(ae_title=cfg.scanner_aet or "VERIF")
        ae.acse_timeout = ae.dimse_timeout = ae.network_timeout = ae.connection_timeout = 8
        ae.add_requested_context("1.2.840.10008.1.1")
        a = ae.associate("127.0.0.1", cfg.port_dicom, ae_title=cfg.aet)
        if not a.is_established:
            raise RuntimeError("connexion DICOM refusee")
        s = a.send_c_echo()
        a.release()
        if not s or s.Status != 0:
            raise RuntimeError("pas de reponse")
    if cfg.scanner_aet and cfg.scanner_ip:
        res(ouvert("127.0.0.1", cfg.port_dicom), "Port DICOM ouvert (echo reserve au scanner)")
    else:
        essayer(f"Echo DICOM vers {cfg.aet}", echo)
    res(ouvert("127.0.0.1", cfg.port_impression), f"Reception des films (port {cfg.port_impression})",
        "Double-clic sur « Demarrer Filming »")

    def application():
        import httpx
        r = httpx.get(f"http://127.0.0.1:{cfg.port_web}/api/etat", timeout=15)
        r.raise_for_status()
        e = r.json()
        if v["empreinte"] and (e.get("version") or {}).get("empreinte") != v["empreinte"]:
            raise RuntimeError("l'ancienne version tourne encore : « Arreter Filming » puis « Demarrer Filming »")
        return f"http://127.0.0.1:{cfg.port_web}"
    essayer("Application web", application, "Double-clic sur « Demarrer Filming »")
    if v["empreinte"]:
        t = ps("Get-ScheduledTask -TaskName 'Vitalife Filming*' | ForEach-Object { [string]$_.State }")
        res(len(t) >= 3 and "Disabled" not in t, f"Demarrage automatique ({len(t)} taches)",
            "Relancer METTRE_A_JOUR.cmd")

    titre("Reseau")
    ips = [i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    dire(f"Adresse(s) de ce PC : {', '.join(ips)}")
    ip_pc = re.search(r'\[pc_manip\][^\[]*?^\s*ip\s*=\s*"([\d.]+)"',
                      (RACINE / "config/filming.toml").read_text(encoding="utf-8-sig"), re.M | re.S)
    if ip_pc:
        res(ip_pc.group(1) in ips, f"Adresse connue du scanner et de Myrian : {ip_pc.group(1)}",
            "l'adresse de ce PC a change : le scanner n'enverra plus rien. Remettre cette adresse")
    if res(bool(cfg.scanner_ip), "Adresse du scanner renseignee", "installation\\configurer.ps1"):
        res(ping(cfg.scanner_ip), f"Scanner {cfg.scanner_ip} joignable", "scanner eteint, cable, ou ping bloque", False)
    if res(bool(cfg.myrian_ip), "Adresse de Myrian renseignee", "[myrian] ip dans config\\filming.toml", False):
        res(ping(cfg.myrian_ip), f"Myrian {cfg.myrian_ip} joignable", "poste eteint ou ping bloque", False)
    if v["empreinte"]:
        regles = ps("Get-NetFirewallRule -DisplayName 'Vitalife filming*' | Where-Object { $_.Enabled -eq 'True' } | "
                    "ForEach-Object { [string]($_ | Get-NetFirewallAddressFilter).RemoteAddress }")
        res(cfg.scanner_ip in regles, "Pare-feu ouvert pour le scanner", "Relancer METTRE_A_JOUR.cmd")
        if cfg.myrian_ip:
            res(cfg.myrian_ip in regles, "Pare-feu ouvert pour Myrian", "Relancer METTRE_A_JOUR.cmd")

    titre("BMVie (lecture seule)")
    if cfg.bmvie_identifiants and cfg.bmvie_identifiants.exists():
        r = subprocess.run([sys.executable, str(RACINE / "installation" / "tester_bmvie.py")], capture_output=True)
        t = (r.stdout.decode("utf-8", "replace").strip().splitlines() or ["aucune reponse"])[-1]
        res(t.startswith("OK"), "Connexion a BMVie", t + " (installation\\configurer.ps1 pour ressaisir)")
    else:
        res(False, "Identifiants BMVie", "installation\\configurer.ps1")

    titre("Imprimante")

    def imprimante():
        from filming import imprimante as imp
        return f"{cfg.imprimante}, {imp.etat(cfg.imprimante)['travaux']} travail(s) en attente"
    essayer("File d'impression", imprimante, "installation\\configurer.ps1")
    port = ps(f"(Get-Printer -Name '{cfg.imprimante}').PortName | ForEach-Object {{ (Get-PrinterPort -Name $_).PrinterHostAddress }}")
    if port and port[0]:
        res(any(ouvert(port[0], p) for p in (9100, 515, 80)), f"Konica {port[0]} joignable", "allumee ? cable ?", False)
    if cfg.finition == "livret" and cfg.imprimante_ip:
        from filming import ipp
        try:
            e = ipp.etat(cfg.imprimante_ip)
            res(e["agrafe_centre"] and e["pli"], "La Konica sait plier et agrafer le livret",
                "module de finition absent ? sinon finition = \"aucune\" dans config\\filming.toml", False)
            res(e["a3"], "Papier A3 dans un bac", "mettre du papier A3", False)
            if e["raisons"]:
                res(False, "Etat de la Konica", e["raisons"], False)
        except Exception as exc:
            res(False, f"Konica {cfg.imprimante_ip} (envoi direct)", str(exc), False)
    return fin()


def fin() -> int:
    n = compte[" KO "]
    dire()
    dire(f"RESULTAT : {compte[' OK ']} OK, {n} a corriger, {compte[' !! ']} a surveiller.")
    dire("Tout est pret." if not n else "Corriger les lignes [ KO ] ci-dessus.")
    if "--rapport" in sys.argv:
        f = Path(sys.argv[sys.argv.index("--rapport") + 1])
        try:
            f.write_text("\r\n".join(lignes) + "\r\n", encoding="utf-8-sig", newline="")
            print(f"Rapport : {f}")
        except OSError as exc:
            print(f"Rapport non ecrit : {exc}")
    return n


if __name__ == "__main__":
    sys.exit(main())
