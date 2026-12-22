from pathlib import Path

from django.conf import settings
from django.db import migrations

ROLES = ("Analyste", "Administrateur")
SEUIL_INITIAL_MW = 75_000
VUES = ("fait_previsions", "fait_production", "fait_consommation", "dim_filiere", "dim_date", "dim_heure")
SQL_VUES = (Path(settings.BASE_DIR) / "sql" / "bi_vues_v1.sql").read_text(encoding="utf-8")
SQL_BI_READER = """
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bi_reader') THEN
        CREATE ROLE bi_reader NOLOGIN;
    END IF;
END $$;
GRANT USAGE ON SCHEMA bi TO bi_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA bi TO bi_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA bi GRANT SELECT ON TABLES TO bi_reader;
"""


def remplir(apps, schema_editor) -> None:
    from ml.calendrier import feries

    for nom in ROLES:
        apps.get_model("auth", "Group").objects.get_or_create(name=nom)
    JourFerie = apps.get_model("core", "JourFerie")
    JourFerie.objects.bulk_create([JourFerie(jour=j) for annee in range(2011, 2041) for j in sorted(feries(annee))])
    apps.get_model("core", "Seuil").objects.create(valeur_mw=SEUIL_INITIAL_MW)


class Migration(migrations.Migration):
    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("core", "0002_jourferie"),
    ]

    operations = [
        migrations.RunPython(remplir, migrations.RunPython.noop),
        migrations.RunSQL(SQL_VUES, "".join(f"DROP VIEW IF EXISTS bi.{v};" for v in VUES)),
        migrations.RunSQL(SQL_BI_READER, "ALTER DEFAULT PRIVILEGES IN SCHEMA bi REVOKE SELECT ON TABLES FROM bi_reader;"),
    ]
