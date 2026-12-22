from datetime import date

import numpy as np
import pandas as pd
import pytest

from ml import calendrier, features as F, train
from ml.mesures import en_pointe, erreurs
from ml.modele import prevoir_jours

from .conftest import serie


def test_jours_feries():
    assert calendrier.paques(2026) == date(2026, 4, 5) and calendrier.paques(2024) == date(2024, 3, 31)
    assert len(calendrier.feries(2026)) == 11 and calendrier.est_ferie(date(2026, 5, 14))  # Ascension
    assert calendrier.est_pont(date(2026, 5, 15)) and not calendrier.est_pont(date(2026, 5, 14))


@pytest.mark.parametrize("jour, attendu", [
    (date(2026, 3, 29), 46), (date(2026, 10, 25), 50), (date(2026, 12, 1), 48),
])
def test_nombre_de_demi_heures_au_changement_d_heure(jour, attendu):
    creneaux = F.creneaux_du_jour(jour)
    assert len(creneaux) == attendu and creneaux["horodatage"].is_unique


def test_la_grille_est_complete_au_changement_d_heure():
    table = F.grille(serie("2026-03-20", "2026-04-05"))
    assert table.loc["2026-03-29"].notna().all()


def test_un_long_trou_ecarte_le_jour():
    donnees = serie("2026-11-01", "2026-12-01")
    trou = donnees["horodatage"].between("2026-11-20 06:00+00:00", "2026-11-20 14:00+00:00")
    table = F.grille(donnees[~trou])
    jeu = F.construire(table, pd.DatetimeIndex(["2026-11-22"]))  # J-2 = 20 novembre
    assert not F.utilisable(jeu).all()


def test_aucune_mesure_posterieure_au_calcul_n_est_utilisee():
    """La veille après 18 h 30 et le jour même peuvent changer : les variables, non."""
    donnees = serie("2026-10-20", "2026-11-20")
    jour = pd.DatetimeIndex(["2026-11-18"])
    limite = pd.Timestamp("2026-11-17 18:30", tz=F.PARIS)
    futur = donnees.copy()
    futur.loc[futur["horodatage"] > limite, "consommation_mw"] = 1
    pd.testing.assert_frame_equal(
        F.construire(F.grille(donnees), jour)[F.VARIABLES], F.construire(F.grille(futur), jour)[F.VARIABLES])
    # Contrôle du test lui-même : une mesure connue, elle, change bien les variables
    passe = donnees.copy()
    passe.loc[passe["horodatage"] == limite, "consommation_mw"] = 1
    assert not F.construire(F.grille(passe), jour)[F.VARIABLES].equals(F.construire(F.grille(donnees), jour)[F.VARIABLES])


def test_la_reference_est_la_meme_heure_sept_jours_avant():
    donnees = serie("2026-11-01", "2026-12-01")
    prevues = prevoir_jours(F.grille(donnees), pd.DatetimeIndex(["2026-11-20"]), None)
    reel = donnees.set_index("horodatage")["consommation_mw"]
    attendu = reel.loc[prevues["horodatage"] - pd.Timedelta(days=7)].to_numpy()
    assert len(prevues) == 48 and np.array_equal(prevues["reference"].to_numpy(), attendu)


def test_erreurs_et_heures_de_pointe():
    instants = pd.Series(pd.to_datetime(["2026-12-01 09:00", "2026-12-01 02:00", "2026-12-25 09:00"]).tz_localize(F.PARIS))
    pointe = en_pointe(instants)
    assert pointe.tolist() == [True, False, False]
    m = erreurs([100, 200, 100], [110, 180, 100], pointe)
    assert m["mae"] == 10 and m["mae_pointe"] == 10 and m["mape"] == pytest.approx(0.2 / 3)
    decale = erreurs([100, 200], [90, 190], [True, True])
    assert decale["mae"] == 10 and decale["biais"] == -10 and decale["mae_sans_biais"] == 0
    assert erreurs([], [], [])["mae"] is None


def test_entrainement_complet_sur_une_serie_artificielle(tmp_path, monkeypatch):
    monkeypatch.setattr(train, "DOSSIER_MODELES", tmp_path)
    monkeypatch.setattr(train, "FENETRES_ANNEES", (1,))
    monkeypatch.setattr(train, "NB_PLIS", 1)
    rapport = train.executer(serie("2024-01-01", "2026-04-01"), "essai", pd.Timestamp("2026-02-01"), pd.Timestamp("2026-03-31"))
    test = rapport["test"]
    assert test["lightgbm"]["n"] == test["rte_j1"]["n"] == test["reference_j7"]["n"] == 59 * 48 - 2
    assert rapport["retenu"] is (test["lightgbm"]["mae"] < test["reference_j7"]["mae"])
    assert test["rte_j1"]["mae"] == pytest.approx(500)
    assert (tmp_path / "model_essai.joblib").exists() and (tmp_path / "rapport_essai.json").exists()
