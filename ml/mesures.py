"""Mesures d'erreur, identiques pour la référence, le modèle et RTE."""

import numpy as np
import pandas as pd

from ml import calendrier
from ml.features import PARIS


def en_pointe(horodatages: pd.Series) -> np.ndarray:
    """Heures de pointe : 8 h-13 h et 18 h-20 h, les jours ouvrés."""
    local = pd.to_datetime(horodatages, utc=True).dt.tz_convert(PARIS)
    ouvre = (local.dt.day_of_week < 5) & ~local.dt.date.map(calendrier.est_ferie)
    heure = local.dt.hour
    return (ouvre & (heure.between(8, 12) | heure.between(18, 19))).to_numpy(dtype=bool)


def erreurs(reel, prevu, pointe) -> dict:
    reel, prevu, pointe = np.asarray(reel, float), np.asarray(prevu, float), np.asarray(pointe, bool)
    if not len(reel):
        return {"mae": None, "mape": None, "mae_pointe": None, "biais": None, "mae_sans_biais": None, "n": 0}
    ecart = np.abs(reel - prevu)
    return {
        "mae": float(ecart.mean()),
        "mape": float((ecart / reel).mean()),
        "mae_pointe": float(ecart[pointe].mean()) if pointe.any() else None,
        "biais": float((prevu - reel).mean()),
        # Erreur qui resterait si le décalage moyen était corrigé (favorable à la prévision évaluée)
        "mae_sans_biais": float(np.abs(prevu - reel - (prevu - reel).mean()).mean()),
        "n": int(len(reel)),
    }
