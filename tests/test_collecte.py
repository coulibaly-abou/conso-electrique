from datetime import datetime, timedelta

import pytest
import requests

from core import collecte, eco2mix
from core.models import JournalCollecte, Mesure, Production

from .conftest import UTC, ligne

ENTETE = ";".join(eco2mix.COLONNES)
MIDI = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def rangee(horodatage: str, conso="50000", rte="50500", filieres="1;2;3;4;5;6;7;8") -> str:
    return f"{horodatage};{conso};{rte};{filieres}"


def test_analyser_ecarte_les_quarts_d_heure_et_garde_les_previsions_futures():
    lignes = list(eco2mix.analyser(iter([
        ENTETE,
        rangee("2026-12-01T12:00:00+00:00"),
        rangee("2026-12-01T12:15:00+00:00"),
        rangee("2026-12-01T12:30:00+00:00", conso="", filieres=";;;;;;;"),
        rangee("2026-12-01T13:00:00+00:00", conso="", rte="", filieres=";;;;;;;"),
    ]), "TEMPS_REEL"))
    assert [(x.horodatage.minute, x.consommation) for x in lignes] == [(0, 50000), (30, None)]
    assert len(lignes[0].productions) == 8 and lignes[1].productions == ()


@pytest.mark.parametrize("contenu", [["date_heure;consommation"], [ENTETE, rangee("2026-12-01T12:00:00")]])
def test_analyser_refuse_un_format_inattendu(contenu):
    with pytest.raises(eco2mix.ErreurCollecte):
        list(eco2mix.analyser(iter(contenu), "TEMPS_REEL"))


@pytest.mark.django_db
def test_relancer_deux_fois_l_import_ne_change_pas_le_nombre_de_lignes():
    lot = [ligne(MIDI + timedelta(minutes=30 * n)) for n in range(10)]
    premier, second = collecte.enregistrer(lot), collecte.enregistrer(lot)
    assert (premier.ajoutees, second.ajoutees, second.modifiees) == (10, 0, 0)
    assert Mesure.objects.count() == 10 and Production.objects.count() == 10


@pytest.mark.django_db
def test_une_correction_de_rte_remplace_la_valeur():
    collecte.enregistrer([ligne(MIDI)])
    bilan = collecte.enregistrer([ligne(MIDI, conso=51_000, productions=(("nucleaire", 41_000),))])
    assert (bilan.ajoutees, bilan.modifiees) == (0, 1)
    assert Mesure.objects.get().consommation_mw == 51_000
    assert Production.objects.get().puissance_mw == 41_000


@pytest.mark.django_db
def test_le_temps_reel_n_ecrase_pas_le_consolide():
    collecte.enregistrer([ligne(MIDI, source="CONSOLIDEE")])
    collecte.enregistrer([ligne(MIDI, conso=1, source="TEMPS_REEL", productions=(("nucleaire", 1),))])
    assert Mesure.objects.get().consommation_mw == 50_000
    assert Production.objects.get().puissance_mw == 40_000


@pytest.mark.django_db
def test_une_heure_en_double_dans_un_lot_ne_cree_qu_une_mesure():
    collecte.enregistrer([ligne(MIDI, conso=None, productions=()), ligne(MIDI)])
    assert Mesure.objects.get().consommation_mw == 50_000


@pytest.mark.django_db
def test_une_coupure_en_cours_de_lecture_n_enregistre_rien():
    def interrompu():
        yield ligne(MIDI)
        raise eco2mix.ErreurCollecte("coupure")

    with pytest.raises(eco2mix.ErreurCollecte):
        collecte.enregistrer(interrompu())
    assert Mesure.objects.count() == 0


@pytest.mark.django_db
def test_une_panne_est_journalisee_et_la_collecte_suivante_rattrape_le_retard(monkeypatch):
    collecte.enregistrer([ligne(MIDI)])

    def en_panne(*args, **kwargs):
        raise requests.ConnectionError("réseau coupé")

    monkeypatch.setattr(requests, "get", en_panne)
    journal = collecte.journaliser("collecte", collecte.collecter)
    assert "injoignable" in journal.erreur and Mesure.objects.count() == 1

    # Cinq jours plus tard, la source répond de nouveau
    demandes = []

    def revenue(source, debut=None, fin=None):
        demandes.append(debut)
        if source == "TEMPS_REEL":
            yield from (ligne(MIDI + timedelta(minutes=30 * n)) for n in range(5 * 48 + 1))

    monkeypatch.setattr(eco2mix, "telecharger", revenue)
    journal = collecte.journaliser("collecte", collecte.collecter)
    assert journal.erreur == "" and journal.lignes_ajoutees == 5 * 48
    assert all(d < MIDI for d in demandes)
    assert JournalCollecte.objects.count() == 2


@pytest.mark.django_db
def test_collecter_sans_historique_explique_quoi_faire():
    with pytest.raises(eco2mix.ErreurCollecte, match="import_historique"):
        collecte.collecter()


def test_telecharger_borne_la_periode(monkeypatch):
    recu = {}

    class Reponse:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def raise_for_status(self): pass
        def iter_lines(self, decode_unicode): return iter([ENTETE, rangee("2026-12-01T12:00:00+00:00")])

    monkeypatch.setattr(requests, "get", lambda url, params, **k: recu.update(params, url=url) or Reponse())
    lignes = list(eco2mix.telecharger("TEMPS_REEL", debut=MIDI, fin=MIDI + timedelta(days=1)))
    assert len(lignes) == 1 and "eco2mix-national-tr" in recu["url"]
    assert recu["where"].count("date_heure") == 2 and recu["timezone"] == "UTC"
