"""API en lecture. La connexion est obligatoire (réglage par défaut de REST_FRAMEWORK)."""

from rest_framework.generics import ListAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from . import previsions
from .models import Alerte, Mesure, Prevision, VersionModele
from .periodes import aujourdhui, bornes
from .serializers import AlerteSerializer, JourSerializer, MesureSerializer, PeriodeSerializer, PrevisionSerializer


class ConsommationView(ListAPIView):
    """GET /api/consommation/?debut=&fin="""

    serializer_class = MesureSerializer

    def get_queryset(self):
        parametres = PeriodeSerializer(data=self.request.query_params)
        parametres.is_valid(raise_exception=True)
        debut, fin = bornes(**parametres.validated_data)
        return Mesure.objects.filter(horodatage__gte=debut, horodatage__lt=fin, consommation_mw__isnull=False)


class PrevisionsView(APIView):
    """GET /api/previsions/?date= : prévision du modèle actif pour un jour, avec celle de RTE."""

    def get(self, request) -> Response:
        parametres = JourSerializer(data=request.query_params)
        parametres.is_valid(raise_exception=True)
        jour = parametres.validated_data["date"]
        debut, fin = bornes(jour, jour)
        lignes = Prevision.objects.filter(
            version_modele__actif=True, horodatage_cible__gte=debut, horodatage_cible__lt=fin
        ).select_related("version_modele")
        rte = dict(Mesure.objects.filter(horodatage__gte=debut, horodatage__lt=fin)
                   .values_list("horodatage", "prevision_rte_j1_mw"))
        return Response({
            "date": jour,
            "nombre": len(lignes),
            "previsions": [
                {**PrevisionSerializer(p).data, "prevision_rte_j1_mw": rte.get(p.horodatage_cible)} for p in lignes
            ],
        })


class AlertesView(ListAPIView):
    """GET /api/alertes/ : pics attendus aujourd'hui et ensuite ; ?toutes=1 pour l'historique."""

    serializer_class = AlerteSerializer

    def get_queryset(self):
        alertes = Alerte.objects.all()
        if self.request.query_params.get("toutes") == "1":
            return alertes
        return alertes.filter(jour__gte=aujourdhui()).exclude(statut=Alerte.Statut.ANNULEE)


class PerformanceView(APIView):
    """GET /api/modele/performance/ : erreur du modèle actif sur le test, et depuis son lancement."""

    def get(self, request) -> Response:
        actif = VersionModele.objects.filter(actif=True).first()
        if actif is None:
            return Response({"detail": "Aucun modèle actif."}, status=404)
        premiere = actif.previsions.values_list("horodatage_cible", flat=True).first()
        suivi = previsions.comparer(premiere, bornes(aujourdhui(), aujourdhui())[1], actif) if premiere else None
        return Response({
            "modele": actif.nom,
            "date_entrainement": actif.date_entrainement,
            "test": {"mae": actif.mae, "mape": actif.mape, "mae_pointe": actif.mae_pointe},
            "suivi_depuis": premiere,
            "suivi": suivi,
        })
