"""Banco de questões compartilhado (v21): o mesmo para todas as pessoas; só administradores escrevem.

Cada questão tem um id fixo (chave) calculado do enunciado. O progresso de cada pessoa (acertos, erros, anotações)
continua no Estado dela e aponta para esse id. Por isso apagar e importar de novo a mesma questão não perde nada.
"""
import gzip
import hashlib
import json
import re
import unicodedata
from pathlib import Path

from django.db import transaction
from django.utils import timezone

INICIAL = Path(__file__).resolve().parent / "banco_inicial" / "questoes.json.gz"
ORIGENS = {"prova", "professor", "autoral", "equipe"}
AVULSAS = "Questões avulsas"
_CRIADA = r"criad[oa]s? (?:por|pel[oa]) (?:IA|Claude|intelig[êe]ncia artificial)\b"


def autoral(s):
    """Nas fontes, o que nós escrevemos aparece só como autoral ("Criada por IA com base em X" vira "Autoral, com base em X")."""
    s = re.sub(rf"^\s*{_CRIADA}[\s,]*", "Autoral, ", str(s or ""), flags=re.I)
    return re.sub(rf"\b{_CRIADA}\s*", "", s, flags=re.I).strip(" ,")


def norm(s):
    """Igual ao norm() do index.html: é o que decide se duas questões são a mesma."""
    s = unicodedata.normalize("NFD", str(s or ""))
    s = re.sub("[\u0300-\u036f]", "", s).lower()
    return re.sub("[^a-z0-9]+", " ", s).strip()


def marca(q):
    return hashlib.sha1(norm(q).encode()).hexdigest()


def chave(q):
    return "Q" + marca(q)[:14]


def _txt(v, tam=None):
    s = str(v if v is not None else "").replace("\x00", "").strip()
    return s[:tam] if tam else s


def _indice(v, padrao=0):
    try:
        v = int(v)
    except (TypeError, ValueError):
        return padrao
    return v if 0 <= v < 200 else padrao


def _campos(it, lote):
    """Limpa uma questão recebida; None se não tiver enunciado ou gabarito."""
    if not isinstance(it, dict):
        return None
    q, g = _txt(it.get("q")), it.get("g")
    if not norm(q) or g not in ("C", "E"):
        return None
    origem = it.get("origem") or lote.get("origem") or ""
    return {"q": q, "g": g, "why": _txt(it.get("why")), "tipo": _txt(it.get("tipo"), 80),
            "i": _indice(it.get("i"), _indice(lote.get("i"))), "j": _indice(it.get("j"), _indice(lote.get("j"))),
            "ass": _txt(it.get("ass"), 300), "origem": origem if origem in ORIGENS else "",
            "fi": _txt(autoral(it.get("fi")), 500), "fonte": _txt(autoral(it.get("fonte") or lote.get("fonte")), 500)}


def incluir(Questao, Lote, lote, user=None, atualizar=True):
    """Põe um lote no banco. Questão que já existe (mesmo enunciado) não duplica: com atualizar=True, ganha o
    gabarito, a explicação e a fonte novos. Devolve {lote, novos, atualizados, repetidos, invalidos}."""
    novos, vistos, repetidos, invalidos = {}, set(), 0, 0
    for it in lote.get("itens") or []:
        c = _campos(it, lote)
        if c is None:
            invalidos += 1
            continue
        m = marca(c["q"])
        if m in vistos:
            repetidos += 1
            continue
        vistos.add(m)
        novos[m] = (c, _txt(it.get("id"), 40))
    with transaction.atomic():
        ja, marcas = {}, list(novos)
        for k in range(0, len(marcas), 500):  # o SQLite limita a quantidade de parâmetros por consulta
            ja.update({x.marca: x for x in Questao.objects.filter(marca__in=marcas[k:k + 500])})
        agora = timezone.now()
        mudou = []
        for m, x in ja.items():
            c = novos.pop(m)[0]
            if not atualizar:
                repetidos += 1
                continue
            x.g, x.atualizado = c["g"], agora
            for k in ("why", "tipo", "origem", "fi", "fonte"):
                if c[k]:
                    setattr(x, k, c[k])
            mudou.append(x)
        Questao.objects.bulk_update(mudou, ["g", "why", "tipo", "origem", "fi", "fonte", "atualizado"], batch_size=100)
        obj, nome = None, _txt(lote.get("nome"), 200)
        if nome:
            obj = next((x for x in Lote.objects.all() if norm(x.nome) == norm(nome)), None)
        if obj is None and mudou:
            obj = next((x.lote for x in mudou if x.lote_id), None)
        if obj is None and novos and nome:
            obj = Lote(nome=nome, i=_indice(lote.get("i")), j=_indice(lote.get("j")), por=user)
        if obj is not None:
            obj.fonte = _txt(autoral(lote.get("fonte")), 500) or obj.fonte
            origem = lote.get("origem")
            obj.origem = origem if origem in ORIGENS else obj.origem
            obj.save()
        Questao.objects.bulk_create([Questao(chave=cid or "Q" + m[:14], marca=m, lote=obj, **c)
                                     for m, (c, cid) in novos.items()], batch_size=60)
    return {"lote": obj.pk if obj else None, "novos": len(novos), "atualizados": len(mudou),
            "repetidos": repetidos, "invalidos": invalidos}


