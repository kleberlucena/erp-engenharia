import datetime
import gzip
import json
import os
import re
import time
import zlib
from pathlib import Path
from urllib.parse import unquote, urlencode

from django.contrib import messages
from django.contrib.auth import get_user_model, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.views import LoginView
from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q, Subquery
from django.core.exceptions import ValidationError
from django.http import FileResponse, Http404, HttpResponse, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.views.decorators.csrf import csrf_exempt, ensure_csrf_cookie
from django.views.decorators.http import require_http_methods

from django.utils import timezone
from django.utils.safestring import mark_safe

from . import analytics, banco, cobranca
from .models import Assinatura, Estado, Lote, Midia, Pagamento, Post, Questao, UsoAmostra
from .seguranca import GRUPO, entrar_no_grupo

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


def _sem_plano():
    """Resposta das APIs para quem está logado mas sem plano ativo (o app manda para a tela Planos)."""
    return JsonResponse({"erro": "plano", "planos": reverse("prf:planos")}, status=402)


AVISO_RENOVAR = (
    '<div id="prf-aviso-plano" style="position:fixed;left:50%;bottom:14px;transform:translateX(-50%);z-index:9999;'
    'background:#0B2A5B;color:#fff;padding:10px 14px;border-radius:12px;font:14px system-ui,sans-serif;'
    'box-shadow:0 6px 18px rgba(0,0,0,.3);display:flex;gap:10px;align-items:center">'
    '<span>{texto}</span><a href="{url}" style="color:#FFC107;font-weight:700">Renovar</a>'
    '<button onclick="this.parentNode.remove()" style="background:none;border:0;color:#fff;font-size:18px;cursor:pointer">×</button></div>'
)
AVISO_PIX = AVISO_RENOVAR.replace("{texto}", "{n} pagamento{s} Pix para conferir.").replace("Renovar", "Conferir")


def _amostra_cfg(user):
    """Configuração do plano grátis que vai junto com o app (window.PRF_AMOSTRA)."""
    preco = f"{cobranca.preco():.2f}".replace(".", ",")
    hoje = cobranca.amostra_hoje(user)
    por_materia = dict(Questao.objects.order_by().values_list("i").annotate(n=Count("pk")))
    return {"limite": cobranca.amostra_limite(), "usadas": len(hoje), "hoje": hoje,
            "cards": cobranca.amostra_flashcards(), "banco": por_materia, "preco": preco,
            "dias": cobranca.dias_plano(), "planos": reverse("prf:planos")}


def _html_app(extra_head="", extra_body=""):
    html = (APP_DIR / "index.html").read_text(encoding="utf-8")
    extra_head += analytics.codigo()
    if extra_head:
        html = html.replace("<head>", "<head>" + extra_head, 1)
    html = html.replace("<body>", "<body>" + analytics.codigo_corpo(), 1)
    if extra_body:
        html = html.replace("</body>", extra_body + "</body>", 1)
    resp = HttpResponse(html, content_type="text/html; charset=utf-8")
    resp["Cache-Control"] = "no-cache"
    return resp


# Matérias mostradas na página pública (as mesmas da lista do app).
MATERIAS = [
    "Português", "Raciocínio Lógico", "Informática", "Física", "Ética e Cidadania", "Geopolítica",
    "Língua Estrangeira", "Legislação de Trânsito", "Direito Administrativo", "Direito Constitucional",
    "Direito Penal", "Direito Processual Penal", "Legislação Especial", "Direitos Humanos",
]


def _pagina_publica(request):
    """O que o visitante vê: apresentação do site, questões para experimentar e preço. Nada do sistema abre sem login."""
    ativa, preco, dias = cobranca.ativa(), cobranca.preco(), cobranca.dias_plano()
    resumo = Questao.objects.aggregate(total=Count("pk"), provas=Count("pk", filter=Q(origem="prova")))
    cheio = {k: f"{v // 100 * 100:,}".replace(",", ".") if v >= 100 else "" for k, v in resumo.items()}
    return render(request, "prf/inicio.html", {
        "vendas": ativa and bool(cobranca.forma()), "preco": preco, "dias": dias, "menos_de_um": preco < dias,
        "cadastro_aberto": cobranca.cadastro_aberto(), "amostra": cobranca.amostra_limite() if ativa else 0,
        "cards": cobranca.amostra_flashcards(), "materias": MATERIAS, "base": cobranca.base_url(request), **cheio})


