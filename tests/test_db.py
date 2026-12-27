"""Base SQLite : ecritures tout-ou-rien et acces depuis plusieurs fils (suivi + requetes web)."""
import threading

import pytest

from filming.db import Base


def test_erreur_en_cours_d_ecriture_ne_bloque_pas_la_base(tmp_path):
    b = Base(tmp_path / "t.sqlite")
    b.ecrire_etat("avant", "1")
    with pytest.raises(Exception):
        # 2e image sans les colonnes de la 1re : l'insertion echoue au milieu
        b.remplacer_images("1.2.3", [{"instance_id": "a", "study_uid": "1.2.3"}, {"nimporte": 1}])
    b.ecrire_etat("apres", "2")
    b.cx.close()  # simule un redemarrage : seul ce qui est valide doit rester
    b2 = Base(tmp_path / "t.sqlite")
    assert b2.lire_etat("avant") == "1"
    assert b2.lire_etat("apres") == "2"  # ecrit apres l'erreur : bien enregistre
    assert b2.cx.execute("SELECT COUNT(*) FROM images").fetchone()[0] == 0  # rien a moitie


def test_lectures_et_ecritures_en_parallele(tmp_path):
    b = Base(tmp_path / "t.sqlite")
    erreurs = []

    def ecrire(n):
        try:
            for i in range(100):
                b.journaliser("essai", f"{n}.{i}")
        except Exception as exc:  # pragma: no cover - c'est ce qu'on verifie
            erreurs.append(exc)

    def lire():
        try:
            for _ in range(100):
                b.impressions()
                b.examens()
        except Exception as exc:  # pragma: no cover
            erreurs.append(exc)

    fils = [threading.Thread(target=ecrire, args=(n,)) for n in range(4)] + \
           [threading.Thread(target=lire) for _ in range(4)]
    for t in fils:
        t.start()
    for t in fils:
        t.join()
    assert not erreurs
    assert b.cx.execute("SELECT COUNT(*) FROM journal WHERE action='essai'").fetchone()[0] == 400
