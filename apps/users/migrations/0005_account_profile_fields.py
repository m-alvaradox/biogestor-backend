import django.db.models.deletion
from django.db import migrations, models


def link_existing_departments(apps, schema_editor):
    """Link unambiguous legacy labels and retain their original text."""
    db_alias = schema_editor.connection.alias
    profiles = apps.get_model("users", "User").objects.using(db_alias)
    departments = (
        apps.get_model("catalogs", "CatalogEntry")
        .objects.using(db_alias)
        .filter(category="department")
    )

    department_ids = {}
    ambiguous_names = set()
    for department_id, name in departments.values_list("id", "name"):
        normalized_name = name.strip().casefold()
        if normalized_name in department_ids:
            ambiguous_names.add(normalized_name)
        department_ids[normalized_name] = department_id

    legacy_labels = profiles.exclude(dept="").order_by().values_list("dept", flat=True).distinct()
    for label in legacy_labels:
        normalized_name = label.strip().casefold()
        department_id = department_ids.get(normalized_name)
        if department_id is not None and normalized_name not in ambiguous_names:
            profiles.filter(dept=label, department_id__isnull=True).update(
                department_id=department_id
            )


class Migration(migrations.Migration):
    dependencies = [
        ("catalogs", "0008_protect_catalog_hierarchy"),
        ("users", "0004_profile_role"),
    ]

    operations = [
        migrations.AlterField(
            model_name="user",
            name="email",
            field=models.EmailField(blank=True, max_length=254, null=True, unique=True),
        ),
        migrations.AddField(
            model_name="user",
            name="department",
            field=models.ForeignKey(
                blank=True,
                limit_choices_to={"category": "department"},
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="user_profiles",
                to="catalogs.catalogentry",
            ),
        ),
        migrations.RunPython(link_existing_departments, migrations.RunPython.noop),
    ]
