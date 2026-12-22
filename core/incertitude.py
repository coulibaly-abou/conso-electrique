"""Probabilité d'erreur du modèle, mesurée par saison sur l'année de test (jamais vue à l'entraînement)."""

from django.core.cache import cache
from django.db import connection

from .models import VersionModele

SAISONS = {
    "hiver": ("Novembre à février", (11, 12, 1, 2)),
    "intermediaire": ("Mars, avril, octobre", (3, 4, 10)),
    "ete": ("Mai à septembre", (5, 6, 7, 8, 9)),
}
CLE_CACHE = "incertitude_du_modele"
DUREE_CACHE = 6 * 3600  # l'année de test ne change qu'avec un nouveau modèle

# Lit directement les tables : la vue bi.fait_previsions fait beaucoup plus de jointures.
SQL = """
WITH comparees AS (
    SELECT abs(p.valeur_mw - m.consommation_mw) AS erreur_mw, m.consommation_mw AS reel,
           extract(month FROM m.horodatage AT TIME ZONE 'Europe/Paris')::int AS mois
    FROM core_prevision p JOIN core_mesure m ON m.horodatage = p.horodatage_cible
    WHERE p.version_modele_id = %s AND m.consommation_mw > 0 AND m.prevision_rte_j1_mw IS NOT NULL
), erreurs AS (
    SELECT erreur_mw, erreur_mw > 0.05 * reel AS grande,
           CASE WHEN mois = ANY(%s) THEN 'hiver' WHEN mois = ANY(%s) THEN 'intermediaire' ELSE 'ete' END AS saison
    FROM comparees
)
SELECT coalesce(saison, 'annee'), round(100 * avg(grande::int)), round(100 * avg((erreur_mw < 2000)::int)),
       round(percentile_cont(0.8) WITHIN GROUP (ORDER BY erreur_mw))
FROM erreurs GROUP BY GROUPING SETS ((saison), ()) HAVING count(*) > 0
"""


def par_saison() -> dict[str, dict]:
    """Par saison et pour l'année : risque de dépasser 5 %, part sous 2 000 MW, erreur non dépassée 8 fois sur 10."""
    connue = cache.get(CLE_CACHE)
    if connue is not None:
        return connue
    evaluee = VersionModele.objects.filter(nom__endswith="_test").order_by("-date_entrainement").first()
    if evaluee is None:
        return {}
    with connection.cursor() as curseur:
        curseur.execute(SQL, [evaluee.pk, list(SAISONS["hiver"][1]), list(SAISONS["intermediaire"][1])])
        resultat = {
            saison: {"nom": SAISONS[saison][0] if saison in SAISONS else "Toute l'année",
                     "risque": int(risque), "sous_2000": int(sous_2000), "marge": int(marge)}
            for saison, risque, sous_2000, marge in curseur.fetchall()
        }
    if resultat:
        cache.set(CLE_CACHE, resultat, DUREE_CACHE)
    return resultat


def du_mois(mois: int) -> dict | None:
    """Incertitude de la saison de ce mois, avec le risque moyen de l'année pour comparer."""
    mesures = par_saison()
    saison = next(nom for nom, (_, liste) in SAISONS.items() if mois in liste)
    if saison not in mesures:
        return None
    return {**mesures[saison], "risque_annee": mesures["annee"]["risque"]}
