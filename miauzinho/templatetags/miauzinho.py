from django import template

from angelus.templatetags.angelus_money import reais

from ..carrinho import Carrinho
from ..models import Departamento

register = template.Library()
register.filter("reais", reais)


@register.simple_tag
def miau_departamentos():
    return list(Departamento.objects.filter(ativo=True))


@register.simple_tag(takes_context=True)
def miau_carrinho_qtd(context):
    request = context.get("request")
    return Carrinho(request).quantidade if request is not None else 0


@register.simple_tag(takes_context=True)
def miau_pode_gerir(context):
    from ..admin import pode_gerir
    request = context.get("request")
    return request is not None and pode_gerir(request.user)


@register.filter
def centavos_reais(centavos):
    """2590 -> '25,90' (para campos de formulário)."""
    reais, resto = divmod(int(centavos or 0), 100)
    return f"{reais},{resto:02d}"


@register.filter
def miau_opcoes(texto):
    """'a:A,b:B' -> [('a','A'), ('b','B')] para montar selects simples no template."""
    return [tuple(par.split(":", 1)) for par in texto.split(",")]


@register.filter
def get_item(dicionario, chave):
    return dicionario.get(chave) if hasattr(dicionario, "get") else None


@register.simple_tag
def url_com(request, **mudancas):
    """Querystring atual com alguns parâmetros trocados (para paginação que mantém os filtros)."""
    params = request.GET.copy()
    for chave, valor in mudancas.items():
        params[chave] = valor
    return params.urlencode()
