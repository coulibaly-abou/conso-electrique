"""Jours fériés français (métropole), calculés sans dépendance externe."""

from datetime import date, timedelta
from functools import lru_cache


def paques(annee: int) -> date:
    """Dimanche de Pâques (algorithme grégorien anonyme)."""
    a, b, c = annee % 19, annee // 100, annee % 100
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    mois, jour = divmod(h + m - 7 * n + 114, 31)
    return date(annee, mois, jour + 1)


@lru_cache
def feries(annee: int) -> frozenset[date]:
    p = paques(annee)
    fixes = ((1, 1), (5, 1), (5, 8), (7, 14), (8, 15), (11, 1), (11, 11), (12, 25))
    mobiles = (1, 39, 50)  # lundi de Pâques, Ascension, lundi de Pentecôte
    return frozenset([date(annee, m, j) for m, j in fixes] + [p + timedelta(days=n) for n in mobiles])


def est_ferie(jour: date) -> bool:
    return jour in feries(jour.year)


def est_pont(jour: date) -> bool:
    """Lundi avant un mardi férié, ou vendredi après un jeudi férié."""
    if est_ferie(jour):
        return False
    return (jour.weekday() == 0 and est_ferie(jour + timedelta(days=1))) or (
        jour.weekday() == 4 and est_ferie(jour - timedelta(days=1))
    )


def est_fin_annee(jour: date) -> bool:
    """Semaine de Noël au jour de l'an : l'activité ralentit même les jours ouvrés."""
    return (jour.month == 12 and jour.day >= 24) or (jour.month == 1 and jour.day == 1)
