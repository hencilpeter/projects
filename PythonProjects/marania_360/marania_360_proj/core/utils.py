"""Small shared helpers for date filtering and pagination."""
from datetime import date, datetime, timedelta

from django.conf import settings
from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator
from django.utils import timezone


def parse_date(value):
    """Parse an ISO date (YYYY-MM-DD) from a GET parameter; return None if invalid."""
    if not value:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except (TypeError, ValueError):
        return None


def get_date_range(request, default_month=False, default_days=30):
    """Return (date_from, date_to) for list/report filters.

    On first load (no ``filtered`` marker in the query string) a sensible
    default range is returned. Once the user submits the filter form, blank
    values are respected as "no bound". ``date_from``/``date_to`` can also be
    passed directly for programmatic callers.
    """
    today = timezone.localdate()
    if "filtered" in request.GET or "date_from" in request.GET or "date_to" in request.GET:
        return (
            parse_date(request.GET.get("date_from")),
            parse_date(request.GET.get("date_to")),
        )
    if default_month:
        return today.replace(day=1), today
    if default_days:
        return today - timedelta(days=default_days - 1), today
    return None, None


def paginate_queryset(queryset, request, per_page=None):
    per_page = per_page or getattr(settings, "PAGE_SIZE", 15)
    paginator = Paginator(queryset, per_page)
    page_number = request.GET.get("page")
    try:
        return paginator.page(page_number)
    except PageNotAnInteger:
        return paginator.page(1)
    except EmptyPage:
        return paginator.page(paginator.num_pages)


def month_bounds(day=None):
    day = day or timezone.localdate()
    start = day.replace(day=1)
    if start.month == 12:
        end = start.replace(year=start.year + 1, month=1, day=1)
    else:
        end = start.replace(month=start.month + 1, day=1)
    return start, end
