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


def _midia_storage():
    """Pasta fora do MEDIA_ROOT: o /media/ é servido sem login, e os anexos do Blog
    só podem sair pela rota prf:midia, que exige login. Ajustável com PRF_MIDIA_ROOT."""
    from pathlib import Path

    from django.core.files.storage import FileSystemStorage

    raiz = getattr(settings, "PRF_MIDIA_ROOT", "") or Path(settings.BASE_DIR) / "media_privada"
    return FileSystemStorage(location=raiz, base_url=None)


class Post(models.Model):
    """Post do Blog: o mesmo para todas as pessoas logadas; só administradores escrevem."""

    autor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="prf_posts")
    titulo = models.CharField(max_length=200, blank=True)
    texto = models.TextField(blank=True)
    categoria = models.CharField(max_length=40, blank=True, default="Outros")
    data = models.DateField()
    fixo = models.BooleanField(default=False)
    criado = models.DateTimeField(auto_now_add=True)
    editado = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-fixo", "-data", "-criado"]
        verbose_name = "post do blog"
        verbose_name_plural = "posts do blog"

    def __str__(self):
        return self.titulo or f"Post {self.pk}"


class Midia(models.Model):
    """Foto, vídeo ou PDF anexado a um post."""

    post = models.ForeignKey(Post, null=True, blank=True, on_delete=models.CASCADE, related_name="midias")
    arquivo = models.FileField(upload_to="prf_blog/%Y/%m/", storage=_midia_storage, max_length=255)
    nome = models.CharField(max_length=200)
    tipo = models.CharField(max_length=10, default="arquivo")  # foto | video | arquivo
    mime = models.CharField(max_length=100, blank=True)
    tamanho = models.BigIntegerField(default=0)
    ordem = models.PositiveIntegerField(default=0)
    enviado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    criado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["ordem", "id"]
        verbose_name = "mídia do blog"
        verbose_name_plural = "mídias do blog"

    def __str__(self):
        return self.nome


class Assinatura(models.Model):
    """Até quando a pessoa pode usar o app (plano pago). Uma linha por pessoa."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="prf_assinatura")
    valido_ate = models.DateTimeField("acesso válido até", null=True, blank=True)
    atualizado = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "acesso pago"
        verbose_name_plural = "acessos pagos"

    def __str__(self):
        return f"Acesso de {self.user}"


class Pagamento(models.Model):
    """Cada tentativa de pagamento no Mercado Pago e cada liberação manual feita por um administrador."""

    MERCADOPAGO, MANUAL = "mercadopago", "manual"
    ORIGENS = [(MERCADOPAGO, "Mercado Pago"), (MANUAL, "Liberação manual")]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="prf_pagamentos")
    origem = models.CharField(max_length=20, choices=ORIGENS, default=MERCADOPAGO)
    referencia = models.CharField(max_length=64, db_index=True)  # external_reference enviada ao Mercado Pago
    preferencia = models.CharField(max_length=80, blank=True)
    mp_id = models.CharField("id do pagamento no Mercado Pago", max_length=40, null=True, blank=True, unique=True)
    status = models.CharField(max_length=30, default="criado")
    detalhe = models.CharField(max_length=60, blank=True)
    metodo = models.CharField(max_length=30, blank=True)
    valor = models.DecimalField(max_digits=8, decimal_places=2)
    dias = models.PositiveIntegerField(default=30)
    creditado = models.BooleanField("dias liberados", default=False)
    aprovado_em = models.DateTimeField(null=True, blank=True)
    por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    observacao = models.CharField(max_length=200, blank=True)
    criado = models.DateTimeField(auto_now_add=True)
    atualizado = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-criado"]
        verbose_name = "pagamento"
        verbose_name_plural = "pagamentos"

    def __str__(self):
        return f"{self.user} · {self.get_origem_display()} · {self.status}"

    STATUS_PT = {
        "criado": "aguardando pagamento", "pending": "pendente", "in_process": "em análise", "authorized": "autorizado",
        "approved": "aprovado", "rejected": "recusado", "cancelled": "cancelado", "refunded": "reembolsado",
        "charged_back": "estornado", "in_mediation": "em disputa", "manual": "manual",
    }

    @property
    def status_pt(self):
        return self.STATUS_PT.get(self.status, self.status)


class UsoAmostra(models.Model):
    """Questões respondidas na amostra grátis, por pessoa e por dia (o limite diário é conferido aqui)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="prf_amostra")
    dia = models.DateField()
    itens = models.JSONField(default=list, blank=True)

    class Meta:
        unique_together = [("user", "dia")]
        verbose_name = "uso da amostra grátis"
        verbose_name_plural = "uso da amostra grátis"

    def __str__(self):
        return f"{self.user} {self.dia}: {len(self.itens or [])}"
