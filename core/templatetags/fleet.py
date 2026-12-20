import json

from django import template
from django.utils.html import format_html

from core.formatting import METHOD_LABEL, entity_label as _entity_label, format_duration, format_kes, format_nairobi

register = template.Library()


@register.filter
def kes(minor):
    return format_kes(minor)


@register.filter
def kes_abs(minor):
    return format_kes(abs(int(minor or 0)))


@register.filter
def nairobi(value):
    return format_nairobi(value)


@register.filter
def duration(delta):
    return format_duration(delta)


@register.filter
def neg_duration(delta):
    return format_duration(-delta)


@register.filter
def method_label(value):
    return METHOD_LABEL.get(value, value)


@register.filter
def entity_label(value):
    return _entity_label(value)


@register.filter
def underscores_to_spaces(value):
    return str(value).replace("_", " ")


@register.filter
def get_item(mapping, key):
    value = (mapping or {}).get(key)
    if value is None:
        return "—"
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


@register.filter
def pretty_json(value):
    return json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True)


@register.filter
def plural(n, word="day"):
    return f"{n} {word}" + ("" if n == 1 else "s")


@register.simple_tag
def time_left(s):
    """One-line description of where a hire stands (FR-T5), with a live countdown hook."""
    attrs = {
        "data-paid-until": s.paid_until.isoformat(),
        "data-grace-minutes": s.grace_minutes,
    }
    if s.state == "active":
        text, css = f"{format_duration(s.to_paid_until)} left", "num"
    elif s.state == "due_back":
        text, css = f"Due back, {format_duration(s.grace_left)} of grace left", "num text-amber"
    elif s.state == "overdue":
        text, css = f"Overdue by {format_duration(-s.to_paid_until)}", "num text-red"
    else:
        return s.state_label
    return format_html(
        '<span class="{} js-countdown" data-paid-until="{}" data-grace-minutes="{}">{}</span>',
        css,
        attrs["data-paid-until"],
        attrs["data-grace-minutes"],
        text,
    )


@register.inclusion_tag("partials/state_badge.html")
def state_badge(state, label=None):
    from rentals.hire_time import STATE_LABEL

    return {"state": state, "label": label or STATE_LABEL.get(state, state)}
