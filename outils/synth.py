"""Generation d'examens CT synthetiques (aucune donnee patient reelle).

Reproduit volontairement les pieges observes sur nos donnees :
PatientID courts ("01"), BodyPartExamined faux ("UpperExtremity"),
champs vides (age, description, accession), scouts de 1 a 3 images.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date

import numpy as np
from pydicom.dataset import Dataset, FileMetaDataset
from pydicom.uid import CTImageStorage, ExplicitVRLittleEndian, generate_uid

# "UpperExtremity" est volontairement invalide (comme sur nos donnees) : pas d'avertissement.
logging.getLogger("pydicom").setLevel(logging.ERROR)

PREFIXE_UID = "1.2.826.0.1.3680043.10.1427."  # racine de test, pas un UID constructeur


@dataclass
class SerieSynth:
    description: str
    nb_images: int
    epaisseur_mm: float = 1.25
    filtre: str = "STND"
    scout: bool = False
    images_in_acquisition: bool = False  # renseigner (0020,1002) ou non


@dataclass
class ExamenSynth:
    nom: str
    patient_id: str
    sexe: str = "M"
    naissance: str = ""  # souvent vide sur nos donnees
    description: str = ""
    accession: str = ""
    date_examen: str = field(default_factory=lambda: date.today().strftime("%Y%m%d"))
    heure: str = "101500"
    series: list[SerieSynth] = field(default_factory=list)
    taille: int = 128  # matrice (512 en reel ; 128 pour des tests rapides)
    pas_mm: tuple[float, float] | None = None  # PixelSpacing (ligne, colonne) ; defaut carre
    study_uid: str = field(default_factory=lambda: generate_uid(prefix=PREFIXE_UID))


def _pixels(taille: int, z: float, filtre: str) -> np.ndarray:
    """Fantome simple : corps ellipse, vertebre, bruit plus fort en filtre os."""
    y, x = np.mgrid[0:taille, 0:taille] / taille - 0.5
    img = np.full((taille, taille), -1000.0)  # air
    corps = (x / 0.42) ** 2 + (y / 0.32) ** 2 <= 1
    img[corps] = 40.0
    r = 0.07 + 0.01 * np.sin(z / 20.0)
    os_ = (x ** 2 + (y - 0.12) ** 2) <= r ** 2
    img[os_] = 700.0
    # Repere du cote GAUCHE du patient (+x en DICOM = colonnes de droite de l'image)
    repere = (np.abs(x - 0.30) < 0.03) & (np.abs(y + 0.05) < 0.03)
    img[repere] = 1500.0
    rng = np.random.default_rng(int(abs(z) * 100) % 2**32)
    bruit = 25.0 if filtre == "BONE" else 8.0
    img += rng.normal(0, bruit, img.shape)
    # Valeurs stockees = HU - intercept (intercept -1024, slope 1)
    return np.clip(img + 1024, 0, 4095).astype(np.uint16)


def generer(ex: ExamenSynth) -> list[Dataset]:
    datasets: list[Dataset] = []
    frame_uid = generate_uid(prefix=PREFIXE_UID)
    for num_serie, s in enumerate(ex.series, start=1):
        series_uid = generate_uid(prefix=PREFIXE_UID)
        for i in range(s.nb_images):
            ds = Dataset()
            meta = FileMetaDataset()
            meta.MediaStorageSOPClassUID = CTImageStorage
            sop = generate_uid(prefix=PREFIXE_UID)
            meta.MediaStorageSOPInstanceUID = sop
            meta.TransferSyntaxUID = ExplicitVRLittleEndian
            ds.file_meta = meta

            ds.SOPClassUID = CTImageStorage
            ds.SOPInstanceUID = sop
            ds.Modality = "CT"
            ds.Manufacturer = "MinFound"
            ds.ManufacturerModelName = "ScintCare CT (synthetique)"
            ds.PatientName = ex.nom
            ds.PatientID = ex.patient_id
            ds.PatientSex = ex.sexe
            ds.PatientBirthDate = ex.naissance
            ds.PatientAge = ""
            ds.StudyInstanceUID = ex.study_uid
            ds.StudyDate = ex.date_examen
            ds.StudyTime = ex.heure
            ds.StudyDescription = ex.description
            ds.AccessionNumber = ex.accession
            ds.StudyID = "1"
            ds.BodyPartExamined = "UpperExtremity"  # faux, comme sur nos donnees
            ds.SeriesInstanceUID = series_uid
            ds.SeriesNumber = num_serie
            ds.SeriesDescription = s.description
            ds.ProtocolName = s.description
            ds.ConvolutionKernel = s.filtre
            ds.FrameOfReferenceUID = frame_uid
            ds.InstanceNumber = i + 1
            if s.images_in_acquisition:
                ds.ImagesInAcquisition = s.nb_images

            if s.scout:
                ds.ImageType = ["ORIGINAL", "PRIMARY", "LOCALIZER"]
                ds.ImageOrientationPatient = [1, 0, 0, 0, 0, -1]
                ds.ImagePositionPatient = [-250, 0, 300]
                z = 0.0
            else:
                ds.ImageType = ["ORIGINAL", "PRIMARY", "AXIAL"]
                ds.ImageOrientationPatient = [1, 0, 0, 0, 1, 0]
                z = -i * s.epaisseur_mm
                ds.ImagePositionPatient = [-180.0, -180.0, z]
                ds.SliceLocation = z
            ds.SliceThickness = s.epaisseur_mm
            ds.PixelSpacing = list(ex.pas_mm) if ex.pas_mm else [360.0 / ex.taille, 360.0 / ex.taille]

            px = _pixels(ex.taille, z, s.filtre)
            ds.Rows, ds.Columns = px.shape
            ds.SamplesPerPixel = 1
            ds.PhotometricInterpretation = "MONOCHROME2"
            ds.BitsAllocated = 16
            ds.BitsStored = 12
            ds.HighBit = 11
            ds.PixelRepresentation = 0
            ds.RescaleIntercept = -1024
            ds.RescaleSlope = 1
            ds.WindowCenter = 40
            ds.WindowWidth = 400
            ds.PixelData = px.tobytes()
            datasets.append(ds)
    return datasets


# --- Examens de reference pour les tests et la demonstration ---------------

def lombaire(nom="TEST^LOMBAIRE", pid="1248000", **kw) -> ExamenSynth:
    return ExamenSynth(nom=nom, patient_id=pid, series=[
        SerieSynth("Scout", 2, scout=True),
        SerieSynth("SPINE_STND", 480, 1.25, "STND"),
        SerieSynth("SPINE_BONE", 480, 1.25, "BONE"),
    ], **kw)


def abdomen(nom="TEST^ABDOMEN", pid="1248001", n=288, **kw) -> ExamenSynth:
    return ExamenSynth(nom=nom, patient_id=pid, series=[
        SerieSynth("Scout", 1, scout=True),
        SerieSynth("ABD_STND", n, 1.25, "STND"),
        SerieSynth("ABD_BONE", n, 1.25, "BONE"),
    ], **kw)


def cerebral(nom="TEST^CEREBRAL", pid="01", **kw) -> ExamenSynth:
    return ExamenSynth(nom=nom, patient_id=pid, series=[
        SerieSynth("Scout", 1, scout=True),
        SerieSynth("HEAD_STND", 144, 1.25, "STND"),
    ], **kw)
