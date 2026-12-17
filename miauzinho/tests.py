import uuid
from io import BytesIO

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image

from miauzinho.forms import ProdutoAdminForm
from miauzinho.models import Cliente, Departamento, Pedido, Produto

pytestmark = pytest.mark.django_db
User = get_user_model()


@pytest.fixture
def depto():
    return Departamento.objects.create(nome="Brinquedos", slug="brinquedos")


@pytest.fixture
def carrinho_controle(depto):
    return Produto.objects.create(departamento=depto, nome="Carrinho", slug="carrinho", preco=4990, estoque=2, condicao="seminovo")


@pytest.fixture
def boneca(depto):
    return Produto.objects.create(departamento=depto, nome="Boneca", slug="boneca", preco=2500, estoque=1)


@pytest.fixture
def cliente(client):
    user = User.objects.create_user("ana@exemplo.com", "ana@exemplo.com", "senha-forte-123", first_name="Ana")
    Cliente.objects.create(usuario=user, telefone="83999999999", endereco="Rua A", numero="10", bairro="Centro", cidade="João Pessoa", uf="PB")
    client.force_login(user)
    return user


def adicionar(client, produto, quantidade=1):
    return client.post(reverse("miauzinho:carrinho_adicionar", args=[produto.pk]), {"quantidade": quantidade})


def finalizar(client, **extra):
    dados = {"entrega": "entrega", "observacao": "", "checkout_key": uuid.uuid4(), **extra}
    return client.post(reverse("miauzinho:checkout"), dados)


def test_vitrine_mostra_so_produtos_a_venda(client, depto, carrinho_controle):
    Produto.objects.create(departamento=depto, nome="Escondido", slug="escondido", preco=100, ativo=False)
    inicio = client.get(reverse("miauzinho:inicio"))
    assert inicio.status_code == 200 and b"Carrinho" in inicio.content and b"Escondido" not in inicio.content
    assert client.get(reverse("miauzinho:departamento", args=["brinquedos"])).status_code == 200
    assert client.get(reverse("miauzinho:produto", args=["escondido"])).status_code == 404
    busca = client.get(reverse("miauzinho:busca"), {"q": "carr"})
    assert b"Carrinho" in busca.content


def test_carrinho_limita_ao_estoque(client, carrinho_controle):
    adicionar(client, carrinho_controle, 5)
    resposta = client.get(reverse("miauzinho:carrinho"))
    assert resposta.context["linhas"][0]["quantidade"] == 2
    assert resposta.context["subtotal"] == 9980
    client.post(reverse("miauzinho:carrinho_atualizar", args=[carrinho_controle.pk]), {"quantidade": 0})
    assert client.get(reverse("miauzinho:carrinho")).context["linhas"] == []


def test_checkout_exige_login(client, carrinho_controle):
    adicionar(client, carrinho_controle)
    resposta = client.get(reverse("miauzinho:checkout"))
    assert resposta.status_code == 302 and reverse("miauzinho:entrar") in resposta["Location"]


def test_cadastro_cria_cliente_e_loga(client):
    resposta = client.post(reverse("miauzinho:cadastro"), {
        "first_name": "Bia", "email": "Bia@Exemplo.com", "telefone": "83988887777",
        "password1": "gatinho-laranja-9", "password2": "gatinho-laranja-9"})
    assert resposta.status_code == 302
    user = User.objects.get(email="bia@exemplo.com")
    assert user.username == "bia@exemplo.com" and user.miauzinho.telefone == "83988887777"
    client.logout()
    assert client.post(reverse("miauzinho:entrar"), {"username": "bia@exemplo.com", "password": "gatinho-laranja-9"}).status_code == 302


def test_checkout_cria_pedido_e_baixa_estoque(client, cliente, carrinho_controle, boneca):
    adicionar(client, carrinho_controle, 2)
    adicionar(client, boneca)
    chave = uuid.uuid4()
    resposta = finalizar(client, checkout_key=chave)
    pedido = Pedido.objects.get()
    assert resposta["Location"] == pedido.get_absolute_url()
    assert pedido.total == 2 * 4990 + 2500 and pedido.status == "aguardando" and pedido.numero == 1001
    assert "Rua A, 10" in pedido.endereco and pedido.itens.count() == 2
    carrinho_controle.refresh_from_db(); boneca.refresh_from_db()
    assert carrinho_controle.estoque == 0 and boneca.estoque == 0
    assert client.get(reverse("miauzinho:carrinho")).context["linhas"] == []
    assert client.get(pedido.get_absolute_url()).status_code == 200
    assert b"#1001" in client.get(reverse("miauzinho:pedidos")).content


