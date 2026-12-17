"""Loja Miauzinho: departamentos, produtos, clientes e pedidos.

Valores em centavos (como no Angelus): 2590 = R$ 25,90.
"""
import uuid

from django.conf import settings
from django.db import models, transaction
from django.db.models import F
from django.urls import reverse


def foto_produto_path(produto, filename):
    return f"miauzinho/produtos/{uuid.uuid4().hex}.jpg"


class Departamento(models.Model):
    nome = models.CharField(max_length=60)
    slug = models.SlugField(unique=True)
    icone = models.CharField("ícone", max_length=40, default="fas fa-paw",
                             help_text="Classe do Font Awesome 5, por exemplo fas fa-baby.")
    ordem = models.PositiveSmallIntegerField(default=0)
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ["ordem", "nome"]

    def __str__(self):
        return self.nome

    def get_absolute_url(self):
        return reverse("miauzinho:departamento", args=[self.slug])


class Produto(models.Model):
    class Condicao(models.TextChoices):
        NOVO = "novo", "Novo"
        SEMINOVO = "seminovo", "Usado, como novo"
        USADO = "usado", "Usado, em bom estado"

    class Origem(models.TextChoices):
        ESTOQUE = "estoque", "Estoque próprio"
        FORNECEDOR = "fornecedor", "Fornecedor (dropshipping)"

    departamento = models.ForeignKey(Departamento, on_delete=models.PROTECT, related_name="produtos")
    nome = models.CharField(max_length=120)
    slug = models.SlugField(max_length=140, unique=True)
    descricao = models.TextField("descrição", blank=True)
    preco = models.PositiveIntegerField("preço (centavos)", help_text="Em centavos: 2590 = R$ 25,90.")
    preco_antigo = models.PositiveIntegerField("preço antigo (centavos)", null=True, blank=True,
                                               help_text="Opcional. Aparece riscado, como promoção.")
    condicao = models.CharField("condição", max_length=10, choices=Condicao.choices, default=Condicao.NOVO)
    origem = models.CharField(max_length=10, choices=Origem.choices, default=Origem.ESTOQUE)
    fornecedor = models.CharField(max_length=120, blank=True, help_text="Nome ou link do fornecedor, se for dropshipping.")
    estoque = models.PositiveIntegerField(default=1)
    foto = models.ImageField(upload_to=foto_produto_path, blank=True)
    ativo = models.BooleanField("à venda", default=True)
    destaque = models.BooleanField(default=False, help_text="Aparece na página inicial.")
    criado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-criado"]
        indexes = [models.Index(fields=["departamento", "ativo"], name="miau_prod_depto_ix")]

    def __str__(self):
        return self.nome

    def get_absolute_url(self):
        return reverse("miauzinho:produto", args=[self.slug])

    @property
    def disponivel(self):
        return self.ativo and self.estoque > 0


class Cliente(models.Model):
    """Dados de contato e endereço de quem compra (a conta é o usuário do Django)."""
    usuario = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="miauzinho")
    telefone = models.CharField("WhatsApp", max_length=20, blank=True)
    cep = models.CharField("CEP", max_length=9, blank=True)
    endereco = models.CharField("endereço", max_length=150, blank=True)
    numero = models.CharField("número", max_length=10, blank=True)
    complemento = models.CharField(max_length=60, blank=True)
    bairro = models.CharField(max_length=60, blank=True)
    cidade = models.CharField(max_length=60, blank=True)
    uf = models.CharField("UF", max_length=2, blank=True)

    def __str__(self):
        return self.usuario.get_full_name() or self.usuario.get_username()

    @property
    def endereco_completo(self):
        partes = [f"{self.endereco}, {self.numero}".strip(", "), self.complemento, self.bairro,
                  f"{self.cidade}/{self.uf}".strip("/"), self.cep]
        return " · ".join(p for p in partes if p)