@ensure_csrf_cookie
def app(request):
    u = request.user
    if not u.is_authenticated:
        return _pagina_publica(request)  # sempre, com a cobrança ligada ou não
    if not cobranca.tem_acesso(u):
        if cobranca.em_amostra(u):  # logado sem pagar: app no plano grátis
            cfg = json.dumps(_amostra_cfg(u), ensure_ascii=False).replace("<", "\\u003c")
            return _html_app(extra_head=f"<script>window.PRF_AMOSTRA={cfg};</script>")
        return redirect("prf:planos")
    if cobranca.ativa() and u.is_staff:
        n = cobranca.pix_pendentes().count()
        if n:  # lembra o administrador de conferir os Pix avisados
            return _html_app(extra_body=AVISO_PIX.format(n=n, s="" if n == 1 else "s", url=reverse("prf:usuarios")))
    if cobranca.ativa() and not (u.is_staff or u.is_superuser):
        dias = cobranca.dias_restantes(u)
        if dias <= 5:  # aviso discreto para renovar
            texto = "Seu acesso vence hoje." if dias <= 1 else f"Seu acesso vence em {dias} dias."
            return _html_app(extra_body=AVISO_RENOVAR.format(texto=texto, url=reverse("prf:planos")))
    return _html_app()


@require_http_methods(["GET", "POST"])
def amostra(request):
    """Plano grátis. GET sorteia questões (?i=matéria, vazio = todas) sem o gabarito. POST conta a resposta no limite do
    dia, conferido aqui no servidor, e só então devolve o gabarito e o comentário."""
    if not request.user.is_authenticated:
        return JsonResponse({"erro": "login"}, status=401)
    if cobranca.tem_acesso(request.user):
        return JsonResponse({"ok": True, "ilimitado": True})
    if not cobranca.em_amostra(request.user):
        return _sem_plano()
    if request.method == "GET":
        i, n = request.GET.get("i", ""), request.GET.get("n", "")
        itens = cobranca.amostra_sorteia(request.user, int(i) if re.fullmatch(r"\d{1,3}", i) else None,
                                         int(n) if re.fullmatch(r"\d{1,3}", n) else None)
        resp = JsonResponse({"itens": itens, "usadas": cobranca.amostra_usadas(request.user),
                             "limite": cobranca.amostra_limite()})
        resp["Cache-Control"] = "private, no-store"
        return resp
    d = _json(request) or {}
    qid = str(d.get("id") or "").strip()
    if not qid or len(qid) > 40:
        return JsonResponse({"erro": "id"}, status=400)
    ok, usadas = cobranca.amostra_registrar(request.user, qid)
    limite = cobranca.amostra_limite()
    if not ok:
        return JsonResponse({"erro": "limite", "usadas": usadas, "limite": limite,
                             "planos": reverse("prf:planos")}, status=429)
    return JsonResponse({"ok": True, "usadas": usadas, "limite": limite, "questao": cobranca.amostra_gabarito(qid)})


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

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        ctx["cadastro_aberto"] = cobranca.cadastro_aberto()
        ctx["amostra"] = cobranca.amostra_limite() if cobranca.ativa() else 0
        ctx["cards"] = cobranca.amostra_flashcards()
        ctx["assinar"] = ctx.get("next") == reverse("prf:planos")
        return ctx


def sair(request):
    logout(request)
    return redirect("prf:app")


# Os dados de estudo passam fácil de 2,5 MB (limite padrão do Django para request.body) quando há muitos lotes de
# questões. Por isso o corpo é lido direto do envio, com limite próprio, e o app manda comprimido e em partes.
ESTADO_MAX = 80 * 1024 * 1024  # tamanho máximo dos dados, já descomprimidos
ESTADO_PROGRESSO = ("topics", "logs", "sims", "qa", "rev", "myq", "red", "plan", "lotes", "sess", "qn", "fc", "bq")


def _estado_vazio(d):
    """Sem nenhum progresso de estudo (só configurações ou nada)."""
    return not any((d or {}).get(k) for k in ESTADO_PROGRESSO)


def _descomprime(b):
    if b[:2] != b"\x1f\x8b":  # navegador antigo, sem compressão
        return b
    z = zlib.decompressobj(31)
    r = z.decompress(b, ESTADO_MAX + 1)
    if not z.eof and len(r) <= ESTADO_MAX:
        raise ValueError("incompleto")
    return r


