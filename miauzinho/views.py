import uuid

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth import views as auth
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import F, Max, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from prf.views import EntrarForm

from .carrinho import Carrinho
from .forms import CadastroForm, CheckoutForm, ClienteForm
from .models import Cliente, Departamento, ItemPedido, MovimentoEstoque, Pedido, Produto, registrar_movimento

POR_PAGINA = 24


def vitrine():
    return Produto.objects.filter(ativo=True, departamento__ativo=True).select_related("departamento")


def destino_seguro(request, padrao="miauzinho:inicio"):
    destino = request.POST.get("next") or request.GET.get("next") or ""
    if url_has_allowed_host_and_scheme(destino, {request.get_host()}, request.is_secure()):
        return destino
    return reverse(padrao)


@require_safe
def inicio(request):
    produtos = vitrine().filter(estoque__gt=0)
    destaques = list(produtos.filter(destaque=True)[:8]) or list(produtos[:8])
    return render(request, "miauzinho/inicio.html", {"destaques": destaques, "novidades": produtos[:12]})


def listar(request, produtos, contexto):
    ordem = request.GET.get("ordem", "")
    produtos = produtos.order_by({"menor": "preco", "maior": "-preco"}.get(ordem, "-criado"))
    condicao = request.GET.get("condicao", "")
    if condicao in Produto.Condicao.values:
        produtos = produtos.filter(condicao=condicao)
    pagina = Paginator(produtos, POR_PAGINA).get_page(request.GET.get("pagina"))
    contexto.update({"pagina": pagina, "ordem": ordem, "condicao": condicao, "condicoes": Produto.Condicao.choices})
    return render(request, "miauzinho/lista.html", contexto)


@require_safe
def departamento(request, slug):
    depto = get_object_or_404(Departamento, slug=slug, ativo=True)
    return listar(request, vitrine().filter(departamento=depto), {"departamento": depto, "titulo": depto.nome})


@require_safe
def busca(request):
    termo = request.GET.get("q", "").strip()[:80]
    produtos = vitrine()
    if termo:
        produtos = produtos.filter(Q(nome__icontains=termo) | Q(descricao__icontains=termo) | Q(departamento__nome__icontains=termo))
    else:
        produtos = produtos.none()
    return listar(request, produtos, {"termo": termo, "titulo": f"Busca: {termo}" if termo else "Busca"})


@require_safe
def produto(request, slug):
    item = get_object_or_404(vitrine(), slug=slug)
    relacionados = vitrine().filter(departamento=item.departamento, estoque__gt=0).exclude(pk=item.pk)[:4]
    return render(request, "miauzinho/produto.html", {"produto": item, "relacionados": relacionados})


@require_safe
def carrinho(request):
    cart = Carrinho(request)
    linhas = cart.linhas()
    if cart.mudou:
        messages.warning(request, "Alguns itens esgotaram ou tiveram a quantidade ajustada ao estoque.")
    return render(request, "miauzinho/carrinho.html", {"linhas": linhas, "subtotal": cart.subtotal(linhas)})


def ler_quantidade(request, padrao):
    try:
        return int(request.POST.get("quantidade", padrao))
    except (TypeError, ValueError):
        return padrao


@require_POST
def carrinho_adicionar(request, produto_id):
    item = get_object_or_404(vitrine(), pk=produto_id)
    if not item.disponivel:
        messages.error(request, "Este produto acabou de esgotar.")
        return redirect(item)
    Carrinho(request).adicionar(item, max(1, ler_quantidade(request, 1)))
    messages.success(request, f"{item.nome} foi para o carrinho.")
    return redirect(destino_seguro(request, "miauzinho:carrinho"))


@require_POST
def carrinho_atualizar(request, produto_id):
    item = get_object_or_404(Produto, pk=produto_id)
    Carrinho(request).definir(item, max(0, ler_quantidade(request, 0)))
    return redirect("miauzinho:carrinho")


class Entrar(auth.LoginView):
    template_name = "miauzinho/entrar.html"
    authentication_form = EntrarForm
    redirect_authenticated_user = True

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        for campo in form.fields.values():
            campo.widget.attrs["class"] = "form-control"
        form.fields["username"].label = "E-mail"
        return form

    def get_default_redirect_url(self):
        return reverse("miauzinho:inicio")


sair = auth.LogoutView.as_view(next_page=reverse_lazy("miauzinho:inicio"))


@require_http_methods(["GET", "HEAD", "POST"])
def cadastro(request):
    destino = destino_seguro(request)
    if request.user.is_authenticated:
        return redirect(destino)
    form = CadastroForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        messages.success(request, f"Bem-vindo(a) ao Miauzinho, {user.first_name}!")
        return redirect(destino)
    return render(request, "miauzinho/cadastro.html", {"form": form, "next": request.POST.get("next") or request.GET.get("next", "")})


