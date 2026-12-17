"""Carrinho guardado na sessão: {id do produto: quantidade}. Funciona antes do login."""
from .models import Produto

CHAVE = "miauzinho_carrinho"
MAX_ITENS = 30
MAX_QTD = 20


class Carrinho:
    def __init__(self, request):
        self.session = request.session
        bruto = self.session.get(CHAVE) or {}
        self.dados = {str(k): int(v) for k, v in bruto.items() if str(k).isdigit() and int(v) > 0}

    def salvar(self):
        self.session[CHAVE] = self.dados
        self.session.modified = True

    def definir(self, produto, quantidade):
        quantidade = max(0, min(int(quantidade), MAX_QTD, produto.estoque))
        chave = str(produto.pk)
        if quantidade == 0 or not produto.ativo:
            self.dados.pop(chave, None)
        elif chave in self.dados or len(self.dados) < MAX_ITENS:
            self.dados[chave] = quantidade
        self.salvar()

    def adicionar(self, produto, quantidade=1):
        self.definir(produto, self.dados.get(str(produto.pk), 0) + quantidade)

    def limpar(self):
        self.dados = {}
        self.salvar()

    @property
    def quantidade(self):
        return sum(self.dados.values())

    def linhas(self):
        """Linhas com o preço e o estoque de agora. Itens que esgotaram ou saíram de venda são
        retirados e quantidades acima do estoque são reduzidas; nesses casos `mudou` fica True."""
        produtos = Produto.objects.filter(pk__in=[int(k) for k in self.dados], ativo=True).select_related("departamento")
        linhas, novos = [], {}
        for produto in produtos:
            pedida = self.dados[str(produto.pk)]
            qtd = min(pedida, produto.estoque)
            if qtd > 0:
                novos[str(produto.pk)] = qtd
                linhas.append({"produto": produto, "quantidade": qtd, "total": qtd * produto.preco, "ajustado": qtd != pedida})
        self.mudou = novos != self.dados
        if self.mudou:
            self.dados = novos
            self.salvar()
        return sorted(linhas, key=lambda linha: linha["produto"].nome)

    def subtotal(self, linhas=None):
        return sum(linha["total"] for linha in (linhas if linhas is not None else self.linhas()))
