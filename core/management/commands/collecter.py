"""Collecte les nouvelles mesures (relançable sans doublon)."""

from django.core.management.base import BaseCommand, CommandError

from core import collecte


class Command(BaseCommand):
    help = __doc__

    def handle(self, *args, **options) -> None:
        journal = collecte.journaliser("collecte", collecte.collecter)
        if journal.erreur:
            raise CommandError(journal.erreur)
        self.stdout.write(self.style.SUCCESS(
            f"{journal.lignes_ajoutees} mesures ajoutées, {journal.lignes_modifiees} modifiées"
        ))
