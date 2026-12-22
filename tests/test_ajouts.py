"""Images ciblees envoyees par Myrian : reconnaissance, images cles (KO), livret.
Donnees DICOM synthetiques uniquement."""
import dataclasses
import time

import numpy as np
import pydicom
from PIL import Image
from pydicom.dataset import Dataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, generate_uid
from pynetdicom import AE
from pynetdicom.sop_class import KeyObjectSelectionDocumentStorage, SecondaryCaptureImageStorage

from filming import ajouts, livret
from filming.suivi import Suivi
from outils import envoi, synth

from conftest import PORT_DICOM_TEST, attendre_stable

H = "127.0.0.1"
AET_MYRIAN = "TEST_MYRIAN"


# --- unitaires ------------------------------------------------------------------

def test_origine(cfg_test):
    c = dataclasses.replace(cfg_test, scanner_ip="192.168.1.213", myrian_ip="192.168.1.50", myrian_aet="MYRIAN")
    assert ajouts.origine(c, {"RemoteIP": "192.168.1.213", "RemoteAET": "CT"}, "CT") == "scanner"
    assert ajouts.origine(c, {"RemoteIP": "192.168.1.50", "RemoteAET": "X"}, "CT") == "ajout"
    assert ajouts.origine(c, {"RemoteIP": "10.0.0.9", "RemoteAET": "MYRIAN"}, "SC") == "ajout"
    assert ajouts.origine(c, {"RemoteIP": "192.168.1.77", "RemoteAET": "AUTRE"}, "SC") == "ajout"
    assert ajouts.origine(c, {"RemoteIP": "127.0.0.1", "RemoteAET": "SIMU_CT"}, "CT") == "scanner"
    assert ajouts.origine(c, {}, "KO") == "ajout"


def test_references_ko_ordre_sans_doublon():
    t = {"ContentSequence": [
        {"ReferencedSOPSequence": [{"ReferencedSOPInstanceUID": "1.2.3"}]},
        {"ReferencedSOPSequence": [{"ReferencedSOPInstanceUID": "1.2.4"}]},
        {"ReferencedSOPSequence": [{"ReferencedSOPInstanceUID": "1.2.3"}]}]}
    assert ajouts.references_ko(t) == ["1.2.3", "1.2.4"]


