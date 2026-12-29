from django.urls import path

from . import views

app_name = "prf"

urlpatterns = [
    path("", views.app, name="app"),
    path("entrar/", views.Entrar.as_view(), name="entrar"),
    path("sair/", views.sair, name="sair"),
    path("usuarios/", views.usuarios, name="usuarios"),
    path("cadastro/", views.cadastro, name="cadastro"),
    path("termos/", views.termos, name="termos"),
    path("planos/", views.planos, name="planos"),
    path("planos/pagar/", views.pagar, name="pagar"),
    path("planos/pix/", views.pix_avisar, name="pix_avisar"),
    path("planos/retorno/", views.pagamento_retorno, name="pagamento_retorno"),
    path("planos/verificar/", views.pagamento_verificar, name="pagamento_verificar"),
    path("pagamento/webhook/", views.pagamento_webhook, name="pagamento_webhook"),
    path("api/estado/", views.estado, name="estado"),
    path("api/amostra/", views.amostra, name="amostra"),
    path("api/questoes/", views.questoes, name="questoes"),
    path("api/questoes/<str:chave>/", views.questao, name="questao"),
    path("api/lotes/<int:pk>/", views.lote, name="lote"),
    path("api/blog/", views.blog, name="blog"),
    path("api/blog/<int:pk>/", views.blog_post, name="blog_post"),
    path("api/midia/", views.midia_enviar, name="midia_enviar"),
    path("midia/<int:pk>/<str:nome>", views.midia, name="midia"),
    path("<str:nome>", views.arquivo, name="arquivo"),
]
