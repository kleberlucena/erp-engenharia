import datetime
import json
import re
from pathlib import Path

from django.contrib import messages
from django.contrib.auth import get_user_model, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.views import LoginView
from django.db.models import Q
from django.core.exceptions import ValidationError
from django.http import FileResponse, Http404, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_http_methods

from django.utils import timezone

from .models import Estado, Midia, Post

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


# ===================== Blog (v16) =====================
# Posts e mídias ficam no servidor, iguais para todas as pessoas logadas. Só administradores (staff) escrevem.
# Só esses formatos são aceitos; o tipo servido sai desta lista, nunca do que o navegador mandou.
FORMATOS = {
    "jpg": ("foto", "image/jpeg"), "jpeg": ("foto", "image/jpeg"), "png": ("foto", "image/png"),
    "gif": ("foto", "image/gif"), "webp": ("foto", "image/webp"), "heic": ("arquivo", "image/heic"),
    "mp4": ("video", "video/mp4"), "m4v": ("video", "video/mp4"), "webm": ("video", "video/webm"),
    "mov": ("video", "video/quicktime"), "3gp": ("video", "video/3gpp"),
    "pdf": ("arquivo", "application/pdf"),
}
LIMITE_MB = {"foto": 25, "video": 500, "arquivo": 50}


def _json(request):
    try:
        d = json.loads(request.body or b"{}")
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def _midia_dict(m):
    return {"id": m.pk, "nome": m.nome, "tipo": m.tipo, "tam": m.tamanho,
            "url": reverse("prf:midia", args=[m.pk, m.nome])}


def _post_dict(p):
    return {"id": str(p.pk), "t": p.titulo, "x": p.texto, "cat": p.categoria or "Outros", "d": p.data.isoformat(),
            "fix": p.fixo, "ts": int(p.criado.timestamp() * 1000), "ed": int(p.editado.timestamp() * 1000),
            "autor": (p.autor.first_name or p.autor.get_username()) if p.autor else "",
            "m": [_midia_dict(m) for m in p.midias.all()]}


def _limpa_soltas(user):
    """Apaga arquivos enviados há mais de um dia que não chegaram a entrar em nenhum post."""
    antigas = Midia.objects.filter(post__isnull=True, enviado_por=user, criado__lt=timezone.now() - datetime.timedelta(days=1))
    for m in antigas:
        m.arquivo.delete(save=False)
        m.delete()


def _grava_post(request, p, d):
    p.titulo = str(d.get("t", ""))[:200]
    p.texto = str(d.get("x", ""))
    p.categoria = (str(d.get("cat", "")).strip() or "Outros")[:40]
    try:
        p.data = datetime.date.fromisoformat(str(d.get("d", "")))
    except ValueError:
        p.data = timezone.localdate()
    p.fixo = bool(d.get("fix"))
    if not p.autor_id:
        p.autor = request.user
    p.save()
    if "m" in d:  # lista de ids das mídias, na ordem
        ids = [int(i) for i in d.get("m") or [] if str(i).isdigit()]
        for m in p.midias.exclude(pk__in=ids):  # tiradas do post: o arquivo some do servidor
            m.arquivo.delete(save=False)
            m.delete()
        validas = {m.pk: m for m in Midia.objects.filter(pk__in=ids).filter(Q(post__isnull=True) | Q(post=p))}
        for n, i in enumerate(ids):
            m = validas.get(i)
            if m:
                m.post, m.ordem = p, n
                m.save(update_fields=["post", "ordem"])
    _limpa_soltas(request.user)
    return p


@require_http_methods(["GET", "POST"])
def blog(request):
    if not request.user.is_authenticated:
        return JsonResponse({"erro": "login"}, status=401)
    if request.method == "POST":
        if not request.user.is_staff:
            return JsonResponse({"erro": "só administradores publicam"}, status=403)
        d = _json(request)
        if d is None:
            return JsonResponse({"erro": "json inválido"}, status=400)
        p = _grava_post(request, Post(), d)
        return JsonResponse({"ok": True, "post": _post_dict(p)})
    posts = Post.objects.select_related("autor").prefetch_related("midias")
    return JsonResponse({"posts": [_post_dict(p) for p in posts], "pode_editar": request.user.is_staff,
                         "limite_mb": LIMITE_MB})


