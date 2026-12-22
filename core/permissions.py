"""Rôles du projet, portés par des groupes Django."""

ANALYSTE = "Analyste"
ADMINISTRATEUR = "Administrateur"
ROLES = (ANALYSTE, ADMINISTRATEUR)


def est_administrateur(utilisateur) -> bool:
    if not utilisateur.is_authenticated:
        return False
    return utilisateur.is_superuser or utilisateur.groups.filter(name=ADMINISTRATEUR).exists()
