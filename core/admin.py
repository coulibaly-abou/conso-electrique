from django.contrib import admin

from . import models


@admin.register(models.Mesure)
class MesureAdmin(admin.ModelAdmin):
    list_display = ("horodatage", "consommation_mw", "prevision_rte_j1_mw", "source")
    list_filter = ("source",)
    date_hierarchy = "horodatage"


@admin.register(models.VersionModele)
class VersionModeleAdmin(admin.ModelAdmin):
    list_display = ("nom", "date_entrainement", "mae", "mape", "mae_pointe", "actif")


@admin.register(models.Alerte)
class AlerteAdmin(admin.ModelAdmin):
    list_display = ("jour", "horodatage_cible", "valeur_prevue", "seuil", "statut")
    list_filter = ("statut",)


@admin.register(models.Seuil)
class SeuilAdmin(admin.ModelAdmin):
    list_display = ("date_debut", "valeur_mw", "auteur")


@admin.register(models.JournalCollecte)
class JournalCollecteAdmin(admin.ModelAdmin):
    list_display = ("debut", "tache", "lignes_ajoutees", "lignes_modifiees", "erreur")
    list_filter = ("tache",)
