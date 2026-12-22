"""Prévisions en base : référence J-7 et modèle actif, puis alertes de pic."""

import logging
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from pathlib import Path

import joblib
import pandas as pd
from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from ml import features as F
from ml.modele import prevoir_jours

from .collecte import Bilan
from .models import Alerte, Mesure, Prevision, Seuil, VersionModele

logger = logging.getLogger(__name__)

REFERENCE = "reference_j7"
HEURE_CALCUL = time(20, 30)  # les mesures de J-1 utilisées s'arrêtent à 18 h 30
HISTORIQUE_NECESSAIRE = timedelta(days=17)
RATTRAPAGE_MAX = 14  # jours recalculés après une panne


class ModeleAbsent(Exception):
    """Aucun modèle entraîné : lancer « python -m ml.train » puis « enregistrer_modele »."""


def chemin_modele(version: str = "v1") -> Path:
    return Path(settings.ML_MODELS_DIR) / f"model_{version}.joblib"


@lru_cache(maxsize=2)
def _charger(chemin: str, _modifie: float) -> dict:
    return joblib.load(chemin)


def charger_modele(version: str = "v1") -> dict:
    chemin = chemin_modele(version)
    if not chemin.exists():
        raise ModeleAbsent(ModeleAbsent.__doc__)
    return _charger(str(chemin), chemin.stat().st_mtime)


def _mesures(debut: datetime, fin: datetime) -> pd.DataFrame:
    lignes = Mesure.objects.filter(
        horodatage__gte=debut, horodatage__lt=fin, consommation_mw__isnull=False
    ).values_list("horodatage", "consommation_mw")
    return pd.DataFrame(list(lignes), columns=["horodatage", "consommation_mw"])


def _minuit(jour: date) -> datetime:
    return datetime.combine(jour, time(), tzinfo=F.PARIS)


SQL_ENREGISTRER = """
INSERT INTO core_prevision AS p (horodatage_cible, date_calcul, valeur_mw, version_modele_id)
SELECT * FROM unnest(%s::timestamptz[], %s::timestamptz[], %s::int[], %s::bigint[])
ON CONFLICT (horodatage_cible, version_modele_id) DO UPDATE
SET valeur_mw = EXCLUDED.valeur_mw, date_calcul = EXCLUDED.date_calcul
WHERE p.valeur_mw <> EXCLUDED.valeur_mw
RETURNING (xmax = 0)
"""


def _enregistrer(previsions: pd.DataFrame, colonne: str, version: VersionModele, calcul: datetime) -> Bilan:
    valides = previsions.dropna(subset=[colonne])
    n = len(valides)
    if not n:
        return Bilan()
    with connection.cursor() as curseur:
        curseur.execute(SQL_ENREGISTRER, [
            [h.to_pydatetime() for h in valides["horodatage"]], [calcul] * n,
            [round(v) for v in valides[colonne]], [version.pk] * n,
        ])
        ajouts = [a for (a,) in curseur.fetchall()]
    return Bilan(sum(ajouts), len(ajouts) - sum(ajouts))


@transaction.atomic
def generer(debut: date, fin: date, version: VersionModele, paquet: dict | None) -> Bilan:
    """Calcule et enregistre les prévisions des jours [debut, fin], modèle et référence."""
    jours = pd.date_range(debut, fin, freq="D")
    table = F.grille(_mesures(_minuit(debut) - HISTORIQUE_NECESSAIRE, _minuit(fin)))
    if table.empty:
        return Bilan()
    previsions = prevoir_jours(table, jours, paquet)
    reference = VersionModele.objects.get(nom=REFERENCE)
    calcul = timezone.now()
    bilan = _enregistrer(previsions, "reference", reference, calcul)
    if paquet:
        bilan += _enregistrer(previsions, "modele", version, calcul)
    return bilan


def dernier_jour_calculable(maintenant: datetime) -> date:
    """Demain à partir de 20 h 30, aujourd'hui avant."""
    local = maintenant.astimezone(F.PARIS)
    return local.date() + timedelta(days=1 if local.time() >= HEURE_CALCUL else 0)


