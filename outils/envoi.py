"""Envoi DICOM (C-STORE) d'examens synthetiques, comme le ferait le scanner."""
from __future__ import annotations

from dataclasses import dataclass

from pydicom.dataset import Dataset
from pynetdicom import AE
from pynetdicom.sop_class import CTImageStorage


@dataclass
class ResultatEnvoi:
    envoyees: int
    acceptees: int
    refusees: int
    interrompu: bool


def envoyer(datasets: list[Dataset], hote: str, port: int, aet_appele: str = "VITAFILM",
            aet_appelant: str = "SIMU_CT", couper_apres: int | None = None) -> ResultatEnvoi:
    """Envoie les images. couper_apres=N : coupe brutalement l'association apres N images."""
    ae = AE(ae_title=aet_appelant)
    ae.add_requested_context(CTImageStorage)
    assoc = ae.associate(hote, port, ae_title=aet_appele)
    if not assoc.is_established:
        raise ConnectionError(f"Association refusee par {aet_appele}@{hote}:{port}")
    envoyees = acceptees = refusees = 0
    interrompu = False
    try:
        for ds in datasets:
            if couper_apres is not None and envoyees >= couper_apres:
                interrompu = True
                assoc.abort()
                break
            statut = assoc.send_c_store(ds)
            envoyees += 1
            if statut and statut.Status == 0x0000:
                acceptees += 1
            else:
                refusees += 1
    finally:
        if assoc.is_established:
            assoc.release()
    return ResultatEnvoi(envoyees, acceptees, refusees, interrompu)


if __name__ == "__main__":
    import argparse

    from outils import synth

    p = argparse.ArgumentParser(description="Envoie un examen synthetique a VITAFILM")
    p.add_argument("examen", choices=["lombaire", "abdomen", "cerebral"])
    p.add_argument("--hote", default="127.0.0.1")
    p.add_argument("--port", type=int, default=11112)
    p.add_argument("--couper", type=int, default=None, help="couper l'envoi apres N images")
    p.add_argument("--nom", default=None)
    p.add_argument("--id", default=None)
    p.add_argument("--taille", type=int, default=128)
    a = p.parse_args()
    kw = {"taille": a.taille}
    if a.nom:
        kw["nom"] = a.nom
    if a.id:
        kw["pid"] = a.id
    ex = getattr(synth, a.examen)(**kw)
    r = envoyer(synth.generer(ex), a.hote, a.port, couper_apres=a.couper)
    print(f"{r.envoyees} envoyees, {r.acceptees} acceptees, {r.refusees} refusees"
          + (" - ENVOI COUPE" if r.interrompu else ""))
