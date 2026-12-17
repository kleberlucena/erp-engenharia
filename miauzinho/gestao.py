"""Gestão própria da loja Miauzinho (/miauzinho/gestao/)."""
import csv
from functools import wraps

from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, F, Q, Sum
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from .admin import pode_gerir
from .forms import (AjusteEstoqueForm, DepartamentoForm, GestaoClienteForm, GestaoProdutoForm,
                    PedidoStatusForm, PrecoEstoqueRapidoForm)
from .models import Cliente, Departamento, ItemPedido, MovimentoEstoque, Pedido, Produto, registrar_movimento
from .relatorios import PERIODOS, STATUS_VALIDOS, fuso, pedidos_do_periodo, resumo

ESTOQUE_BAIXO = 2


def gestor(view):
    @wraps(view)
    def inner(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path(), reverse("miauzinho:entrar"))
        if not pode_gerir(request.user):
            return HttpResponseForbidden("Sua conta não tem acesso à gestão do Miauzinho.")
        return view(request, *args, **kwargs)
    return inner


def paginar(request, qs, por_pagina=30):
    return Paginator(qs, por_pagina).get_page(request.GET.get("pagina"))


# ---------------------------------------------------------------- painel

@require_safe
@gestor
def painel(request):
    dados = resumo(request.GET.get("dias", "30"))
    hoje = resumo("1")
    produtos = Produto.objects.all()
    return render(request, "miauzinho/gestao/painel.html", {
        "r": dados, "hoje": hoje,
        "aguardando": Pedido.objects.filter(status=Pedido.Status.AGUARDANDO).count(),
        "a_enviar": Pedido.objects.filter(status__in=[Pedido.Status.PAGO, Pedido.Status.SEPARANDO]).count(),
        "a_venda": produtos.filter(ativo=True, estoque__gt=0).count(),
        "estoque_baixo": produtos.filter(ativo=True, estoque__lte=ESTOQUE_BAIXO).order_by("estoque", "nome")[:8],
        "recentes": Pedido.objects.select_related("cliente")[:8],
        "clientes": Cliente.objects.count(),
    })


# ---------------------------------------------------------------- produtos

@require_safe
@gestor
def produtos(request):
    qs = Produto.objects.select_related("departamento").order_by("nome")
    termo = request.GET.get("q", "").strip()[:80]
    if termo:
        qs = qs.filter(Q(nome__icontains=termo) | Q(descricao__icontains=termo) | Q(fornecedor__icontains=termo))
    depto = request.GET.get("departamento", "")
    if depto.isdigit():
        qs = qs.filter(departamento_id=depto)
    situacao = request.GET.get("situacao", "")
    qs = {"venda": qs.filter(ativo=True, estoque__gt=0), "pausados": qs.filter(ativo=False),
          "esgotados": qs.filter(estoque=0), "baixo": qs.filter(estoque__lte=ESTOQUE_BAIXO),
          "fornecedor": qs.filter(origem=Produto.Origem.FORNECEDOR)}.get(situacao, qs)
    vendidos = dict(ItemPedido.objects.filter(pedido__status__in=STATUS_VALIDOS).values_list("produto").annotate(n=Sum("quantidade")))
    pagina = paginar(request, qs)
    for p in pagina:
        p.vendidos = vendidos.get(p.pk, 0)
    return render(request, "miauzinho/gestao/produtos.html", {
        "pagina": pagina, "termo": termo, "depto": depto, "situacao": situacao,
        "departamentos": Departamento.objects.all(), "estoque_baixo": ESTOQUE_BAIXO,
    })


@require_http_methods(["GET", "HEAD", "POST"])
@gestor
def produto_form(request, pk=None):
    produto = get_object_or_404(Produto, pk=pk) if pk else None
    form = GestaoProdutoForm(request.POST or None, request.FILES or None, instance=produto)
    antiga = produto.foto.name if produto else ""
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            novo = produto is None
            if novo:
                form.instance.estoque = form.cleaned_data["estoque_inicial"]
            salvo = form.save()
            if novo and salvo.estoque:
                registrar_movimento(salvo.pk, MovimentoEstoque.Tipo.CADASTRO, salvo.estoque, usuario=request.user, motivo="Estoque inicial")
        if antiga and salvo.foto.name != antiga:
            salvo.foto.storage.delete(antiga)
        messages.success(request, f"{salvo.nome} {'cadastrado' if novo else 'salvo'}.")
        return redirect("miauzinho:g_produto", salvo.pk)
    contexto = {"form": form, "produto": produto, "ajuste": AjusteEstoqueForm()}
    if produto:
        contexto["movimentos"] = produto.movimentos.select_related("usuario", "pedido")[:30]
        contexto["vendas"] = ItemPedido.objects.filter(produto=produto, pedido__status__in=STATUS_VALIDOS).aggregate(
            unidades=Sum("quantidade"), pedidos=Count("pedido", distinct=True))
    return render(request, "miauzinho/gestao/produto_form.html", contexto)


