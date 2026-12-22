# Prévoir la consommation électrique de la France

Une application Django qui prévoit chaque soir la consommation électrique française du lendemain, demi-heure par demi-heure, et compare ses prévisions à celles de RTE.

**Site en ligne : https://conso-electrique.onrender.com** (la première page peut mettre une minute à s'afficher)

![Faire une prédiction](docs/captures/5_prediction.png)

## Le problème

L'électricité se stocke mal : il faut produire à chaque instant ce qui est consommé. Prévoir la demande du lendemain aide à anticiper les pics. Ce projet répond à trois questions :

- Combien la France va-t-elle consommer demain, et à quelle heure sera le pic ?
- Ce pic dépasse-t-il un seuil d'alerte ?
- Le modèle fait-il mieux qu'une règle simple, et mieux que RTE ?

## Résultats

Erreur absolue moyenne, calculée sur les mêmes demi-heures pour les trois prévisions :

| Période | Règle simple (même heure, 7 jours avant) | Modèle LightGBM | RTE |
|---|---:|---:|---:|
| Année de test, 01/11/2025 – 31/10/2026 (17 467 demi-heures) | 3 488 MW (6,51 %) | 1 543 MW (2,86 %) | **1 419 MW (2,79 %)** |
| Suivi, 01/11/2026 – 22/12/2026 (2 495 demi-heures) | 4 654 MW (7,93 %) | 1 790 MW (3,07 %) | **890 MW (1,50 %)** |

Le modèle fait 56 % d'erreur en moins que la règle simple sur l'année de test. **RTE reste meilleur**, surtout en hiver : en décembre 2025, le modèle se trompe de 2 987 MW en moyenne, contre 1 374 MW pour RTE.

![Le modèle face à RTE](docs/captures/2_modele_face_a_rte.png)

**À savoir pour lire ce tableau.** Depuis 2023, la consommation consolidée dépasse la prévision de RTE d'environ 1 000 MW en moyenne. Je n'ai pas confirmé la cause de cet écart. Il pénalise RTE sur l'année de test : sans ce biais, son erreur serait de 1 092 MW. Il explique aussi une partie de l'avantage apparent du modèle d'avril à septembre.

### Quel est le risque d'erreur ?

Mesuré sur l'année de test :

| Période | Risque de plus de 5 % d'erreur | Erreur sous 2 000 MW | 8 fois sur 10, erreur sous |
|---|---:|---:|---:|
| Novembre à février | 31 % | 51 % | 3 952 MW |
| Mars, avril, octobre | 12 % | 80 % | 1 972 MW |
| Mai à septembre | 9 % | 86 % | 1 580 MW |
| Toute l'année | 17 % | 73 % | 2 444 MW |

L'application affiche ce risque et la fourchette probable à côté de chaque prédiction. Ils dépendent de la saison, pas de l'heure ni de la météo du jour.

## Installation

Il faut Docker et Git.

```bash
cp .env.example .env      # puis remplacer chaque « a-changer »
docker compose up -d
docker compose exec web python manage.py import_historique    # données de 2012 à aujourd'hui
docker compose exec web python manage.py enregistrer_modele   # active le modèle fourni
docker compose exec web python manage.py charger_demo         # comptes analyste et administrateur
```

Le site est sur http://localhost:8200. Le mot de passe des deux comptes est `DEMO_PASSWORD`, dans `.env`.

Réentraîner le modèle est facultatif : `docker compose exec web python -m ml.train`, puis `enregistrer_modele`.

## Ce que fait l'application

| Page | Accès | Contenu |
|---|---|---|
| Prévision du jour | public | courbes, pic prévu, alerte, sources d'électricité |
| Faire une prédiction | public | un jour et une heure → prédiction, fourchette, risque d'erreur, RTE, réel et écart |
| Modèle face à RTE | connecté | erreurs par période et par mois |
| Alertes | connecté | pics prévus ; le seuil est réglable par l'administrateur |
| Collectes | connecté | journal des collectes et de leurs erreurs |

L'API demande une connexion :

- `/api/consommation/?debut=2026-12-01&fin=2026-12-02`
- `/api/previsions/?date=2026-12-23`
- `/api/alertes/`
- `/api/modele/performance/`

## Architecture

```
API éCO2mix (ODRÉ) ──► scheduler : collecte chaque heure, prévision chaque soir à 20 h 30
                              │
                              ▼
                       PostgreSQL 17 ◄──► web : Django, Django REST Framework
                              ▲
                              └── ml/ : variables, entraînement, modèle LightGBM
```

- **Collecte** : relancer un import ne crée pas de doublon. Après une panne, la collecte suivante rattrape le retard.
- **Prévision** : 48 valeurs par jour. Le calcul simule un lancement la veille à 20 h 30 et n'utilise que les mesures connues jusqu'à 18 h 30.
- **Modèle** : LightGBM prévoit l'écart avec la même heure 7 jours avant, à partir du calendrier (jours fériés, ponts) et des consommations passées. Les réglages sont choisis par validation glissante, sans toucher à l'année de test.
- **Changements d'heure** : tout est stocké en UTC et affiché à l'heure de Paris.
- **Analyse** : le schéma `bi` contient des vues que le compte `bi_reader` peut seulement lire.

## Tests

```bash
docker compose exec web pytest --cov=core --cov=ml
```

GitHub Actions lance les mêmes tests et refuse une couverture inférieure à 80 %.

## Mise en ligne

| Rôle | Service |
|---|---|
| Site Django | Render, décrit dans `render.yaml` |
| Base PostgreSQL | Neon |
| Collecte et prévisions | GitHub Actions, `.github/workflows/collecte.yml`, une fois par heure |

Les accès à la base sont saisis dans Render et dans les secrets GitHub, jamais dans le dépôt. Le site gratuit s'endort après 15 minutes sans visite : la première page met alors environ une minute à s'afficher.

## Limites

- **Pas de température.** C'est la première amélioration à faire, car le froid joue beaucoup sur la consommation en hiver.
- **Suivi de novembre et décembre 2026 recalculé après coup**, avec les seules données disponibles la veille. Les prévisions faites en conditions réelles commencent le 22/12/2026.
- **Deux versions du modèle.** Les erreurs de l'année de test viennent d'une version qui ne l'a jamais vue. La version utilisée chaque jour est ensuite réentraînée avec cette année.
- **Prévision du lendemain seulement**, pour la France entière.

## Données

[éCO2mix](https://odre.opendatasoft.com/), RTE / ODRÉ, Licence Ouverte 2.0. Aucune donnée n'est simulée. Les heures de pointe sont ici 8 h – 13 h et 18 h – 20 h, les jours ouvrés.
