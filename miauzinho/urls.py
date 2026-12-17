from django.urls import path

from . import views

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
]
