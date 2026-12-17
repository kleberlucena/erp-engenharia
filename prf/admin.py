from django.contrib import admin

from .models import Assinatura, Estado, Midia, Pagamento, Post, UsoAmostra


@admin.register(Estado)
class EstadoAdmin(admin.ModelAdmin):
    list_display = ("user", "atualizado")
    readonly_fields = ("atualizado",)


class MidiaInline(admin.TabularInline):
    model = Midia
    extra = 0
    fields = ("nome", "tipo", "tamanho", "arquivo")
    readonly_fields = ("tamanho",)


@admin.register(Post)
class PostAdmin(admin.ModelAdmin):
    list_display = ("titulo", "categoria", "data", "fixo", "autor")
    list_filter = ("categoria", "fixo")
    inlines = [MidiaInline]


@admin.register(Assinatura)
class AssinaturaAdmin(admin.ModelAdmin):
    list_display = ("user", "valido_ate", "atualizado")
    search_fields = ("user__username", "user__email")
    readonly_fields = ("atualizado",)


@admin.register(Pagamento)
class PagamentoAdmin(admin.ModelAdmin):
    list_display = ("criado", "user", "origem", "status", "valor", "dias", "creditado", "metodo", "mp_id")
    list_filter = ("origem", "status", "creditado")
    search_fields = ("user__username", "user__email", "mp_id", "referencia")
    readonly_fields = [f.name for f in Pagamento._meta.fields]  # histórico: não se edita, só consulta

    def has_add_permission(self, request):
        return False  # para liberar alguém na mão, use /prf/usuarios/ (fica registrado)


@admin.register(UsoAmostra)
class UsoAmostraAdmin(admin.ModelAdmin):
    list_display = ("dia", "user", "qtd")
    list_filter = ("dia",)
    search_fields = ("user__username",)

    @admin.display(description="questões")
    def qtd(self, obj):
        return len(obj.itens or [])
