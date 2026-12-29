"""Page d'accueil : ce qui reste a faire, livrets oublies des jours precedents, etat de la Konica (donnees fictives)."""
from dataclasses import replace
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from filming import ipp
from filming.main import creer_app
from filming.ris import Demande

CR = {"titre": "SCANNER", "resultats": "Texte fictif.", "conclusion": "RAS", "medecin": "Dr Exemple"}
AUJ = date.today()


def jour(n: int) -> str:
    return (AUJ - timedelta(days=n)).isoformat()


@pytest.fixture()
def client(cfg_test):
    app = creer_app(cfg_test, demarrer_suivi=False)
    base = app.state.base

    def vider():
        for t in ("films", "examens", "demandes", "comptes_rendus"):
            base.cx.execute(f"DELETE FROM {t}")
        base.cx.execute("DELETE FROM journal WHERE action='impression_livret'")
    vider()
    dossier = cfg_test.dossier_stockage.parent / "films"
    dossier.mkdir(parents=True, exist_ok=True)

    def ajouter(ident: str, il_y_a: int, heure: str, film: bool, cr: bool):
        base.enregistrer_demande(Demande(id=ident, date=f"{jour(il_y_a)}T{heure}:00", patient_bmvie="77" + ident, nom="TEST " + ident,
                                         naissance="19900201", sexe="F", actes=[{"id": "1", "nom": "Scanner Lombaire"}]))
        if film:
            Image.new("L", (200, 240), 60).save(dossier / f"tb{ident}.png")
            base.ajouter_film({"id": f"tb{ident}", "recu_le": f"{jour(il_y_a)}T{heure}:30", "fichier": f"tb{ident}.png", "nb_images": 1})
            base.ranger_film(f"tb{ident}", ident, "auto")
        if cr:
            base.ecrire_compte_rendu("ris:" + ident, CR, None)
    yield TestClient(app), base, ajouter
    vider()


def test_ce_qui_manque_et_depuis_quand(client):
    c, _, ajouter = client
    ajouter("810001", 0, "08:00", film=True, cr=True)
    ajouter("810002", 0, "09:00", film=True, cr=False)
    ajouter("810003", 0, "10:00", film=False, cr=False)
    l = {x["uid"]: x for x in c.get("/api/tableau").json()["lignes"]}
    assert (l["ris:810001"]["niveau"], l["ris:810001"]["attend"], l["ris:810001"]["depuis"]) == ("a_faire", None, None)
    assert (l["ris:810002"]["attend"], l["ris:810002"]["depuis"]) == ("compte_rendu", f"{jour(0)}T09:00:30")
    assert (l["ris:810003"]["attend"], l["ris:810003"]["depuis"]) == ("films", f"{jour(0)}T10:00:00")
    assert l["ris:810001"]["numero"] == "77810001" and l["ris:810001"]["date"] == jour(0)


def test_livret_oublie_reste_visible_puis_disparait_une_fois_imprime(client):
    c, base, ajouter = client
    ajouter("820001", 2, "08:00", film=True, cr=True)    # pret, jamais imprime
    ajouter("820002", 2, "09:00", film=True, cr=False)   # pas pret : n'encombre pas
    ajouter("820003", 9, "09:00", film=True, cr=True)    # plus de 7 jours
    r = c.get("/api/tableau").json()
    assert r["lignes"] == [] and [x["uid"] for x in r["anciens"]] == ["ris:820001"]
    assert r["anciens"][0]["date"] == jour(2)
    base.journaliser("impression_livret", "ris:820001", "1 feuille(s) A3")
    assert c.get("/api/tableau").json()["anciens"] == []


def test_revoir_un_autre_jour(client):
    c, _, ajouter = client
    ajouter("830001", 1, "08:00", film=True, cr=True)
    r = c.get("/api/tableau", params={"jour": jour(1)}).json()
    assert r["jour"] == jour(1) and [x["uid"] for x in r["lignes"]] == ["ris:830001"] and r["anciens"] == []
    assert c.get("/api/tableau", params={"jour": "hier"}).status_code == 400


def test_etat_konica(cfg_test, monkeypatch):
    assert TestClient(creer_app(cfg_test, demarrer_suivi=False)).get("/api/imprimante").json() == {"configuree": False}
    cfg = replace(cfg_test, imprimante_ip="192.0.2.1", finition="livret")
    appels = []

    def etat(rep):
        def lire(hote):
            appels.append(hote)
            if isinstance(rep, Exception):
                raise rep
            return {"agrafe_centre": True, "pli": True, "a3": True, "modele": "", "raisons": "", **rep}
        monkeypatch.setattr(ipp, "etat", lire)
        c = TestClient(creer_app(cfg, demarrer_suivi=False))
        c.get("/api/imprimante")
        return c.get("/api/imprimante").json()
    assert etat({}) == {"configuree": True, "joignable": True, "soucis": ""} and len(appels) == 1  # pas a chaque page
    assert etat({"a3": False, "raisons": "toner vide"})["soucis"] == "toner vide, pas de papier A3"
    assert etat({"pli": False})["soucis"] == "pliage et agrafage indisponibles"
    assert etat(ipp.ErreurImpression("x"))["joignable"] is False
