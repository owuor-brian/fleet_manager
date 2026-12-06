"""Signed webhook in the app's own standard format.

Used by the GPS simulator, and by gps-go.com later if it can push positions.

    POST /gps/webhook/
    X-Signature: hex(HMAC-SHA256(raw body, GPS_WEBHOOK_SECRET))
    { "positions": [ { "provider", "device_id", "lat", "lon", "recorded_at",
                       "speed_kph"?, "course"?, "ignition"? } ] }
"""
from __future__ import annotations

import hashlib
import hmac
import math
from datetime import datetime

from django.utils.dateparse import parse_datetime

from tracking.ingest import PROVIDERS, PositionRecord

MAX_POSITIONS = 500
MIN_SECRET_LENGTH = 16


class PayloadError(ValueError):
    pass


def sign(body: bytes, secret: str) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def verify_signature(body: bytes, signature: str | None, secret: str) -> bool:
    if not signature or not secret or len(secret) < MIN_SECRET_LENGTH:
        return False
    return hmac.compare_digest(sign(body, secret), signature.strip().lower())


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _parse_time(value) -> datetime | None:
    if not isinstance(value, str):
        return None
    parsed = parse_datetime(value.replace("Z", "+00:00")) if value else None
    if parsed is None or parsed.tzinfo is None:
        return None
    return parsed


def parse_standard_payload(data) -> list[PositionRecord]:
    items = data.get("positions") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise PayloadError("Body must be { positions: [...] }")
    if len(items) > MAX_POSITIONS:
        raise PayloadError(f"At most {MAX_POSITIONS} positions per request")
    out = []
    for i, p in enumerate(items):
        if not isinstance(p, dict):
            raise PayloadError(f"positions[{i}] must be an object")
        if p.get("provider") not in PROVIDERS:
            raise PayloadError(f"positions[{i}].provider is invalid")
        if not p.get("device_id") or not isinstance(p.get("device_id"), (str, int)):
            raise PayloadError(f"positions[{i}].device_id is required")
        if not _number(p.get("lat")) or not _number(p.get("lon")):
            raise PayloadError(f"positions[{i}] lat/lon must be numbers")
        recorded = _parse_time(p.get("recorded_at"))
        if recorded is None:
            raise PayloadError(f"positions[{i}].recorded_at is not a date with a time zone")
        out.append(
            PositionRecord(
                provider=p["provider"],
                device_id=str(p["device_id"]),
                lat=float(p["lat"]),
                lon=float(p["lon"]),
                recorded_at=recorded,
                speed_kph=float(p["speed_kph"]) if _number(p.get("speed_kph")) else None,
                course=int(p["course"]) if _number(p.get("course")) else None,
                ignition=p["ignition"] if isinstance(p.get("ignition"), bool) else None,
            )
        )
    return out
