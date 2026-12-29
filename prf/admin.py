from django.contrib import admin

from .models import Assinatura, Estado, Lote, Midia, Pagamento, Plano, Post, Questao, UsoAmostra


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


@admin.register(Plano)
class PlanoAdmin(admin.ModelAdmin):
    list_display = ("preco", "dias", "por", "atualizado")

    def has_add_permission(self, request):  # muda-se em /prf/usuarios/
        return False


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


@admin.register(Lote)
class LoteAdmin(admin.ModelAdmin):
    list_display = ("nome", "origem", "fonte", "criado", "por")
    search_fields = ("nome", "fonte")


@admin.register(Questao)
class QuestaoAdmin(admin.ModelAdmin):
    list_display = ("q", "g", "lote", "origem")
    list_filter = ("g", "origem")
    list_select_related = ("lote",)
    search_fields = ("q", "why", "fi", "lote__nome")
    readonly_fields = ("chave", "marca", "q")  # o enunciado define o id: para trocar, apague e importe de novo
    raw_id_fields = ("lote",)

    def has_add_permission(self, request):
        return False  # questões entram pelo app: Questões > Importar lote
