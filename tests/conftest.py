from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest
from django.contrib.auth.models import Group, User
from django.core.cache import cache
from django.db import connection
from django.utils import timezone as tz
from rest_framework.test import APIClient

from core import previsions
from core.eco2mix import Ligne
from core.models import Mesure, VersionModele
from ml.features import PARIS


def consommation(instants: pd.DatetimeIndex) -> np.ndarray:
    """Série artificielle : cycle du jour, baisse le week-end, saison, léger bruit reproductible."""
    local = instants.tz_convert(PARIS)
    heure = local.hour + local.minute / 60
    bruit = np.random.default_rng(1).normal(0, 300, len(instants))
    return (
        50_000 + 6_000 * np.sin((heure - 8) / 24 * 2 * np.pi) - 5_000 * (local.day_of_week >= 5)
        + 9_000 * np.cos(local.day_of_year / 365 * 2 * np.pi) + bruit
    ).round()


def serie(debut: str, fin: str) -> pd.DataFrame:
    instants = pd.date_range(debut, fin, freq="30min", tz="UTC", inclusive="left")
    valeurs = consommation(instants)
    return pd.DataFrame({"horodatage": instants, "consommation_mw": valeurs, "prevision_rte_j1_mw": valeurs + 500})


def ligne(horodatage: datetime, conso=50_000, rte=50_500, source="TEMPS_REEL", productions=(("nucleaire", 40_000),)) -> Ligne:
    return Ligne(horodatage, conso, rte, source, productions)


@pytest.fixture(scope="session")
def django_db_setup(django_db_setup, django_db_blocker):
    """Coupe le nettoyage automatique de PostgreSQL dans la base de test.

    Chaque test annule ses lignes. Un nettoyage à ce moment-là fait croire que les tables sont vides,
    et les requêtes du test suivant peuvent alors durer plusieurs minutes.
    """
    with django_db_blocker.unblock(), connection.cursor() as curseur:
        for table in ("core_mesure", "core_production", "core_prevision", "core_jourferie"):
            curseur.execute(f"ALTER TABLE {table} SET (autovacuum_enabled = false)")


@pytest.fixture(autouse=True)
def cache_vide():
    cache.clear()


@pytest.fixture
def mesures_en_base(db):
    """40 jours de mesures, jusqu'au 10/12/2026 à 18 h 30 (heure de Paris)."""
    donnees = serie("2026-11-01", "2026-12-10 18:00")
    Mesure.objects.bulk_create([
        Mesure(horodatage=h.to_pydatetime(), consommation_mw=int(c), prevision_rte_j1_mw=int(r), source="TEMPS_REEL")
        for h, c, r in donnees.itertuples(index=False)
    ])
    return donnees


@pytest.fixture
def reference_active(db) -> VersionModele:
    return VersionModele.objects.create(nom=previsions.REFERENCE, date_entrainement=tz.now(), actif=True)


@pytest.fixture
def le_10_decembre_a_20h31() -> datetime:
    return datetime(2026, 12, 10, 20, 31, tzinfo=PARIS)


def compte(role: str) -> User:
    utilisateur = User.objects.create_user(role.lower(), password="mot-de-passe-de-test")
    utilisateur.groups.add(Group.objects.get(name=role))
    return utilisateur


@pytest.fixture
def analyste(db) -> User:
    return compte("Analyste")


@pytest.fixture
def administrateur(db) -> User:
    return compte("Administrateur")


@pytest.fixture
def api(analyste) -> APIClient:
    client = APIClient()
    client.force_authenticate(analyste)
    return client


UTC = timezone.utc
__all__ = ["UTC", "consommation", "date", "ligne", "serie", "timedelta"]
