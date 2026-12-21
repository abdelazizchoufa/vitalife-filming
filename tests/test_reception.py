"""Tests d'integration de la phase 1, sur une vraie instance Orthanc de test.

Criteres de validation de la phase 1 :
- un envoi de 480 images arrive complet ;
- un envoi coupe a 20/288 est signale ;
- deux patients avec l'ID "01" restent separes.
"""
import pydicom

from filming.disque import controler_disque
from outils import envoi, synth

from conftest import PORT_DICOM_TEST, attendre_reanalyse, attendre_stable

H = "127.0.0.1"


def test_lombaire_2x480_complet(suivi_test):
    ex = synth.lombaire()
    r = envoi.envoyer(synth.generer(ex), H, PORT_DICOM_TEST)
    assert r.acceptees == 962 and r.refusees == 0
    e = attendre_stable(suivi_test, ex.study_uid)
    assert e["nb_images"] == 962
    assert e["completude"] == "complet" and e["certain"] == 1
    axiales = [s for s in e["series"] if s["etat"] != "scout"]
    assert sorted(s["nb_images"] for s in axiales) == [480, 480]


def test_coupure_20_sur_288_signalee_puis_renvoi_sans_doublon(suivi_test, orthanc_test):
    ex = synth.abdomen(n=288)
    ds = synth.generer(ex)
    scout_stnd = ds[:1 + 288]
    bone = ds[1 + 288:]
    # STND complet, BONE coupe brutalement a 20/288
    envoi.envoyer(scout_stnd, H, PORT_DICOM_TEST)
    r = envoi.envoyer(bone, H, PORT_DICOM_TEST, couper_apres=20)
    assert r.interrompu and r.acceptees == 20
    e = attendre_stable(suivi_test, ex.study_uid)
    assert e["completude"] == "incomplet"
    bone_s = next(s for s in e["series"] if s["description"] == "ABD_BONE")
    assert bone_s["nb_images"] == 20 and bone_s["attendu"] == 288

    # Renvoi complet par le scanner : aucun doublon, examen complet
    avant = e["maj"]
    r2 = envoi.envoyer(ds, H, PORT_DICOM_TEST)
    assert r2.refusees == 0
    e2 = attendre_reanalyse(suivi_test, ex.study_uid, avant)
    assert e2["completude"] == "complet"
    assert e2["nb_images"] == 1 + 288 + 288
    assert orthanc_test.nb_instances_examen(e2["orthanc_id"]) == 577


def test_coupure_annoncee_par_le_scanner(suivi_test):
    ex = synth.ExamenSynth(nom="TEST^SEUL", patient_id="1248010", series=[
        synth.SerieSynth("Scout", 1, scout=True),
        synth.SerieSynth("THORAX", 288, 1.25, images_in_acquisition=True)])
    envoi.envoyer(synth.generer(ex), H, PORT_DICOM_TEST, couper_apres=21)
    e = attendre_stable(suivi_test, ex.study_uid)
    assert e["completude"] == "incomplet"


def test_deux_patients_id_01_restent_separes(suivi_test):
    a = synth.cerebral(nom="TEST^ALPHA", pid="01")
    b = synth.cerebral(nom="TEST^BETA", pid="01")
    envoi.envoyer(synth.generer(a), H, PORT_DICOM_TEST)
    envoi.envoyer(synth.generer(b), H, PORT_DICOM_TEST)
    ea = attendre_stable(suivi_test, a.study_uid)
    eb = attendre_stable(suivi_test, b.study_uid)
    suivi_test.tick()
    ea, eb = suivi_test.base.examen(a.study_uid), suivi_test.base.examen(b.study_uid)
    # Deux examens distincts, chacun avec SON nom (Orthanc les range sous le meme "patient" 01)
    assert ea["study_uid"] != eb["study_uid"]
    assert ea["patient_nom"] == "TEST ALPHA" and eb["patient_nom"] == "TEST BETA"
    assert ea["nb_images"] == eb["nb_images"] == 145
    for e in (ea, eb):
        assert any("trop court" in x for x in e["alertes"])
        assert any("déjà utilisé" in x for x in e["alertes"])


def test_disque_plein_refus_avec_code_echec(cfg_test, suivi_test):
    ex = synth.cerebral(nom="TEST^DISQUE", pid="1248020")
    ds = synth.generer(ex)
    try:
        etat = controler_disque(cfg_test, suivi_test.base, libre_octets=1 * 1024 ** 3)
        assert etat["niveau"] == "refus" and cfg_test.fichier_refus.exists()
        r = envoi.envoyer(ds[:5], H, PORT_DICOM_TEST)
        # Le scanner recoit un echec : il sait que les images ne sont pas stockees
        assert r.acceptees == 0 and r.refusees == 5
    finally:
        etat = controler_disque(cfg_test, suivi_test.base, libre_octets=500 * 1024 ** 3)
    assert not cfg_test.fichier_refus.exists()
    r = envoi.envoyer(ds[:5], H, PORT_DICOM_TEST)
    assert r.acceptees == 5


def test_alerte_disque_sous_20_go(cfg_test):
    from filming.disque import etat_disque
    assert etat_disque(cfg_test, libre_octets=15 * 1024 ** 3)["niveau"] == "alerte"
    assert etat_disque(cfg_test, libre_octets=50 * 1024 ** 3)["niveau"] == "ok"


def test_images_originales_intactes(orthanc_test, suivi_test):
    """Orthanc stocke le fichier recu tel quel (pas de modification des DICOM d'origine)."""
    ex = synth.cerebral(nom="TEST^INTACT", pid="1248030")
    ds = synth.generer(ex)
    envoi.envoyer(ds[:2], H, PORT_DICOM_TEST)
    e = attendre_stable(suivi_test, ex.study_uid)
    serie = next(s for s in e["series"] if s["etat"] != "scout")
    inst = orthanc_test.get(f"/series/{serie['orthanc_id']}/instances")[0]
    brut = orthanc_test.http.get(f"/instances/{inst['ID']}/file").content
    import io
    lu = pydicom.dcmread(io.BytesIO(brut))
    original = next(d for d in ds if d.SOPInstanceUID == lu.SOPInstanceUID)
    assert lu.PixelData == original.PixelData
    assert lu.PatientName == original.PatientName
