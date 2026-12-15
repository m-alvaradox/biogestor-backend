from django.db import migrations


def seed_organization_settings(apps, schema_editor):
    organization_settings = apps.get_model("catalogs", "OrganizationSettings")
    organization_settings.objects.using(schema_editor.connection.alias).get_or_create(
        pk=1,
        defaults={"name": "BioDynamics"},
    )


class Migration(migrations.Migration):
    dependencies = [
        ("catalogs", "0006_organization_settings"),
    ]

    operations = [
        migrations.RunPython(seed_organization_settings, migrations.RunPython.noop),
    ]