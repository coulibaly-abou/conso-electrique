"""Lecture d'éCO2mix (RTE, plateforme ODRÉ) : historique consolidé et temps réel, sans clé."""

import csv
import logging
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime

import requests

from .models import Mesure, Production

logger = logging.getLogger(__name__)

URL = "https://odre.opendatasoft.com/api/explore/v2.1/catalog/datasets/{jeu}/exports/csv"
JEUX = {
    Mesure.Source.CONSOLIDEE: "eco2mix-national-cons-def",
    Mesure.Source.TEMPS_REEL: "eco2mix-national-tr",
}
FILIERES = [f.value for f in Production.Filiere]
COLONNES = ["date_heure", "consommation", "prevision_j1", *FILIERES]
DELAIS = (10, 180)  # connexion, lecture (secondes)


class ErreurCollecte(Exception):
    """La source ne répond pas ou son format a changé."""


@dataclass(frozen=True)
class Ligne:
    horodatage: datetime
    consommation: int | None
    prevision_j1: int | None
    source: str
    productions: tuple[tuple[str, int], ...]


def _entier(valeur: str | None) -> int | None:
    if valeur is None or valeur.strip() in ("", "ND"):
        return None
    return round(float(valeur))


def _positif(valeur: str | None) -> int | None:
    nombre = _entier(valeur)
    return nombre if nombre is not None and nombre > 0 else None


def analyser(lignes: Iterator[str], source: str) -> Iterator[Ligne]:
    """Transforme le CSV en mesures, au pas de 30 minutes (les quarts d'heure sont écartés)."""
    lecteur = csv.DictReader(lignes, delimiter=";")
    manquantes = set(COLONNES) - set(lecteur.fieldnames or [])
    if manquantes:
        raise ErreurCollecte(f"Colonnes absentes du fichier éCO2mix : {', '.join(sorted(manquantes))}")
    for brut in lecteur:
        horodatage = datetime.fromisoformat(brut["date_heure"])
        if horodatage.tzinfo is None:
            raise ErreurCollecte("Date sans fuseau horaire : import refusé")
        if horodatage.minute not in (0, 30):
            continue
        consommation, prevision = _positif(brut["consommation"]), _positif(brut["prevision_j1"])
        if consommation is None and prevision is None:
            continue
        productions = tuple(
            (f, valeur) for f in FILIERES if (valeur := _entier(brut[f])) is not None
        ) if consommation is not None else ()
        yield Ligne(horodatage, consommation, prevision, source, productions)


def telecharger(source: str, debut: datetime | None = None, fin: datetime | None = None) -> Iterator[Ligne]:
    """Lit le jeu demandé, éventuellement borné à [debut, fin[."""
    conditions = []
    if debut:
        conditions.append(f"date_heure >= date'{debut.isoformat()}'")
    if fin:
        conditions.append(f"date_heure < date'{fin.isoformat()}'")
    parametres = {"select": ",".join(COLONNES), "timezone": "UTC", "delimiter": ";", "order_by": "date_heure"}
    if conditions:
        parametres["where"] = " and ".join(conditions)
    try:
        with requests.get(URL.format(jeu=JEUX[source]), params=parametres, stream=True, timeout=DELAIS) as reponse:
            reponse.raise_for_status()
            reponse.encoding = "utf-8-sig"
            yield from analyser(reponse.iter_lines(decode_unicode=True), source)
    except requests.RequestException as erreur:
        raise ErreurCollecte(f"éCO2mix injoignable : {erreur}") from erreur
