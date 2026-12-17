import csv
import io
import uuid
from datetime import datetime
from unittest import mock
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.urls import reverse

from miauzinho.admin import GRUPO_GESTAO
from miauzinho.forms import ReaisField
from miauzinho.models import Cliente, Departamento, MovimentoEstoque, Pedido, Produto

pytestmark = pytest.mark.django_db
User = get_user_model()
TZ = ZoneInfo("America/Fortaleza")


@pytest.fixture
def depto():
    return Departamento.objects.create(nome="Perfumaria", slug="perfumaria")


@pytest.fixture
def produto(depto):
    return Produto.objects.create(departamento=depto, nome="Colônia", slug="colonia", preco=3490, estoque=5)


@pytest.fixture
def gestor(client):
    user = User.objects.create_user("gestor@miau.com", "gestor@miau.com", "senha-forte-123", first_name="Gi")
    user.groups.add(Group.objects.get_or_create(name=GRUPO_GESTAO)[0])
    client.force_login(user)
    return user


def comprar(client, produto, quantidade=1, quando=None):
    """Um cliente compra pela loja (opcionalmente numa data/hora fixa)."""
    user = User.objects.create_user(f"c{uuid.uuid4().hex[:6]}@x.com", None, "senha-forte-123", first_name="Cli")
    user.email = user.username
    user.save()
    Cliente.objects.create(usuario=user, endereco="Rua", numero="1", cidade="JP", uf="PB", telefone="83999990000")
    from django.test import Client
    c = Client()
    c.force_login(user)
    c.post(reverse("miauzinho:carrinho_adicionar", args=[produto.pk]), {"quantidade": quantidade})
    with mock.patch("django.utils.timezone.now", return_value=quando or datetime.now(TZ)):
        c.post(reverse("miauzinho:checkout"), {"entrega": "entrega", "checkout_key": uuid.uuid4()})
    return Pedido.objects.filter(cliente=user).get()


TELAS = ["g_painel", "g_produtos", "g_produto_novo", "g_departamentos", "g_pedidos", "g_clientes",
         "g_cliente_novo", "g_vendas", "g_horarios"]


@pytest.mark.parametrize("tela", TELAS)
def test_telas_so_para_gestor(client, tela, produto):
    url = reverse(f"miauzinho:{tela}")
    assert client.get(url).status_code == 302  # visitante vai para o login
    User.objects.create_user("x@x.com", "x@x.com", "senha-forte-123", is_staff=True)
    client.login(username="x@x.com", password="senha-forte-123")
    assert client.get(url).status_code == 403  # staff do ERP não é gestor da loja


@pytest.mark.parametrize("tela", TELAS)
def test_telas_abrem_para_gestor(client, gestor, tela, produto):
    comprar(client, produto)
    assert client.get(reverse(f"miauzinho:{tela}")).status_code == 200


def test_reais_field():
    campo = ReaisField()
    assert campo.clean("25,90") == 2590 and campo.clean("1.299,00") == 129900 and campo.clean("25.9") == 2590
    assert campo.clean("R$ 7") == 700
    for ruim in ("abc", "1,999", "-5"):
        with pytest.raises(Exception):
            campo.clean(ruim)


def test_cadastra_produto_com_estoque_inicial(client, gestor, depto):
    resposta = client.post(reverse("miauzinho:g_produto_novo"), {
        "departamento": depto.pk, "nome": "Perfume Gatinho", "slug": "", "descricao": "", "preco": "59,90",
        "preco_antigo": "", "condicao": "novo", "ativo": "on", "origem": "estoque", "fornecedor": "", "estoque_inicial": 7})
    produto = Produto.objects.get(nome="Perfume Gatinho")
    assert resposta.status_code == 302 and produto.slug == "perfume-gatinho" and produto.preco == 5990 and produto.estoque == 7
    assert produto.movimentos.get().tipo == "cadastro"


def test_edicao_rapida_muda_preco_estoque_e_registra(client, gestor, produto):
    client.post(reverse("miauzinho:g_produto_rapido", args=[produto.pk]), {"preco": "29,90", "estoque": 9, "ativo": "on"})
    produto.refresh_from_db()
    assert produto.preco == 2990 and produto.estoque == 9 and produto.ativo
    mov = produto.movimentos.get()
    assert mov.quantidade == 4 and mov.saldo == 9 and mov.usuario == gestor
    client.post(reverse("miauzinho:g_produto_rapido", args=[produto.pk]), {"preco": "29,90", "estoque": 9})
    produto.refresh_from_db()
    assert not produto.ativo and produto.movimentos.count() == 1  # pausar não mexe no estoque


