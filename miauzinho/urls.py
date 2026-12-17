from django.urls import path

from . import gestao, views

app_name = "miauzinho"

urlpatterns = [
    path("", views.inicio, name="inicio"),
    path("busca/", views.busca, name="busca"),
    path("d/<slug:slug>/", views.departamento, name="departamento"),
    path("p/<slug:slug>/", views.produto, name="produto"),
    path("carrinho/", views.carrinho, name="carrinho"),
    path("carrinho/adicionar/<int:produto_id>/", views.carrinho_adicionar, name="carrinho_adicionar"),
    path("carrinho/atualizar/<int:produto_id>/", views.carrinho_atualizar, name="carrinho_atualizar"),
    path("finalizar/", views.checkout, name="checkout"),
    path("entrar/", views.Entrar.as_view(), name="entrar"),
    path("sair/", views.sair, name="sair"),
    path("cadastro/", views.cadastro, name="cadastro"),
    path("minha-conta/", views.minha_conta, name="minha_conta"),
    path("pedidos/", views.pedidos, name="pedidos"),
    path("pedidos/<uuid:pedido_id>/", views.pedido, name="pedido"),
    # Gestão própria da loja
    path("gestao/", gestao.painel, name="g_painel"),
    path("gestao/produtos/", gestao.produtos, name="g_produtos"),
    path("gestao/produtos/novo/", gestao.produto_form, name="g_produto_novo"),
    path("gestao/produtos/<int:pk>/", gestao.produto_form, name="g_produto"),
    path("gestao/produtos/<int:pk>/rapido/", gestao.produto_rapido, name="g_produto_rapido"),
    path("gestao/produtos/<int:pk>/estoque/", gestao.produto_estoque, name="g_produto_estoque"),
    path("gestao/departamentos/", gestao.departamentos, name="g_departamentos"),
    path("gestao/pedidos/", gestao.pedidos, name="g_pedidos"),
    path("gestao/pedidos/<uuid:pk>/", gestao.pedido, name="g_pedido"),
    path("gestao/clientes/", gestao.clientes, name="g_clientes"),
    path("gestao/clientes/novo/", gestao.cliente_form, name="g_cliente_novo"),
    path("gestao/clientes/<int:pk>/", gestao.cliente_form, name="g_cliente"),
    path("gestao/vendas/", gestao.vendas, name="g_vendas"),
    path("gestao/horarios/", gestao.horarios, name="g_horarios"),
]