def generer_manquantes(maintenant: datetime | None = None) -> Bilan:
    """Calcule les jours sans prévision du modèle actif, jusqu'au dernier jour calculable."""
    dernier = dernier_jour_calculable(maintenant or timezone.now())
    actif = VersionModele.objects.filter(actif=True).first()
    if actif is None:
        raise ModeleAbsent(ModeleAbsent.__doc__)
    paquet = None if actif.nom == REFERENCE else charger_modele()["production"]
    premier = dernier - timedelta(days=RATTRAPAGE_MAX)
    bilan = Bilan()
    for n in range(RATTRAPAGE_MAX + 1):
        jour = premier + timedelta(days=n)
        debut, fin = _minuit(jour), _minuit(jour + timedelta(days=1))
        if actif.previsions.filter(horodatage_cible__gte=debut, horodatage_cible__lt=fin).exists():
            continue
        bilan += generer(jour, jour, actif, paquet)
        mettre_a_jour_alerte(jour)
    return bilan


def seuil_actuel() -> Seuil | None:
    return Seuil.objects.first()


def mettre_a_jour_alerte(jour: date) -> Alerte | None:
    """Une alerte par jour si le pic prévu par le modèle actif dépasse le seuil en vigueur."""
    seuil = seuil_actuel()
    pic = (
        Prevision.objects.filter(
            version_modele__actif=True, horodatage_cible__gte=_minuit(jour),
            horodatage_cible__lt=_minuit(jour + timedelta(days=1)),
        ).order_by("-valeur_mw", "horodatage_cible").first()
    )
    existante = Alerte.objects.filter(jour=jour).first()
    if seuil is None or pic is None or pic.valeur_mw <= seuil.valeur_mw:
        if existante and existante.statut != Alerte.Statut.ANNULEE:
            existante.statut = Alerte.Statut.ANNULEE
            existante.save(update_fields=["statut"])
        return None
    valeurs = {"horodatage_cible": pic.horodatage_cible, "valeur_prevue": pic.valeur_mw, "seuil": seuil.valeur_mw}
    if existante is None:
        return Alerte.objects.create(jour=jour, **valeurs)
    if existante.statut == Alerte.Statut.ANNULEE:
        existante.statut = Alerte.Statut.NOUVELLE
    for champ, valeur in valeurs.items():
        setattr(existante, champ, valeur)
    existante.save()
    return existante


def changer_seuil(valeur_mw: int, auteur) -> Seuil:
    """Nouveau seuil : les alertes d'aujourd'hui et des jours suivants sont recalculées."""
    seuil = Seuil.objects.create(valeur_mw=valeur_mw, auteur=auteur)
    aujourdhui = timezone.now().astimezone(F.PARIS).date()
    for n in range(2):
        mettre_a_jour_alerte(aujourdhui + timedelta(days=n))
    return seuil


def comparer(debut: datetime, fin: datetime, version: VersionModele) -> dict:
    """Erreurs du modèle, de la référence et de RTE sur les mêmes demi-heures de [debut, fin[."""
    from ml.mesures import en_pointe, erreurs

    with connection.cursor() as curseur:
        curseur.execute(
            """
            SELECT m.horodatage, m.consommation_mw, m.prevision_rte_j1_mw, p.valeur_mw, r.valeur_mw
            FROM core_mesure m
            JOIN core_prevision p ON p.horodatage_cible = m.horodatage AND p.version_modele_id = %s
            JOIN core_prevision r ON r.horodatage_cible = m.horodatage
            JOIN core_versionmodele v ON v.id = r.version_modele_id AND v.nom = %s
            WHERE m.horodatage >= %s AND m.horodatage < %s
              AND m.consommation_mw IS NOT NULL AND m.prevision_rte_j1_mw IS NOT NULL
            """,
            [version.pk, REFERENCE, debut, fin],
        )
        donnees = pd.DataFrame(curseur.fetchall(), columns=["horodatage", "reel", "rte", "modele", "reference"])
    pointe = en_pointe(donnees["horodatage"]) if len(donnees) else []
    return {nom: erreurs(donnees["reel"], donnees[nom], pointe) for nom in ("modele", "rte", "reference")}
