from django import template
from django.conf import settings

from angelus.models import Membership, Tenant

register = template.Library()


@register.filter
def reais(cents):
    units, fraction = divmod(cents, 100)
    return f"R$ {units:,}".replace(",", ".") + f",{fraction:02d}"


@register.simple_tag
def angelus_social():
    """Endereços de login social (django-allauth), definidos em settings.ANGELUS_SOCIAL_LOGIN."""
    config = getattr(settings, "ANGELUS_SOCIAL_LOGIN", None) or {}
    return {"google": config.get("google", ""), "facebook": config.get("facebook", "")}


@register.simple_tag(takes_context=True)
def angelus_my_stores(context):
    """Lojas em que o usuário logado trabalha, para o menu do usuário."""
    user = getattr(context.get("request"), "user", None)
    if user is None or not user.is_authenticated:
        return []
    if user.is_superuser:
        return [{"tenant": tenant, "role": "manager"} for tenant in Tenant.objects.filter(active=True).order_by("name")[:20]]
    rows = Membership.objects.filter(user=user, tenant__active=True).select_related("tenant").order_by("tenant__name")[:20]
    return [{"tenant": row.tenant, "role": row.role} for row in rows]
