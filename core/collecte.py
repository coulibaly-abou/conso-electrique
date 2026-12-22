"""Écriture des mesures en base, sans doublon, avec un journal de chaque passage."""

import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import timedelta

from django.db import connection, transaction
from django.utils import timezone

from . import eco2mix
from .models import JournalCollecte, Mesure

logger = logging.getLogger(__name__)

# On relit toujours quelques jours : RTE corrige ses mesures récentes.
RECOUVREMENT = timedelta(days=3)


@dataclass(frozen=True)
class Bilan:
    ajoutees: int = 0
    modifiees: int = 0

    def __add__(self, autre: "Bilan") -> "Bilan":
        return Bilan(self.ajoutees + autre.ajoutees, self.modifiees + autre.modifiees)


SQL_MESURES = """
INSERT INTO core_mesure AS m (horodatage, consommation_mw, prevision_rte_j1_mw, source)
SELECT DISTINCT ON (horodatage) horodatage, consommation, prevision, source
FROM lot ORDER BY horodatage, (consommation IS NULL)
ON CONFLICT (horodatage) DO UPDATE SET
    consommation_mw = COALESCE(EXCLUDED.consommation_mw, m.consommation_mw),
    prevision_rte_j1_mw = COALESCE(EXCLUDED.prevision_rte_j1_mw, m.prevision_rte_j1_mw),
    source = EXCLUDED.source
WHERE NOT (m.source = 'CONSOLIDEE' AND EXCLUDED.source = 'TEMPS_REEL')
  AND (COALESCE(EXCLUDED.consommation_mw, m.consommation_mw),
       COALESCE(EXCLUDED.prevision_rte_j1_mw, m.prevision_rte_j1_mw), EXCLUDED.source)
      IS DISTINCT FROM (m.consommation_mw, m.prevision_rte_j1_mw, m.source)
RETURNING (xmax = 0)
"""

SQL_PRODUCTIONS = """
INSERT INTO core_production AS p (mesure_id, filiere, puissance_mw)
SELECT DISTINCT ON (m.id, l.filiere) m.id, l.filiere, l.puissance
FROM lot_production l JOIN core_mesure m ON m.horodatage = l.horodatage AND m.source = l.source
ORDER BY m.id, l.filiere
ON CONFLICT (mesure_id, filiere) DO UPDATE SET puissance_mw = EXCLUDED.puissance_mw
WHERE p.puissance_mw IS DISTINCT FROM EXCLUDED.puissance_mw
"""


def enregistrer(lignes: Iterable[eco2mix.Ligne]) -> Bilan:
    """Tout ou rien : une coupure en cours de lecture ne laisse pas un import partiel."""
    with transaction.atomic(), connection.cursor() as curseur:
        curseur.execute(
            "CREATE TEMP TABLE lot (horodatage timestamptz, consommation int, prevision int, source text) ON COMMIT DROP;"
            "CREATE TEMP TABLE lot_production (horodatage timestamptz, source text, filiere text, puissance int) ON COMMIT DROP"
        )
        productions = []
        with curseur.copy("COPY lot FROM STDIN") as copie:
            for ligne in lignes:
                copie.write_row((ligne.horodatage, ligne.consommation, ligne.prevision_j1, str(ligne.source)))
                productions.extend((ligne.horodatage, str(ligne.source), f, v) for f, v in ligne.productions)
        with curseur.copy("COPY lot_production FROM STDIN") as copie:
            for rangee in productions:
                copie.write_row(rangee)
        curseur.execute(SQL_MESURES)
        nouvelles = [ajout for (ajout,) in curseur.fetchall()]
        curseur.execute(SQL_PRODUCTIONS)
        curseur.execute("DROP TABLE lot, lot_production")
    return Bilan(sum(nouvelles), len(nouvelles) - sum(nouvelles))


def journaliser(tache: str, action: Callable[[], Bilan]) -> JournalCollecte:
    """Exécute l'action et note son résultat. Une erreur est journalisée, jamais avalée en silence."""
    journal = JournalCollecte.objects.create(tache=tache, debut=timezone.now())
    try:
        bilan = action()
        journal.lignes_ajoutees, journal.lignes_modifiees = bilan.ajoutees, bilan.modifiees
    except Exception as erreur:  # noqa: BLE001 - le planificateur doit survivre à toute panne
        logger.exception("Échec de la tâche %s", tache)
        journal.erreur = f"{type(erreur).__name__} : {erreur}"[:2000]
    journal.fin = timezone.now()
    journal.save()
    return journal


def importer_historique() -> Bilan:
    return enregistrer(eco2mix.telecharger(Mesure.Source.CONSOLIDEE))


def collecter() -> Bilan:
    """Reprend à la dernière mesure connue : après une panne, tout le retard est rattrapé."""
    derniere = (
        Mesure.objects.filter(consommation_mw__isnull=False)
        .order_by("-horodatage").values_list("horodatage", flat=True).first()
    )
    if derniere is None:
        raise eco2mix.ErreurCollecte("Base vide : lancer d'abord « manage.py import_historique »")
    debut = derniere - RECOUVREMENT
    bilan = Bilan()
    # Le consolidé d'abord : il comble une panne plus longue que la fenêtre du temps réel.
    for source in (Mesure.Source.CONSOLIDEE, Mesure.Source.TEMPS_REEL):
        bilan += enregistrer(eco2mix.telecharger(source, debut=debut))
    return bilan
