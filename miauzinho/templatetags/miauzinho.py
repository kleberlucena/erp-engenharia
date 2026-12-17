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