@require_POST
@gestor
def produto_rapido(request, pk):
    """Muda preço, estoque e 'à venda' direto da lista. Mudança de estoque vira um ajuste no histórico."""
    form = PrecoEstoqueRapidoForm(request.POST)
    voltar = request.POST.get("voltar") or reverse("miauzinho:g_produtos")
    if not voltar.startswith("/miauzinho/gestao/"):
        voltar = reverse("miauzinho:g_produtos")
    if not form.is_valid():
        messages.error(request, "Não salvei: " + " ".join(e for erros in form.errors.values() for e in erros))
        return redirect(voltar)
    with transaction.atomic():
        produto = get_object_or_404(Produto.objects.select_for_update(), pk=pk)
        dados = form.cleaned_data
        diferenca = dados["estoque"] - produto.estoque
        if produto.preco_antigo is not None and produto.preco_antigo <= dados["preco"]:
            produto.preco_antigo = None  # a promoção deixou de fazer sentido
        produto.preco, produto.estoque, produto.ativo = dados["preco"], dados["estoque"], dados["ativo"]
        produto.save(update_fields=["preco", "preco_antigo", "estoque", "ativo"])
        if diferenca:
            registrar_movimento(produto.pk, MovimentoEstoque.Tipo.AJUSTE, diferenca, usuario=request.user, motivo="Edição rápida na lista")
    messages.success(request, f"{produto.nome} atualizado.")
    return redirect(voltar)


@require_POST
@gestor
def produto_estoque(request, pk):
    form = AjusteEstoqueForm(request.POST)
    if form.is_valid():
        dados = form.cleaned_data
        with transaction.atomic():
            produto = get_object_or_404(Produto.objects.select_for_update(), pk=pk)
            qtd = dados["quantidade"]
            if dados["tipo"] == "entrada":
                delta = qtd
            elif dados["tipo"] == "saida":
                delta = -min(qtd, produto.estoque)
            else:
                delta = qtd - produto.estoque
            if delta:
                Produto.objects.filter(pk=pk).update(estoque=F("estoque") + delta)
                registrar_movimento(pk, dados["tipo"], delta, usuario=request.user, motivo=dados["motivo"])
        produto.refresh_from_db()
        messages.success(request, f"Estoque de {produto.nome}: {produto.estoque}.")
    else:
        messages.error(request, "Confira a quantidade do ajuste.")
    return redirect("miauzinho:g_produto", pk)


# ---------------------------------------------------------------- departamentos

@require_http_methods(["GET", "HEAD", "POST"])
@gestor
def departamentos(request):
    editar = request.GET.get("editar", "")
    depto = get_object_or_404(Departamento, pk=editar) if editar.isdigit() else None
    form = DepartamentoForm(request.POST or None, instance=depto)
    if request.method == "POST" and form.is_valid():
        salvo = form.save()
        messages.success(request, f"Departamento {salvo.nome} salvo.")
        return redirect("miauzinho:g_departamentos")
    lista = Departamento.objects.annotate(qtd=Count("produtos"))
    return render(request, "miauzinho/gestao/departamentos.html", {"form": form, "depto": depto, "lista": lista})


# ---------------------------------------------------------------- pedidos

def filtrar_pedidos(request):
    qs = Pedido.objects.select_related("cliente").annotate(itens_qtd=Sum("itens__quantidade")).order_by("-criado")
    dias = request.GET.get("dias", "")
    if dias:
        qs = qs.filter(pk__in=pedidos_do_periodo(dias).values("pk"))
    status = request.GET.get("status", "")
    if status in Pedido.Status.values:
        qs = qs.filter(status=status)
    termo = request.GET.get("q", "").strip()[:80]
    if termo:
        filtro = Q(cliente__first_name__icontains=termo) | Q(cliente__email__icontains=termo) | Q(telefone__icontains=termo)
        if termo.lstrip("#").isdigit():
            filtro |= Q(numero=int(termo.lstrip("#")))
        qs = qs.filter(filtro)
    return qs, {"dias": dias, "status": status, "termo": termo}


@require_safe
@gestor
def pedidos(request):
    qs, filtros = filtrar_pedidos(request)
    return render(request, "miauzinho/gestao/pedidos.html", {
        "pagina": paginar(request, qs), **filtros, "periodos": PERIODOS, "status_lista": Pedido.Status.choices,
        "contagem": dict(Pedido.objects.values_list("status").annotate(n=Count("pk"))),
    })


