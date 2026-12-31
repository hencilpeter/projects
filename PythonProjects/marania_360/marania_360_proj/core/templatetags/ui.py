import json

from django import template
from django.http import QueryDict

register = template.Library()


@register.filter
def pretty(value):
    """Pretty-print JSON/dict data for the audit log."""
    try:
        return json.dumps(value, indent=2, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return str(value)


@register.simple_tag(takes_context=True)
def query_transform(context, **kwargs):
    """Return the current query string with the given keys replaced/removed."""
    request = context.get("request")
    query = request.GET.copy() if request is not None else QueryDict(mutable=True)
    for key, value in kwargs.items():
        if value is None:
            query.pop(key, None)
        else:
            query[key] = value
    return query.urlencode()
