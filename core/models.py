"""Tables du projet. Toutes les dates sont stockées en UTC, au pas de 30 minutes."""

from django.conf import settings
from django.db import models
from django.db.models import Q


class Mesure(models.Model):
    class Source(models.TextChoices):
        CONSOLIDEE = "CONSOLIDEE", "Consolidée ou définitive"
        TEMPS_REEL = "TEMPS_REEL", "Temps réel"

    horodatage = models.DateTimeField(unique=True)
    # Vide pour les créneaux à venir : RTE publie sa prévision avant la mesure.
    consommation_mw = models.PositiveIntegerField(null=True, blank=True)
    prevision_rte_j1_mw = models.PositiveIntegerField(null=True, blank=True)
    source = models.CharField(max_length=10, choices=Source)

    class Meta:
        ordering = ["horodatage"]

    def __str__(self) -> str:
        return f"{self.horodatage:%Y-%m-%d %H:%M} UTC : {self.consommation_mw} MW"


class Production(models.Model):
    class Filiere(models.TextChoices):
        NUCLEAIRE = "nucleaire", "Nucléaire"
        HYDRAULIQUE = "hydraulique", "Hydraulique"
        EOLIEN = "eolien", "Éolien"
        SOLAIRE = "solaire", "Solaire"
        GAZ = "gaz", "Gaz"
        BIOENERGIES = "bioenergies", "Bioénergies"
        CHARBON = "charbon", "Charbon"
        FIOUL = "fioul", "Fioul"

    mesure = models.ForeignKey(Mesure, on_delete=models.CASCADE, related_name="productions")
    filiere = models.CharField(max_length=12, choices=Filiere)
    puissance_mw = models.IntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["mesure", "filiere"], name="production_unique_par_mesure")
        ]


class VersionModele(models.Model):
    nom = models.CharField(max_length=40, unique=True)
    description = models.CharField(max_length=200, blank=True)
    date_entrainement = models.DateTimeField()
    # Mesures sur l'année de test (voir ml/train.py)
    mae = models.FloatField(null=True, blank=True)
    mape = models.FloatField(null=True, blank=True)
    mae_pointe = models.FloatField(null=True, blank=True)
    actif = models.BooleanField(default=False)

    class Meta:
        ordering = ["nom"]
        constraints = [
            models.UniqueConstraint(fields=["actif"], condition=Q(actif=True), name="un_seul_modele_actif")
        ]

    def __str__(self) -> str:
        return self.nom


class Prevision(models.Model):
    horodatage_cible = models.DateTimeField()
    date_calcul = models.DateTimeField()
    valeur_mw = models.PositiveIntegerField()
    version_modele = models.ForeignKey(VersionModele, on_delete=models.PROTECT, related_name="previsions")

    class Meta:
        ordering = ["horodatage_cible"]
        constraints = [
            models.UniqueConstraint(fields=["horodatage_cible", "version_modele"], name="prevision_unique")
        ]


class Seuil(models.Model):
    """Historique du seuil d'alerte : le plus récent est le seuil en vigueur."""

    valeur_mw = models.PositiveIntegerField()
    date_debut = models.DateTimeField(auto_now_add=True)
    auteur = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-date_debut", "-pk"]


class Alerte(models.Model):
    class Statut(models.TextChoices):
        NOUVELLE = "NOUVELLE", "Nouvelle"
        VUE = "VUE", "Vue"
        ANNULEE = "ANNULEE", "Annulée (prévision ou seuil modifié)"

    jour = models.DateField(unique=True)  # une alerte par jour : celle du pic prévu
    horodatage_cible = models.DateTimeField()
    valeur_prevue = models.PositiveIntegerField()
    seuil = models.PositiveIntegerField()
    statut = models.CharField(max_length=8, choices=Statut, default=Statut.NOUVELLE)

    class Meta:
        ordering = ["-jour"]


class JournalCollecte(models.Model):
    tache = models.CharField(max_length=40)
    debut = models.DateTimeField()
    fin = models.DateTimeField(null=True, blank=True)
    lignes_ajoutees = models.PositiveIntegerField(default=0)
    lignes_modifiees = models.PositiveIntegerField(default=0)
    erreur = models.TextField(blank=True)

    class Meta:
        ordering = ["-debut"]


class JourFerie(models.Model):
    """Jours fériés, remplis par migration depuis ml/calendrier.py (utilisés par les vues bi)."""

    jour = models.DateField(primary_key=True)
