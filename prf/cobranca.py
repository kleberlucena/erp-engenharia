"""Cobrança do plano PRF 2027 pelo Mercado Pago (Checkout Pro, pagamento avulso por período).

Como funciona, em resumo:
1. A pessoa clica em "Pagar" e o site cria uma "preferência" no Mercado Pago com uma referência
   única (external_reference) ligada a ela. Ela paga na página do Mercado Pago (Pix ou cartão).
2. O Mercado Pago avisa o site (webhook) e/ou devolve a pessoa para a página de retorno.
3. Nos dois casos o site NUNCA confia no que veio no aviso: ele consulta o pagamento direto na API
   do Mercado Pago com o token secreto e só então libera os dias.

Configuração (variáveis de ambiente; também podem ser definidas no settings.py com o mesmo nome):
    PRF_COBRANCA_ATIVA      "1" liga o bloqueio. Desligado, todos os logados usam o app como antes.
    PRF_MP_ACCESS_TOKEN     Access Token do Mercado Pago (de TESTE enquanto estiver testando).
    PRF_MP_WEBHOOK_SECRET   Assinatura secreta dos webhooks (Suas integrações > Webhooks).
    PRF_SITE_URL            Endereço público do site, ex.: https://meusite.com.br (sem / no fim).
    PRF_PLANO_PRECO         Preço em reais, padrão 29.90.
    PRF_PLANO_DIAS          Dias de acesso por pagamento, padrão 30.
    PRF_PLANO_NOME          Nome que aparece no Mercado Pago.
    PRF_CADASTRO_ABERTO     "1" deixa qualquer pessoa criar a própria conta em /prf/cadastro/.
    PRF_AMOSTRA_QUESTOES    Questões por dia na amostra grátis de quem está logado sem plano. Padrão 10.
                            "0" desliga a amostra: quem não tem plano vai direto para a tela Planos.
    PRF_AMOSTRA_MATERIA     Matéria da amostra (número na lista do app). Padrão 7 = Legislação de Trânsito.
"""
import datetime
import hashlib
import hmac
import json
import logging
import os
import urllib.error
import urllib.parse
import urllib.request
import uuid
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import transaction
from django.utils import timezone

log = logging.getLogger("prf.cobranca")

API = "https://api.mercadopago.com"
STATUS_ESTORNO = {"refunded", "charged_back", "cancelled"}


# --------------------------------------------------------------------------- configuração
def conf(nome, padrao=""):
    valor = getattr(settings, nome, None)
    if valor is None:
        valor = os.environ.get(nome, padrao)
    return valor


def _sim(valor):
    return str(valor).strip().lower() in {"1", "true", "sim", "yes", "on"}


def ativa():
    return _sim(conf("PRF_COBRANCA_ATIVA", "0"))


def cadastro_aberto():
    return _sim(conf("PRF_CADASTRO_ABERTO", "0"))


def preco():
    try:
        return Decimal(str(conf("PRF_PLANO_PRECO", "29.90")).replace(",", ".")).quantize(Decimal("0.01"))
    except InvalidOperation:
        return Decimal("29.90")


def dias_plano():
    try:
        return max(1, int(conf("PRF_PLANO_DIAS", "30")))
    except ValueError:
        return 30


def nome_plano():
    return conf("PRF_PLANO_NOME", "") or f"PRF 2027 - acesso por {dias_plano()} dias"


def configurada():
    return bool(conf("PRF_MP_ACCESS_TOKEN"))


def amostra_limite():
    try:
        return max(0, int(conf("PRF_AMOSTRA_QUESTOES", "10")))
    except ValueError:
        return 10


def amostra_materia():
    try:
        return max(0, int(conf("PRF_AMOSTRA_MATERIA", "7")))
    except ValueError:
        return 7


# --------------------------------------------------------------------------- acesso
def validade(user):
    """Data/hora até quando a pessoa tem acesso pago (ou None)."""
    from .models import Assinatura

    a = Assinatura.objects.filter(user=user).first()
    return a.valido_ate if a else None


def tem_acesso(user):
    if not user.is_authenticated:
        return False
    if not ativa() or user.is_staff or user.is_superuser:
        return True
    v = validade(user)
    return bool(v and v > timezone.now())


def em_amostra(user):
    """Logado, cobrança ligada, sem plano ativo e com a amostra grátis ligada."""
    return bool(user.is_authenticated and ativa() and amostra_limite() > 0 and not tem_acesso(user))


def pode_usar_app(user):
    return tem_acesso(user) or em_amostra(user)


