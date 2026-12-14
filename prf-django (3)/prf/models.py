from django.conf import settings
from django.db import models


class Estado(models.Model):
    """Todo o progresso de estudo de uma pessoa (registros, simulados, questões...), em JSON."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="prf_estado")
    dados = models.JSONField(default=dict, blank=True)
    atualizado = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "estado de estudo"
        verbose_name_plural = "estados de estudo"

    def __str__(self):
        return f"Estudos de {self.user}"
