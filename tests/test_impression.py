"""Serveur d'impression : un faux scanner envoie un film comme l'impression virtuelle
du MinFound (AET DCMPSTATE, Basic Grayscale Print Management)."""
import json

import numpy as np
import pytest
from PIL import Image
from pydicom.dataset import Dataset
from pydicom.uid import generate_uid
from pynetdicom import AE
from pynetdicom.sop_class import (
    BasicFilmBox, BasicFilmSession, BasicGrayscaleImageBox, BasicGrayscalePrintManagementMeta,
    Printer, PrinterInstance,
)

from filming.db import Base
from filming.impression import ServeurImpression, composer, parser_format

PORT = 11121
META = BasicGrayscalePrintManagementMeta


@pytest.fixture(scope="module")
def serveur(cfg_test, tmp_path_factory):
    base = Base(cfg_test.base_sqlite)
    dossier = tmp_path_factory.mktemp("films")
    s = ServeurImpression(cfg_test, base, dossier, aet="VITAFILM", port=PORT)
    s.demarrer(bloquant=False)
    yield s, base, dossier
    s.arreter()


def _image_box(valeur, bits=8, mono="MONOCHROME2", taille=(64, 48)):
    lignes, colonnes = taille
    sous = Dataset()
    sous.SamplesPerPixel = 1
    sous.PhotometricInterpretation = mono
    sous.Rows, sous.Columns = lignes, colonnes
    sous.PixelAspectRatio = [1, 1]
    sous.BitsAllocated = bits
    sous.BitsStored = 12 if bits == 16 else 8
    sous.HighBit = sous.BitsStored - 1
    sous.PixelRepresentation = 0
    dtype = np.uint16 if bits == 16 else np.uint8
    sous.PixelData = np.full((lignes, colonnes), valeur, dtype=dtype).tobytes()
    ds = Dataset()
    ds.BasicGrayscaleImageSequence = [sous]
    return ds


def envoyer_film(fmt="STANDARD\\2,2", taille="14INX17IN", valeurs=(255, 4095, 0)):
    ae = AE(ae_title="DCMPSTATE")
    ae.add_requested_context(META)
    assoc = ae.associate("127.0.0.1", PORT, ae_title="VITAFILM")
    assert assoc.is_established
    st, rep = assoc.send_n_get([0x21100010, 0x21100020], Printer, PrinterInstance, meta_uid=META)
    assert st.Status == 0 and rep.PrinterStatus == "NORMAL"

    fs = Dataset()
    fs.NumberOfCopies = "1"
    fs.MediumType = "BLUE FILM"
    session_uid = generate_uid()
    st, rep = assoc.send_n_create(fs, BasicFilmSession, session_uid, meta_uid=META)
    assert st.Status == 0

    fb = Dataset()
    fb.ImageDisplayFormat = fmt
    fb.FilmOrientation = "PORTRAIT"
    fb.FilmSizeID = taille
    ref = Dataset()
    ref.ReferencedSOPClassUID = BasicFilmSession
    ref.ReferencedSOPInstanceUID = session_uid
    fb.ReferencedFilmSessionSequence = [ref]
    box_uid = generate_uid()
    st, rep = assoc.send_n_create(fb, BasicFilmBox, box_uid, meta_uid=META)
    assert st.Status == 0
    cases = rep.ReferencedImageBoxSequence

    for pos, v in enumerate(valeurs, start=1):
        bits = 16 if v > 255 else 8
        ib = _image_box(v, bits=bits)
        ib.ImageBoxPosition = pos
        st, _ = assoc.send_n_set(ib, BasicGrayscaleImageBox, cases[pos - 1].ReferencedSOPInstanceUID,
                                 meta_uid=META)
        assert st.Status == 0
    st, _ = assoc.send_n_action(None, 1, BasicFilmBox, box_uid, meta_uid=META)
    assert st.Status == 0
    assoc.send_n_delete(BasicFilmSession, session_uid, meta_uid=META)
    assoc.release()
    return len(cases)


def test_format_grille():
    assert parser_format("STANDARD\\4,5") == [4, 4, 4, 4, 4]
    assert parser_format("ROW\\2,3") == [2, 3]


def test_film_recu_et_recompose(serveur):
    s, base, dossier = serveur
    n = envoyer_film()
    assert n == 4
    films = base.films()
    assert len(films) == 1
    f = films[0]
    assert f["appelant"] == "DCMPSTATE" and f["format"] == "STANDARD\\2,2" and f["nb_images"] == 3
    img = np.asarray(Image.open(dossier / f["fichier"]))
    h, l = img.shape
    assert l / h == pytest.approx(14 / 17, abs=0.002)  # proportions du film 14x17
    # Case 1 (haut gauche) blanche 8 bits, case 2 (haut droite) blanche 12 bits, case 3 noire, case 4 vide
    assert img[h // 4, l // 4] == 255
    assert img[h // 4, 3 * l // 4] == 255
    assert img[3 * h // 4, l // 4] == 0
    meta = json.loads((dossier / f["fichier"].replace(".png", ".json")).read_text(encoding="utf-8"))
    assert meta["cases_prevues"] == 4 and meta["taille"] == "14INX17IN"


def test_monochrome1_inverse():
    from filming.impression import Case, FilmBox
    fb = FilmBox("x", "", "STANDARD\\1,1", "PORTRAIT", "14INX17IN", {}, ["c"])
    fb.cases[1] = Case(1, np.full((10, 10), 200, dtype=np.uint8))
    assert np.asarray(composer(fb))[1000, 800] == 200
