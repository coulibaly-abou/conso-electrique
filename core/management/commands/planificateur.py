"""Tourne en continu : collecte et prévisions manquantes, à chaque heure et à 20 h 31."""

import logging
import time
from datetime import datetime, timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections
from django.utils import timezone

from core import collecte, previsions
from core.models import VersionModele
from ml.features import PARIS

logger = logging.getLogger(__name__)
MINUTES = (5, 31)  # hh:05 pour la collecte ; hh:31 pour prévoir demain dès 20 h 31


def prochain_passage(maintenant: datetime) -> datetime:
    """Prochain hh:05, ou 20 h 31 heure de Paris."""
    local = maintenant.astimezone(PARIS).replace(second=0, microsecond=0)
    candidats = [
        local.replace(minute=MINUTES[0]),
        local.replace(minute=MINUTES[0]) + timedelta(hours=1),
        local.replace(hour=20, minute=MINUTES[1]),
    ]
    return min(c for c in candidats if c > maintenant)


class Command(BaseCommand):
    help = __doc__

    def passage(self) -> list[str]:
        """Un passage complet. Renvoie les erreurs inscrites au journal."""
        journal = collecte.journaliser("collecte", collecte.collecter)
        logger.info("Collecte : %d ajoutées, %d modifiées %s",
                    journal.lignes_ajoutees, journal.lignes_modifiees, journal.erreur)
        erreurs = [journal.erreur]
        if VersionModele.objects.filter(actif=True).exists():
            journal = collecte.journaliser("previsions", previsions.generer_manquantes)
            logger.info("Prévisions : %d ajoutées %s", journal.lignes_ajoutees, journal.erreur)
            erreurs.append(journal.erreur)
        return [e for e in erreurs if e]

    def add_arguments(self, parser) -> None:
        parser.add_argument("--une-fois", action="store_true", help="Un seul passage, puis arrêt")

    def handle(self, *args, **options) -> None:
        if options["une_fois"]:
            if erreurs := self.passage():
                raise CommandError(" ; ".join(erreurs))
            return
        while True:
            try:
                self.passage()
            except Exception:  # noqa: BLE001 - base momentanément injoignable : on réessaie au passage suivant
                logger.exception("Passage du planificateur interrompu")
            attente = (prochain_passage(timezone.now()) - timezone.now()).total_seconds()
            time.sleep(max(1, attente))
            close_old_connections()  # la connexion a pu être coupée pendant l'attente
