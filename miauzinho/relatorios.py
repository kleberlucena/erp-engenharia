"""Relatórios de vendas da gestão do Miauzinho (horário local da loja)."""
from collections import Counter
from datetime import datetime, time, timedelta
from math import ceil
from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone

from angelus.reports import DAYPARTS, WEEKDAYS, _in_daypart, chart_rows

from .models import ItemPedido, Pedido

PERIODOS = ((1, "Hoje"), (7, "Últimos 7 dias"), (30, "Últimos 30 dias"), (90, "Últimos 90 dias"), (365, "Últimos 12 meses"))
# Vendas que contam no faturamento: tudo que não foi cancelado. Com o Mercado Pago (etapa 2),
# a gestão poderá filtrar só os pagos.
STATUS_VALIDOS = [s for s in Pedido.Status.values if s != Pedido.Status.CANCELADO]


def fuso():
    return ZoneInfo(getattr(settings, "MIAUZINHO_TIMEZONE", "America/Fortaleza"))


def intervalo(dias):
    """(dias, início, fim) do período escolhido, em datetimes com fuso da loja."""
    dias = next((d for d, _ in PERIODOS if str(d) == str(dias)), 30)
    hoje = timezone.localdate(timezone=fuso())
    inicio = hoje - timedelta(days=dias - 1)
    return dias, inicio, hoje, datetime.combine(inicio, time.min, fuso()), datetime.combine(hoje + timedelta(days=1), time.min, fuso())


def pedidos_do_periodo(dias):
    _, _, _, comeco, fim = intervalo(dias)
    return Pedido.objects.filter(criado__gte=comeco, criado__lt=fim)


def resumo(dias="30"):
    dias, inicio, hoje, comeco, fim = intervalo(dias)
    tz = fuso()
    validos = Pedido.objects.filter(criado__gte=comeco, criado__lt=fim, status__in=STATUS_VALIDOS)
    por_dia = dict.fromkeys((inicio + timedelta(days=n) for n in range(dias)), 0)
    horas, valor_hora = [0] * 24, [0] * 24
    grade = [[0] * 24 for _ in WEEKDAYS]
    entrega = Counter()
    qtd = faturamento = 0
    for criado, subtotal, modo in validos.values_list("criado", "subtotal", "entrega").iterator():
        local = timezone.localtime(criado, tz)
        qtd += 1
        faturamento += subtotal
        por_dia[local.date()] += subtotal
        horas[local.hour] += 1
        valor_hora[local.hour] += subtotal
        grade[local.weekday()][local.hour] += 1
        entrega[modo] += 1

    produtos, deptos, valor_produto = Counter(), Counter(), Counter()
    origem = Counter()
    unidades = 0
    itens = ItemPedido.objects.filter(pedido__in=validos).values_list(
        "nome", "quantidade", "preco", "produto__departamento__nome", "origem")
    for nome, quantidade, preco, depto, orig in itens.iterator():
        produtos[nome] += quantidade
        valor_produto[nome] += quantidade * preco
        deptos[depto or "Sem departamento"] += quantidade * preco
        origem[orig] += quantidade * preco
        unidades += quantidade

    maximo = max((c for linha in grade for c in linha), default=0)
    mapa = [{"label": WEEKDAYS[i], "total": sum(linha),
             "cells": [{"hour": h, "value": v, "level": ceil(v * 4 / maximo) if v else 0} for h, v in enumerate(linha)]}
            for i, linha in enumerate(grade)]
    totais_semana = [sum(linha) for linha in grade]
    faixas = []
    for nome, a, b in DAYPARTS:
        n = sum(v for h, v in enumerate(horas) if _in_daypart(h, a, b))
        faixas.append({"name": nome, "range": f"{a:02d}h–{b:02d}h", "orders": n, "share": round(n * 100 / qtd) if qtd else 0})

    status = Counter()
    for s in Pedido.objects.filter(criado__gte=comeco, criado__lt=fim).values_list("status", flat=True):
        status[s] += 1
    rotulos_entrega = dict(Pedido.Entrega.choices)
    rotulos_origem = {"estoque": "Estoque próprio", "fornecedor": "Fornecedor"}

    return {
        "dias": dias, "periodos": PERIODOS, "inicio": inicio, "fim": hoje,
        "pedidos": qtd, "faturamento": faturamento, "unidades": unidades,
        "ticket": round(faturamento / qtd) if qtd else 0,
        "diario": chart_rows([(d.strftime("%d/%m"), v) for d, v in reversed(por_dia.items())]),
        "por_hora": chart_rows([(f"{h:02d}h", v) for h, v in enumerate(horas)]),
        "valor_hora": chart_rows([(f"{h:02d}h", v) for h, v in enumerate(valor_hora)]),
        "semana": chart_rows(list(zip(WEEKDAYS, totais_semana))),
        "mapa": mapa, "horas_rotulo": [f"{h:02d}" for h in range(24)],
        "pico_hora": horas.index(max(horas)) if qtd else None,
        "pico_dia": WEEKDAYS[totais_semana.index(max(totais_semana))] if qtd else None,
        "faixas": faixas, "faixa_forte": max(faixas, key=lambda f: f["orders"])["name"] if qtd else None,
        "mais_vendidos": chart_rows(sorted(produtos.items(), key=lambda r: (-r[1], r[0].casefold()))[:10]),
        "maior_valor": chart_rows(sorted(valor_produto.items(), key=lambda r: (-r[1], r[0].casefold()))[:10]),
        "departamentos": chart_rows(sorted(deptos.items(), key=lambda r: -r[1])),
        "entrega": chart_rows([(rotulos_entrega.get(k, k), v) for k, v in entrega.most_common()]),
        "origem": chart_rows([(rotulos_origem.get(k, k), v) for k, v in origem.most_common()]),
        "status": [(label, status.get(valor, 0), valor) for valor, label in Pedido.Status.choices],
    }
