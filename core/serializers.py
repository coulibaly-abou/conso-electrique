from rest_framework import serializers

from .models import Alerte, Mesure, Prevision


class MesureSerializer(serializers.ModelSerializer):
    class Meta:
        model = Mesure
        fields = ("horodatage", "consommation_mw", "prevision_rte_j1_mw", "source")


class PrevisionSerializer(serializers.ModelSerializer):
    version_modele = serializers.CharField(source="version_modele.nom")

    class Meta:
        model = Prevision
        fields = ("horodatage_cible", "valeur_mw", "version_modele", "date_calcul")


class AlerteSerializer(serializers.ModelSerializer):
    class Meta:
        model = Alerte
        fields = ("id", "jour", "horodatage_cible", "valeur_prevue", "seuil", "statut")


class PeriodeSerializer(serializers.Serializer):
    """Paramètres ?debut=AAAA-MM-JJ&fin=AAAA-MM-JJ, jours locaux inclus."""

    debut = serializers.DateField()
    fin = serializers.DateField()

    def validate(self, donnees: dict) -> dict:
        if donnees["fin"] < donnees["debut"]:
            raise serializers.ValidationError("La date de fin précède la date de début.")
        return donnees


class JourSerializer(serializers.Serializer):
    date = serializers.DateField()
