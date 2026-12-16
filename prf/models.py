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
