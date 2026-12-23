from datetime import datetime, timedelta

import pytest
from django.contrib.auth.models import User
from django.core.management import CommandError, call_command
from django.db import connection
from django.urls import reverse
from django.utils import timezone

from core import collecte, previsions
from core.models import Alerte, Mesure, Prevision, Seuil, VersionModele
from core.periodes import aujourdhui

from .conftest import UTC, ligne

pytestmark = pytest.mark.django_db
PRIVEES = ("performance", "alertes", "collectes")
API = ("/api/consommation/?debut=2026-12-01&fin=2026-12-01", "/api/previsions/?date=2026-12-11", "/api/alertes/",
       "/api/modele/performance/")


@pytest.fixture
def donnees(mesures_en_base, reference_active, le_10_decembre_a_20h31):
    previsions.generer_manquantes(le_10_decembre_a_20h31)


@pytest.fixture
def alerte() -> Alerte:
    return Alerte.objects.create(jour=aujourdhui(), horodatage_cible=timezone.now(), valeur_prevue=80_000, seuil=75_000)


def test_le_tableau_de_bord_est_public(client, donnees):
    page = client.get("/").content.decode()
    assert "Pic prévu par RTE" in page and "11 décembre 2026" in page
    assert client.get("/?date=2026-12-05").status_code == client.get("/?date=nimporte").status_code == 200


def test_les_pages_publiques_fonctionnent_avec_une_base_vide(client):
    assert client.get("/").status_code == client.get(reverse("prediction")).status_code == 200


def test_prediction_d_une_heure_deja_mesuree(client, donnees):
    VersionModele.objects.update(mae=100_000)
    page = client.get("/prediction/?date=2026-12-09&heure=19:00")
    resultat = page.context["resultat"]
    mesure = Mesure.objects.get(horodatage=datetime(2026, 12, 9, 18, tzinfo=UTC))  # 19 h à Paris
    assert resultat["reel"] == mesure.consommation_mw and resultat["rte"] == mesure.prevision_rte_j1_mw
    assert resultat["ecart"] == resultat["prevision"] - resultat["reel"]
    assert "Dans l&#x27;erreur moyenne" in page.content.decode() or "Dans l'erreur moyenne" in page.content.decode()
    VersionModele.objects.update(mae=0)
    assert client.get("/prediction/?date=2026-12-09&heure=19:00").context["resultat"]["trop_grand"]


def test_prediction_d_une_heure_a_venir(client, donnees):
    Seuil.objects.create(valeur_mw=30_000)
    page = client.get("/prediction/?date=2026-12-11&heure=19:00")
    assert page.context["resultat"]["ecart"] is None and page.context["resultat"]["alerte"]
    assert "À venir" in page.content.decode()


def test_risque_d_erreur_mesure_sur_l_annee_de_test(client, donnees, analyste):
    """Décembre : 8 erreurs de 1 000 MW, puis 2 de 20 000 MW, soit 20 % de prévisions très fausses."""
    essai = VersionModele.objects.create(nom="lgbm_v1_test", date_entrainement=timezone.now(), mae=1_000)
    mesures = list(Mesure.objects.filter(horodatage__gte=datetime(2026, 12, 2, tzinfo=UTC))[:10])
    Prevision.objects.bulk_create([
        Prevision(horodatage_cible=m.horodatage, date_calcul=timezone.now(), version_modele=essai,
                  valeur_mw=m.consommation_mw + (1_000 if n < 8 else 20_000)) for n, m in enumerate(mesures)])
    resultat = client.get("/prediction/?date=2026-12-11&heure=19:00").context["resultat"]
    doute = resultat["doute"]
    assert doute["risque"] == doute["risque_annee"] == 20 and doute["sous_2000"] == 80
    assert doute["haut"] - resultat["prevision"] == resultat["prevision"] - doute["bas"] == doute["marge"]
    client.force_login(analyste)
    assert "risque d'erreur du modèle" in client.get(reverse("performance")).content.decode()


def test_pas_de_risque_affiche_sans_annee_de_test(client, donnees):
    page = client.get("/prediction/?date=2026-12-11&heure=19:00")
    assert page.context["resultat"]["doute"] is None and "8 chances sur 10" not in page.content.decode()


def test_prediction_impossible_ou_invalide(client, donnees):
    assert "Pas de prédiction" in client.get("/prediction/?date=2030-01-01&heure=19:00").content.decode()
    page = client.get("/prediction/?date=nimporte&heure=25:00")
    assert page.status_code == 200 and set(page.context["formulaire"].errors) == {"date", "heure"}


def test_l_annee_de_test_utilise_le_modele_qui_ne_l_a_pas_apprise(client, donnees):
    essai = VersionModele.objects.create(nom="lgbm_v1_test", date_entrainement=timezone.now(), mae=1_000)
    Prevision.objects.create(horodatage_cible=datetime(2026, 3, 1, 11, tzinfo=UTC), date_calcul=timezone.now(),
                             valeur_mw=61_234, version_modele=essai)
    assert client.get("/prediction/?date=2026-03-01&heure=12:00").context["resultat"]["prevision"] == 61_234


