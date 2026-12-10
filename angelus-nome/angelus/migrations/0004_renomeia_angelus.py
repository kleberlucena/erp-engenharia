from django.db import migrations


def renomear(apps, schema_editor):
    Tenant = apps.get_model("angelus", "Tenant")
    Tenant.objects.filter(name__iregex=r"^angelus( burg(u)?er)?$").update(name="Angelu's")


class Migration(migrations.Migration):
    dependencies = [("angelus", "0003_product_photo_alter_membership_role_and_more")]
    operations = [migrations.RunPython(renomear, migrations.RunPython.noop)]
