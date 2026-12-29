"""Mantém quem é só do PRF (cadastro aberto ou criado em /prf/usuarios/) dentro do PRF.

Os usuários do PRF são os mesmos do resto do projeto Django. Com PRF_CADASTRO_ABERTO=1 qualquer pessoa cria conta, e
telas de outros apps que só pedem login se abririam para ela. Com este middleware ligado, quem está no grupo
"PRF assinantes" (e não é administrador) só acessa os endereços do PRF e os arquivos estáticos.

Ligar: em MIDDLEWARE, no settings.py, depois de "django.contrib.auth.middleware.AuthenticationMiddleware":
    "prf.seguranca.SomentePRF",
"""
from django.conf import settings
from django.shortcuts import redirect
from django.urls import reverse

GRUPO = "PRF assinantes"


def entrar_no_grupo(user):
    """Marca a conta como sendo só do Pró PRF (cadastro aberto e pessoas criadas em /prf/usuarios/)."""
    from django.contrib.auth.models import Group

    user.groups.add(Group.objects.get_or_create(name=GRUPO)[0])


class SomentePRF:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        livres = [reverse("prf:app")]
        estaticos = settings.STATIC_URL or ""
        if len(estaticos) > 1 and estaticos.startswith("/"):
            livres.append(estaticos)
        if not request.path.startswith(tuple(livres)):
            u = request.user
            if u.is_authenticated and not (u.is_staff or u.is_superuser) and u.groups.filter(name=GRUPO).exists():
                return redirect("prf:app")
        return self.get_response(request)
