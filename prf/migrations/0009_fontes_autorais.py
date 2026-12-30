from django.db import migrations
from django.utils import timezone


def limpar(apps, schema_editor):
    """Troca "Criada por IA..." por "Autoral..." nas fontes já gravadas. Enunciado, gabarito e comentário não mudam."""
    from prf.banco import autoral
    agora = timezone.now()
    for nome, campos in (("Questao", ("fi", "fonte")), ("Lote", ("nome", "fonte"))):
        modelo, mudou = apps.get_model("prf", nome), []
        for x in modelo.objects.only("pk", *campos).iterator(chunk_size=500):
            novo = {k: autoral(getattr(x, k)) for k in campos}
            if any(novo[k] != getattr(x, k) for k in campos):
                for k in campos:
                    setattr(x, k, novo[k])
                x.atualizado = agora
                mudou.append(x)
        modelo.objects.bulk_update(mudou, [*campos, "atualizado"], batch_size=100)


class Migration(migrations.Migration):
    dependencies = [("prf", "0008_preco_plano")]
    operations = [migrations.RunPython(limpar, migrations.RunPython.noop)]
