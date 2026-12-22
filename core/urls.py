from django.urls import path

from . import views

urlpatterns = [
    path("consommation/", views.ConsommationView.as_view(), name="api_consommation"),
    path("previsions/", views.PrevisionsView.as_view(), name="api_previsions"),
    path("alertes/", views.AlertesView.as_view(), name="api_alertes"),
    path("modele/performance/", views.PerformanceView.as_view(), name="api_performance"),
]
