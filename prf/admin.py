from django.contrib import admin

from .models import Estado, Midia, Post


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
