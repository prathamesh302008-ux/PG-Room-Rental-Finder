from django.db import migrations


def create_active_property_tables(apps, schema_editor):
    property_model = apps.get_model("properties", "Property")
    image_model = apps.get_model("properties", "PropertyImage")
    old_property_table = property_model._meta.db_table
    old_image_table = image_model._meta.db_table
    tables = set(schema_editor.connection.introspection.table_names())

    try:
        property_model._meta.db_table = "rental_properties_property"
        image_model._meta.db_table = "rental_properties_propertyimage"

        if property_model._meta.db_table not in tables:
            schema_editor.create_model(property_model)
        if image_model._meta.db_table not in tables:
            schema_editor.create_model(image_model)
    finally:
        property_model._meta.db_table = old_property_table
        image_model._meta.db_table = old_image_table


class Migration(migrations.Migration):

    dependencies = [
        ("properties", "0001_initial"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunPython(create_active_property_tables),
            ],
            state_operations=[
                migrations.AlterModelTable(
                    name="property",
                    table="rental_properties_property",
                ),
                migrations.AlterModelTable(
                    name="propertyimage",
                    table="rental_properties_propertyimage",
                ),
            ],
        ),
    ]
