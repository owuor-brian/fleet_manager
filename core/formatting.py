"""Money, phone, reference and time helpers for Kenya. Money is integer KES cents."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from django.utils import timezone

MINUS = "−"

_KES_RE = re.compile(r"^\d+(\.\d{1,2})?$")
_PHONE_RE = re.compile(r"^\+254[17]\d{8}$")
_MPESA_RE = re.compile(r"^[A-Z0-9]{10}$")


def format_kes(minor: int | None) -> str:
    if minor is None:
        return "—"
    minor = int(minor)
    sign = MINUS if minor < 0 else ""
    whole, cents = divmod(abs(minor), 100)
    text = f"{whole:,}" + (f".{cents:02d}" if cents else "")
    return f"{sign}KES {text}"


def parse_kes(value: str | None) -> int | None:
    """'4,000' or '4000.50' -> 400050. None when not a positive amount."""
    if value is None:
        return None
    clean = re.sub(r"[,\s]", "", str(value))
    clean = re.sub(r"^KES", "", clean, flags=re.IGNORECASE)
    if not _KES_RE.match(clean):
        return None
    whole, _, frac = clean.partition(".")
    minor = int(whole) * 100 + int(frac.ljust(2, "0") or 0)
    return minor if 0 < minor < 2**63 else None


def normalise_kenyan_phone(value: str | None) -> str | None:
    """Accepts 0712345678, 712345678, 254712345678, +254 712 345 678 and 01xx numbers."""
    if not value:
        return None
    digits = re.sub(r"[\s\-()]", "", value).lstrip("+")
    if re.fullmatch(r"254[17]\d{8}", digits):
        local = digits[3:]
    elif re.fullmatch(r"0[17]\d{8}", digits):
        local = digits[1:]
    elif re.fullmatch(r"[17]\d{8}", digits):
        local = digits
    else:
        return None
    return f"+254{local}"


def is_kenyan_phone(value: str | None) -> bool:
    return bool(value and _PHONE_RE.match(value))


def normalise_reference(value: str | None) -> str:
    return re.sub(r"\s+", "", (value or "").strip()).upper()


def is_valid_mpesa_code(value: str | None) -> bool:
    """M-Pesa transaction codes are 10 letters and digits, e.g. QGH7K2LM9P."""
    return bool(_MPESA_RE.match(normalise_reference(value)))


def format_nairobi(value: datetime | None) -> str:
    if not value:
        return "—"
    return timezone.localtime(value).strftime("%d %b %Y, %H:%M")


# The audit log stores table names. People read these, so give them words.
AUDIT_ENTITY_LABEL = {
    "payments": "Payment",
    "hires": "Hire",
    "vehicles": "Vehicle",
    "vehicle_rates": "Daily rate",
    "clients": "Client",
    "breaches": "Boundary alert",
    "notifications": "Alert sent",
    "geofences": "City boundary",
    "users": "Person",
    "app_settings": "Settings",
    "message_templates": "Alert message",
}
AUDIT_ENTITY_PLURAL = {
    "payments": "Payments",
    "hires": "Hires",
    "vehicles": "Vehicles",
    "vehicle_rates": "Daily rates",
    "clients": "Clients",
    "breaches": "Boundary alerts",
    "notifications": "Alerts sent",
    "geofences": "City boundary",
    "users": "People",
    "app_settings": "Settings",
    "message_templates": "Alert messages",
}


def entity_label(key: str) -> str:
    return AUDIT_ENTITY_LABEL.get(key, str(key).replace("_", " "))


def nairobi_midnight(now: datetime | None = None) -> datetime:
    local = timezone.localtime(now or timezone.now())
    return local.replace(hour=0, minute=0, second=0, microsecond=0)


def format_duration(delta: timedelta) -> str:
    """'2 d 5 h', '5 h 20 m', '12 m'; negative values get a leading minus."""
    seconds = delta.total_seconds()
    sign = MINUS if seconds < 0 else ""
    mins = int(abs(seconds) // 60)
    days, mins = divmod(mins, 1440)
    hours, mins = divmod(mins, 60)
    if days > 0:
        return f"{sign}{days} d {hours} h"
    if hours > 0:
        return f"{sign}{hours} h {mins} m"
    return f"{sign}{mins} m"


METHOD_LABEL = {
    "mpesa": "M-Pesa",
    "airtel_money": "Airtel Money",
    "bank_transfer": "Bank transfer",
}
