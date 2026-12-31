from decimal import Decimal

from django import template

register = template.Library()


@register.filter
def is_number(value):
    return isinstance(value, (int, float, Decimal)) and not isinstance(value, bool)


@register.filter
def cell(value):
    """Format report values for HTML/PDF display."""
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            return f"{int(value):,}"
        return f"{value:,.2f}"
    if isinstance(value, float):
        return f"{value:,.2f}"
    text = str(value)
    return text if text != "" else "—"
