"""Calcule les prévisions manquantes, demain compris à partir de 20 h 30, et les alertes."""

from django.core.management.base import BaseCommand, CommandError

from core import collecte, previsions


class Command(BaseCommand):
    help = __doc__

    def handle(self, *args, **options) -> None:
        journal = collecte.journaliser("previsions", previsions.generer_manquantes)
        if journal.erreur:
            raise CommandError(journal.erreur)
        self.stdout.write(self.style.SUCCESS(f"{journal.lignes_ajoutees} prévisions ajoutées"))
