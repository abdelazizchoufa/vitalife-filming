"""Un examen qui fait echouer l'analyse ne bloque pas la reception des suivants (sans Orthanc reel)."""
import httpx
import pytest

from filming.db import Base
from filming.suivi import Suivi


class FauxOrthanc:
    def __init__(self, changements):
        self.liste = changements

    def changements(self, depuis, limite=500):
        reste = [c for c in self.liste if c["Seq"] > depuis]
        return {"Changes": reste, "Last": max([c["Seq"] for c in self.liste] + [depuis]), "Done": True}

    def nb_instances_examen(self, _):
        return 0


def _chg(seq, ident, type_="StableStudy"):
    return {"Seq": seq, "ResourceType": "Study", "ChangeType": type_, "ID": ident}


@pytest.fixture
def suivi(tmp_path, monkeypatch):
    s = Suivi(cfg=None, orthanc=FauxOrthanc([_chg(1, "abime"), _chg(2, "bon")]), base=Base(tmp_path / "s.sqlite"))
    s.vus = []

    def stable(ident):
        if ident == "abime":
            raise ValueError("image abimee")
        s.vus.append(ident)

    monkeypatch.setattr(s, "examen_stable", stable)
    return s


def test_examen_abime_passe_apres_plusieurs_essais(suivi):
    for _ in range(Suivi.ESSAIS_MAX - 1):
        with pytest.raises(ValueError):
            suivi.tick()
        assert suivi.vus == []  # on reessaie d'abord : l'erreur peut etre passagere
    suivi.tick()
    assert suivi.vus == ["bon"]  # l'examen suivant est bien recu
    assert suivi.base.lire_etat("derniere_seq") == "2"
    j = suivi.base.cx.execute("SELECT detail FROM journal WHERE action='analyse_abandonnee'").fetchall()
    assert len(j) == 1 and "abime" in j[0]["detail"]
    assert suivi.base.lire_etat("echecs_changement:1") is None


def test_orthanc_injoignable_ne_compte_pas_comme_echec(suivi, monkeypatch):
    def coupe(ident):
        raise httpx.ConnectError("Orthanc arrete")

    monkeypatch.setattr(suivi, "examen_stable", coupe)
    for _ in range(Suivi.ESSAIS_MAX + 2):
        with pytest.raises(httpx.ConnectError):
            suivi.tick()
    assert suivi.base.lire_etat("derniere_seq", "0") == "0"  # rien n'est saute
    assert not suivi.base.cx.execute("SELECT 1 FROM journal WHERE action='analyse_abandonnee'").fetchall()
