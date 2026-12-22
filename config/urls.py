from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.http import HttpResponse
from django.urls import include, path

from core import pages

urlpatterns = [
    path("sante/", lambda requete: HttpResponse("ok"), name="sante"),
    path("admin/", admin.site.urls),
    path("api/", include("core.urls")),
    path("connexion/", auth_views.LoginView.as_view(), name="login"),
    path("deconnexion/", auth_views.LogoutView.as_view(), name="logout"),
    path("", pages.tableau_de_bord, name="tableau_de_bord"),
    path("prediction/", pages.prediction, name="prediction"),
    path("performance/", pages.performance, name="performance"),
    path("alertes/", pages.alertes, name="alertes"),
    path("alertes/<int:pk>/vue/", pages.marquer_vue, name="marquer_vue"),
    path("alertes/seuil/", pages.regler_seuil, name="regler_seuil"),
    path("collectes/", pages.collectes, name="collectes"),
]
