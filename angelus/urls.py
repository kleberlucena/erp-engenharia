from django.contrib.auth import views as auth
from django.urls import path, reverse_lazy

from . import views


class BootstrapLoginView(auth.LoginView):
    template_name = "angelus/login.html"
    next_page = reverse_lazy("angelus:home")

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        for field in form.fields.values():
            field.widget.attrs["class"] = "form-control"
        return form


app_name = "angelus"

urlpatterns = [
    path("", views.index, name="home"),
    path("health/", views.health, name="health"),
    path("entrar/", BootstrapLoginView.as_view(), name="login"),
    path("sair/", auth.LogoutView.as_view(next_page=reverse_lazy("angelus:home")), name="logout"),
    path("loja/<slug:slug>/", views.shop, name="shop"),
    path("loja/<slug:slug>/pedido/<uuid:order_id>/", views.tracking, name="tracking"),
    path("loja/<slug:slug>/cozinha/", views.kitchen, name="kitchen"),
    path("loja/<slug:slug>/cozinha/<uuid:order_id>/avancar/", views.advance, name="advance"),
    path("loja/<slug:slug>/gestao/", views.dashboard, name="dashboard"),
    path("api/lojas/<slug:slug>/catalogo/", views.catalog, name="catalog"),
]
