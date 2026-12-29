"""Livret plie et agrafe : ordre IPP envoye a une FAUSSE Konica (aucune impression reelle)."""
import struct

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from filming import ipp
from filming.imprimante import ErreurImpression
from filming.main import creer_app


def _rep(code, *attrs):
    return struct.pack(">BBHI", 2, 0, code, 1) + b"\x02" + b"".join(attrs) + b"\x03"


class FausseKonica:
    def __init__(self, code=0, etat_travail=9, raisons=("none",)):
        self.recus, self.code, self.etat_travail, self.raisons = [], code, etat_travail, raisons

    def post(self, url, content, **_):
        self.recus.append((url, content))
        op = struct.unpack(">H", content[2:4])[0]
        if op == ipp.IMPRIMER:
            corps = _rep(self.code, ipp._attribut(0x21, "job-id", 42))
        elif op == ipp.ETAT_TRAVAIL:
            corps = _rep(0, ipp._attribut(0x23, "job-state", self.etat_travail))
        else:
            corps = _rep(0, ipp._attribut(0x23, "finishings-supported", 8), ipp._attribut(0x23, "", 93),
                         ipp._attribut(0x44, "media-ready", "iso_a3_297x420mm"),
                         *[ipp._attribut(0x44, "printer-state-reasons" if not i else "", r)
                           for i, r in enumerate(self.raisons)])
        return httpx.Response(200, content=corps)


@pytest.fixture()
def konica(monkeypatch):
    k = FausseKonica()
    monkeypatch.setattr(ipp.httpx, "post", k.post)
    monkeypatch.setattr(ipp.time, "sleep", lambda s: None)
    return k


def _attrs(corps):
    return ipp.lire_reponse(corps[:corps.index(b"%PDF")] if b"%PDF" in corps else corps)[1]


@pytest.mark.parametrize("faces,plier,finition", [(4, True, [8]), (2, True, [93]), (1, False, None)])
def test_ordre_envoye(konica, faces, plier, finition):
    assert ipp.imprimer("10.0.0.9", b"%PDF-1.4 essai", faces, plier=plier) == ""
    url, corps = konica.recus[0]
    a = _attrs(corps)
    assert url == "http://10.0.0.9:631/ipp" and corps.endswith(b"%PDF-1.4 essai")
    assert a.get("finishings") == finition
    assert a["sides"] == ["two-sided-short-edge"] and a["media"] == ["iso_a3_297x420mm"]
    assert a["print-scaling"] == ["none"] and a["copies"] == [1]
    assert a["ipp-attribute-fidelity"] == ["\x01"]  # refuser plutot que sortir a plat


@pytest.mark.parametrize("code,texte", [(0x040B, "plier et agrafer"), (0x0507, "occupée"), (0x0400, "refusé")])
def test_refus_en_clair(konica, code, texte):
    konica.code = code
    with pytest.raises(ErreurImpression, match=texte):
        ipp.imprimer("k", b"%PDF", 4)


def test_travail_annule_et_avertissement(konica):
    konica.etat_travail = 8
    with pytest.raises(ErreurImpression, match="annulé"):
        ipp.imprimer("k", b"%PDF", 4)
    konica.etat_travail, konica.raisons = 5, ("toner-empty-warning", "media-jam-error")
    assert ipp.imprimer("k", b"%PDF", 4, attente_s=0.05) == "La Konica signale : bourrage papier."


def test_limites_et_konica_eteinte(konica, monkeypatch):
    with pytest.raises(ErreurImpression, match="20 au maximum"):
        ipp.imprimer("k", b"%PDF", 42)
    assert not konica.recus

    def coupe(*_, **__):
        raise httpx.ConnectError("x")
    monkeypatch.setattr(ipp.httpx, "post", coupe)
    with pytest.raises(ErreurImpression, match="allumée"):
        ipp.imprimer("k", b"%PDF", 4)


def test_reponse_tronquee_jamais_un_succes():
    with pytest.raises(ErreurImpression, match="illisible"):
        ipp.lire_reponse(_rep(0, ipp._attribut(0x21, "job-id", 1))[:-6])


def test_bouton_imprimer_plie_et_agrafe(konica, cfg_test, monkeypatch):
    monkeypatch.setattr(cfg_test, "finition", "livret")
    monkeypatch.setattr(cfg_test, "imprimante_ip", "10.0.0.9")
    app = creer_app(cfg_test, demarrer_suivi=False)
    base = app.state.base
    base.upsert_examen({"study_uid": "6.6.1", "orthanc_id": "o", "patient_nom": "NOMSECRET^TEST", "patient_id": "9",
                        "reception": "terminee", "nb_images": 0, "premiere_image": "2026-01-01T09:00:00"})
    films = cfg_test.dossier_stockage.parent / "films"
    films.mkdir(parents=True, exist_ok=True)
    for i in range(3):
        Image.new("L", (300, 360), 90).save(films / f"ipp{i}.png")
        base.ajouter_film({"id": f"ipp{i}", "recu_le": f"2026-01-01T09:0{i}:00", "fichier": f"ipp{i}.png", "nb_images": 1})
        base.rattacher_film(f"ipp{i}", "6.6.1", "test")
    r = TestClient(app).post("/api/examens/6.6.1/livret/imprimer", json={"utilisateur": "test"})
    base.cx.execute("DELETE FROM films WHERE id LIKE 'ipp%'")
    base.cx.execute("DELETE FROM examens WHERE study_uid='6.6.1'")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["plie"] and j["feuilles"] == 2 and j["faces"] == 4
    entete = konica.recus[0][1].split(b"%PDF")[0]
    assert _attrs(konica.recus[0][1])["finishings"] == [8] and b"NOMSECRET" not in entete
