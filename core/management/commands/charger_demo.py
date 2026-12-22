"""Crée les comptes de démonstration : analyste et administrateur (mot de passe DEMO_PASSWORD du .env)."""

import os

from django.contrib.auth.models import Group, User
from django.core.management.base import BaseCommand, CommandError

from core.permissions import ROLES


class Command(BaseCommand):
    help = __doc__

    def handle(self, *args, **options) -> None:
        mot_de_passe = os.environ.get("DEMO_PASSWORD", "")
        if not mot_de_passe or mot_de_passe == "a-changer":
            raise CommandError("Définir DEMO_PASSWORD dans le fichier .env")
        for role in ROLES:
            compte, _ = User.objects.get_or_create(username=role.lower())
            compte.set_password(mot_de_passe)
            compte.save()
            compte.groups.set([Group.objects.get(name=role)])
        self.stdout.write(self.style.SUCCESS("Comptes prêts : analyste, administrateur"))
