"""Prévision d'une liste de jours à partir d'un modèle enregistré. Code commun à l'évaluation et à l'application."""

import pandas as pd

from ml import features as F

BASES = {
    # Le modèle prévoit l'écart à une base simple, plutôt que la consommation elle-même.
    "j7": lambda jeu: jeu["j7"],
    "j7_evolution": lambda jeu: jeu["j7"] + jeu["veille_evolution"].fillna(0),
}


def predire(paquet: dict, jeu: pd.DataFrame) -> pd.Series:
    ecart = paquet["modele"].predict(jeu[paquet["variables"]])
    return (BASES[paquet["base"]](jeu) + ecart).clip(lower=0)


def prevoir_jours(table: pd.DataFrame, jours: pd.DatetimeIndex, paquet: dict | None) -> pd.DataFrame:
    """Prévisions par horodatage UTC : référence J-7 et, si `paquet` est fourni, modèle.

    Les jours dont les mesures passées manquent sont absents du résultat.
    """
    colonnes = ["horodatage", "reference", "modele"]
    jeu = F.construire(table, jours)
    jeu = jeu[F.utilisable(jeu)]
    if jeu.empty:
        return pd.DataFrame(columns=colonnes)
    jeu = jeu.assign(reference=jeu["j7"], modele=predire(paquet, jeu) if paquet else float("nan"))
    calendrier = pd.concat(
        [F.creneaux_du_jour(j.date()).assign(jour=j) for j in jeu["jour"].drop_duplicates()], ignore_index=True
    )
    return calendrier.merge(jeu[["jour", "creneau", "reference", "modele"]], on=["jour", "creneau"])[colonnes]