def test_ajustes_de_estoque(client, gestor, produto):
    url = reverse("miauzinho:g_produto_estoque", args=[produto.pk])
    client.post(url, {"tipo": "entrada", "quantidade": 3, "motivo": "chegou caixa"})
    client.post(url, {"tipo": "saida", "quantidade": 100, "motivo": "quebrou"})  # não fica negativo
    produto.refresh_from_db()
    assert produto.estoque == 0
    client.post(url, {"tipo": "ajuste", "quantidade": 4})
    produto.refresh_from_db()
    assert produto.estoque == 4
    assert [m.quantidade for m in produto.movimentos.order_by("pk")] == [3, -8, 4]


def test_venda_e_cancelamento_ficam_no_historico(client, gestor, produto):
    pedido = comprar(client, produto, 2)
    client.post(reverse("miauzinho:g_pedido", args=[pedido.pk]), {"acao": "cancelar"})
    pedido.refresh_from_db()
    produto.refresh_from_db()
    assert pedido.status == "cancelado" and produto.estoque == 5
    assert [(m.tipo, m.quantidade, m.saldo) for m in produto.movimentos.order_by("pk")] == [("venda", -2, 3), ("cancelamento", 2, 5)]


def test_atualiza_status_frete_e_nota(client, gestor, produto):
    pedido = comprar(client, produto)
    client.post(reverse("miauzinho:g_pedido", args=[pedido.pk]), {"status": "enviado", "frete": "12,50", "nota_interna": "BR123"})
    pedido.refresh_from_db()
    assert pedido.status == "enviado" and pedido.frete == 1250 and pedido.total == 3490 + 1250 and pedido.nota_interna == "BR123"
    pagina = client.get(reverse("miauzinho:g_pedido", args=[pedido.pk]))
    assert b"wa.me/5583999990000" in pagina.content


def test_gestor_cadastra_e_edita_cliente(client, gestor):
    client.post(reverse("miauzinho:g_cliente_novo"), {"nome": "Dona Maria", "email": "", "telefone": "83911112222",
                                                       "cep": "58000000", "endereco": "Rua B", "numero": "5", "uf": "pb"})
    cliente = Cliente.objects.get(usuario__first_name="Dona Maria")
    assert cliente.cep == "58000-000" and cliente.uf == "PB" and not cliente.usuario.has_usable_password()
    client.post(reverse("miauzinho:g_cliente", args=[cliente.pk]), {"nome": "Maria Silva", "email": "maria@x.com", "telefone": "1"})
    cliente.usuario.refresh_from_db()
    assert cliente.usuario.first_name == "Maria Silva" and cliente.usuario.username == "maria@x.com"
    lista = client.get(reverse("miauzinho:g_clientes"), {"q": "maria"})
    assert b"Maria Silva" in lista.content


def test_relatorio_conta_horario_local_e_ignora_cancelados(client, gestor, produto):
    hoje = datetime.now(TZ).replace(hour=20, minute=15, second=0, microsecond=0)
    p1 = comprar(client, produto, 2, quando=hoje)
    p2 = comprar(client, produto, 1, quando=hoje)
    p2.cancelar()
    from miauzinho.relatorios import resumo
    r = resumo("7")
    assert r["pedidos"] == 1 and r["faturamento"] == 2 * 3490 and r["unidades"] == 2
    assert r["pico_hora"] == 20 and r["departamentos"][0]["label"] == "Perfumaria"
    resposta = client.get(reverse("miauzinho:g_vendas"), {"dias": 7, "formato": "csv"})
    linhas = list(csv.reader(io.StringIO(resposta.content.decode("utf-8-sig")), delimiter=";"))
    assert linhas[0][:3] == ["Data", "Hora", "Dia da semana"] and len(linhas) == 2
    assert linhas[1][1] == "20:15" and linhas[1][3] == str(p1.numero) and linhas[1][-1] == "69,80"


def test_logo_da_gestao_leva_para_a_loja(client, gestor):
    pagina = client.get(reverse("miauzinho:g_painel")).content.decode()
    assert f'<a href="{reverse("miauzinho:inicio")}" class="brand-link"' in pagina
