"""Shared form helpers used by every MARANIA 360 module."""
import re
from datetime import time

from django import forms
from django.core.exceptions import ValidationError


class StyledFormMixin:
    """Apply consistent CSS classes to all widgets so templates stay simple."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            widget = field.widget
            existing = widget.attrs.get("class", "")
            if isinstance(widget, forms.CheckboxInput):
                css = "form-check-input"
            elif isinstance(widget, forms.Select):
                css = "form-select"
            else:
                css = "form-control"
            widget.attrs["class"] = f"{existing} {css}".strip()
            if isinstance(widget, forms.Textarea):
                widget.attrs.setdefault("rows", 3)
            if isinstance(widget, forms.DateInput):
                widget.attrs.setdefault("placeholder", "YYYY-MM-DD")
            field.widget.attrs.setdefault("data-field", name)


def date_widget():
    return forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


def time_widget():
    return forms.TimeInput(attrs={"type": "time"}, format="%H:%M")


def datetime_widget():
    return forms.DateTimeInput(
        attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"
    )


class DateRangeForm(forms.Form):
    """Small reusable GET filter form (kept for completeness / future API use)."""

    date_from = forms.DateField(required=False, widget=date_widget())
    date_to = forms.DateField(required=False, widget=date_widget())


TIME_OPTIONS = [f"{hour:02d}:{minute:02d}" for hour in range(6, 22) for minute in (0, 30)]

TIME_ENTRY_PATTERN = re.compile(r"^(\d{1,2})(?:[:.h]?(\d{2}))?(?:([ap])\.?m?\.?)?$")


def parse_flexible_time(value):
    """Parse typed times: 9, 930, 0930, 9:30, 9.30, 2pm, 2.30pm, 1430."""
    text = re.sub(r"\s+", "", str(value)).lower()
    match = TIME_ENTRY_PATTERN.match(text)
    if not match:
        raise ValidationError("Enter a time such as 09:00, 0930, 9 or 2pm.")
    hour = int(match.group(1))
    minute = int(match.group(2) or 0)
    meridiem = match.group(3)
    if meridiem:
        if not 1 <= hour <= 12:
            raise ValidationError("Use an hour from 1 to 12 when entering am or pm.")
        if meridiem == "p" and hour < 12:
            hour += 12
        if meridiem == "a" and hour == 12:
            hour = 0
    if hour > 23 or minute > 59:
        raise ValidationError("Enter a valid time between 00:00 and 23:59.")
    return time(hour, minute)


class FlexibleTimeField(forms.TimeField):
    """Time field that accepts quick typed values as well as HH:MM."""

    def to_python(self, value):
        if value in self.empty_values:
            return None
        if isinstance(value, time):
            return value
        return parse_flexible_time(value)


class TimeTextInput(forms.TimeInput):
    """Text box that shows and accepts times as HH:MM (no seconds)."""

    input_type = "text"


def time_entry_widget():
    return TimeTextInput(
        attrs={
            "inputmode": "numeric",
            "placeholder": "HH:MM",
            "autocomplete": "off",
            "maxlength": "5",
            "list": "timeOptions",
            "data-time-input": "1",
        },
        format="%H:%M",
    )