def carregar_inicial(Questao, Lote):
    """Banco que vem com o app: as questões fixas (ids b0, b1..., os mesmos de sempre) e todos os lotes já feitos."""
    d = json.loads(gzip.decompress(INICIAL.read_bytes()))
    incluir(Questao, Lote, {"nome": "Questões que já vinham no app", "itens": d["fixas"]}, atualizar=False)
    for lote in d["lotes"]:
        incluir(Questao, Lote, lote, atualizar=False)


def juntar_de_estado(Questao, Lote, dados, user=None):
    """Leva para o banco o que uma pessoa tinha importado só na conta dela. Não mexe nos dados da pessoa."""
    dados = dados if isinstance(dados, dict) else {}
    lotes = {x.get("id"): x for x in dados.get("lotes") or [] if isinstance(x, dict)}
    grupos = {}
    for q in dados.get("myq") or []:
        if isinstance(q, dict):
            grupos.setdefault(q.get("lote") if q.get("lote") in lotes else None, []).append(q)
    n = 0
    for lid, itens in grupos.items():
        x = lotes.get(lid) or {"nome": AVULSAS}
        itens = [{**q, "id": "", "origem": q.get("origem") or ("equipe" if str(q.get("id", "")).startswith("u") else "")}
                 for q in itens]  # id vazio: a questão ganha o id fixo do banco
        n += incluir(Questao, Lote, {**x, "itens": itens}, user, atualizar=False)["novos"]
    return n


_CACHE = {}  # últimas respostas prontas (já comprimidas), uma para administradores e outra para o público


def origem_publica(origem, origem_lote=""):
    """O que a pessoa comum pode saber: só se a questão é autoral. Das outras, a origem não sai do servidor."""
    return "autoral" if (origem or origem_lote) in ("autoral", "equipe") else ""


def versao(publico=False):
    from django.db.models import Count, Max

    from .models import Lote, Questao
    q = Questao.objects.aggregate(n=Count("pk"), m=Max("atualizado"), p=Max("pk"))
    x = Lote.objects.aggregate(n=Count("pk"), m=Max("atualizado"))
    return hashlib.sha1(repr((q["n"], q["m"], q["p"], x["n"], x["m"])).encode()).hexdigest()[:16] + ("-p" if publico else "")


def pacote(publico=False):
    """Todas as questões em JSON comprimido, com a versão. Com publico=True (quem não é administrador) vai sem fonte
    do item, fonte do lote, lote e origem; fica só a marca de autoral."""
    from .models import Lote, Questao
    v = versao(publico)
    if _CACHE.get(publico, ("",))[0] != v:
        lotes = {x.pk: x for x in Lote.objects.all()}
        itens = []
        for q in Questao.objects.order_by("pk").values("chave", "i", "j", "q", "g", "why", "tipo", "ass", "origem",
                                                       "fi", "fonte", "lote_id"):
            pk = q.pop("lote_id")
            if publico:
                q["origem"] = origem_publica(q["origem"], lotes[pk].origem if pk in lotes else "")
                q["fi"] = q["fonte"] = ""
            elif pk in lotes:
                q["lote"] = f"S{pk}"
                if q["fonte"] == lotes[pk].fonte:
                    q.pop("fonte")  # o app usa a do lote
            q["id"] = q.pop("chave")
            itens.append({k: x for k, x in q.items() if x != ""})
        d = {"v": v, "itens": itens, "lotes": [
            {"id": f"S{x.pk}", "nome": x.nome, "i": x.i, "j": x.j, "fonte": x.fonte, "origem": x.origem,
             "d": timezone.localtime(x.criado).date().isoformat()} for x in ([] if publico else lotes.values())]}
        _CACHE[publico] = (v, gzip.compress(json.dumps(d, ensure_ascii=False, separators=(",", ":")).encode(), 6))
    return _CACHE[publico][1]