def amostra_usadas(user):
    from .models import UsoAmostra

    u = UsoAmostra.objects.filter(user=user, dia=timezone.localdate()).first()
    return len(u.itens) if u else 0


def amostra_registrar(user, qid):
    """Conta uma questão respondida hoje na amostra. A mesma questão no mesmo dia conta uma vez só.
    Devolve (aceita, usadas_hoje)."""
    from .models import UsoAmostra

    qid = str(qid)[:40]
    with transaction.atomic():
        u, _ = UsoAmostra.objects.select_for_update().get_or_create(user=user, dia=timezone.localdate())
        itens = list(u.itens or [])
        if qid in itens:
            return True, len(itens)
        if len(itens) >= amostra_limite():
            return False, len(itens)
        itens.append(qid)
        u.itens = itens
        u.save(update_fields=["itens"])
        return True, len(itens)


def dias_restantes(user):
    v = validade(user)
    if not v:
        return 0
    seg = (v - timezone.now()).total_seconds()
    return max(0, int(-(-seg // 86400)))  # arredonda para cima


def _ajusta(user, dias):
    """Soma (ou tira, se negativo) dias do acesso. Renovar antes de vencer soma a partir da data atual de vencimento."""
    from .models import Assinatura

    a, _ = Assinatura.objects.select_for_update().get_or_create(user=user)
    agora = timezone.now()
    if dias >= 0:
        base = a.valido_ate if a.valido_ate and a.valido_ate > agora else agora
        a.valido_ate = base + datetime.timedelta(days=dias)
    else:
        if a.valido_ate:
            a.valido_ate = a.valido_ate + datetime.timedelta(days=dias)
    a.save()
    return a


def liberar_manual(user, dias, por, motivo=""):
    """Admin libera (dias > 0) ou encerra (dias = 0) o acesso de alguém. Fica registrado."""
    from .models import Assinatura, Pagamento

    with transaction.atomic():
        if dias > 0:
            _ajusta(user, dias)
            obs = motivo or f"Liberado manualmente por {dias} dias"
        else:
            a, _ = Assinatura.objects.select_for_update().get_or_create(user=user)
            a.valido_ate = timezone.now()
            a.save()
            obs = motivo or "Acesso encerrado manualmente"
        Pagamento.objects.create(user=user, origem=Pagamento.MANUAL, referencia=uuid.uuid4().hex, status="manual",
                                 valor=Decimal("0"), dias=max(dias, 0), creditado=dias > 0, por=por, observacao=obs)


# --------------------------------------------------------------------------- API do Mercado Pago
class ErroMP(Exception):
    pass


def _api(metodo, caminho, corpo=None, idem=None):
    token = conf("PRF_MP_ACCESS_TOKEN")
    if not token:
        raise ErroMP("PRF_MP_ACCESS_TOKEN não configurado")
    dados = json.dumps(corpo).encode() if corpo is not None else None
    req = urllib.request.Request(API + caminho, data=dados, method=metodo)
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Accept", "application/json")
    if dados is not None:
        req.add_header("Content-Type", "application/json")
    if idem:
        req.add_header("X-Idempotency-Key", idem)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        texto = e.read()[:500].decode("utf-8", "replace")
        log.warning("Mercado Pago %s %s -> %s %s", metodo, caminho, e.code, texto)
        raise ErroMP(f"Mercado Pago respondeu {e.code}") from e
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        log.warning("Mercado Pago %s %s falhou: %s", metodo, caminho, e)
        raise ErroMP("não foi possível falar com o Mercado Pago") from e


def base_url(request=None):
    base = (conf("PRF_SITE_URL") or "").rstrip("/")
    if not base and request is not None:
        base = request.build_absolute_uri("/").rstrip("/")
    return base


def criar_checkout(user, request=None):
    """Cria um pedido local + preferência no Mercado Pago. Devolve (pagamento, url_do_checkout)."""
    from django.urls import reverse

    from .models import Pagamento

    ref = uuid.uuid4().hex
    p = Pagamento.objects.create(user=user, referencia=ref, status="criado", valor=preco(), dias=dias_plano())
    base = base_url(request)
    retorno = base + reverse("prf:pagamento_retorno")
    corpo = {
        "items": [{"id": f"prf-{dias_plano()}d", "title": nome_plano(), "quantity": 1,
                   "unit_price": float(p.valor), "currency_id": "BRL"}],
        "external_reference": ref,
        "back_urls": {"success": retorno, "pending": retorno, "failure": retorno},
        "statement_descriptor": "PRF2027",
        "payment_methods": {"installments": 1},
        "metadata": {"user_id": user.pk},
    }
    if user.email:
        corpo["payer"] = {"email": user.email}
    if base.startswith("https://"):
        # O Mercado Pago só aceita aviso automático e volta automática para endereços públicos com https.
        corpo["auto_return"] = "approved"
        corpo["notification_url"] = base + reverse("prf:pagamento_webhook") + "?source_news=webhooks"
    pref = _api("POST", "/checkout/preferences", corpo, idem=ref)
    p.preferencia = str(pref.get("id", ""))[:80]
    p.save(update_fields=["preferencia"])
    url = pref.get("init_point") or pref.get("sandbox_init_point")
    if not url:
        raise ErroMP("o Mercado Pago não devolveu o link de pagamento")
    return p, url


def consultar_pagamento(mp_id):
    return _api("GET", f"/v1/payments/{urllib.parse.quote(str(mp_id), safe='')}")


def buscar_por_referencia(ref):
    q = urllib.parse.urlencode({"external_reference": ref, "sort": "date_created", "criteria": "desc"})
    return (_api("GET", f"/v1/payments/search?{q}") or {}).get("results") or []


# --------------------------------------------------------------------------- processar um pagamento
def processar(info):
    """Aplica o estado de um pagamento CONSULTADO NA API (nunca o corpo do webhook).
    É idempotente: o mesmo pagamento pode chegar várias vezes (webhook, retorno, botão verificar)."""
    from .models import Pagamento

    mp_id = str(info.get("id") or "")
    ref = str(info.get("external_reference") or "")
    status = str(info.get("status") or "")
    if not mp_id or not ref:
        return None
    with transaction.atomic():
        pedido = Pagamento.objects.select_for_update().filter(referencia=ref, origem=Pagamento.MERCADOPAGO).order_by("id").first()
        if not pedido:
            log.warning("Pagamento %s com referência desconhecida %s", mp_id, ref)
            return None
        p = Pagamento.objects.select_for_update().filter(mp_id=mp_id).first()
        if p is None:
            if not pedido.mp_id:
                p = pedido
            else:  # a mesma preferência foi paga de novo: vira um registro próprio
                p = Pagamento(user=pedido.user, referencia=ref, preferencia=pedido.preferencia,
                              valor=pedido.valor, dias=pedido.dias)
            p.mp_id = mp_id
        p.status = status[:30]
        p.detalhe = str(info.get("status_detail") or "")[:60]
        p.metodo = str(info.get("payment_type_id") or info.get("payment_method_id") or "")[:30]
        valor_pago = Decimal(str(info.get("transaction_amount") or "0"))
        moeda_ok = (info.get("currency_id") or "BRL") == "BRL"

        if status == "approved" and not p.creditado:
            if moeda_ok and valor_pago >= p.valor:
                _ajusta(p.user, p.dias)
                p.creditado = True
                p.aprovado_em = timezone.now()
            else:
                p.observacao = (f"Pago {valor_pago} {info.get('currency_id') or ''}, esperado {p.valor} BRL: acesso não liberado")[:200]
                log.warning("Pagamento %s: %s", mp_id, p.observacao)
        elif status in STATUS_ESTORNO and p.creditado:
            _ajusta(p.user, -p.dias)
            p.creditado = False
            p.observacao = f"Acesso retirado ({status})"
        p.save()
        return p


# --------------------------------------------------------------------------- webhook
def assinatura_valida(x_signature, x_request_id, data_id, segredo):
    """Confere o cabeçalho x-signature do Mercado Pago ("ts=...,v1=...").
    Manifesto: "id:<data.id>;request-id:<x-request-id>;ts:<ts>;" (partes vazias são omitidas),
    HMAC-SHA256 com a assinatura secreta, comparado em tempo constante."""
    if not segredo or not x_signature:
        return False
    ts, v1 = None, None
    for parte in str(x_signature).split(","):
        if "=" not in parte:
            continue
        k, v = parte.split("=", 1)
        k, v = k.strip().lower(), v.strip()
        if k == "ts":
            ts = v
        elif k == "v1":
            v1 = v
    if not ts or not v1:
        return False
    partes = []
    if data_id:
        partes.append(f"id:{str(data_id).strip()}")
    if x_request_id:
        partes.append(f"request-id:{str(x_request_id).strip()}")
    partes.append(f"ts:{ts}")
    manifesto = ";".join(partes) + ";"
    calc = hmac.new(segredo.encode(), manifesto.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(calc, v1.lower())
