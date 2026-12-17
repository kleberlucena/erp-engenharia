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

## Gestão da loja (/miauzinho/gestao/)

Painel próprio da loja, separado do `/admin/` do ERP-Engenharia. Entra quem for superusuário do ERP
ou estiver no grupo **Gestão Miauzinho** (ser staff do ERP não basta), com o login da própria loja.
Para dar ou tirar o acesso de uma conta já cadastrada:

```bash
python manage.py miauzinho_gestor email@exemplo.com
python manage.py miauzinho_gestor email@exemplo.com --remover
```

- **Visão geral**: vendido hoje, faturamento e ticket médio do período, pedidos aguardando, estoque
  baixo, pedidos recentes, vendas por dia, mais vendidos e pedidos por hora.
- **Produtos e estoque**: busca e filtros (à venda, pausados, esgotados, estoque baixo, fornecedor).
  Na própria lista dá para mudar **preço, estoque e "à venda"** de cada produto. Na ficha do produto:
  cadastro completo com foto, preço em reais (ex. `25,90`), **entrada / saída / contagem de estoque**
  e o **histórico do estoque** (vendas, cancelamentos e ajustes, com quem fez e quando).
- **Departamentos**: criar, renomear, ordenar, ocultar.
- **Pedidos**: filtro por status, período e busca (número, nome, e-mail, telefone). No pedido: mudar o
  status (pago, em separação, enviado, entregue), lançar o frete, anotação interna (ex. rastreio),
  botão do WhatsApp do cliente e **cancelar** (devolve ao estoque).
- **Clientes**: busca, quem mais comprou, cadastro pela loja (venda no balcão ou WhatsApp, com ou
  sem e-mail) e histórico de compras.
- **Vendas**: faturamento, pedidos, ticket médio e unidades no período; por dia, por departamento,
  por produto, por tipo de entrega e estoque próprio × fornecedor; a lista **do que foi vendido, com
  data e hora**, e o botão **Baixar planilha** (CSV que abre no Excel).
- **Horários de venda**: hora de pico, dia mais forte, mapa de calor dia × hora e faixas do dia.

Os relatórios contam pedidos que não foram cancelados, no fuso da loja
(`MIAUZINHO_TIMEZONE`, padrão `America/Fortaleza`). **Cadastros completos** (`/miauzinho/admin/`)
continua disponível para casos avançados.

## Próximas etapas

2. Pagamento pelo Mercado Pago (Pix, cartão parcelado e boleto), reaproveitando `prf/cobranca.py`,
   e taxa de entrega por bairro.
3. Dropshipping: fila de pedidos a repassar ao fornecedor e, depois, integração automática.

## Testes

```bash
python -m pytest --ds=config.settings miauzinho/tests.py miauzinho/tests_gestao.py
```