@require_http_methods(["GET", "HEAD", "POST"])
@gestor
def pedido(request, pk):
    item = get_object_or_404(Pedido.objects.select_related("cliente").prefetch_related("itens__produto"), pk=pk)
    form = PedidoStatusForm(request.POST or None, initial={"status": item.status, "frete": item.frete, "nota_interna": item.nota_interna})
    if request.method == "POST":
        if request.POST.get("acao") == "cancelar":
            if item.cancelar(request.user):
                messages.success(request, f"Pedido #{item.numero} cancelado e itens devolvidos ao estoque.")
            return redirect("miauzinho:g_pedido", pk)
        if item.status == Pedido.Status.CANCELADO:
            messages.error(request, "Pedido cancelado não pode mudar de status.")
        elif form.is_valid():
            dados = form.cleaned_data
            item.status = dados["status"]
            item.frete = dados["frete"] or 0
            item.total = item.subtotal + item.frete
            item.nota_interna = dados["nota_interna"]
            item.save(update_fields=["status", "frete", "total", "nota_interna", "atualizado"])
            messages.success(request, f"Pedido #{item.numero}: {item.get_status_display()}.")
            return redirect("miauzinho:g_pedido", pk)
    cliente = Cliente.objects.filter(usuario=item.cliente).first()
    fone = "".join(c for c in (item.telefone or (cliente.telefone if cliente else "")) if c.isdigit())
    if fone and not fone.startswith("55"):
        fone = "55" + fone
    return render(request, "miauzinho/gestao/pedido.html", {"pedido": item, "form": form, "cliente": cliente, "whatsapp": fone})


# ---------------------------------------------------------------- clientes

@require_safe
@gestor
def clientes(request):
    qs = Cliente.objects.select_related("usuario").annotate(
        pedidos=Count("usuario__pedidos_miauzinho", filter=Q(usuario__pedidos_miauzinho__status__in=STATUS_VALIDOS)),
        gasto=Sum("usuario__pedidos_miauzinho__total", filter=Q(usuario__pedidos_miauzinho__status__in=STATUS_VALIDOS)),
    ).order_by("usuario__first_name")
    termo = request.GET.get("q", "").strip()[:80]
    if termo:
        qs = qs.filter(Q(usuario__first_name__icontains=termo) | Q(usuario__email__icontains=termo)
                       | Q(telefone__icontains=termo) | Q(cidade__icontains=termo) | Q(bairro__icontains=termo))
    ordem = request.GET.get("ordem", "")
    if ordem == "gasto":
        qs = qs.order_by(F("gasto").desc(nulls_last=True))
    elif ordem == "recentes":
        qs = qs.order_by("-usuario__date_joined")
    return render(request, "miauzinho/gestao/clientes.html", {"pagina": paginar(request, qs), "termo": termo, "ordem": ordem})


@require_http_methods(["GET", "HEAD", "POST"])
@gestor
def cliente_form(request, pk=None):
    cliente = get_object_or_404(Cliente.objects.select_related("usuario"), pk=pk) if pk else None
    form = GestaoClienteForm(request.POST or None, instance=cliente)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            salvo = form.save()
        messages.success(request, f"Cliente {salvo} salvo.")
        return redirect("miauzinho:g_cliente", salvo.pk)
    historico = cliente.usuario.pedidos_miauzinho.all()[:30] if cliente else []
    return render(request, "miauzinho/gestao/cliente_form.html", {"form": form, "cliente": cliente, "historico": historico})


# ---------------------------------------------------------------- vendas

@require_safe
@gestor
def vendas(request):
    dias = request.GET.get("dias", "30")
    itens = (ItemPedido.objects.filter(pedido__in=pedidos_do_periodo(dias).filter(status__in=STATUS_VALIDOS))
             .select_related("pedido", "pedido__cliente", "produto__departamento").order_by("-pedido__criado", "pk"))
    if request.GET.get("formato") == "csv":
        return exportar_csv(itens)
    return render(request, "miauzinho/gestao/vendas.html", {"r": resumo(dias), "pagina": paginar(request, itens, 50)})


@require_safe
@gestor
def horarios(request):
    return render(request, "miauzinho/gestao/horarios.html", {"r": resumo(request.GET.get("dias", "30"))})


def exportar_csv(itens):
    resposta = HttpResponse(content_type="text/csv; charset=utf-8")
    resposta["Content-Disposition"] = f'attachment; filename="miauzinho-vendas-{timezone.localdate(timezone=fuso()):%Y-%m-%d}.csv"'
    resposta.write("\ufeff")  # o Excel abre os acentos certinho
    planilha = csv.writer(resposta, delimiter=";")
    planilha.writerow(["Data", "Hora", "Dia da semana", "Pedido", "Status", "Cliente", "E-mail", "Entrega",
                       "Produto", "Departamento", "Origem", "Quantidade", "Preço unitário", "Total do item"])
    dias_semana = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
    real = lambda centavos: f"{centavos / 100:.2f}".replace(".", ",")
    for item in itens.iterator():
        local = timezone.localtime(item.pedido.criado, fuso())
        planilha.writerow([
            local.strftime("%d/%m/%Y"), local.strftime("%H:%M"), dias_semana[local.weekday()], item.pedido.numero,
            item.pedido.get_status_display(), item.pedido.cliente.first_name, item.pedido.cliente.email,
            item.pedido.get_entrega_display(), item.nome,
            item.produto.departamento.nome if item.produto else "", item.get_origem_display(),
            item.quantidade, real(item.preco), real(item.total),
        ])
    return resposta
