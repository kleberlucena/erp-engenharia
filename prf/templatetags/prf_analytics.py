from django import template

from .. import analytics

register = template.Library()
register.simple_tag(analytics.codigo, name="google_analytics")
register.simple_tag(analytics.codigo_corpo, name="google_analytics_corpo")
