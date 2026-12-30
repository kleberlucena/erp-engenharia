"""Cobrança do plano Pró PRF (pagamento avulso por período).

Pix direto (v22, o que vale quando PRF_PIX_CHAVE está preenchida):
1. A tela Planos mostra a chave Pix, o "copia e cola" e o QR code já com o valor do plano.
2. A pessoa paga no banco dela e toca em "Já paguei". Isso só cria um aviso: NÃO libera nada.
3. Um administrador confere o dinheiro no extrato e aprova em /prf/usuarios/. Só aí os dias entram.

Mercado Pago (desligado; só funciona com PRF_MP_ATIVO=1 e sem PRF_PIX_CHAVE), em resumo:
1. A pessoa clica em "Pagar" e o site cria uma "preferência" no Mercado Pago com uma referência
   única (external_reference) ligada a ela. Ela paga na página do Mercado Pago (Pix ou cartão).
2. O Mercado Pago avisa o site (webhook) e/ou devolve a pessoa para a página de retorno.
3. Nos dois casos o site NUNCA confia no que veio no aviso: ele consulta o pagamento direto na API
   do Mercado Pago com o token secreto e só então libera os dias.

Configuração (variáveis de ambiente; também podem ser definidas no settings.py com o mesmo nome):
    PRF_COBRANCA_ATIVA      "1" liga o bloqueio. Desligado, todos os logados usam o app como antes.
    PRF_PIX_CHAVE           Chave Pix que recebe (prefira a aleatória: ela aparece para quem vai pagar).
                            Celular precisa do +55 na frente, ex.: +5583999998888.
    PRF_PIX_NOME            Nome do titular da conta, como aparece no banco.
    PRF_PIX_CIDADE          Cidade do titular (o padrão do Pix exige). Padrão BRASIL.
    PRF_PIX_PRAZO           Opcional: prazo de conferência mostrado na tela, ex.: "até 24 horas".
    PRF_MP_ATIVO            "1" permite usar o Mercado Pago. Desligado por padrão.
    PRF_MP_ACCESS_TOKEN     Access Token do Mercado Pago (de TESTE enquanto estiver testando).
    PRF_MP_WEBHOOK_SECRET   Assinatura secreta dos webhooks (Suas integrações > Webhooks).
    PRF_SITE_URL            Endereço público do site, ex.: https://meusite.com.br (sem / no fim).
    PRF_PLANO_PRECO         Preço em reais, padrão 29.90. Só vale até um administrador salvar o preço em /prf/usuarios/.
    PRF_PLANO_DIAS          Dias de acesso por pagamento, padrão 30.
    PRF_PLANO_NOME          Nome que aparece no Mercado Pago.
    PRF_CADASTRO_ABERTO     "1" deixa qualquer pessoa criar a própria conta em /prf/cadastro/.
    PRF_AMOSTRA_QUESTOES    Plano grátis: questões por dia, de qualquer matéria, para quem está logado sem pagar.
                            Padrão 10. "0" desliga o plano grátis: quem não pagou vai direto para a tela Planos.
    PRF_AMOSTRA_FLASHCARDS  Plano grátis: quantos flashcards a pessoa pode ter. Padrão 10.
"""
import datetime
import hashlib
import hmac
import json
import logging
import os
import random
import re
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core import signing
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


PRECO_MIN, PRECO_MAX, DIAS_MAX = Decimal("1"), Decimal("9999.99"), 3650


def plano_salvo():
    """Preço e dias salvos pelo administrador na tela (ou None)."""
    from .models import Plano

    return Plano.objects.filter(pk=1).select_related("por").first()


def ler_preco(texto):
    """Lê "29,90", "R$ 29,90", "29.90" ou "1.234,56". Devolve Decimal, ou None se não for um preço aceito."""
    t = re.sub(r"^R\$", "", re.sub(r"\s", "", str(texto or "")), flags=re.I)
    if re.fullmatch(r"[0-9]{1,3}(\.[0-9]{3})+(,[0-9]{1,2})?", t):
        t = t.replace(".", "")
    elif not re.fullmatch(r"[0-9]{1,6}([.,][0-9]{1,2})?", t):
        return None
    v = Decimal(t.replace(",", ".")).quantize(Decimal("0.01"))
    return v if PRECO_MIN <= v <= PRECO_MAX else None


def salvar_plano(novo_preco, dias, por):
    from .models import Plano

    return Plano.objects.update_or_create(pk=1, defaults={"preco": novo_preco, "dias": dias, "por": por})[0]