@require_http_methods(["PUT", "DELETE"])
def blog_post(request, pk):
    if not request.user.is_authenticated:
        return JsonResponse({"erro": "login"}, status=401)
    if not request.user.is_staff:
        return JsonResponse({"erro": "só administradores editam"}, status=403)
    p = get_object_or_404(Post, pk=pk)
    if request.method == "DELETE":
        for m in p.midias.all():
            m.arquivo.delete(save=False)
        p.delete()
        return JsonResponse({"ok": True})
    d = _json(request)
    if d is None:
        return JsonResponse({"erro": "json inválido"}, status=400)
    return JsonResponse({"ok": True, "post": _post_dict(_grava_post(request, p, d))})


@require_http_methods(["POST"])
def midia_enviar(request):
    if not request.user.is_authenticated:
        return JsonResponse({"erro": "login"}, status=401)
    if not request.user.is_staff:
        return JsonResponse({"erro": "só administradores enviam arquivos"}, status=403)
    f = request.FILES.get("arquivo")
    if not f:
        return JsonResponse({"erro": "nenhum arquivo"}, status=400)
    ext = f.name.rsplit(".", 1)[-1].lower() if "." in f.name else ""
    if ext not in FORMATOS:
        return JsonResponse({"erro": f"formato .{ext or '?'} não aceito (use JPG, PNG, WEBP, GIF, MP4, MOV, WEBM ou PDF)"}, status=400)
    tipo, mime = FORMATOS[ext]
    if f.size > LIMITE_MB[tipo] * 1024 * 1024:
        return JsonResponse({"erro": f"arquivo grande demais: o limite para {tipo} é {LIMITE_MB[tipo]} MB"}, status=400)
    nome = re.sub(r"[^\w.\- ]+", "_", Path(f.name).name).strip() or f"arquivo.{ext}"
    m = Midia(nome=nome[:200], tipo=tipo, mime=mime, tamanho=f.size, enviado_por=request.user)
    m.arquivo.save(nome, f, save=False)
    m.save()
    return JsonResponse({"ok": True, "midia": _midia_dict(m)})


def _pedacos(f, inicio, total, bloco=1024 * 512):
    try:
        f.seek(inicio)
        while total > 0:
            b = f.read(min(bloco, total))
            if not b:
                break
            total -= len(b)
            yield b
    finally:
        f.close()


def midia(request, pk, nome):
    """Entrega a foto/vídeo/PDF para quem está logado. ?baixar=1 força o download.
    Aceita pedidos por partes (Range), para o vídeo poder avançar e voltar."""
    if not request.user.is_authenticated:
        return redirect(LOGIN_URL)
    m = get_object_or_404(Midia, pk=pk)
    mime = m.mime or "application/octet-stream"
    baixar = request.GET.get("baixar") == "1"
    try:
        f = m.arquivo.open("rb")
    except (FileNotFoundError, OSError):
        raise Http404
    tam = m.arquivo.size
    faixa = re.match(r"bytes=(\d*)-(\d*)$", request.headers.get("Range", ""))
    if faixa and not baixar and (faixa[1] or faixa[2]):
        if faixa[1]:
            ini = int(faixa[1])
            fim = min(int(faixa[2]), tam - 1) if faixa[2] else tam - 1
        else:
            ini, fim = max(0, tam - int(faixa[2])), tam - 1
        if ini >= tam or ini > fim:
            f.close()
            r = JsonResponse({"erro": "faixa inválida"}, status=416)
            r["Content-Range"] = f"bytes */{tam}"
            return r
        resp = StreamingHttpResponse(_pedacos(f, ini, fim - ini + 1), status=206, content_type=mime)
        resp["Content-Range"] = f"bytes {ini}-{fim}/{tam}"
        resp["Content-Length"] = str(fim - ini + 1)
    else:
        resp = FileResponse(f, content_type=mime, as_attachment=baixar, filename=m.nome)
    resp["Accept-Ranges"] = "bytes"
    resp["X-Content-Type-Options"] = "nosniff"
    resp["Cache-Control"] = "private, max-age=86400"
    return resp