def test_clique_duplo_nao_duplica_pedido(client, cliente, depto):
    produto = Produto.objects.create(departamento=depto, nome="Bola", slug="bola", preco=1000, estoque=10)
    adicionar(client, produto)
    chave = uuid.uuid4()
    finalizar(client, checkout_key=chave)
    adicionar(client, produto)
    finalizar(client, checkout_key=chave)
    assert Pedido.objects.count() == 1
    produto.refresh_from_db()
    assert produto.estoque == 9


def test_peca_unica_esgotada_no_meio_nao_grava_nada(client, cliente, boneca, carrinho_controle):
    adicionar(client, carrinho_controle)
    adicionar(client, boneca)
    Produto.objects.filter(pk=boneca.pk).update(estoque=0)  # outra pessoa comprou antes
    resposta = finalizar(client)
    assert resposta["Location"] == reverse("miauzinho:carrinho")
    assert Pedido.objects.count() == 0
    carrinho_controle.refresh_from_db()
    assert carrinho_controle.estoque == 2


def test_entrega_exige_endereco(client, depto, carrinho_controle):
    user = User.objects.create_user("sem@end.com", "sem@end.com", "senha-forte-123")
    client.force_login(user)
    adicionar(client, carrinho_controle)
    assert finalizar(client).status_code == 200 and Pedido.objects.count() == 0
    assert finalizar(client, entrega="retirada").status_code == 302 and Pedido.objects.count() == 1


def test_cliente_nao_ve_pedido_de_outro(client, cliente, carrinho_controle):
    adicionar(client, carrinho_controle)
    finalizar(client)
    pedido = Pedido.objects.get()
    outro = User.objects.create_user("x@y.com", "x@y.com", "senha-forte-123")
    client.force_login(outro)
    assert client.get(pedido.get_absolute_url()).status_code == 404


def test_cancelar_devolve_estoque(client, cliente, carrinho_controle):
    adicionar(client, carrinho_controle, 2)
    finalizar(client)
    pedido = Pedido.objects.get()
    assert pedido.cancelar() is True and pedido.cancelar() is False
    carrinho_controle.refresh_from_db()
    assert carrinho_controle.estoque == 2


def test_redirect_externo_bloqueado(client, carrinho_controle):
    resposta = client.post(reverse("miauzinho:carrinho_adicionar", args=[carrinho_controle.pk]), {"next": "https://malicioso.test/"})
    assert resposta["Location"] == reverse("miauzinho:carrinho")


def test_foto_do_admin_vira_jpeg(depto, tmp_path, settings):
    settings.MEDIA_ROOT = tmp_path
    buffer = BytesIO()
    Image.new("RGBA", (2400, 1600), (255, 0, 0, 128)).save(buffer, format="PNG")
    arquivo = SimpleUploadedFile("foto.png", buffer.getvalue(), content_type="image/png")
    form = ProdutoAdminForm(data={"departamento": depto.pk, "nome": "Urso", "slug": "urso", "preco": 1000, "estoque": 1,
                                  "condicao": "novo", "origem": "estoque", "ativo": "on"}, files={"foto": arquivo})
    assert form.is_valid(), form.errors
    produto = form.save()
    with Image.open(produto.foto.path) as imagem:
        assert imagem.format == "JPEG" and max(imagem.size) == 1200


def test_carrinho_avisa_e_remove_item_esgotado(client, boneca, carrinho_controle):
    adicionar(client, boneca)
    adicionar(client, carrinho_controle)
    Produto.objects.filter(pk=boneca.pk).update(estoque=0)
    primeira = client.get(reverse("miauzinho:carrinho"))
    assert [l["produto"].pk for l in primeira.context["linhas"]] == [carrinho_controle.pk]
    assert any("esgotaram" in str(m) for m in primeira.context["messages"])
    segunda = client.get(reverse("miauzinho:carrinho"))
    assert not list(segunda.context["messages"])


def test_seed_demo_gera_vitrine_valida(client):
    from django.core.management import call_command
    call_command("seed_miauzinho", "--demo", verbosity=0)
    assert Departamento.objects.count() == 6 and Produto.objects.count() == 6
    assert client.get(reverse("miauzinho:inicio")).status_code == 200
