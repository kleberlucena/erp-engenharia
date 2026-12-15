import json
from pathlib import Path

from django.contrib import messages
from django.contrib.auth import get_user_model, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.views import LoginView
from django.core.exceptions import ValidationError
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_http_methods

from .models import Estado

APP_DIR = Path(__file__).resolve().parent / "app"
LOGIN_URL = reverse_lazy("prf:entrar")
ARQUIVOS = {
    "sw.js": "application/javascript",
    "manifest.json": "application/manifest+json",
    "icon-192.png": "image/png",
    "icon-512.png": "image/png",
}
User = get_user_model()


def _arquivo(nome, tipo):
    resp = FileResponse(open(APP_DIR / nome, "rb"), content_type=tipo)
    resp["Cache-Control"] = "no-cache"
    return resp


@ensure_csrf_cookie
@login_required(login_url=LOGIN_URL)
def app(request):
    return _arquivo("index.html", "text/html; charset=utf-8")


def arquivo(request, nome):
    if nome not in ARQUIVOS:
        raise Http404
    return _arquivo(nome, ARQUIVOS[nome])


class EntrarForm(AuthenticationForm):
    """Aceita o usuário com qualquer combinação de maiúsculas e minúsculas (o celular põe a primeira em maiúscula)."""

    def clean_username(self):
        nome = self.cleaned_data.get("username", "").strip()
        achados = list(User.objects.filter(username__iexact=nome).values_list("username", flat=True)[:2])
        return achados[0] if len(achados) == 1 else nome


class Entrar(LoginView):
    template_name = "prf/entrar.html"
    authentication_form = EntrarForm
    redirect_authenticated_user = True

    def get_default_redirect_url(self):
        return reverse("prf:app")


def sair(request):
    logout(request)
    return redirect("prf:entrar")


@require_http_methods(["GET", "PUT"])
def estado(request):
    if not request.user.is_authenticated:
        return JsonResponse({"erro": "login"}, status=401)
    obj, _ = Estado.objects.get_or_create(user=request.user)
    if request.method == "PUT":
        try:
            dados = json.loads(request.body or b"{}")
        except ValueError:
            return JsonResponse({"erro": "json inválido"}, status=400)
        if not isinstance(dados, dict):
            return JsonResponse({"erro": "formato inválido"}, status=400)
        obj.dados = dados
        obj.save()
        return JsonResponse({"ok": True, "atualizado": obj.atualizado.isoformat()})
    u = request.user
    return JsonResponse({
        "usuario": u.get_username(),
        "nome": u.first_name or u.get_username(),
        "staff": u.is_staff,
        "dados": obj.dados or None,
        "atualizado": obj.atualizado.isoformat(),
    })


@login_required(login_url=LOGIN_URL)
def usuarios(request):
    if not request.user.is_staff:
        return redirect("prf:app")  # só administradores cadastram pessoas
    if request.method == "POST":
        acao = request.POST.get("acao")
        if acao == "criar":
            nome_usuario = request.POST.get("usuario", "").strip().lower()
            senha = request.POST.get("senha", "")
            if not nome_usuario:
                messages.error(request, "Informe o nome de usuário.")
            elif User.objects.filter(username__iexact=nome_usuario).exists():
                messages.error(request, f"O usuário {nome_usuario} já existe.")
            else:
                novo = User(username=nome_usuario, first_name=request.POST.get("nome", "").strip(),
                            is_staff=bool(request.POST.get("admin")))
                try:
                    validate_password(senha, novo)
                except ValidationError as e:
                    messages.error(request, " ".join(e.messages))
                else:
                    novo.set_password(senha)
                    novo.save()
                    messages.success(request, f"Usuário {nome_usuario} criado.")
        else:
            alvo = get_object_or_404(User, pk=request.POST.get("id"))
            if acao == "senha":
                senha = request.POST.get("senha", "")
                try:
                    validate_password(senha, alvo)
                except ValidationError as e:
                    messages.error(request, "Senha não alterada: " + " ".join(e.messages), extra_tags=str(alvo.pk))
                else:
                    alvo.set_password(senha)
                    alvo.save()
                    messages.success(request, f"Senha de {alvo.username} alterada.", extra_tags=str(alvo.pk))
            elif acao == "ativo" and alvo != request.user:
                alvo.is_active = not alvo.is_active
                alvo.save()
                messages.success(request, f"{alvo.username} {'reativado' if alvo.is_active else 'desativado'}.",
                                 extra_tags=str(alvo.pk))
            # volta para a linha da pessoa, onde o aviso aparece
            return redirect(f"{reverse('prf:usuarios')}#u{alvo.pk}")
        return redirect("prf:usuarios")
    lista = User.objects.order_by("username").select_related("prf_estado")
    return render(request, "prf/usuarios.html", {"lista": lista})
