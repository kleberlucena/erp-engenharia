import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [migrations.swappable_dependency(settings.AUTH_USER_MODEL)]

    operations = [
        migrations.CreateModel(
            name="Estado",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("dados", models.JSONField(blank=True, default=dict)),
                ("atualizado", models.DateTimeField(auto_now=True)),
                ("user", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="prf_estado", to=settings.AUTH_USER_MODEL)),
            ],
            options={"verbose_name": "estado de estudo", "verbose_name_plural": "estados de estudo"},
        ),
    ]