def test_mise_en_page_libre_centree():
    im = Image.new("RGB", (400, 100), "white")  # image tres large
    pages = ajouts.composer_pages({7: im, 8: im}, [
        {"disposition": "3a", "cases": [7, None, 8]}, {"disposition": "4", "cases": [None] * 4}])
    assert len(pages) == 1  # une page vide n'est pas imprimee
    pg = pages[0]
    assert pg.size == (ajouts.PAGE_L, ajouts.PAGE_H)
    # case 1 (moitie haute) : image centree verticalement -> noir en haut de case, blanc au milieu
    assert pg.getpixel((ajouts.PAGE_L // 2, 30)) == (0, 0, 0)
    assert pg.getpixel((ajouts.PAGE_L // 2, ajouts.PAGE_H // 4)) == (255, 255, 255)
    # case 2 vide (bas gauche) ; case 3 (bas droite) occupee
    assert pg.getpixel((ajouts.PAGE_L // 4, 3 * ajouts.PAGE_H // 4)) == (0, 0, 0)
    assert pg.getpixel((3 * ajouts.PAGE_L // 4, 3 * ajouts.PAGE_H // 4)) == (255, 255, 255)


def test_valider_pages():
    import pytest
    assert ajouts.valider_pages([{"disposition": "2h", "cases": [1]}], {1}) == [{"disposition": "2h", "cases": [1, None]}]
    with pytest.raises(ValueError):
        ajouts.valider_pages([{"disposition": "5x5", "cases": []}], {1})
    with pytest.raises(ValueError):
        ajouts.valider_pages([{"disposition": "1", "cases": [99]}], {1})
    assert [p["disposition"] for p in ajouts.disposition_auto([1, 2, 3, 4, 5, 6, 7])] == ["4", "3a"]


def test_livret_avec_page_en_memoire(suivi_test):
    ex = {"study_uid": "1.2", "patient_nom": "TEST^LIVRET", "patient_id": "1248099"}
    pdf = livret.lecture(suivi_test.base, ex, None, [Image.new("RGB", (800, 600), "gray")],
                         suivi_test.cfg.centre, False)
    assert pdf.startswith(b"%PDF") and len(pdf) > 1000


# --- integration (Orthanc de test) -------------------------------------------

def _meta(ds, sop_class):
    ds.file_meta = FileMetaDataset()
    ds.file_meta.MediaStorageSOPClassUID = sop_class
    ds.file_meta.MediaStorageSOPInstanceUID = ds.SOPInstanceUID
    ds.file_meta.TransferSyntaxUID = ExplicitVRLittleEndian
    return ds


def _capture(ct: Dataset) -> Dataset:
    ds = Dataset()
    for k in ("PatientName", "PatientID", "PatientBirthDate", "PatientSex", "StudyInstanceUID", "StudyDate"):
        setattr(ds, k, getattr(ct, k, ""))
    ds.SOPClassUID = SecondaryCaptureImageStorage
    ds.SOPInstanceUID = generate_uid()
    ds.SeriesInstanceUID = generate_uid()
    ds.Modality, ds.SeriesNumber, ds.InstanceNumber = "SC", 900, 1
    ds.Rows, ds.Columns, ds.SamplesPerPixel, ds.PlanarConfiguration = 64, 96, 3, 0
    ds.PhotometricInterpretation, ds.BitsAllocated, ds.BitsStored, ds.HighBit = "RGB", 8, 8, 7
    ds.PixelRepresentation = 0
    a = np.zeros((64, 96, 3), np.uint8); a[..., 0] = 220
    ds.PixelData = a.tobytes()
    return _meta(ds, SecondaryCaptureImageStorage)


def _ko(ct: Dataset, refs: list[Dataset]) -> Dataset:
    ds = Dataset()
    for k in ("PatientName", "PatientID", "PatientBirthDate", "PatientSex", "StudyInstanceUID", "StudyDate"):
        setattr(ds, k, getattr(ct, k, ""))
    ds.SOPClassUID = KeyObjectSelectionDocumentStorage
    ds.SOPInstanceUID = generate_uid()
    ds.SeriesInstanceUID = generate_uid()
    ds.Modality, ds.SeriesNumber, ds.InstanceNumber = "KO", 901, 1
    ds.ValueType = "CONTAINER"
    items = []
    for r in refs:
        ref = Dataset(); ref.ReferencedSOPClassUID = r.SOPClassUID; ref.ReferencedSOPInstanceUID = r.SOPInstanceUID
        it = Dataset(); it.RelationshipType = "CONTAINS"; it.ValueType = "IMAGE"; it.ReferencedSOPSequence = [ref]
        items.append(it)
    ds.ContentSequence = items
    return _meta(ds, KeyObjectSelectionDocumentStorage)


def _envoyer_myrian(datasets):
    ae = AE(ae_title=AET_MYRIAN)
    ae.add_requested_context(SecondaryCaptureImageStorage, ExplicitVRLittleEndian)
    ae.add_requested_context(KeyObjectSelectionDocumentStorage, ExplicitVRLittleEndian)
    a = ae.associate(H, PORT_DICOM_TEST, ae_title="VITAFILM")
    assert a.is_established
    try:
        for ds in datasets:
            st = a.send_c_store(ds)
            assert st and st.Status == 0, hex(st.Status) if st else None
    finally:
        a.release()


def test_images_myrian_ajoutees_au_dossier(cfg_test, orthanc_test, suivi_test):
    cfg = dataclasses.replace(cfg_test, myrian_aet=AET_MYRIAN)
    suivi = Suivi(cfg, orthanc_test, suivi_test.base)
    ex = synth.cerebral(nom="TEST^MYRIAN", pid="1248077")
    cts = synth.generer(ex)
    envoi.envoyer(cts, H, PORT_DICOM_TEST)
    e = attendre_stable(suivi, ex.study_uid)
    n_scanner, comp = e["nb_images"], e["completude"]

    axiales = [d for d in cts if getattr(d, "ImageType", [""])[-1:] != ["LOCALIZER"]]
    _envoyer_myrian([_capture(cts[0]), _ko(cts[0], [axiales[10], axiales[20]])])
    fin = time.monotonic() + 40
    while time.monotonic() < fin:
        suivi.tick()
        if len(suivi.base.ajouts(ex.study_uid)) >= 3:
            break
        time.sleep(0.5)
    aj = suivi.base.ajouts(ex.study_uid)
    assert sorted(a["source"] for a in aj) == ["image", "image_cle", "image_cle"]
    e2 = suivi.base.examen(ex.study_uid)
    # les series Myrian ne faussent ni le compte des coupes ni la completude
    assert e2["nb_images"] == n_scanner and e2["completude"] == comp
    assert len(e2["series"]) == len({d.SeriesInstanceUID for d in cts})

    # rendu : capture couleur conservee, image cle fenetree en niveaux de gris
    rendus = {a["source"]: ajouts.rendre(orthanc_test, a["instance_id"], "molles") for a in aj}
    assert rendus["image"].mode == "RGB" and rendus["image"].getpixel((5, 5))[0] > 200
    assert rendus["image_cle"].mode == "L"

    # renvoi des memes images : aucun doublon
    assert suivi.base.ajouter_images(ex.study_uid, [{"instance_id": aj[0]["instance_id"]}]) == 0


def test_api_livret_avec_images_myrian(cfg_test, orthanc_test, suivi_test):
    from fastapi.testclient import TestClient
    from filming.main import creer_app
    ex = next(e for e in suivi_test.base.examens(500) if e["patient_nom"] == "TEST MYRIAN")
    uid = ex["study_uid"]
    app = creer_app(dataclasses.replace(cfg_test, myrian_aet=AET_MYRIAN), demarrer_suivi=False)
    with TestClient(app) as c:
        j = c.get(f"/api/examens/{uid}/composition").json()
        refs = [x["ref"] for x in j["ajouts"]]
        ids = [x["id"] for x in j["ajouts"]]
        assert len(refs) == 3 and not j["films"]
        # par defaut : les 3 images sur une page "1 grande en haut, 2 en bas"
        assert [cs["ref"] for l in j["pages"][0]["lignes"] for cs in l["cases"]] == refs
        assert c.get(f"/api/ajouts/{ids[0]}/vignette.png").status_code == 200
        # aucun film : 3 images l'une sous l'autre, puis la 1re seule sur une page, page vide ignoree
        pages = [{"lignes": [{"h": 1 / 3, "cases": [{"w": 1, "ref": r}]} for r in refs]},
                 {"lignes": [{"h": 1, "cases": [{"w": 1, "ref": refs[0], "mode": "remplir"}]}]},
                 {"lignes": [{"h": 1, "cases": [{"w": 1, "ref": None}]}]}]
        assert c.put(f"/api/examens/{uid}/composition", json={"pages": pages}).status_code == 200
        # reglages de la copie imprimee : enregistres, appliques a l'apercu, refuses s'ils sont invalides
        assert c.put(f"/api/ajouts/{ids[1]}/reglages", json={"fenetre": "cerveau",
                     "reglages": {"luminosite": 1.3, "contraste": 1.6, "rotation": 90}}).status_code == 200
        j = c.get(f"/api/examens/{uid}/composition").json()
        a1 = next(x for x in j["ajouts"] if x["id"] == ids[1])
        assert a1["reglages"]["contraste"] == 1.6 and a1["fenetre"] == "cerveau"
        v0 = c.get(f"/api/ajouts/{ids[1]}/vignette.png?r={{}}").content
        v1 = c.get(f"/api/ajouts/{ids[1]}/vignette.png").content
        assert v0 != v1
        assert c.put(f"/api/ajouts/{ids[1]}/reglages", json={"reglages": {"rotation": 45}}).status_code == 400
        assert c.put(f"/api/ajouts/{ids[1]}/reglages", json={"fenetre": "rouge"}).status_code == 400
        p = c.get(f"/api/examens/{uid}/livret/plan").json()
        assert p["films"] == 0 and p["ajouts"] == 3 and p["pages_images"] == 2 and p["pages"] % 4 == 0
        pdf = c.get(f"/api/examens/{uid}/livret.pdf")
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
        # corbeille d'une image Myrian : retiree des cases, restaurable
        assert c.post(f"/api/ajouts/{ids[2]}/corbeille", json={}).status_code == 200
        j = c.get(f"/api/examens/{uid}/composition").json()
        assert refs[2] not in str(j["pages"]) and [x["ref"] for x in j["corbeille"]] == [refs[2]]
        assert c.post(f"/api/ajouts/{ids[2]}/corbeille", json={"restaurer": True}).status_code == 200
        assert refs[2] in str(c.get(f"/api/examens/{uid}/composition").json()["pages"])
        # regle un seul examen : une image d'un autre examen glissee dans le dossier est refusee
        ex2 = synth.cerebral(nom="TEST^AUTRE", pid="1248078")
        envoi.envoyer(synth.generer(ex2), H, PORT_DICOM_TEST)
        autre = attendre_stable(suivi_test, ex2.study_uid)
        inst = orthanc_test.get(f"/studies/{autre['orthanc_id']}/instances")[0]["ID"]
        suivi_test.base.ajouter_images(uid, [{"instance_id": inst, "source": "image"}])
        intrus = max(a["id"] for a in suivi_test.base.ajouts(uid))
        pages[1]["lignes"][0]["cases"][0]["ref"] = f"a:{intrus}"
        assert c.put(f"/api/examens/{uid}/composition", json={"pages": pages}).status_code == 200
        assert c.get(f"/api/examens/{uid}/livret.pdf").status_code == 409


def test_composition_cases_libres():
    from filming import composition as cp
    im = Image.new("RGB", (400, 100), "white")  # image tres large
    pg = cp.valider([{"lignes": [{"h": 0.3, "cases": [{"w": 1, "ref": "a:1"}]},
                                 {"h": 0.7, "cases": [{"w": 0.25, "ref": "a:1", "mode": "remplir"}, {"w": 0.75, "ref": None}]}]}],
                    {"a:1"})[0]
    page = cp.composer(pg, {"a:1": im}, 1000, 1000, ecart=0)
    assert page.getpixel((500, 5)) == (0, 0, 0)            # image entiere : centree, bandes noires
    assert page.getpixel((500, 150)) == (255, 255, 255)
    assert page.getpixel((10, 990)) == (255, 255, 255)     # case remplie jusqu'au bord
    assert page.getpixel((600, 650)) == (0, 0, 0)          # case vide
    # tailles minimales et normalisation
    pg = cp.valider([{"lignes": [{"h": 5, "cases": [{"w": 0.001, "ref": None}, {"w": 1, "ref": None}]}]}], set())[0]
    assert abs(sum(c["w"] for c in pg["lignes"][0]["cases"]) - 1) < 1e-3 and pg["lignes"][0]["cases"][0]["w"] > 0.07
    # un element retire (corbeille) devient une case vide quand on relit la composition
    assert cp.valider([{"lignes": [{"h": 1, "cases": [{"w": 1, "ref": "f:x"}]}]}], set(), tolerer_inconnus=True)[0][
        "lignes"][0]["cases"][0]["ref"] is None
