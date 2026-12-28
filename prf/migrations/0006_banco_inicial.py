from django.db import migrations

from prf import banco


def juntar(apps, schema_editor):
    """Enche o banco compartilhado com tudo o que já existia: as questões do app, os lotes prontos e o que os
    administradores tinham importado na conta deles. Os dados de estudo de cada pessoa não são alterados."""
    Questao, Lote, Estado = (apps.get_model("prf", m) for m in ("Questao", "Lote", "Estado"))
    banco.carregar_inicial(Questao, Lote)
    for e in Estado.objects.filter(user__is_staff=True).select_related("user"):
        banco.juntar_de_estado(Questao, Lote, e.dados, e.user)


class Migration(migrations.Migration):

    dependencies = [("prf", "0005_banco_questoes")]

    operations = [migrations.RunPython(juntar, migrations.RunPython.noop)]
