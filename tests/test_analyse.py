"""Tests unitaires : completude, ordre spatial, alertes d'identite."""
from filming import analyse
from filming.analyse import ImageMeta, SerieMeta

AXIAL = (1.0, 0, 0, 0, 1.0, 0)


def serie(n, uid="s1", desc="STND", ep=1.25, numeros=None, z=None, acq=None, frame="F1"):
    numeros = numeros or list(range(1, n + 1))
    z = z or [-(k - 1) * ep for k in numeros]
    imgs = [ImageMeta(numero=k, position=(0, 0, zz), orientation=AXIAL, images_in_acquisition=acq,
                      image_type="ORIGINAL\\PRIMARY\\AXIAL") for k, zz in zip(numeros, z)]
    return SerieMeta(uid=uid, description=desc, epaisseur=ep, frame_uid=frame, images=imgs)


def test_serie_complete_480():
    v = analyse.verifier_serie(serie(480))
    assert v.etat == analyse.COMPLET and v.nb_images == 480


def test_coupure_detectee_par_nombre_annonce():
    s = serie(20, acq=288)
    v = analyse.verifier_serie(s)
    assert v.etat == analyse.INCOMPLET and v.attendu == 288
    assert "20/288" in v.motifs[0]


def test_coupure_detectee_par_reconstruction_jumelle():
    stnd, bone = serie(288, "a", "ABD_STND"), serie(20, "b", "ABD_BONE")
    verdicts = {s.uid: analyse.verifier_serie(s) for s in (stnd, bone)}
    analyse.comparer_reconstructions([stnd, bone], verdicts)
    assert verdicts["b"].etat == analyse.INCOMPLET
    assert verdicts["b"].attendu == 288
    assert verdicts["a"].etat == analyse.COMPLET and verdicts["a"].certain


def test_trou_au_milieu():
    numeros = [k for k in range(1, 289) if not 100 <= k < 110]
    v = analyse.verifier_serie(serie(len(numeros), numeros=numeros))
    assert v.etat == analyse.INCOMPLET


def test_debut_manquant():
    v = analyse.verifier_serie(serie(20, numeros=list(range(269, 289))))
    assert v.etat == analyse.INCOMPLET


def test_coupure_seule_sans_indice_reste_non_certaine():
    """Sans nombre annonce ni jumelle, 20 images contigues ne peuvent pas etre
    distinguees d'un examen court : l'etat n'est pas certain, le manip doit comparer."""
    v = analyse.verifier_serie(serie(20))
    assert v.etat == analyse.COMPLET and not v.certain


def test_scout_ignore():
    s = serie(2)
    for i in s.images:
        i.image_type = "ORIGINAL\\PRIMARY\\LOCALIZER"
    assert analyse.verifier_serie(s).etat == analyse.SCOUT


def test_serie_axiale_courte_n_est_pas_un_scout():
    assert analyse.verifier_serie(serie(2)).etat != analyse.SCOUT


def test_ordre_spatial_independant_du_numero():
    # Numeros dans le desordre par rapport a la position
    imgs = [ImageMeta(numero=n, position=(0, 0, z), orientation=AXIAL)
            for n, z in [(1, -2.5), (2, 0.0), (3, -1.25)]]
    assert analyse.positions_triees(imgs) == [-2.5, -1.25, 0.0]


def test_alerte_id_court():
    al = analyse.alertes_identite("01", "TEST A", 4, [])
    assert any("trop court" in a for a in al)


def test_alerte_id_reutilise_autre_nom():
    al = analyse.alertes_identite("01", "TEST A", 4, ["TEST B"])
    assert any("déjà utilisé" in a for a in al)


def test_meme_patient_meme_nom_pas_d_alerte_reutilisation():
    al = analyse.alertes_identite("1248701", "DUPONT^JEAN", 4, ["JEAN DUPONT"])
    assert al == []
