"""Pages web : tableau de bord et prédiction publics, puis performance, alertes et collectes pour les comptes connectés."""

from datetime import date, datetime, time, timedelta

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.db.models import Max, Min, QuerySet
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from ml.features import PARIS

from . import incertitude, previsions
from .models import Alerte, JournalCollecte, Mesure, Prevision, Seuil, VersionModele
from .periodes import aujourdhui, bornes
from .permissions import est_administrateur


class JourForm(forms.Form):
    date = forms.DateField()


class PredictionForm(forms.Form):
    """Un jour et une demi-heure, à l'heure de Paris."""

    date = forms.DateField(label="Jour", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    heure = forms.TypedChoiceField(
        label="Heure", coerce=time.fromisoformat,
        choices=[(f"{n // 2:02}:{n % 2 * 30:02}",) * 2 for n in range(48)])


class SeuilForm(forms.Form):
    valeur_mw = forms.IntegerField(label="Seuil (MW)", min_value=30_000, max_value=120_000)


def _previsions_du_modele(jour: date) -> QuerySet[Prevision]:
    """Prévisions du modèle actif ; pour l'année de test, celles du modèle qui ne l'avait pas apprise."""
    debut, fin = bornes(jour, jour)
    du_jour = Prevision.objects.filter(horodatage_cible__gte=debut, horodatage_cible__lt=fin)
    actives = du_jour.filter(version_modele__actif=True)
    return actives if actives.exists() else du_jour.exclude(version_modele__nom=previsions.REFERENCE)


def _courbes(jour: date) -> dict:
    """Réel, modèle, RTE et seuil sur deux jours : la veille et le jour demandé."""
    debut, fin = bornes(jour - timedelta(days=1), jour)
    mesures = {m.horodatage: m for m in Mesure.objects.filter(horodatage__gte=debut, horodatage__lt=fin)}
    modele = {
        instant: valeur for j in (jour - timedelta(days=1), jour)
        for instant, valeur in _previsions_du_modele(j).values_list("horodatage_cible", "valeur_mw")
    }
    instants = sorted(set(mesures) | set(modele))
    return {
        "instants": [i.astimezone(PARIS).strftime("%d/%m %H:%M") for i in instants],
        "reel": [mesures[i].consommation_mw if i in mesures else None for i in instants],
        "rte": [mesures[i].prevision_rte_j1_mw if i in mesures else None for i in instants],
        "modele": [modele.get(i) for i in instants],
    }


@require_GET
def tableau_de_bord(request: HttpRequest) -> HttpResponse:
    formulaire = JourForm(request.GET) if "date" in request.GET else None
    limites = Prevision.objects.filter(version_modele__actif=True).aggregate(
        premier=Min("horodatage_cible"), dernier=Max("horodatage_cible"))
    dernier = limites["dernier"].astimezone(PARIS).date() if limites["dernier"] else aujourdhui()
    jour = dernier
    if formulaire is not None:
        if formulaire.is_valid():
            jour = formulaire.cleaned_data["date"]
        else:
            messages.error(request, "Date invalide : affichage du dernier jour prévu.")
    debut, fin = bornes(jour, jour)
    pic = _previsions_du_modele(jour).order_by("-valeur_mw", "horodatage_cible").first()
    pic_rte = (Mesure.objects.filter(horodatage__gte=debut, horodatage__lt=fin, prevision_rte_j1_mw__isnull=False)
               .order_by("-prevision_rte_j1_mw", "horodatage").first())
    derniere = Mesure.objects.filter(consommation_mw__isnull=False).order_by("-horodatage").first()
    mix = []
    if derniere:
        productions = sorted(derniere.productions.all(), key=lambda p: -p.puissance_mw)
        total = sum(max(p.puissance_mw, 0) for p in productions) or 1
        mix = [{"nom": p.get_filiere_display(), "mw": p.puissance_mw, "part": 100 * max(p.puissance_mw, 0) / total}
               for p in productions]
    seuil = previsions.seuil_actuel()
    return render(request, "core/tableau_de_bord.html", {
        "jour": jour, "veille": jour - timedelta(days=1), "suivant": jour + timedelta(days=1), "dernier": dernier,
        "pic": pic, "pic_rte": pic_rte, "derniere": derniere, "mix": mix, "seuil": seuil,
        "alerte": bool(pic and seuil and pic.valeur_mw > seuil.valeur_mw),
        "courbes": {**_courbes(jour), "seuil": seuil.valeur_mw if seuil else None},
        "actif": VersionModele.objects.filter(actif=True).first(),
    })


def _resultat(jour: date, heure: time) -> dict:
    """Prévision du modèle à cette demi-heure, comparée à RTE et à la mesure si elle est connue."""
    instant = datetime.combine(jour, heure, tzinfo=PARIS)
    prevision = _previsions_du_modele(jour).filter(horodatage_cible=instant).select_related("version_modele").first()
    if prevision is None:
        return {}
    mesure = Mesure.objects.filter(horodatage=instant).first()
    reel = mesure.consommation_mw if mesure else None
    rte = mesure.prevision_rte_j1_mw if mesure else None
    habituelle = prevision.version_modele.mae
    ecart = None if reel is None else prevision.valeur_mw - reel
    seuil = previsions.seuil_actuel()
    doute = incertitude.du_mois(jour.month)
    if doute:
        doute |= {"bas": max(0, prevision.valeur_mw - doute["marge"]), "haut": prevision.valeur_mw + doute["marge"]}
    return {
        "doute": doute,
        "instant": instant, "prevision": prevision.valeur_mw, "rte": rte, "reel": reel,
        "ecart": ecart, "ecart_rte": None if reel is None or rte is None else rte - reel,
        "habituelle": habituelle and round(habituelle),
        "trop_grand": ecart is not None and habituelle is not None and abs(ecart) > habituelle,
        "alerte": seuil is not None and prevision.valeur_mw > seuil.valeur_mw, "seuil": seuil,
    }


@require_GET
def prediction(request: HttpRequest) -> HttpResponse:
    limites = Prevision.objects.aggregate(premier=Min("horodatage_cible"), dernier=Max("horodatage_cible"))
    premier, dernier = (i.astimezone(PARIS).date() if i else aujourdhui() for i in limites.values())
    initial = {"date": dernier, "heure": "19:00"}
    formulaire = PredictionForm(request.GET if "date" in request.GET else {k: str(v) for k, v in initial.items()})
    formulaire.fields["date"].widget.attrs.update(min=premier.isoformat(), max=dernier.isoformat())
    contexte = {"formulaire": formulaire, "premier": premier, "dernier": dernier}
    if formulaire.is_valid():
        jour, heure = formulaire.cleaned_data["date"], formulaire.cleaned_data["heure"]
        resultat = _resultat(jour, heure)
        contexte |= {"demande": True, "resultat": resultat}
        if resultat:
            contexte["courbes"] = {**_courbes(jour), "seuil": None, "choisi": resultat["instant"].strftime("%d/%m %H:%M"),
                                   "marge": resultat["doute"]["marge"] if resultat["doute"] else None,
                                   "jour": jour.strftime("%d/%m")}
    return render(request, "core/prediction.html", contexte)


SQL_PAR_MOIS = """
SELECT to_char(date, 'YYYY-MM') AS mois, modele, round(avg(erreur_mw)) FROM bi.fait_previsions GROUP BY 1, 2 ORDER BY 1
"""
SQL_SYNTHESE = """
WITH centre AS (
    SELECT *, avg(ecart_mw) OVER (PARTITION BY periode, modele) AS biais FROM bi.fait_previsions
)
SELECT periode, modele, round(avg(erreur_mw)), round(100 * avg(erreur_pct), 2),
       round(avg(erreur_mw) FILTER (WHERE heure_pointe)), round(avg(ecart_mw)), round(avg(abs(ecart_mw - biais))),
       count(*), min(date), max(date)
FROM centre GROUP BY 1, 2
ORDER BY 1, 3
"""


@login_required
@require_GET
def performance(request: HttpRequest) -> HttpResponse:
    with connection.cursor() as curseur:
        curseur.execute(SQL_PAR_MOIS)
        par_mois = curseur.fetchall()
        curseur.execute(SQL_SYNTHESE)
        champs = ("periode", "modele", "mae", "mape", "pointe", "biais", "sans_biais", "n", "debut", "fin")
        synthese = [dict(zip(champs, ligne)) for ligne in curseur.fetchall()]
    mois = sorted({m for m, _, _ in par_mois})
    valeurs = {(m, nom): float(v) for m, nom, v in par_mois}
    series = {nom: [valeurs.get((m, nom)) for m in mois] for nom in ("LightGBM", "RTE", "Référence J-7")}
    return render(request, "core/performance.html", {
        "synthese": synthese, "graphique": {"mois": mois, "series": series},
        "versions": VersionModele.objects.all(),
        "saisons": [s for nom in (*incertitude.SAISONS, "annee") if (s := incertitude.par_saison().get(nom))],
    })


@login_required
@require_GET
def alertes(request: HttpRequest) -> HttpResponse:
    return render(request, "core/alertes.html", {
        "alertes": Alerte.objects.all()[:60], "seuils": Seuil.objects.select_related("auteur")[:10],
        "formulaire": SeuilForm(initial={"valeur_mw": getattr(previsions.seuil_actuel(), "valeur_mw", None)}),
        "peut_regler": est_administrateur(request.user),
    })


@login_required
@require_POST
def marquer_vue(request: HttpRequest, pk: int) -> HttpResponse:
    alerte = get_object_or_404(Alerte, pk=pk)
    if alerte.statut == Alerte.Statut.NOUVELLE:
        alerte.statut = Alerte.Statut.VUE
        alerte.save(update_fields=["statut"])
    return redirect("alertes")


@login_required
@require_POST
def regler_seuil(request: HttpRequest) -> HttpResponse:
    if not est_administrateur(request.user):
        raise PermissionDenied
    formulaire = SeuilForm(request.POST)
    if formulaire.is_valid():
        previsions.changer_seuil(formulaire.cleaned_data["valeur_mw"], request.user)
        messages.success(request, "Seuil enregistré : les alertes à venir sont recalculées.")
    else:
        messages.error(request, "Le seuil doit être un nombre entre 30 000 et 120 000 MW.")
    return redirect("alertes")


@login_required
@require_GET
def collectes(request: HttpRequest) -> HttpResponse:
    return render(request, "core/collectes.html", {"journaux": JournalCollecte.objects.all()[:60]})
