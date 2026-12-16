from django.urls import path

from . import views

app_name = "prf"

urlpatterns = [
    path("", views.app, name="app"),
    path("entrar/", views.Entrar.as_view(), name="entrar"),
    path("sair/", views.sair, name="sair"),
    path("usuarios/", views.usuarios, name="usuarios"),
    path("api/estado/", views.estado, name="estado"),
    path("api/blog/", views.blog, name="blog"),
    path("api/blog/<int:pk>/", views.blog_post, name="blog_post"),
    path("api/midia/", views.midia_enviar, name="midia_enviar"),
    path("midia/<int:pk>/<str:nome>", views.midia, name="midia"),
    path("<str:nome>", views.arquivo, name="arquivo"),
]
