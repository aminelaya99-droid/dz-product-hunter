from django import template
from django.utils.html import format_html

register = template.Library()


@register.filter
def da(value):
    return format_html('<bdi class="num">{}</bdi> دج', f"{round(value):,}")


@register.filter
def usd(value):
    return format_html('<bdi class="num">${}</bdi>', f"{value:.2f}")


@register.filter
def pct(value):
    return format_html('<bdi class="num">{}%</bdi>', round(value))