def test_le_reste_demande_une_connexion(client):
    for nom in PRIVEES:
        assert client.get(reverse(nom)).status_code == 302
    for route in API:
        assert client.get(route).status_code == 403


def test_pages_connectees(client, donnees, analyste, alerte):
    client.force_login(analyste)
    for nom in PRIVEES:
        assert client.get(reverse(nom)).status_code == 200


def test_les_tableaux_larges_ont_une_version_telephone(client, donnees, analyste, alerte):
    assert 'name="viewport"' in client.get("/").content.decode()
    client.force_login(analyste)
    for page, titre in (("performance", "Rôle"), ("alertes", "Pic prévu")):
        contenu = client.get(reverse(page)).content.decode()
        assert 'class="fiches"' in contenu and f'data-titre="{titre}"' in contenu


def test_seul_un_administrateur_regle_le_seuil(client, analyste, administrateur):
    depart = Seuil.objects.count()
    client.force_login(analyste)
    assert client.post(reverse("regler_seuil"), {"valeur_mw": 60_000}).status_code == 403
    client.force_login(administrateur)
    client.post(reverse("regler_seuil"), {"valeur_mw": 12})
    assert Seuil.objects.count() == depart
    client.post(reverse("regler_seuil"), {"valeur_mw": 60_000})
    assert previsions.seuil_actuel().valeur_mw == 60_000 and previsions.seuil_actuel().auteur == administrateur


def test_marquer_une_alerte_comme_vue(client, analyste, alerte):
    client.force_login(analyste)
    client.post(reverse("marquer_vue", args=[alerte.pk]))
    alerte.refresh_from_db()
    assert alerte.statut == Alerte.Statut.VUE


def test_api_consommation(api, donnees):
    reponse = api.get(API[0]).json()
    assert reponse["count"] == 48
    assert api.get("/api/consommation/").status_code == 400
    assert api.get("/api/consommation/?debut=2026-12-02&fin=2026-12-01").status_code == 400


def test_api_previsions(api, donnees):
    reponse = api.get(API[1]).json()
    assert reponse["nombre"] == 48 and reponse["previsions"][0]["version_modele"] == "reference_j7"
    assert api.get("/api/previsions/?date=demain").status_code == 400


def test_api_alertes(api, alerte):
    Alerte.objects.create(jour=aujourdhui() - timedelta(days=3), horodatage_cible=timezone.now(), valeur_prevue=1, seuil=0)
    assert api.get("/api/alertes/").json()["count"] == 1
    assert api.get("/api/alertes/?toutes=1").json()["count"] == 2


def test_api_performance(api, donnees):
    reponse = api.get(API[3]).json()
    assert reponse["suivi"]["rte"]["n"] == reponse["suivi"]["modele"]["n"] > 0


def test_api_performance_sans_modele(api):
    assert api.get(API[3]).status_code == 404


def test_vues_bi_coherentes_avec_les_tables(donnees):
    instant = timezone.now().replace(minute=0, second=0, microsecond=0)
    collecte.enregistrer([ligne(instant), ligne(instant + timedelta(minutes=30))])
    with connection.cursor() as curseur:
        curseur.execute("SELECT sum(consommation_mw), sum(energie_mwh) * 2 FROM bi.fait_consommation")
        puissance, double_energie = curseur.fetchone()
        curseur.execute("SELECT sum(consommation_mw) FROM core_mesure")
        assert puissance == double_energie == curseur.fetchone()[0]
        curseur.execute("SELECT sum(energie_mwh) FROM bi.fait_production WHERE filiere = 'nucleaire'")
        assert curseur.fetchone()[0] == 40_000
        curseur.execute("""SELECT count(*) FROM bi.fait_consommation c
                           LEFT JOIN bi.dim_date d USING (date) LEFT JOIN bi.dim_heure h USING (creneau)
                           WHERE d.date IS NULL OR h.creneau IS NULL""")
        assert curseur.fetchone()[0] == 0
        curseur.execute("SELECT count(*), count(DISTINCT date) FROM bi.dim_date WHERE annee = 2026")
        assert curseur.fetchone() == (365, 365)


def test_bi_reader_lit_bi_mais_pas_les_tables():
    with connection.cursor() as curseur:
        curseur.execute("""SELECT has_table_privilege('bi_reader', 'bi.fait_consommation', 'SELECT'),
                                  has_table_privilege('bi_reader', 'public.core_mesure', 'SELECT'),
                                  has_table_privilege('bi_reader', 'bi.fait_consommation', 'INSERT')""")
        assert curseur.fetchone() == (True, False, False)


def test_comptes_de_demonstration(monkeypatch):
    monkeypatch.delenv("DEMO_PASSWORD", raising=False)
    with pytest.raises(CommandError):
        call_command("charger_demo")
    monkeypatch.setenv("DEMO_PASSWORD", "mot-de-passe-de-test")
    call_command("charger_demo")
    assert User.objects.filter(username__in=("analyste", "administrateur")).count() == 2
    assert Prevision.objects.count() == 0
