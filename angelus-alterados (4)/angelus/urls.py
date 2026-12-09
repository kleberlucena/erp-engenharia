from django.contrib.auth import views as auth
from django.urls import path, reverse_lazy

from . import views


class BootstrapLoginView(auth.LoginView):
    template_name = "angelus/login.html"
    next_page = reverse_lazy("angelus:home")
    redirect_authenticated_user = True

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        for field in form.fields.values():
            field.widget.attrs["class"] = "form-control"
        form.fields["username"].label = "E-mail ou usuário"
        return form


app_name = "angelus"

urlpatterns = [
    path("", views.index, name="home"),
    path("health/", views.health, name="health"),
    path("entrar/", BootstrapLoginView.as_view(), name="login"),
    path("cadastro/", views.signup, name="signup"),
    path("sair/", auth.LogoutView.as_view(next_page=reverse_lazy("angelus:home")), name="logout"),
    path("loja/<slug:slug>/", views.shop, name="shop"),
    path("loja/<slug:slug>/inicio/", views.shop, name="store_home"),
    path("loja/<slug:slug>/pedido/<uuid:order_id>/", views.tracking, name="tracking"),
    path("loja/<slug:slug>/cozinha/", views.kitchen, name="kitchen"),
    path("loja/<slug:slug>/cozinha/<uuid:order_id>/avancar/", views.advance, name="advance"),
    path("loja/<slug:slug>/gestao/", views.dashboard, name="dashboard"),
    path("loja/<slug:slug>/entregas/", views.deliveries, name="deliveries"),
    path("loja/<slug:slug>/entregas/<uuid:order_id>/avancar/", views.advance_delivery, name="advance_delivery"),
    path("loja/<slug:slug>/entregas/areas/", views.delivery_zones, name="delivery_zones"),
    path("loja/<slug:slug>/gestao/produtos/", views.products, name="products"),
    path("loja/<slug:slug>/gestao/vendas/", views.sales, name="sales"),
    path("loja/<slug:slug>/gestao/horarios/", views.hours, name="hours"),
    path("loja/<slug:slug>/gestao/usuarios/", views.store_users, name="store_users"),
    path("loja/<slug:slug>/gestao/usuarios/<int:member_id>/", views.store_user_update, name="store_user_update"),
    path("api/lojas/<slug:slug>/catalogo/", views.catalog, name="catalog"),
]