def preco():
    p = plano_salvo()
    if p:
        return p.preco
    try:
        return Decimal(str(conf("PRF_PLANO_PRECO", "29.90")).replace(",", ".")).quantize(Decimal("0.01"))
    except InvalidOperation:
        return Decimal("29.90")


def dias_plano():
    p = plano_salvo()
    if p:
        return p.dias
    try:
        return max(1, int(conf("PRF_PLANO_DIAS", "30")))
    except ValueError:
        return 30


def nome_plano():
    # com os dias salvos na tela, um nome fixo no servidor ("... 30 dias") poderia ficar errado
    return (not plano_salvo() and conf("PRF_PLANO_NOME", "")) or f"Pró PRF - acesso por {dias_plano()} dias"


def configurada():
    """Mercado Pago ligado de propósito e com credencial."""
    return _sim(conf("PRF_MP_ATIVO", "0")) and bool(conf("PRF_MP_ACCESS_TOKEN"))


def pix_chave():
    """Chave Pix no formato que os bancos esperam (sem pontuação em CPF, CNPJ e celular)."""
    c = str(conf("PRF_PIX_CHAVE") or "").strip()
    if "@" in c:
        return c.lower()
    if c.startswith("+"):
        return "+" + re.sub(r"\D", "", c)
    if re.fullmatch(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", c):
        return c.lower()
    return re.sub(r"[\s./-]", "", c).upper()


def forma():
    """Como o site recebe: "pix" (direto na chave), "mercadopago" ou "" (nada configurado)."""
    if pix_chave():
        return "pix"
    return "mercadopago" if configurada() else ""


def amostra_limite():
    try:
        return max(0, int(conf("PRF_AMOSTRA_QUESTOES", "10")))
    except ValueError:
        return 10


def amostra_flashcards():
    try:
        return max(0, int(conf("PRF_AMOSTRA_FLASHCARDS", "10")))
    except ValueError:
        return 10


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
    """No plano grátis: logado, cobrança ligada, sem plano pago ativo e com o plano grátis ligado."""
    return bool(user.is_authenticated and ativa() and amostra_limite() > 0 and not tem_acesso(user))


def pode_usar_app(user):
    return tem_acesso(user) or em_amostra(user)


def amostra_hoje(user):
    """Ids das questões que a pessoa já respondeu hoje no plano grátis."""
    from .models import UsoAmostra

    u = UsoAmostra.objects.filter(user=user, dia=timezone.localdate()).first()
    return list(u.itens or []) if u else []


def amostra_usadas(user):
    return len(amostra_hoje(user))


def amostra_sorteia(user, materia=None, n=None):
    """Sorteia questões do banco para o plano grátis: primeiro as que a pessoa nunca respondeu.
    Vão SEM gabarito e sem comentário; os dois só saem em amostra_registrar, que conta a questão no limite do dia."""
    from .banco import origem_publica
    from .models import Estado, Questao, UsoAmostra

    restam = amostra_limite() - amostra_usadas(user)
    n = max(0, min(restam if n is None else n, restam))
    if not n:
        return []
    qs = Questao.objects.all() if materia is None else Questao.objects.filter(i=materia)
    est = Estado.objects.filter(user=user).first()
    qa = (est.dados or {}).get("qa") if est else None
    feitas = set(qa) if isinstance(qa, dict) else set()
    hoje = set()
    for dia, itens in UsoAmostra.objects.filter(user=user).values_list("dia", "itens"):
        feitas.update(itens or [])
        if dia == timezone.localdate():
            hoje.update(itens or [])
    todas = [c for c in qs.values_list("chave", flat=True) if c not in hoje]
    novas = [c for c in todas if c not in feitas]
    escolha = random.sample(novas, min(n, len(novas)))
    if len(escolha) < n:  # já respondeu tudo desta matéria: completa com as antigas
        velhas = [c for c in todas if c in feitas]
        escolha += random.sample(velhas, min(n - len(escolha), len(velhas)))
    itens = [{"id": q.chave, "i": q.i, "j": q.j, "q": q.q, "ass": q.ass,
              "origem": origem_publica(q.origem, q.lote.origem if q.lote else "")}
             for q in Questao.objects.filter(chave__in=escolha).select_related("lote")]
    random.shuffle(itens)
    return itens


def amostra_gabarito(qid):
    from .models import Questao

    q = Questao.objects.filter(chave=qid).first()
    return {"g": q.g, "why": q.why, "tipo": q.tipo} if q else None


def amostra_registrar(user, qid):
    """Conta uma questão respondida hoje no plano grátis. A mesma questão no mesmo dia conta uma vez só.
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


# --------------------------------------------------------------------------- Pix direto (conferência manual)
def _tlv(campo, valor):
    return f"{campo}{len(valor):02d}{valor}"


def _ascii(texto, limite):
    t = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9 ]+", " ", t).strip().upper()[:limite].strip()


def _crc16(texto):
    """CRC-16/CCITT-FALSE, o que o padrão do Pix (BR Code) usa."""
    crc = 0xFFFF
    for b in texto.encode("ascii"):
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021 if crc & 0x8000 else crc << 1) & 0xFFFF
    return f"{crc:04X}"


def pix_copia_e_cola():
    """Código Pix estático (BR Code) com a chave e o valor do plano. Vazio se não houver chave."""
    chave = pix_chave()
    if not chave:
        return ""
    corpo = (_tlv("00", "01") + _tlv("26", _tlv("00", "br.gov.bcb.pix") + _tlv("01", chave)) + _tlv("52", "0000")
             + _tlv("53", "986") + _tlv("54", f"{preco():.2f}") + _tlv("58", "BR")
             + _tlv("59", _ascii(conf("PRF_PIX_NOME"), 25) or "PRO PRF")
             + _tlv("60", _ascii(conf("PRF_PIX_CIDADE"), 15) or "BRASIL")
             + _tlv("62", _tlv("05", "***")) + "6304")
    return corpo + _crc16(corpo)


def pix_qr_svg():
    """QR code do copia e cola, em SVG (sem depender de nenhum serviço de fora)."""
    from .qrcodegen import QrCode

    texto = pix_copia_e_cola()
    if not texto:
        return ""
    qr = QrCode.encode_text(texto, QrCode.Ecc.MEDIUM)
    n = qr.get_size()
    d = "".join(f"M{x + 4},{y + 4}h1v1h-1z" for y in range(n) for x in range(n) if qr.get_module(x, y))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n + 8} {n + 8}" role="img" aria-label="QR code do Pix" '
            f'shape-rendering="crispEdges"><path fill="#fff" d="M0,0h{n + 8}v{n + 8}H0z"/><path fill="#000" d="{d}"/></svg>')


def oferta():
    """Preço e dias que a tela Planos está mostrando, assinados. Se o preço mudar enquanto a pessoa paga, o aviso dela
    fica com o valor do QR code que ela viu."""
    return signing.dumps([str(preco()), dias_plano()], salt="prf.oferta")


def _ler_oferta(token):
    try:
        v, d = signing.loads(token or "", salt="prf.oferta", max_age=86400)
        return Decimal(v), int(d)
    except (signing.BadSignature, ValueError, TypeError, InvalidOperation):
        return preco(), dias_plano()


def pix_avisar(user, pagador="", token=""):
    """A pessoa diz que pagou. Não libera nada. Um aviso aberto por pessoa: tocar de novo não cria outro.
    Devolve (aviso, criado_agora)."""
    from django.contrib.auth import get_user_model

    from .models import Pagamento

    valor, dias = _ler_oferta(token)
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(pk=user.pk)
        p = Pagamento.objects.filter(user=user, origem=Pagamento.PIX, status="aguardando").first()
        if p:
            return p, False
        return Pagamento.objects.create(
            user=user, origem=Pagamento.PIX, referencia=uuid.uuid4().hex, status="aguardando", metodo="pix",
            detalhe=" ".join(str(pagador).split())[:60], valor=valor, dias=dias), True


def pix_pendentes():
    from .models import Pagamento

    return Pagamento.objects.filter(origem=Pagamento.PIX, status="aguardando").select_related("user").order_by("criado")


def pix_resolver(pagamento_id, aprovar, por):
    """Administrador aprova (soma os dias) ou marca como não localizado. Cada aviso só pode ser resolvido uma vez.
    Devolve o pagamento, ou None se ele já tinha sido resolvido."""
    from .models import Pagamento

    with transaction.atomic():
        p = (Pagamento.objects.select_for_update()
             .filter(pk=pagamento_id, origem=Pagamento.PIX, status="aguardando", creditado=False).first())
        if not p:
            return None
        if aprovar:
            _ajusta(p.user, p.dias)
            p.status, p.creditado, p.aprovado_em = "approved", True, timezone.now()
        else:
            p.status = "nao_localizado"
        p.por = por
        p.save()
        return p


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
        "statement_descriptor": "PROPRF",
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