def _estado_corpo(request):
    """Devolve (bytes, None) com o envio completo, ou (None, resposta) se faltam partes ou houve erro."""
    try:
        tam = int(request.META.get("CONTENT_LENGTH") or 0)
    except ValueError:
        tam = 0
    if tam > ESTADO_MAX:
        return None, JsonResponse({"erro": "tamanho"}, status=413)
    corpo = request.read(tam)
    if len(corpo) != tam:
        return None, JsonResponse({"erro": "envio incompleto"}, status=400)
    if "total" not in request.GET:
        return corpo, None
    try:
        total, inicio = int(request.GET["total"]), int(request.GET.get("inicio", 0))
    except ValueError:
        return None, JsonResponse({"erro": "pedido inválido"}, status=400)
    up = request.GET.get("up", "")
    if not re.fullmatch(r"[0-9a-f]{32}", up) or not 0 < total <= ESTADO_MAX or inicio < 0:
        return None, JsonResponse({"erro": "pedido inválido"}, status=400)
    pasta = Path(Midia._meta.get_field("arquivo").storage.path("prf_estado_tmp"))
    pasta.mkdir(parents=True, exist_ok=True)
    parte = pasta / f"{request.user.pk}_{up}.part"
    if inicio == 0:  # começo de um envio: limpa restos de envios abandonados desta pessoa
        for velho in pasta.glob(f"{request.user.pk}_*.part"):
            if velho == parte or time.time() - velho.stat().st_mtime > 3600:
                velho.unlink(missing_ok=True)
    atual = parte.stat().st_size if parte.exists() else 0
    if inicio != atual or atual + len(corpo) > total:
        return None, JsonResponse({"erro": "fora de ordem"}, status=400)
    with open(parte, "ab") as fh:
        fh.write(corpo)
    if atual + len(corpo) < total:
        return None, JsonResponse({"ok": True, "recebido": atual + len(corpo)}, status=202)
    corpo = parte.read_bytes()
    parte.unlink(missing_ok=True)
    return corpo, None


@require_http_methods(["GET", "PUT"])
def estado(request):
    if not request.user.is_authenticated:
        return JsonResponse({"erro": "login"}, status=401)
    if not cobranca.pode_usar_app(request.user):  # o plano grátis também guarda o progresso
        return _sem_plano()
    if request.method == "PUT":
        dono = request.headers.get("X-PRF-Usuario")
        if dono and unquote(dono) != request.user.get_username():  # entraram com outra conta em outra aba
            return JsonResponse({"erro": "outra conta"}, status=401)
        corpo, resp = _estado_corpo(request)
        if resp:
            return resp
        try:
            corpo = _descomprime(corpo)
            if len(corpo) > ESTADO_MAX:
                return JsonResponse({"erro": "tamanho"}, status=413)
            dados = json.loads(corpo or b"{}")
        except (ValueError, zlib.error):
            return JsonResponse({"erro": "json inválido"}, status=400)
        if not isinstance(dados, dict):
            return JsonResponse({"erro": "formato inválido"}, status=400)
        Estado.objects.get_or_create(user=request.user)
        with transaction.atomic():
            obj = Estado.objects.select_for_update().get(user=request.user)
            if not _estado_vazio(obj.dados):
                # "base" é a versão do servidor que o app conhecia. Se outro aparelho salvou depois, o app recebe
                # os dados atuais, junta com os dele e manda de novo: um aparelho não apaga o que o outro fez.
                base = request.headers.get("X-PRF-Base")
                if base is not None and base != obj.atualizado.isoformat():
                    return JsonResponse({"erro": "conflito", "dados": obj.dados,
                                         "atualizado": obj.atualizado.isoformat()}, status=409)
                if _estado_vazio(dados) and request.headers.get("X-PRF-Zerar") != "1":
                    return JsonResponse({"erro": "vazio", "dados": obj.dados,
                                         "atualizado": obj.atualizado.isoformat()}, status=409)
            obj.dados = dados
            obj.save()
        return JsonResponse({"ok": True, "atualizado": obj.atualizado.isoformat()})
    obj, _ = Estado.objects.get_or_create(user=request.user)
    u = request.user
    return JsonResponse({
        "usuario": u.get_username(),
        "nome": u.first_name or u.get_username(),
        "staff": u.is_staff,
        "acesso_ate": (cobranca.validade(u).isoformat() if cobranca.ativa() and cobranca.validade(u) else None),
        "amostra": ({"limite": cobranca.amostra_limite(), "usadas": cobranca.amostra_usadas(u)}
                    if cobranca.em_amostra(u) else None),
        "dados": obj.dados or None,
        "atualizado": obj.atualizado.isoformat(),
    })


def pessoas_prf():
    """Só quem é do Pró PRF. As contas são as mesmas do resto do projeto Django, então as dos outros sistemas ficam de
    fora. É do PRF quem está no grupo "PRF assinantes" ou já tem algo aqui: abriu o app, usou o plano grátis, pagou ou
    teve dias liberados. Vale também para administradores."""
    def tem(modelo):
        return Exists(modelo.objects.filter(user=OuterRef("pk")))

    no_grupo = Exists(User.groups.through.objects.filter(user_id=OuterRef("pk"), group__name=GRUPO))
    return User.objects.filter(no_grupo | tem(Estado) | tem(Assinatura) | tem(Pagamento) | tem(UsoAmostra))


