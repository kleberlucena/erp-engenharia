from django.contrib import admin
from django.http import HttpResponseForbidden
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.html import format_html
from django.utils.http import urlencode

from angelus.templatetags.angelus_money import reais

from .forms import ProdutoAdminForm
from .models import Cliente, Departamento, ItemPedido, Pedido, Produto

GRUPO_GESTAO = "Gestão Miauzinho"


def pode_gerir(user):
    """Gestor da loja: superusuário do ERP ou membro do grupo Gestão Miauzinho (não precisa ser staff)."""
    return user.is_active and user.is_authenticated and (
        user.is_superuser or user.groups.filter(name=GRUPO_GESTAO).exists())


class MiauzinhoAdminSite(admin.AdminSite):
    """Painel só da loja, em /miauzinho/admin/, separado do /admin/ do ERP-Engenharia."""
    site_header = "Miauzinho · Gestão da loja"
    site_title = "Gestão Miauzinho"
    index_title = "Loja Miauzinho"
    site_url = "/miauzinho/"

    def has_permission(self, request):
        return pode_gerir(request.user)

    def login(self, request, extra_context=None):
        # Usa o login da própria loja (o do /admin/ exigiria conta de staff do ERP).
        if request.user.is_authenticated:
            # Já entrou, mas não é gestor: mandar ao login de novo faria um vaivém sem fim.
            return HttpResponseForbidden("Sua conta não tem acesso à gestão do Miauzinho.")
        destino = request.GET.get("next") or reverse("miauzinho_admin:index")
        return redirect(f"{reverse('miauzinho:entrar')}?{urlencode({'next': destino})}")


miau_admin = MiauzinhoAdminSite(name="miauzinho_admin")


class GestaoMixin:
    """Quem pode entrar no painel da loja pode gerir todos os cadastros dela."""

    def has_module_permission(self, request):
        return pode_gerir(request.user)

    def has_view_permission(self, request, obj=None):
        return pode_gerir(request.user)

    def has_add_permission(self, request, *args):
        return pode_gerir(request.user)

    def has_change_permission(self, request, obj=None):
        return pode_gerir(request.user)

    def has_delete_permission(self, request, obj=None):
        return pode_gerir(request.user)


@admin.register(Departamento, site=miau_admin)
class DepartamentoAdmin(GestaoMixin, admin.ModelAdmin):
    list_display = ["nome", "slug", "ordem", "ativo"]
    list_editable = ["ordem", "ativo"]
    prepopulated_fields = {"slug": ["nome"]}


@admin.register(Produto, site=miau_admin)
class ProdutoAdmin(GestaoMixin, admin.ModelAdmin):
    form = ProdutoAdminForm
    list_display = ["miniatura", "nome", "departamento", "preco_reais", "estoque", "condicao", "origem", "ativo", "destaque"]
    list_display_links = ["miniatura", "nome"]
    list_editable = ["estoque", "ativo", "destaque"]
    list_filter = ["departamento", "condicao", "origem", "ativo", "destaque"]
    search_fields = ["nome", "descricao", "fornecedor"]
    prepopulated_fields = {"slug": ["nome"]}
    fieldsets = [
        (None, {"fields": ["departamento", "nome", "slug", "descricao", "foto"]}),
        ("Preço e estoque", {"fields": ["preco", "preco_antigo", "estoque", "condicao", "ativo", "destaque"]}),
        ("Origem", {"fields": ["origem", "fornecedor"]}),
    ]

    @admin.display(description="foto")
    def miniatura(self, obj):
        if obj.foto:
            return format_html('<img src="{}" style="width:48px;height:48px;object-fit:cover;border-radius:6px">', obj.foto.url)
        return "—"

    @admin.display(description="preço", ordering="preco")
    def preco_reais(self, obj):
        return reais(obj.preco)


class ItemPedidoInline(GestaoMixin, admin.TabularInline):
    model = ItemPedido
    extra = 0
    can_delete = False
    readonly_fields = ["produto", "nome", "preco", "quantidade", "origem"]

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Pedido, site=miau_admin)
class PedidoAdmin(GestaoMixin, admin.ModelAdmin):
    list_display = ["numero", "criado", "cliente", "status", "entrega", "total_reais"]
    list_filter = ["status", "entrega"]
    search_fields = ["numero", "cliente__email", "cliente__first_name"]
    readonly_fields = ["numero", "cliente", "criado", "subtotal", "frete", "total", "checkout_key"]
    inlines = [ItemPedidoInline]
    actions = ["cancelar_pedidos"]

    @admin.action(description="Cancelar e devolver itens ao estoque")
    def cancelar_pedidos(self, request, queryset):
        cancelados = sum(pedido.cancelar(request.user) for pedido in queryset)
        self.message_user(request, f"{cancelados} pedido(s) cancelado(s) e itens devolvidos ao estoque.")

    def save_model(self, request, obj, form, change):
        if change and "status" in form.changed_data and obj.status == Pedido.Status.CANCELADO:
            obj.status = form.initial["status"]
            super().save_model(request, obj, form, change)
            obj.cancelar(request.user)  # cancelar pelo formulário também devolve o estoque
            return
        super().save_model(request, obj, form, change)

    def get_readonly_fields(self, request, obj=None):
        campos = list(self.readonly_fields)
        if obj and obj.status == Pedido.Status.CANCELADO:
            campos.append("status")  # reabrir exigiria baixar o estoque de novo
        return campos

    @admin.display(description="total", ordering="total")
    def total_reais(self, obj):
        return reais(obj.total)


@admin.register(Cliente, site=miau_admin)
class ClienteAdmin(GestaoMixin, admin.ModelAdmin):
    list_display = ["__str__", "telefone", "cidade", "uf"]
    search_fields = ["usuario__email", "usuario__first_name", "telefone"]