class Pedido(models.Model):
    class Status(models.TextChoices):
        AGUARDANDO = "aguardando", "Aguardando pagamento"
        PAGO = "pago", "Pago"
        SEPARANDO = "separando", "Em separação"
        ENVIADO = "enviado", "Enviado"
        ENTREGUE = "entregue", "Entregue"
        CANCELADO = "cancelado", "Cancelado"

    class Entrega(models.TextChoices):
        RETIRADA = "retirada", "Retirar na loja"
        ENTREGA = "entrega", "Receber em casa"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    numero = models.PositiveIntegerField(unique=True, editable=False)
    cliente = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="pedidos_miauzinho")
    criado = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.AGUARDANDO)
    entrega = models.CharField(max_length=10, choices=Entrega.choices)
    endereco = models.CharField("endereço de entrega", max_length=300, blank=True)
    telefone = models.CharField(max_length=20, blank=True)
    observacao = models.CharField("observação", max_length=250, blank=True)
    subtotal = models.PositiveIntegerField()
    frete = models.PositiveIntegerField(default=0)
    total = models.PositiveIntegerField()
    checkout_key = models.UUIDField(unique=True)
    atualizado = models.DateTimeField(auto_now=True)
    nota_interna = models.CharField("anotação interna", max_length=250, blank=True,
                                    help_text="Só a equipe vê. Ex.: código de rastreio, combinado com o cliente.")

    class Meta:
        ordering = ["-criado"]
        indexes = [models.Index(fields=["status", "-criado"], name="miau_pedido_status_ix")]

    def __str__(self):
        return f"Pedido #{self.numero}"

    def get_absolute_url(self):
        return reverse("miauzinho:pedido", args=[self.pk])

    def cancelar(self, usuario=None):
        """Cancela e devolve os itens ao estoque. Retorna False se já estava cancelado."""
        with transaction.atomic():
            atualizados = Pedido.objects.filter(pk=self.pk).exclude(status=self.Status.CANCELADO).update(status=self.Status.CANCELADO)
            if not atualizados:
                return False
            for item in self.itens.exclude(produto=None):
                Produto.objects.filter(pk=item.produto_id).update(estoque=F("estoque") + item.quantidade)
                registrar_movimento(item.produto_id, MovimentoEstoque.Tipo.CANCELAMENTO, item.quantidade,
                                    usuario=usuario, pedido=self, motivo=f"Pedido #{self.numero} cancelado")
        self.status = self.Status.CANCELADO
        return True


class ItemPedido(models.Model):
    pedido = models.ForeignKey(Pedido, on_delete=models.CASCADE, related_name="itens")
    produto = models.ForeignKey(Produto, on_delete=models.SET_NULL, null=True, related_name="+")
    nome = models.CharField(max_length=120)
    preco = models.PositiveIntegerField()
    quantidade = models.PositiveIntegerField()
    origem = models.CharField(max_length=10, choices=Produto.Origem.choices)

    @property
    def total(self):
        return self.preco * self.quantidade


class MovimentoEstoque(models.Model):
    """Histórico de tudo que mexe no estoque: vendas, cancelamentos e ajustes da gestão."""

    class Tipo(models.TextChoices):
        VENDA = "venda", "Venda"
        CANCELAMENTO = "cancelamento", "Cancelamento"
        ENTRADA = "entrada", "Entrada"
        SAIDA = "saida", "Saída / perda"
        AJUSTE = "ajuste", "Ajuste de contagem"
        CADASTRO = "cadastro", "Cadastro"

    produto = models.ForeignKey(Produto, on_delete=models.CASCADE, related_name="movimentos")
    criado = models.DateTimeField(auto_now_add=True)
    tipo = models.CharField(max_length=12, choices=Tipo.choices)
    quantidade = models.IntegerField(help_text="Positivo entra, negativo sai.")
    saldo = models.PositiveIntegerField("estoque depois")
    motivo = models.CharField(max_length=150, blank=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    pedido = models.ForeignKey("Pedido", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-criado", "-pk"]


def registrar_movimento(produto_id, tipo, quantidade, usuario=None, pedido=None, motivo=""):
    """Grava o movimento com o saldo atual (chamar depois de atualizar o estoque, na mesma transação)."""
    saldo = Produto.objects.values_list("estoque", flat=True).get(pk=produto_id)
    return MovimentoEstoque.objects.create(produto_id=produto_id, tipo=tipo, quantidade=quantidade, saldo=saldo,
                                           usuario=usuario, pedido=pedido, motivo=motivo[:150])
