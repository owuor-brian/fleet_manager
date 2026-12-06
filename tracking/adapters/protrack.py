"""Protrack open API adapter (https://www.protrack365.com/api.html).

Pull-only, so positions are polled (FR-G1, FR-G4).
  Login:  GET /api/authorization?time&account&signature
          signature = md5(md5(password) + time). The token lasts 2 h and a new
          login invalidates the old one, so the token is cached in the database.
  Latest: GET /api/track?access_token&imeis  (at most 100 IMEIs per call)
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from datetime import datetime, timezone as dt_timezone

import requests
from django.conf import settings

from tracking.ingest import PositionRecord

TOKEN_ERRORS = {10002, 10003, 10010, 10011, 10012}
MAX_IMEIS = 100
REFRESH_MARGIN_S = 300
TOKEN_KEY = "protrack_token"


class ProtrackError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(f"Protrack error {code}: {message or 'no message'}")
        self.code = code


@dataclass
class ProtrackConfig:
    base_url: str
    account: str
    password: str


def config_from_settings() -> ProtrackConfig | None:
    if not settings.PROTRACK_ACCOUNT or not settings.PROTRACK_PASSWORD:
        return None
    return ProtrackConfig(settings.PROTRACK_BASE_URL, settings.PROTRACK_ACCOUNT, settings.PROTRACK_PASSWORD)


def _md5(text: str) -> str:
    return hashlib.md5(text.encode(), usedforsecurity=False).hexdigest()


def signature(password: str, unix_seconds: int) -> str:
    return _md5(_md5(password) + str(unix_seconds))


def token_is_usable(token: dict | None, now_s: int) -> bool:
    return bool(token and token.get("access_token") and token.get("expires_at", 0) - REFRESH_MARGIN_S > now_s)


def _call(session, url: str, params: dict) -> dict:
    res = session.get(url, params=params, headers={"Accept": "application/json"}, timeout=20)
    if res.status_code >= 400:
        raise ProtrackError(-1, f"HTTP {res.status_code}")
    data = res.json()
    if not isinstance(data, dict) or data.get("code") != 0:
        code = data.get("code", -1) if isinstance(data, dict) else -1
        raise ProtrackError(int(code), str(data.get("message", "") if isinstance(data, dict) else ""))
    return data


def login(cfg: ProtrackConfig, now_s: int, session=requests) -> dict:
    data = _call(
        session,
        cfg.base_url.rstrip("/") + "/api/authorization",
        {"time": now_s, "account": cfg.account, "signature": signature(cfg.password, now_s)},
    )
    record = data.get("record") or {}
    token = record.get("access_token")
    if not token:
        raise ProtrackError(-1, "Login response had no access_token")
    return {"access_token": str(token), "expires_at": now_s + int(record.get("expires_in") or 7200)}


def _to_dt(value) -> datetime | None:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    if n <= 0:
        return None
    if n > 1e12:  # milliseconds, defensively
        n /= 1000
    return datetime.fromtimestamp(n, tz=dt_timezone.utc)


def _num(value) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_track_record(r) -> PositionRecord | None:
    if not isinstance(r, dict) or not r.get("imei"):
        return None
    if str(r.get("datastatus")) == "1":  # never online: no real position yet
        return None
    recorded = _to_dt(r.get("gpstime"))
    lat, lon = _num(r.get("latitude")), _num(r.get("longitude"))
    if recorded is None or lat is None or lon is None or (lat == 0 and lon == 0):
        return None
    acc = str(r.get("accstatus"))
    course = _num(r.get("course"))
    return PositionRecord(
        provider="protrack",
        device_id=str(r["imei"]),
        lat=lat,
        lon=lon,
        recorded_at=recorded,
        speed_kph=_num(r.get("speed")),
        course=int(course) if course is not None else None,
        ignition=True if acc == "1" else False if acc == "0" else None,
    )


def latest(cfg: ProtrackConfig, token: dict, imeis: list[str], session=requests) -> list[PositionRecord]:
    out = []
    for i in range(0, len(imeis), MAX_IMEIS):
        data = _call(
            session,
            cfg.base_url.rstrip("/") + "/api/track",
            {"access_token": token["access_token"], "imeis": ",".join(imeis[i : i + MAX_IMEIS])},
        )
        for r in data.get("record") or []:
            p = parse_track_record(r)
            if p:
                out.append(p)
    return out


def poll(session=requests) -> tuple[list[PositionRecord], str | None]:
    """Fetch the latest point for every Protrack vehicle. Returns (positions, note)."""
    from rentals.models import Vehicle, VehicleStatus
    from tracking.models import IntegrationState

    cfg = config_from_settings()
    if cfg is None:
        return [], "Protrack not configured"
    imeis = list(
        Vehicle.objects.filter(gps_provider="protrack")
        .exclude(status=VehicleStatus.ARCHIVED)
        .values_list("gps_device_id", flat=True)
    )
    if not imeis:
        return [], "No Protrack vehicles"

    def fresh() -> dict:
        tok = login(cfg, int(time.time()), session)
        IntegrationState.objects.update_or_create(key=TOKEN_KEY, defaults={"value": tok})
        return tok

    stored = IntegrationState.objects.filter(key=TOKEN_KEY).first()
    token = stored.value if stored else None
    if not token_is_usable(token, int(time.time())):
        token = fresh()
    try:
        return latest(cfg, token, imeis, session), None
    except ProtrackError as exc:
        # A token can be invalidated early (e.g. a login elsewhere). Retry once.
        if exc.code in TOKEN_ERRORS:
            return latest(cfg, fresh(), imeis, session), None
        raise
