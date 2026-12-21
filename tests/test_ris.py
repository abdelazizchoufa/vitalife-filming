"""RIS BMVie : lecture des demandes (donnees fictives, jamais le vrai BMVie)."""
from filming import modeles as modeles_mod
from filming.lecture import similarite
from filming.ris import analyser_etiquette, convertir, demande_pour_examen, demande_pour_film

BRUT = {
    "imageRequestId": 900001, "patientId": 777001, "requestingDate": "2026-12-15T08:48:00",
    "patientNomPrenomAgeSexe": "TEST FILMING - 01/02/1990 - F",
    "procedureTypesString": "#Scanner Lombaire",
    "procedureTypesString2": "<ProcedureAsStringDateProj><ProcedureId>5001</ProcedureId><status>3</status>"
                             "<LongName>Scanner Lombaire</LongName></ProcedureAsStringDateProj>",
}
MOTS = ["Scanner", "TDM"]


def test_etiquette():
    assert analyser_etiquette("TEST FILMING - 01/02/1990 - F") == ("TEST FILMING", "19900201", "F")
    assert analyser_etiquette("ETIQUETTE BIZARRE")[1] is None


def test_convertir_filtre_scanner():
    d = convertir(BRUT, MOTS)
    assert d.libelle == "Scanner Lombaire" and d.patient_bmvie == "777001" and d.naissance == "19900201"
    echo = {**BRUT, "procedureTypesString": "#Echographie Abdomino-Pelvienne", "procedureTypesString2": ""}
    assert convertir(echo, MOTS) is None


def _dem(**k):
    d = convertir(BRUT, MOTS)
    base = {"id": d.id, "date": d.date, "patient_bmvie": d.patient_bmvie, "nom": d.nom,
            "naissance": d.naissance, "libelle": d.libelle}
    return {**base, **k}


def test_examen_par_numero_patient_puis_par_nom():
    ex = {"patient_id": "777001", "patient_nom": "X^Y", "naissance": None,
          "premiere_image": "2026-12-15T09:10:00"}
    assert demande_pour_examen(ex, [_dem()])[0]["id"] == "900001"
    ex2 = {"patient_id": "AUTRE", "patient_nom": "FILMING^TEST", "naissance": "19900201",
           "premiere_image": "2026-12-15T09:10:00"}
    assert demande_pour_examen(ex2, [_dem()])[1] == "même nom et date de naissance"
    ex3 = {**ex2, "naissance": "19900202"}
    assert demande_pour_examen(ex3, [_dem()])[0] is None
    ex4 = {**ex, "premiere_image": "2026-12-20T09:10:00"}  # autre jour
    assert demande_pour_examen(ex4, [_dem()])[0] is None


def test_film_par_nom_lu():
    f = {"nom_lu": "TEST FILMING", "naissance_lu": "19900201", "recu_le": "2026-12-15T09:30:00"}
    assert demande_pour_film(f, [_dem()], similarite)["id"] == "900001"
    assert demande_pour_film({**f, "naissance_lu": "19800101"}, [_dem()], similarite) is None


def test_type_bmvie_choisit_le_modele():
    m, mots = modeles_mod.detecter(modeles_mod.charger(), ["Scanner Lombaire", None, "BODY 1.0"])
    assert m.id == "rachis_lombaire"
    m, _ = modeles_mod.detecter(modeles_mod.charger(), ["Scanner Cérébral"])
    assert m.id == "cerebral"


def test_film_sans_date_nom_unique():
    f = {"nom_lu": "TEST FILMING", "naissance_lu": None, "recu_le": "2026-12-15T09:30:00"}
    autre = _dem(id="900002", nom="AUTRE PERSONNE", naissance="19700101")
    assert demande_pour_film(f, [_dem(), autre], similarite)["id"] == "900001"
    homonyme = _dem(id="900003", naissance="19700101")
    assert demande_pour_film(f, [_dem(), homonyme], similarite) is None  # deux TEST FILMING : on ne choisit pas


def test_film_et_examen_meme_demande():
    from filming.lecture import correspondance
    film = {"recu_le": "2026-12-15T10:30:00", "nom_lu": "TEST FILMING", "naissance_lu": None, "ris_id": "900001"}
    ex = {"study_uid": "s1", "patient_nom": "TEST^FILMING", "naissance": None,
          "premiere_image": "2026-12-15T10:00:00", "ris_id": "900001"}
    assert correspondance(film, [ex])[:2] == ("s1", "sur")
