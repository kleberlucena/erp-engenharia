# Miauzinho (loja beta)

Terceiro app do ERP-Engenharia, ao lado do Angelus e do PRF. Fica em `/miauzinho/`.

## Instalar no servidor

Com o ambiente virtual ativo, ao lado do `manage.py`:

```bash
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py seed_miauzinho          # cria os 6 departamentos e o grupo Gestão Miauzinho
python manage.py seed_miauzinho --demo   # opcional: 6 produtos de exemplo
python manage.py collectstatic           # em produção
```

Reinicie o servidor e abra `/miauzinho/`.

## O que esta versão faz (etapa 1)

- **Vitrine** com departamentos, busca, filtro novo/usado, ordem por preço e página do produto.
- **Cadastro e login de clientes** (o e-mail é o login, igual ao Angelus). Em **Minha conta** o
  cliente salva WhatsApp e endereço.
- **Carrinho** na sessão (funciona antes do login) e limitado ao estoque.
- **Finalizar compra** cria o pedido como **Aguardando pagamento** e já reserva o estoque.
  Se uma peça única for comprada por outra pessoa no meio do caminho, nada é gravado e o cliente
  volta ao carrinho com um aviso. Clique duplo no botão não duplica o pedido.
- **Meus pedidos** mostra o histórico e o status de cada pedido.

## Gestão da loja (/miauzinho/admin/)

O painel da loja fica em **`/miauzinho/admin/`**, separado do `/admin/` do ERP-Engenharia. Entra quem
for superusuário do ERP ou estiver no grupo **Gestão Miauzinho** (ser staff do ERP não basta). O login é
o da própria loja. Para dar ou tirar o acesso de uma conta já cadastrada:

```bash
python manage.py miauzinho_gestor email@exemplo.com
python manage.py miauzinho_gestor email@exemplo.com --remover
```

No painel:

- **Departamentos**: nome, ícone (Font Awesome 5, ex. `fas fa-baby`), ordem e ativo.
- **Produtos**: foto (JPG/PNG/WebP até 8 MB, convertida para JPEG de 1200 px), preço em centavos
  (2590 = R$ 25,90), preço antigo opcional para promoção, condição (novo/usado), estoque,
  destaque na página inicial e **origem** (estoque próprio ou fornecedor/dropshipping).
- **Pedidos**: mude o status. Cancelar (pelo formulário ou pela ação "Cancelar e devolver itens
  ao estoque") devolve os itens ao estoque.

O painel próprio de vendas e relatórios vem na etapa 3.

## Próximas etapas

2. Pagamento pelo Mercado Pago (Pix, cartão parcelado e boleto), reaproveitando `prf/cobranca.py`,
   e taxa de entrega por bairro.
3. Painel de vendas, estoque e relatórios.
4. Dropshipping: fila de pedidos a repassar ao fornecedor e, depois, integração automática.

## Testes

```bash
python -m pytest --ds=config.settings miauzinho/tests.py
```
