"""Enregistre le modèle entraîné en base, avec ses prévisions de l'année de test et les suivantes."""

from datetime import date, datetime, timedelta

import pandas as pd
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from core import previsions
from core.models import VersionModele


class Command(BaseCommand):
    help = __doc__

    @transaction.atomic
    def handle(self, *args, **options) -> None:
        try:
            paquet = previsions.charger_modele()
        except previsions.ModeleAbsent as erreur:
            raise CommandError(str(erreur)) from erreur
        rapport = paquet["rapport"]
        test = rapport["test"]
        entraine = datetime.fromisoformat(rapport["date_entrainement"])

        def version(nom: str, description: str, mesures: dict) -> VersionModele:
            return VersionModele.objects.update_or_create(nom=nom, defaults={
                "description": description, "date_entrainement": entraine, "actif": False,
                "mae": mesures["mae"], "mape": mesures["mape"], "mae_pointe": mesures["mae_pointe"],
            })[0]

        VersionModele.objects.update(actif=False)
        reference = version(previsions.REFERENCE, "Même heure, 7 jours avant", test["reference_j7"])
        evaluation = version(f"{rapport['version']}_test", "Entraîné avant l'année de test : sert à l'évaluation",
                             test["lightgbm"])
        production = version(rapport["version"], "Réentraîné avec l'année de test : sert chaque jour. "
                             "Erreurs mesurées sur la version _test", test["lightgbm"])
        actif = production if rapport["retenu"] else reference
        actif.actif = True
        actif.save(update_fields=["actif"])

        debut, fin = date.fromisoformat(test["debut"]), date.fromisoformat(test["fin"])
        dernier = previsions.dernier_jour_calculable(timezone.now())
        # Recalcul complet : les anciennes prévisions de ces versions sont remplacées.
        for v in (evaluation, production):
            v.previsions.all().delete()
        bilan = previsions.generer(debut, fin, evaluation, paquet["evaluation"])
        for mois in pd.date_range(fin + timedelta(days=1), dernier, freq="MS"):
            fin_mois = min((mois + pd.offsets.MonthEnd(0)).date(), dernier)
            bilan += previsions.generer(mois.date(), fin_mois, production, paquet["production"])
        for n in range(2):
            previsions.mettre_a_jour_alerte(dernier - timedelta(days=n))
        self.stdout.write(self.style.SUCCESS(f"Modèle actif : {actif} ; {bilan.ajoutees} prévisions enregistrées"))
