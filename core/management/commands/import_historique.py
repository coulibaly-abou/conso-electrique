"""Charge tout l'historique éCO2mix (depuis 2012), puis le temps réel."""

from django.core.management.base import BaseCommand, CommandError

from core import collecte


class Command(BaseCommand):
    help = __doc__

    def handle(self, *args, **options) -> None:
        for tache, action in (("import_historique", collecte.importer_historique), ("collecte", collecte.collecter)):
            journal = collecte.journaliser(tache, action)
            if journal.erreur:
                raise CommandError(f"{tache} : {journal.erreur}")
            self.stdout.write(self.style.SUCCESS(
                f"{tache} : {journal.lignes_ajoutees} mesures ajoutées, {journal.lignes_modifiees} modifiées"
            ))
