import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

import prf.models


class Migration(migrations.Migration):
    dependencies = [
        ("prf", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Post",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("titulo", models.CharField(blank=True, max_length=200)),
                ("texto", models.TextField(blank=True)),
                ("categoria", models.CharField(blank=True, default="Outros", max_length=40)),
                ("data", models.DateField()),
                ("fixo", models.BooleanField(default=False)),
                ("criado", models.DateTimeField(auto_now_add=True)),
                ("editado", models.DateTimeField(auto_now=True)),
                ("autor", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="prf_posts", to=settings.AUTH_USER_MODEL)),
            ],
            options={"verbose_name": "post do blog", "verbose_name_plural": "posts do blog", "ordering": ["-fixo", "-data", "-criado"]},
        ),
        migrations.CreateModel(
            name="Midia",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("arquivo", models.FileField(max_length=255, storage=prf.models._midia_storage, upload_to="prf_blog/%Y/%m/")),
                ("nome", models.CharField(max_length=200)),
                ("tipo", models.CharField(default="arquivo", max_length=10)),
                ("mime", models.CharField(blank=True, max_length=100)),
                ("tamanho", models.BigIntegerField(default=0)),
                ("ordem", models.PositiveIntegerField(default=0)),
                ("criado", models.DateTimeField(auto_now_add=True)),
                ("enviado_por", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("post", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="midias", to="prf.post")),
            ],
            options={"verbose_name": "mídia do blog", "verbose_name_plural": "mídias do blog", "ordering": ["ordem", "id"]},
        ),
    ]
