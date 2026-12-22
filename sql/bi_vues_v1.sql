CREATE SCHEMA IF NOT EXISTS bi;

CREATE VIEW bi.dim_heure AS
SELECT c AS creneau,
       c / 2 AS heure,
       lpad((c / 2)::text, 2, '0') || ':' || CASE WHEN c % 2 = 0 THEN '00' ELSE '30' END AS libelle,
       CASE WHEN c / 2 < 6 THEN '1. Nuit' WHEN c / 2 < 13 THEN '2. Matin'
            WHEN c / 2 < 18 THEN '3. Après-midi' ELSE '4. Soirée' END AS moment
FROM generate_series(0, 47) AS c;

CREATE VIEW bi.dim_date AS
WITH bornes AS (
    SELECT date_trunc('year', min(horodatage) AT TIME ZONE 'Europe/Paris' + interval '1 hour')::date AS debut,
           (date_trunc('year', max(horodatage) AT TIME ZONE 'Europe/Paris') + interval '1 year - 1 day')::date AS fin
    FROM core_mesure
)
SELECT d::date AS date,
       extract(year FROM d)::int AS annee,
       extract(month FROM d)::int AS mois,
       to_char(d, 'YYYY-MM') AS annee_mois,
       extract(isodow FROM d)::int AS jour_semaine,
       (ARRAY['Lundi','Mardi','Mercredi','Jeudi','Vendredi','Samedi','Dimanche'])[extract(isodow FROM d)::int] AS nom_jour,
       f.jour IS NOT NULL AS est_ferie,
       extract(isodow FROM d) < 6 AND f.jour IS NULL AS est_ouvre
FROM bornes, generate_series(bornes.debut, bornes.fin, interval '1 day') AS d
LEFT JOIN core_jourferie f ON f.jour = d::date;

CREATE VIEW bi.dim_filiere AS
SELECT * FROM (VALUES
    ('nucleaire', 'Nucléaire', 'Bas carbone', 1), ('hydraulique', 'Hydraulique', 'Renouvelable', 2),
    ('eolien', 'Éolien', 'Renouvelable', 3), ('solaire', 'Solaire', 'Renouvelable', 4),
    ('gaz', 'Gaz', 'Fossile', 5), ('bioenergies', 'Bioénergies', 'Renouvelable', 6),
    ('charbon', 'Charbon', 'Fossile', 7), ('fioul', 'Fioul', 'Fossile', 8)
) AS f (filiere, nom, famille, ordre);

CREATE VIEW bi.fait_consommation AS
SELECT horodatage AS horodatage_utc,
       (horodatage AT TIME ZONE 'Europe/Paris')::date AS date,
       (extract(hour FROM horodatage AT TIME ZONE 'Europe/Paris') * 2
        + extract(minute FROM horodatage AT TIME ZONE 'Europe/Paris') / 30)::int AS creneau,
       consommation_mw,
       consommation_mw * 0.5 AS energie_mwh,  -- une demi-heure à cette puissance
       source
FROM core_mesure
WHERE consommation_mw IS NOT NULL;

-- Une ligne par jour et par filière : assez fin pour le mix
CREATE VIEW bi.fait_production AS
SELECT (m.horodatage AT TIME ZONE 'Europe/Paris')::date AS date,
       p.filiere,
       SUM(p.puissance_mw) * 0.5 AS energie_mwh
FROM core_production p
JOIN core_mesure m ON m.id = p.mesure_id
GROUP BY 1, 2;

-- Trois prévisions du même instant : LightGBM, RTE et référence J-7.
-- Seules les demi-heures mesurées et prévues par les trois sont gardées : même période, même mesure.
CREATE VIEW bi.fait_previsions AS
WITH modele AS (
    SELECT p.horodatage_cible, p.valeur_mw, v.nom LIKE '%\_test' AS est_test
    FROM core_prevision p JOIN core_versionmodele v ON v.id = p.version_modele_id
    WHERE v.nom LIKE 'lgbm%' AND v.date_entrainement =
          (SELECT max(date_entrainement) FROM core_versionmodele WHERE nom LIKE 'lgbm%')
), commun AS (
    SELECT m.horodatage, m.consommation_mw AS reel, mo.est_test,
           mo.valeur_mw AS lightgbm, m.prevision_rte_j1_mw AS rte, r.valeur_mw AS reference,
           m.horodatage AT TIME ZONE 'Europe/Paris' AS heure_locale
    FROM modele mo
    JOIN core_mesure m ON m.horodatage = mo.horodatage_cible
    JOIN core_prevision r ON r.horodatage_cible = mo.horodatage_cible
    JOIN core_versionmodele vr ON vr.id = r.version_modele_id AND vr.nom = 'reference_j7'
    WHERE m.consommation_mw IS NOT NULL AND m.prevision_rte_j1_mw IS NOT NULL
)
SELECT c.horodatage AS horodatage_utc,
       c.heure_locale::date AS date,
       (extract(hour FROM c.heure_locale) * 2 + extract(minute FROM c.heure_locale) / 30)::int AS creneau,
       x.modele,
       CASE WHEN c.est_test THEN 'Année de test' ELSE 'Suivi' END AS periode,
       x.valeur AS prevu_mw,
       c.reel AS reel_mw,
       x.valeur - c.reel AS ecart_mw,
       abs(x.valeur - c.reel) AS erreur_mw,
       abs(x.valeur - c.reel)::numeric / c.reel AS erreur_pct,
       extract(isodow FROM c.heure_locale) < 6 AND f.jour IS NULL
           AND extract(hour FROM c.heure_locale) IN (8, 9, 10, 11, 12, 18, 19) AS heure_pointe
FROM commun c
CROSS JOIN LATERAL (VALUES ('LightGBM', c.lightgbm), ('RTE', c.rte), ('Référence J-7', c.reference)) AS x (modele, valeur)
LEFT JOIN core_jourferie f ON f.jour = c.heure_locale::date;
