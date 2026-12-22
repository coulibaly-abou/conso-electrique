"""Entraîne LightGBM et le compare à la référence J-7 et à la prévision officielle de RTE.

    python -m ml.train            # écrit ml/models/model_v1.joblib et rapport_v1.json

1. Réglages choisis par validation glissante : 4 semestres successifs, tous avant le test.
2. Évaluation unique sur l'année de test, jamais utilisée avant.
3. Réentraînement sur toutes les données consolidées pour l'usage quotidien.
Le modèle n'est « retenu » que s'il bat la référence J-7 (MAE) sur le test.
"""

import argparse
import json
import logging
import os
from datetime import datetime, timezone
from itertools import product
from pathlib import Path

import joblib
import lightgbm as lgb
import pandas as pd

from ml import features as F
from ml.mesures import en_pointe, erreurs
from ml.modele import BASES, prevoir_jours

logger = logging.getLogger("ml.train")

DOSSIER_MODELES = Path(__file__).resolve().parent / "models"
DEBUT_TEST = pd.Timestamp("2025-11-01")
FIN_TEST = pd.Timestamp("2026-10-31")
NB_PLIS = 4
FENETRES_ANNEES = (4, 8)
PARAMETRES = {
    "objective": "l1",
    "metric": "l1",
    "learning_rate": 0.05,
    "num_leaves": 63,
    "min_data_in_leaf": 100,
    "feature_fraction": 0.8,
    "bagging_fraction": 0.8,
    "bagging_freq": 1,
    "seed": 2026,
    "deterministic": True,
    "force_row_wise": True,
    "num_threads": 4,
    "verbose": -1,
}

SQL = "SELECT horodatage, consommation_mw, prevision_rte_j1_mw FROM core_mesure ORDER BY horodatage"


def charger(connexion) -> pd.DataFrame:
    with connexion.cursor() as curseur:
        curseur.execute(SQL)
        mesures = pd.DataFrame(curseur.fetchall(), columns=["horodatage", "consommation_mw", "prevision_rte_j1_mw"])
    mesures["horodatage"] = pd.to_datetime(mesures["horodatage"], utc=True)
    return mesures


def periode(jeu: pd.DataFrame, debut: pd.Timestamp, fin: pd.Timestamp) -> pd.DataFrame:
    return jeu[(jeu["jour"] >= debut) & (jeu["jour"] < fin)]


def entrainer(jeu: pd.DataFrame, base: str, tours: int, validation: pd.DataFrame | None = None) -> lgb.Booster:
    def donnees(d: pd.DataFrame, reference=None) -> lgb.Dataset:
        return lgb.Dataset(d[F.VARIABLES], d["cible"] - BASES[base](d), reference=reference)

    entrainement = donnees(jeu)
    if validation is None:
        return lgb.train(PARAMETRES, entrainement, num_boost_round=tours)
    return lgb.train(
        PARAMETRES, entrainement, num_boost_round=tours, valid_sets=[donnees(validation, entrainement)],
        callbacks=[lgb.early_stopping(60, verbose=False)],
    )


def valider(jeu: pd.DataFrame, debut_test: pd.Timestamp) -> list[dict]:
    """Validation glissante : chaque pli s'entraîne sur le passé et se mesure sur les 6 mois suivants."""
    resultats = []
    for base, annees in product(BASES, FENETRES_ANNEES):
        maes, tours = [], []
        for pli in range(NB_PLIS, 0, -1):
            debut = debut_test - pd.DateOffset(months=6 * pli)
            fin = debut + pd.DateOffset(months=6)
            passe = periode(jeu, debut - pd.DateOffset(years=annees), debut)
            modele = entrainer(passe, base, 1500, periode(jeu, debut, fin))
            maes.append(modele.best_score["valid_0"]["l1"])
            tours.append(modele.best_iteration)
        resultats.append({
            "base": base, "annees": annees, "mae": sum(maes) / len(maes),
            "mae_par_pli": [round(m, 1) for m in maes], "tours": round(sum(tours) / len(tours)),
        })
        logger.info("Validation %s, %d ans : MAE %.0f MW", base, annees, resultats[-1]["mae"])
    return resultats


def evaluer(mesures: pd.DataFrame, table: pd.DataFrame, paquet: dict, debut: pd.Timestamp, fin: pd.Timestamp) -> dict:
    """Référence, modèle et RTE sur exactement les mêmes demi-heures."""
    previsions = prevoir_jours(table, pd.date_range(debut, fin, freq="D"), paquet)
    ensemble = previsions.merge(mesures, on="horodatage").dropna()
    pointe = en_pointe(ensemble["horodatage"])
    return {
        nom: erreurs(ensemble["consommation_mw"], ensemble[colonne], pointe)
        for nom, colonne in (("reference_j7", "reference"), ("lightgbm", "modele"), ("rte_j1", "prevision_rte_j1_mw"))
    }


def executer(mesures: pd.DataFrame, version: str, debut_test=DEBUT_TEST, fin_test=FIN_TEST) -> dict:
    table = F.grille(mesures[mesures["horodatage"] < (fin_test + pd.Timedelta(days=1)).tz_localize(F.PARIS)])
    jeu = F.ajouter_cible(F.construire(table, table.index), table)
    jeu = jeu[F.utilisable(jeu) & jeu["cible"].notna()]

    essais = valider(jeu, debut_test)
    choix = min(essais, key=lambda e: e["mae"])

    def assembler(avant: pd.Timestamp) -> dict:
        passe = periode(jeu, avant - pd.DateOffset(years=choix["annees"]), avant)
        return {"modele": entrainer(passe, choix["base"], choix["tours"]), "base": choix["base"], "variables": F.VARIABLES}

    evaluation = assembler(debut_test)
    test = evaluer(mesures, table, evaluation, debut_test, fin_test)
    production = assembler(fin_test + pd.Timedelta(days=1))
    importance = pd.Series(
        evaluation["modele"].feature_importance("gain"), index=F.VARIABLES).sort_values(ascending=False)

    rapport = {
        "version": f"lgbm_{version}",
        "date_entrainement": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "choix": choix,
        "validation_glissante": essais,
        "test": {"debut": str(debut_test.date()), "fin": str(fin_test.date()), **test},
        "importance_pct": (100 * importance / importance.sum()).round(1).head(10).to_dict(),
        "retenu": test["lightgbm"]["mae"] < test["reference_j7"]["mae"],
    }
    DOSSIER_MODELES.mkdir(exist_ok=True)
    joblib.dump({"rapport": rapport, "evaluation": evaluation, "production": production},
                DOSSIER_MODELES / f"model_{version}.joblib", compress=3)
    (DOSSIER_MODELES / f"rapport_{version}.json").write_text(
        json.dumps(rapport, indent=2, ensure_ascii=False), encoding="utf-8")
    return rapport


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", default="v1")
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from django.db import connection

    rapport = executer(charger(connection), arguments.version)
    print(f"Test du {rapport['test']['debut']} au {rapport['test']['fin']}")
    for nom in ("reference_j7", "lightgbm", "rte_j1"):
        m = rapport["test"][nom]
        print(f"  {nom:13} MAE {m['mae']:6.0f} MW  MAPE {m['mape']:.2%}  pointe {m['mae_pointe']:6.0f} MW"
              f"  biais {m['biais']:+6.0f} MW  sans biais {m['mae_sans_biais']:6.0f} MW  ({m['n']} demi-heures)")
    print("  => modèle retenu" if rapport["retenu"] else "  => modèle NON retenu : la référence J-7 reste active")


if __name__ == "__main__":
    main()