def _lista_pessoas(eu):
    """Pessoas do PRF com a situação de cada uma, e quantas há em cada filtro."""
    ultimo = Estado.objects.filter(user=OuterRef("pk")).values("atualizado")[:1]  # sem carregar os dados de estudo
    pix = {p.user_id for p in cobranca.pix_pendentes()} if cobranca.ativa() else set()
    lista = list(User.objects.filter(Q(pk__in=pessoas_prf().values("pk")) | Q(pk=eu.pk))
                 .select_related("prf_assinatura").annotate(ultimo_uso=Subquery(ultimo)))
    agora = timezone.now()
    conta = {"todos": len(lista), "pagante": 0, "gratis": 0, "pix": 0, "vencido": 0}
    for u in lista:
        a = getattr(u, "prf_assinatura", None)
        u.vence = a.valido_ate if a else None
        u.pix = u.pk in pix
        if u.is_staff or u.is_superuser:
            u.situacao = "admin"
        elif u.vence and u.vence > agora:
            u.situacao = "pagante"
            u.faltam = int(-(-(u.vence - agora).total_seconds() // 86400))
        else:
            u.situacao = "vencido" if u.vence else "gratis"
        if u.situacao in conta:
            conta[u.situacao] += 1
        conta["pix"] += u.pix
        u.busca = f"{u.first_name} {u.last_name} {u.username} {u.email}"
        u.protegida = u.is_superuser and not eu.is_superuser
    lista.sort(key=lambda u: (not u.pix, not u.is_active, (u.first_name or u.username).lower(), u.username))
    return lista, conta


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
                if pessoas_prf().filter(username__iexact=nome_usuario).exists():
                    messages.error(request, f"O usuário {nome_usuario} já existe.")
                else:
                    messages.error(request, f"O usuário {nome_usuario} já existe em outro sistema do site. "
                                            "Escolha outro nome ou use \"Falta alguém na lista?\".")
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
                    entrar_no_grupo(novo)
                    messages.success(request, f"Usuário {nome_usuario} criado.")
        elif acao == "incluir":
            # Conta que já existia no site e nunca abriu o Pró PRF. Não entra no grupo, porque o middleware SomentePRF
            # tiraria dela os outros sistemas: um registro de acesso sem data já basta para aparecer na lista.
            nome_usuario = request.POST.get("usuario", "").strip()
            achados = list(User.objects.filter(Q(username__iexact=nome_usuario) | Q(email__iexact=nome_usuario))[:2]
                           ) if nome_usuario else []
            if not request.user.is_superuser:
                messages.error(request, "Só o administrador principal do site inclui contas de outros sistemas.")
            elif len(achados) != 1:
                messages.error(request, "Não achei uma conta única com esse usuário ou e-mail. Confira como foi escrito.")
            else:
                Assinatura.objects.get_or_create(user=achados[0])
                messages.success(request, f"{achados[0].username} agora aparece na lista.")
        elif acao == "plano":
            novo, dias = cobranca.ler_preco(request.POST.get("preco")), request.POST.get("dias", "").strip()
            if novo is None:
                messages.error(request, "Preço inválido. Escreva em reais, por exemplo 29,90 (de R$ 1,00 a R$ 9.999,99).")
            elif not re.fullmatch(r"[0-9]{1,4}", dias) or not 1 <= int(dias) <= cobranca.DIAS_MAX:
                messages.error(request, f"Dias de acesso inválidos. Use um número de 1 a {cobranca.DIAS_MAX}.")
            else:
                cobranca.salvar_plano(novo, int(dias), request.user)
                valor = f"{novo:.2f}".replace(".", ",")
                messages.success(request, f"Plano atualizado: R$ {valor} por {int(dias)} dia{'' if int(dias) == 1 else 's'}.")
        elif acao in {"pix_aprovar", "pix_recusar"}:
            pid = request.POST.get("pagamento", "")
            p = cobranca.pix_resolver(pid, acao == "pix_aprovar", request.user) if pid.isdecimal() else None
            if not p:
                messages.error(request, "Esse aviso de Pix já foi resolvido.")
            elif p.creditado:
                messages.success(request, f"Pix de {p.user.username} aprovado: +{p.dias} dias de acesso.")
            else:
                messages.success(request, f"Pix de {p.user.username} marcado como não localizado.")
        else:
            pk = request.POST.get("id", "")
            # só mexe em quem é do PRF: contas dos outros sistemas dão 404 mesmo que alguém mande o número delas
            alvo = get_object_or_404(User.objects.filter(Q(pk__in=pessoas_prf().values("pk")) | Q(pk=request.user.pk)),
                                     pk=pk if pk.isdecimal() else 0)
            if acao in {"senha", "ativo"} and alvo.is_superuser and not request.user.is_superuser:
                messages.error(request, "Só o administrador principal do site muda essa conta.")
            elif acao == "senha":
                senha = request.POST.get("senha", "")
                try:
                    validate_password(senha, alvo)
                except ValidationError as e:
                    messages.error(request, "Senha não alterada: " + " ".join(e.messages))
                else:
                    alvo.set_password(senha)
                    alvo.save()
                    messages.success(request, f"Senha de {alvo.username} alterada.")
            elif acao == "liberar":
                try:
                    dias = max(1, min(3650, int(request.POST.get("dias") or cobranca.dias_plano())))
                except ValueError:
                    dias = cobranca.dias_plano()
                cobranca.liberar_manual(alvo, dias, request.user, request.POST.get("motivo", "").strip()[:200])
                messages.success(request, f"{alvo.username}: +{dias} dias de acesso.")
            elif acao == "encerrar":
                cobranca.liberar_manual(alvo, 0, request.user)
                messages.success(request, f"Acesso de {alvo.username} encerrado.")
            elif acao == "ativo" and alvo != request.user:
                alvo.is_active = not alvo.is_active
                alvo.save()
                messages.success(request, f"{alvo.username} {'reativado' if alvo.is_active else 'desativado'}.")
        filtro = {k: v for k in ("q", "f") if (v := request.GET.get(k, "")[:100])}  # volta para a mesma busca
        return redirect(reverse("prf:usuarios") + (f"?{urlencode(filtro)}" if filtro else ""))
    lista, conta = _lista_pessoas(request.user)
    gratis = cobranca.ativa() and cobranca.amostra_limite() > 0
    filtros = [("todos", "Todos", conta["todos"])]
    if cobranca.ativa():
        filtros += [("pagante", "Pagantes", conta["pagante"]), ("gratis", "Grátis" if gratis else "Sem plano", conta["gratis"]),
                    ("pix", "Aguardando Pix", conta["pix"]), ("vencido", "Vencidos", conta["vencido"])]
    return render(request, "prf/usuarios.html", {
        "lista": lista, "filtros": filtros, "cobranca": cobranca.ativa(), "gratis": gratis,
        "dias_plano": cobranca.dias_plano(), "preco": f"{cobranca.preco():.2f}".replace(".", ","),
        "plano": cobranca.plano_salvo(), "dias_max": cobranca.DIAS_MAX,
        "pix": cobranca.pix_pendentes() if cobranca.ativa() else []})


# ===================== Banco de questões (v21) =====================
# Um banco só, igual para todas as pessoas logadas com acesso. Só administradores (staff) incluem ou apagam.
def _so_staff(request):
    if not request.user.is_authenticated:
        return JsonResponse({"erro": "login"}, status=401)
    if not request.user.is_staff:
        return JsonResponse({"erro": "só administradores mexem no banco de questões"}, status=403)
    return None


@require_http_methods(["GET", "POST"])
def questoes(request):
    if request.method == "POST":
        nao = _so_staff(request)
        if nao:
            return nao
        d = _json(request)
        if d is None or not isinstance(d.get("itens"), list) or not d["itens"]:
            return JsonResponse({"erro": "lote sem itens"}, status=400)
        if not str(d.get("nome") or "").strip():
            d["nome"] = banco.AVULSAS
        return JsonResponse({"ok": True, **banco.incluir(Questao, Lote, d, request.user)})
    if not request.user.is_authenticated:
        return JsonResponse({"erro": "login"}, status=401)
    if not cobranca.tem_acesso(request.user):
        return _sem_plano()
    publico = not request.user.is_staff  # fonte, lote e origem só vão para administradores
    if request.GET.get("v") and request.GET["v"] == banco.versao(publico):
        return JsonResponse({"igual": True})
    gz = banco.pacote(publico)
    if "gzip" in request.headers.get("Accept-Encoding", ""):
        resp = HttpResponse(gz, content_type="application/json")
        resp["Content-Encoding"] = "gzip"
    else:
        resp = HttpResponse(gzip.decompress(gz), content_type="application/json")
    resp["Vary"] = "Accept-Encoding, Cookie"
    resp["Cache-Control"] = "private, no-store"
    return resp


@require_http_methods(["DELETE"])
def questao(request, chave):
    nao = _so_staff(request)
    if nao:
        return nao
    get_object_or_404(Questao, chave=chave).delete()
    return JsonResponse({"ok": True})


@require_http_methods(["PUT", "DELETE"])
def lote(request, pk):
    nao = _so_staff(request)
    if nao:
        return nao
    x = get_object_or_404(Lote, pk=pk)
    if request.method == "DELETE":
        x.delete()
        return JsonResponse({"ok": True})
    d = _json(request)
    if d is None or d.get("origem", "") not in banco.ORIGENS | {""}:
        return JsonResponse({"erro": "pedido inválido"}, status=400)
    x.origem = d.get("origem", "")
    x.save()
    return JsonResponse({"ok": True})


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
    if not cobranca.tem_acesso(request.user):
        return _sem_plano()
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
    if request.POST.get("total"):
        return _midia_partes(request, f)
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


def _checa_formato(nome, tamanho):
    ext = nome.rsplit(".", 1)[-1].lower() if "." in nome else ""
    if ext not in FORMATOS:
        return None, f"formato .{ext or '?'} não aceito (use JPG, PNG, WEBP, GIF, MP4, MOV, WEBM ou PDF)"
    tipo, mime = FORMATOS[ext]
    if tamanho > LIMITE_MB[tipo] * 1024 * 1024:
        return None, f"arquivo grande demais: o limite para {tipo} é {LIMITE_MB[tipo]} MB"
    return (ext, tipo, mime), None


def _midia_partes(request, pedaco):
    """Envio em partes: o app manda o arquivo em pedaços pequenos (padrão 8 MB, menor se o servidor recusar),
    para passar por limites de proxy/nginx (erro 413). Os pedaços se juntam numa pasta temporária."""
    from django.core.files import File

    nome = re.sub(r"[^\w.\- ]+", "_", Path(request.POST.get("nome", "")).name).strip()
    try:
        total, inicio = int(request.POST["total"]), int(request.POST.get("inicio", 0))
    except ValueError:
        return JsonResponse({"erro": "pedido inválido"}, status=400)
    info, erro = _checa_formato(nome, total)
    if erro:
        return JsonResponse({"erro": erro}, status=400)
    ext, tipo, mime = info
    up = request.POST.get("up") or os.urandom(16).hex()
    if not re.fullmatch(r"[0-9a-f]{32}", up):
        return JsonResponse({"erro": "envio inválido"}, status=400)
    pasta = Path(Midia._meta.get_field("arquivo").storage.path("prf_blog/tmp"))
    pasta.mkdir(parents=True, exist_ok=True)
    if not request.POST.get("up"):  # começo de um envio: limpa restos de envios abandonados
        for velho in pasta.glob("*.part"):
            if time.time() - velho.stat().st_mtime > 86400:
                velho.unlink(missing_ok=True)
    parte = pasta / f"{request.user.pk}_{up}.part"
    atual = parte.stat().st_size if parte.exists() else 0
    if inicio != atual:
        return JsonResponse({"erro": "fora de ordem", "up": up, "recebido": atual}, status=409)
    with open(parte, "ab") as fh:
        for b in pedaco.chunks():
            fh.write(b)
    atual = parte.stat().st_size
    if atual > total:
        parte.unlink(missing_ok=True)
        return JsonResponse({"erro": "arquivo maior que o informado"}, status=400)
    if atual < total:
        return JsonResponse({"ok": True, "up": up, "recebido": atual})
    m = Midia(nome=(nome or f"arquivo.{ext}")[:200], tipo=tipo, mime=mime, tamanho=total, enviado_por=request.user)
    with open(parte, "rb") as fh:
        m.arquivo.save(m.nome, File(fh), save=False)
    m.save()
    parte.unlink(missing_ok=True)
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
    if not cobranca.tem_acesso(request.user):
        return redirect("prf:planos")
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


# ===================== Cobrança (v18) =====================
# Plano avulso: paga por Pix direto (conferência manual, v22) ou Mercado Pago (desligado) e ganha
# PRF_PLANO_DIAS dias. Ver cobranca.py.
def planos(request):
    u = request.user
    if not u.is_authenticated:  # visitante: os preços e o plano grátis estão na página pública, não atrás do login
        return redirect(reverse("prf:app") + "#preco")
    forma = cobranca.forma()
    hist = Pagamento.objects.filter(user=u).exclude(status="criado", mp_id__isnull=True,
                                                     criado__lt=timezone.now() - datetime.timedelta(days=2))[:15]
    return render(request, "prf/planos.html", {
        "ativa": cobranca.ativa(), "tem_acesso": cobranca.tem_acesso(u),
        "admin": u.is_staff or u.is_superuser, "valido_ate": cobranca.validade(u),
        "dias_restantes": cobranca.dias_restantes(u), "preco": cobranca.preco(), "dias": cobranca.dias_plano(),
        "nome_plano": cobranca.nome_plano(), "historico": hist,
        "amostra": cobranca.em_amostra(u), "amostra_limite": cobranca.amostra_limite(),
        "amostra_cards": cobranca.amostra_flashcards(), "cards_usados": _flashcards(u),
        "amostra_usadas": cobranca.amostra_usadas(u) if cobranca.em_amostra(u) else 0,
        "oferta": cobranca.oferta(), "forma": forma, "pix_chave": cobranca.pix_chave(), "pix_nome": cobranca.conf("PRF_PIX_NOME"),
        "pix_prazo": cobranca.conf("PRF_PIX_PRAZO"),
        "pix_codigo": cobranca.pix_copia_e_cola(), "pix_qr": mark_safe(cobranca.pix_qr_svg()),  # só números e tags nossas
        "pix_aviso": Pagamento.objects.filter(user=u, origem=Pagamento.PIX, status="aguardando").first(),
    })


@require_http_methods(["POST"])
@login_required(login_url=LOGIN_URL)
def pix_avisar(request):
    """"Já paguei": registra o aviso para um administrador conferir. Não libera o acesso."""
    if cobranca.forma() != "pix":
        messages.error(request, "O pagamento por Pix não está configurado. Fale com o administrador.")
        return redirect("prf:planos")
    _, novo = cobranca.pix_avisar(request.user, request.POST.get("pagador", ""), request.POST.get("oferta", ""))
    messages.success(request, "Aviso recebido! Vamos conferir o Pix e liberar o seu acesso." if novo
                     else "Seu aviso já foi recebido e está em conferência.")
    return redirect("prf:planos")


@require_http_methods(["POST"])
@login_required(login_url=LOGIN_URL)
def pagar(request):
    if cobranca.forma() != "mercadopago":
        messages.error(request, "O pagamento ainda não foi configurado. Fale com o administrador.")
        return redirect("prf:planos")
    try:
        _, url = cobranca.criar_checkout(request.user, request)
    except cobranca.ErroMP as e:
        messages.error(request, f"Não foi possível abrir o pagamento agora ({e}). Tente de novo em instantes.")
        return redirect("prf:planos")
    return redirect(url)


def _verificar_pedidos(user):
    """Consulta no Mercado Pago os pedidos recentes ainda não liberados. Devolve quantos foram aprovados agora."""
    novos = 0
    refs = (Pagamento.objects.filter(user=user, origem=Pagamento.MERCADOPAGO, creditado=False,
                                     criado__gte=timezone.now() - datetime.timedelta(days=7))
            .values_list("referencia", flat=True).distinct()[:10])
    for ref in refs:
        for info in cobranca.buscar_por_referencia(ref):
            antes = Pagamento.objects.filter(mp_id=str(info.get("id")), creditado=True).exists()
            p = cobranca.processar(info)
            if p and p.creditado and not antes:
                novos += 1
    return novos


@login_required(login_url=LOGIN_URL)
def pagamento_retorno(request):
    """Para onde o Mercado Pago devolve a pessoa depois de pagar. Confere o pagamento direto na API."""
    mp_id = request.GET.get("payment_id") or request.GET.get("collection_id")
    if mp_id and mp_id != "null" and cobranca.configurada():
        try:
            info = cobranca.consultar_pagamento(mp_id)
            ref = str(info.get("external_reference") or "")
            if Pagamento.objects.filter(referencia=ref, user=request.user).exists():
                p = cobranca.processar(info)
                if p and p.creditado:
                    messages.success(request, "Pagamento aprovado! Seu acesso está liberado.")
                elif info.get("status") in {"pending", "in_process", "authorized"}:
                    messages.info(request, "Pagamento recebido e ainda em processamento. Assim que for aprovado, o acesso libera sozinho.")
                elif info.get("status") == "rejected":
                    messages.error(request, "O pagamento foi recusado. Você pode tentar de novo com outro meio.")
        except cobranca.ErroMP:
            messages.info(request, "Ainda não conseguimos confirmar o pagamento. Use o botão \"Já paguei, verificar\".")
    elif request.GET.get("status") in {"failure", "rejected"}:
        messages.error(request, "O pagamento não foi concluído.")
    if cobranca.tem_acesso(request.user) and request.GET.get("status") == "approved":
        return redirect("prf:app")
    return redirect("prf:planos")


@require_http_methods(["POST"])
@login_required(login_url=LOGIN_URL)
def pagamento_verificar(request):
    if not cobranca.configurada():
        return redirect("prf:planos")
    try:
        n = _verificar_pedidos(request.user)
    except cobranca.ErroMP:
        messages.error(request, "Não foi possível consultar o Mercado Pago agora. Tente de novo em instantes.")
        return redirect("prf:planos")
    if n:
        messages.success(request, "Pagamento confirmado! Seu acesso está liberado.")
    else:
        messages.info(request, "Nenhum pagamento aprovado encontrado ainda. Pix costuma cair em segundos; cartão pode levar alguns minutos.")
    return redirect("prf:planos")


@csrf_exempt
@require_http_methods(["POST"])
def pagamento_webhook(request):
    """Aviso automático do Mercado Pago. Só aceita avisos assinados; o conteúdo é sempre conferido na API."""
    segredo = cobranca.conf("PRF_MP_WEBHOOK_SECRET")
    if not segredo or not cobranca.configurada():
        return JsonResponse({"erro": "webhook não configurado"}, status=503)
    corpo = _json(request) or {}
    data_id = request.GET.get("data.id") or str((corpo.get("data") or {}).get("id") or "")
    tipo = request.GET.get("type") or request.GET.get("topic") or corpo.get("type") or ""
    if not cobranca.assinatura_valida(request.headers.get("x-signature"), request.headers.get("x-request-id"),
                                      request.GET.get("data.id"), segredo):
        return JsonResponse({"erro": "assinatura inválida"}, status=401)
    if tipo != "payment" or not data_id:
        return JsonResponse({"ok": True, "ignorado": True})
    try:
        cobranca.processar(cobranca.consultar_pagamento(data_id))
    except cobranca.ErroMP:
        return JsonResponse({"erro": "falha ao consultar"}, status=502)  # o Mercado Pago tenta de novo depois
    return JsonResponse({"ok": True})


def cadastro(request):
    """Qualquer pessoa cria a própria conta (só se PRF_CADASTRO_ABERTO=1). Depois cai no app, no plano grátis.
    Vai para Planos se escolheu assinar (?assinar=1) ou se o plano grátis estiver desligado."""
    from django.contrib.auth import login

    if not cobranca.cadastro_aberto():
        raise Http404
    assinar = (request.POST if request.method == "POST" else request.GET).get("assinar") == "1"
    if request.user.is_authenticated:
        return redirect("prf:planos" if assinar else "prf:app")
    erros, dados = [], {}
    if request.method == "POST":
        dados = {k: request.POST.get(k, "").strip() for k in ("nome", "usuario", "email")}
        dados["usuario"] = dados["usuario"].lower()
        senha = request.POST.get("senha", "")
        if not re.fullmatch(r"[\w.@+-]{3,150}", dados["usuario"]):
            erros.append("Usuário deve ter ao menos 3 caracteres (letras, números, . _ -).")
        elif User.objects.filter(username__iexact=dados["usuario"]).exists():
            erros.append("Esse usuário já existe. Escolha outro.")
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", dados["email"]):
            erros.append("Informe um e-mail válido.")
        elif User.objects.filter(email__iexact=dados["email"]).exists():
            erros.append("Já existe uma conta com esse e-mail.")
        if request.POST.get("termos") != "1":
            erros.append("É preciso aceitar os termos de uso.")
        novo = User(username=dados["usuario"], first_name=dados["nome"][:150], email=dados["email"])
        if not erros:
            try:
                validate_password(senha, novo)
            except ValidationError as e:
                erros.extend(e.messages)
        if not erros:
            novo.set_password(senha)
            novo.save()
            entrar_no_grupo(novo)
            login(request, novo, backend="django.contrib.auth.backends.ModelBackend")
            return redirect("prf:app" if cobranca.em_amostra(novo) and not assinar else "prf:planos")
    return render(request, "prf/cadastro.html", {
        "erros": erros, "d": dados, "assinar": assinar, "preco": cobranca.preco(), "dias": cobranca.dias_plano(),
        "amostra": cobranca.amostra_limite() if cobranca.ativa() else 0, "cards": cobranca.amostra_flashcards()})


def _flashcards(user):
    est = Estado.objects.filter(user=user).first()
    fc = (est.dados or {}).get("fc") if est else None
    return len(fc) if isinstance(fc, list) else 0


def termos(request):
    return render(request, "prf/termos.html", {"amostra": cobranca.amostra_limite() if cobranca.ativa() else 0,
                                               "cards": cobranca.amostra_flashcards(),
                                               "preco": cobranca.preco(), "dias": cobranca.dias_plano(),
                                               "forma": cobranca.forma(), "ga": analytics.ligado(),
                                               "ga_recusa": analytics.RECUSA})
