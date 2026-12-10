from django.urls import path

from . import views

app_name = "prf"

urlpatterns = [
    path("", views.app, name="app"),
    path("entrar/", views.Entrar.as_view(), name="entrar"),
    path("sair/", views.sair, name="sair"),
    path("usuarios/", views.usuarios, name="usuarios"),
    path("api/estado/", views.estado, name="estado"),
    path("<str:nome>", views.arquivo, name="arquivo"),
]
