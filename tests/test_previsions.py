from datetime import date, datetime

import pytest
from django.core.management import CommandError, call_command
from django.db import connection

from core import previsions
from core.management.commands.planificateur import prochain_passage
from core.models import Alerte, JournalCollecte, Mesure, Prevision, Seuil, VersionModele
from core.periodes import bornes
from ml import train
from ml.features import PARIS

from .conftest import serie

DEMAIN = date(2026, 12, 11)
pytestmark = pytest.mark.django_db


def previsions_du(jour: date):
    debut, fin = bornes(jour, jour)
    return Prevision.objects.filter(version_modele__actif=True, horodatage_cible__gte=debut, horodatage_cible__lt=fin)


def test_demain_n_est_calculable_qu_a_partir_de_20h30():
    assert previsions.dernier_jour_calculable(datetime(2026, 12, 10, 20, 29, tzinfo=PARIS)) == date(2026, 12, 10)
    assert previsions.dernier_jour_calculable(datetime(2026, 12, 10, 20, 30, tzinfo=PARIS)) == DEMAIN


def test_48_valeurs_pour_demain_sans_doublon(mesures_en_base, reference_active, le_10_decembre_a_20h31):
    premier = previsions.generer_manquantes(le_10_decembre_a_20h31)
    second = previsions.generer_manquantes(le_10_decembre_a_20h31)
    assert previsions_du(DEMAIN).count() == 48
    assert premier.ajoutees == 48 * 15 and second.ajoutees == 0


def test_sans_les_mesures_de_la_veille_on_ne_prevoit_pas(mesures_en_base, reference_active, le_10_decembre_a_20h31):
    Mesure.objects.filter(horodatage__gte=datetime(2026, 12, 10, 8, tzinfo=PARIS)).delete()
    previsions.generer_manquantes(le_10_decembre_a_20h31)
    assert not previsions_du(DEMAIN).exists() and previsions_du(date(2026, 12, 10)).exists()


def test_generer_sans_modele_explique_quoi_faire(db):
    with pytest.raises(previsions.ModeleAbsent, match="ml.train"):
        previsions.generer_manquantes()


def test_alerte_selon_le_seuil(mesures_en_base, reference_active, le_10_decembre_a_20h31):
    previsions.generer_manquantes(le_10_decembre_a_20h31)
    pic = previsions_du(DEMAIN).order_by("-valeur_mw").first()
    Seuil.objects.create(valeur_mw=pic.valeur_mw)
    assert previsions.mettre_a_jour_alerte(DEMAIN) is None  # égal au seuil : pas de dépassement
    Seuil.objects.create(valeur_mw=pic.valeur_mw - 1)
    alerte = previsions.mettre_a_jour_alerte(DEMAIN)
    assert (alerte.valeur_prevue, alerte.horodatage_cible) == (pic.valeur_mw, pic.horodatage_cible)
    previsions.mettre_a_jour_alerte(DEMAIN)
    assert Alerte.objects.count() == 1
    Seuil.objects.create(valeur_mw=100_000)
    previsions.mettre_a_jour_alerte(DEMAIN)
    assert Alerte.objects.get().statut == Alerte.Statut.ANNULEE
    Seuil.objects.create(valeur_mw=40_000)
    assert previsions.mettre_a_jour_alerte(DEMAIN).statut == Alerte.Statut.NOUVELLE


def test_planificateur_horaires():
    passage = lambda h, m: prochain_passage(datetime(2026, 12, 10, h, m, 30, tzinfo=PARIS)).strftime("%H:%M")  # noqa: E731
    assert [passage(9, 0), passage(9, 5), passage(20, 6), passage(20, 31), passage(23, 50)] == \
        ["09:05", "10:05", "20:31", "21:05", "00:05"]


def test_planificateur_survit_a_une_collecte_en_echec(reference_active):
    # Base vide : la collecte échoue, la prévision passe quand même, puis l'échec est signalé à l'appelant
    with pytest.raises(CommandError):
        call_command("planificateur", "--une-fois")
    assert JournalCollecte.objects.filter(tache="collecte").exclude(erreur="").count() == 1
    assert JournalCollecte.objects.filter(tache="previsions", erreur="").count() == 1


def test_du_modele_entraine_aux_vues_bi(tmp_path, monkeypatch, settings, le_10_decembre_a_20h31):
    """Chaîne complète : entraînement, enregistrement, comparaison à RTE dans bi.fait_previsions."""
    settings.ML_MODELS_DIR = tmp_path
    monkeypatch.setattr(train, "DOSSIER_MODELES", tmp_path)
    monkeypatch.setattr(train, "FENETRES_ANNEES", (1,))
    monkeypatch.setattr(train, "NB_PLIS", 1)
    donnees = serie("2025-06-01", "2026-12-10 18:00")
    Mesure.objects.bulk_create([
        Mesure(horodatage=h.to_pydatetime(), consommation_mw=int(c), prevision_rte_j1_mw=int(r), source="TEMPS_REEL")
        for h, c, r in donnees.itertuples(index=False)
    ])
    import pandas as pd

    rapport = train.executer(train.charger(connection), "v1", pd.Timestamp("2026-10-01"), pd.Timestamp("2026-10-31"))
    monkeypatch.setattr(previsions, "dernier_jour_calculable", lambda _: DEMAIN)
    call_command("enregistrer_modele")
    call_command("enregistrer_modele")  # relançable
    assert VersionModele.objects.filter(actif=True).count() == 1

    with connection.cursor() as curseur:
        curseur.execute("ANALYZE")  # statistiques périmées après un autre test : la vue bi serait très lente
        curseur.execute("""SELECT modele, avg(erreur_mw), count(*) FROM bi.fait_previsions
                           WHERE periode = 'Année de test' GROUP BY 1""")
        vues = {nom: (float(mae), n) for nom, mae, n in curseur.fetchall()}
    assert len({n for _, n in vues.values()}) == 1  # mêmes demi-heures pour les trois
    assert vues["RTE"][0] == pytest.approx(500)
    assert vues["LightGBM"][0] == pytest.approx(rapport["test"]["lightgbm"]["mae"], abs=1)
    actif = VersionModele.objects.get(actif=True)
    suivi = previsions.comparer(*bornes(date(2026, 11, 1), DEMAIN), actif)
    assert suivi["rte"]["mae"] == pytest.approx(500) and suivi["modele"]["n"] == suivi["rte"]["n"] > 1000
