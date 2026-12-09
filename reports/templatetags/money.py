from decimal import Decimal

from django import template

register = template.Library()


@register.filter
def money(cents):
    return f"${Decimal(cents).scaleb(-2):,.2f}"