@login_required(login_url="miauzinho:entrar")
@require_http_methods(["GET", "HEAD", "POST"])
def minha_conta(request):
    cliente, _ = Cliente.objects.get_or_create(usuario=request.user)
    form = ClienteForm(request.POST or None, instance=cliente)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Seus dados foram salvos.")
        return redirect(destino_seguro(request, "miauzinho:minha_conta"))
    return render(request, "miauzinho/conta.html", {"form": form, "next": request.GET.get("next", "")})


class SemEstoque(Exception):
    pass


def proximo_numero():
    return (Pedido.objects.aggregate(m=Max("numero"))["m"] or 1000) + 1


def criar_pedido(user, cliente, linhas, dados):
    """Cria o pedido e reserva o estoque na mesma transação. Se algo esgotou no meio, nada é gravado."""
    subtotal = sum(linha["total"] for linha in linhas)
    entrega = dados["entrega"]
    for tentativa in range(5):
        try:
            with transaction.atomic():
                pedido = Pedido.objects.create(
                    numero=proximo_numero(), cliente=user, entrega=entrega, checkout_key=dados["checkout_key"],
                    endereco=cliente.endereco_completo if entrega == Pedido.Entrega.ENTREGA else "",
                    telefone=cliente.telefone, observacao=dados["observacao"],
                    subtotal=subtotal, frete=0, total=subtotal,
                )
                for linha in linhas:
                    item, qtd = linha["produto"], linha["quantidade"]
                    baixou = Produto.objects.filter(pk=item.pk, ativo=True, estoque__gte=qtd).update(estoque=F("estoque") - qtd)
                    if not baixou:
                        raise SemEstoque(item.nome)
                    ItemPedido.objects.create(pedido=pedido, produto=item, nome=item.nome, preco=item.preco,
                                              quantidade=qtd, origem=item.origem)
                    registrar_movimento(item.pk, MovimentoEstoque.Tipo.VENDA, -qtd, usuario=user, pedido=pedido,
                                        motivo=f"Pedido #{pedido.numero}")
                return pedido
        except IntegrityError:
            existente = Pedido.objects.filter(checkout_key=dados["checkout_key"], cliente=user).first()
            if existente:
                return existente  # clique duplo no botão: devolve o mesmo pedido
            if tentativa == 4:
                raise


@login_required(login_url="miauzinho:entrar")
@require_http_methods(["GET", "HEAD", "POST"])
def checkout(request):
    cart = Carrinho(request)
    linhas = cart.linhas()
    if not linhas:
        messages.info(request, "Seu carrinho está vazio.")
        return redirect("miauzinho:carrinho")
    cliente, _ = Cliente.objects.get_or_create(usuario=request.user)
    form = CheckoutForm(request.POST or None, initial={"checkout_key": uuid.uuid4(), "entrega": Pedido.Entrega.ENTREGA})
    if request.method == "POST" and form.is_valid():
        dados = form.cleaned_data
        if dados["entrega"] == Pedido.Entrega.ENTREGA and not (cliente.endereco and cliente.numero and cliente.cidade):
            form.add_error("entrega", "Cadastre seu endereço em Minha conta para receber em casa.")
        elif cart.mudou:
            messages.warning(request, "O estoque de algum item mudou. Confira o carrinho antes de finalizar.")
            return redirect("miauzinho:carrinho")
        else:
            try:
                pedido = criar_pedido(request.user, cliente, linhas, dados)
            except SemEstoque as exc:
                messages.error(request, f"{exc} esgotou enquanto você comprava. Confira o carrinho.")
                return redirect("miauzinho:carrinho")
            cart.limpar()
            messages.success(request, f"Pedido #{pedido.numero} criado!")
            return redirect(pedido)
    return render(request, "miauzinho/checkout.html", {
        "form": form, "linhas": linhas, "subtotal": cart.subtotal(linhas), "cliente": cliente})


@login_required(login_url="miauzinho:entrar")
@require_safe
def pedidos(request):
    lista = request.user.pedidos_miauzinho.prefetch_related("itens")
    return render(request, "miauzinho/pedidos.html", {"pedidos": lista})


@login_required(login_url="miauzinho:entrar")
@require_safe
def pedido(request, pedido_id):
    item = get_object_or_404(Pedido.objects.prefetch_related("itens"), pk=pedido_id, cliente=request.user)
    return render(request, "miauzinho/pedido.html", {"pedido": item})
