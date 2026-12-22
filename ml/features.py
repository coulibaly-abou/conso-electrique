"""Variables de prévision, partagées par l'entraînement et par l'application.

Une ligne = une demi-heure du jour J à prévoir. Le calcul se fait la veille (J-1) à 20 h 30 :
les seules mesures utilisées sont celles de J-2 et avant, et celles de J-1 jusqu'à 18 h 30.
La soirée de J-1 n'est jamais utilisée, car elle n'est pas encore connue.
"""

from datetime import date, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from ml import calendrier

PARIS = ZoneInfo("Europe/Paris")
CRENEAUX = 48
DERNIER_CRENEAU_CONNU = 37  # créneau de 18 h 30 à J-1
VARIABLES = [
    "creneau", "jour_semaine", "jour_annee", "mois", "ferie", "ferie_veille", "ferie_lendemain", "pont", "fin_annee",
    "j2", "j7", "j14", "ferie_j7", "moy_j2", "moy_j7", "moy_7j", "ecart_j2_j9",
    "veille_moyenne", "veille_evolution", "veille_dernier", "veille_creneau",
]


def grille(mesures: pd.DataFrame) -> pd.DataFrame:
    """Tableau jour local × 48 créneaux, depuis des mesures UTC (horodatage, consommation_mw).

    Changement d'heure : l'heure répétée en octobre est moyennée ; l'heure absente en mars est
    interpolée. Un trou de plus de 2 heures reste vide : le jour concerné sera écarté.
    """
    mesures = mesures.dropna(subset=["consommation_mw"])
    local = pd.to_datetime(mesures["horodatage"], utc=True).dt.tz_convert(PARIS)
    table = (
        pd.DataFrame({
            "jour": local.dt.tz_localize(None).dt.normalize(),
            "creneau": local.dt.hour * 2 + local.dt.minute // 30,
            "mw": mesures["consommation_mw"].astype(float),
        })
        .pivot_table(index="jour", columns="creneau", values="mw", aggfunc="mean")
        .reindex(columns=range(CRENEAUX))
    )
    if table.empty:
        return table
    table = table.reindex(pd.date_range(table.index.min(), table.index.max(), freq="D"))
    return table.interpolate(axis=1, limit=4, limit_area="inside")


def construire(table: pd.DataFrame, jours: pd.DatetimeIndex) -> pd.DataFrame:
    """Variables des jours demandés. Les valeurs inconnues restent vides (NaN)."""
    etendue = table.reindex(table.index.union(jours))
    etendue = etendue.reindex(pd.date_range(etendue.index.min(), etendue.index.max(), freq="D"))

    def decale(source: pd.DataFrame, n: int) -> np.ndarray:
        return source.shift(n).reindex(jours).to_numpy()

    # J-1 : on efface explicitement tout ce qui suit 18 h 30
    veille = decale(etendue, 1).copy()
    veille[:, DERNIER_CRENEAU_CONNU + 1:] = np.nan
    j2, j7, j8, j9, j14 = (decale(etendue, n) for n in (2, 7, 8, 9, 14))
    connus = slice(0, DERNIER_CRENEAU_CONNU + 1)
    moyenne = etendue.mean(axis=1, skipna=False)
    moy = {n: moyenne.shift(n).reindex(jours).to_numpy() for n in (2, 7, 9)}
    moy_7j = moyenne.rolling(7, min_periods=5).mean().shift(2).reindex(jours).to_numpy()

    def par_creneau(valeurs) -> np.ndarray:
        return np.repeat(np.asarray(valeurs), CRENEAUX)

    dates = [j.date() for j in jours]
    un = timedelta(days=1)
    veille_moyenne = veille[:, connus].mean(axis=1) if len(jours) else np.array([])
    jeu = pd.DataFrame({
        "jour": np.repeat(jours, CRENEAUX),
        "creneau": np.tile(np.arange(CRENEAUX), len(jours)),
        "jour_semaine": par_creneau(jours.day_of_week),
        "jour_annee": par_creneau(jours.day_of_year),
        "mois": par_creneau(jours.month),
        "ferie": par_creneau([calendrier.est_ferie(d) for d in dates]).astype(int),
        "ferie_veille": par_creneau([calendrier.est_ferie(d - un) for d in dates]).astype(int),
        "ferie_lendemain": par_creneau([calendrier.est_ferie(d + un) for d in dates]).astype(int),
        "pont": par_creneau([calendrier.est_pont(d) for d in dates]).astype(int),
        "fin_annee": par_creneau([calendrier.est_fin_annee(d) for d in dates]).astype(int),
        "j2": j2.ravel(),
        "j7": j7.ravel(),
        "j14": j14.ravel(),
        "ferie_j7": par_creneau([calendrier.est_ferie(d - 7 * un) for d in dates]).astype(int),
        "moy_j2": par_creneau(moy[2]),
        "moy_j7": par_creneau(moy[7]),
        "moy_7j": par_creneau(moy_7j),
        "ecart_j2_j9": par_creneau(moy[2] - moy[9]),
        "veille_moyenne": par_creneau(veille_moyenne),
        # Hier par rapport au même jour une semaine avant, aux mêmes heures : effet météo récent
        "veille_evolution": par_creneau(veille_moyenne - j8[:, connus].mean(axis=1)),
        "veille_dernier": par_creneau(veille[:, DERNIER_CRENEAU_CONNU]),
        "veille_creneau": veille.ravel(),
    })
    return jeu


def ajouter_cible(jeu: pd.DataFrame, table: pd.DataFrame) -> pd.DataFrame:
    cible = table.reindex(pd.DatetimeIndex(jeu["jour"].unique())).to_numpy().ravel()
    return jeu.assign(cible=cible)


def utilisable(jeu: pd.DataFrame) -> pd.Series:
    """La prévision part de J-7 : sans J-7, J-2 et la veille, on ne prévoit pas."""
    return jeu[["j7", "j2", "veille_moyenne"]].notna().all(axis=1)


def creneaux_du_jour(jour: date) -> pd.DataFrame:
    """Horodatages UTC du jour local et leur créneau : 48 lignes, 46 ou 50 au changement d'heure."""
    debut = pd.Timestamp(jour).tz_localize(PARIS)
    fin = pd.Timestamp(jour + timedelta(days=1)).tz_localize(PARIS)
    local = pd.date_range(debut, fin, freq="30min", inclusive="left")
    return pd.DataFrame({"horodatage": local.tz_convert("UTC"), "creneau": local.hour * 2 + local.minute // 30})
