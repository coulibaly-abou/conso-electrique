"""Bornes en temps local, pour les filtres des pages et de l'API."""

from datetime import date, datetime, time, timedelta

from django.utils import timezone

from ml.features import PARIS


def aujourdhui() -> date:
    return timezone.now().astimezone(PARIS).date()


def bornes(debut: date, fin: date) -> tuple[datetime, datetime]:
    """[debut 0 h, fin + 1 jour 0 h[ à l'heure de Paris."""
    return (
        datetime.combine(debut, time(), tzinfo=PARIS),
        datetime.combine(fin + timedelta(days=1), time(), tzinfo=PARIS),
    )
