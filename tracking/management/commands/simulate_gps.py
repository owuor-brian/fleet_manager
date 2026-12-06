"""Drive fake trackers so the whole pipeline can be watched: live marker,
geofence breach, alert queue, red badge. TESTING ONLY (needs ALLOW_DEMO_DATA).

  manage.py simulate_gps --demo-fleet               move the sample fleet (demo_data seed)
  manage.py simulate_gps --device SIM-001           one vehicle out past the boundary and back
  manage.py simulate_gps --device SIM-001 --url https://host/gps/webhook/
                                                    the same, through the signed webhook
"""
import json
import math
import random
import time

import requests
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from core.demo import DEMO_ROUTES
from tracking.adapters.webhook import sign
from tracking.ingest import PositionRecord, ingest_many

SINGLE_ROUTE_OUT = [
    (-1.2864, 36.8172), (-1.2600, 36.8400), (-1.2300, 36.8700), (-1.2100, 36.8900),
    (-1.1800, 36.9200), (-1.1500, 36.9500), (-1.1200, 36.9700), (-1.0900, 36.9900), (-1.0700, 37.0000),
]


def _at(points, period, offset, seconds):
    n = len(points)
    t = (((seconds + offset) % period) / period) * n
    i = math.floor(t)
    f = t - i
    a, b = points[i % n], points[(i + 1) % n]
    return (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f), a != b


class Command(BaseCommand):
    help = "TESTING ONLY: simulate GPS trackers (requires ALLOW_DEMO_DATA=true)."

    def add_arguments(self, parser):
        parser.add_argument("--demo-fleet", action="store_true")
        parser.add_argument("--device")
        parser.add_argument("--provider", default="protrack", choices=["protrack", "gpsgo"])
        parser.add_argument("--interval", type=float, default=5.0)
        parser.add_argument("--url", help="POST to this webhook URL instead of ingesting directly.")
        parser.add_argument("--steps", type=int, default=0, help="Stop after this many steps (0 = run until stopped).")

    def handle(self, *args, demo_fleet, device, provider, interval, url, steps, **options):
        if not settings.ALLOW_DEMO_DATA:
            raise CommandError("The simulator is for test deployments only. Set ALLOW_DEMO_DATA=true to use it.")
        if not demo_fleet and not device:
            raise CommandError("Give --demo-fleet or --device <id>.")
        if url and not settings.GPS_WEBHOOK_SECRET:
            raise CommandError("Set GPS_WEBHOOK_SECRET to sign webhook calls.")
        route = SINGLE_ROUTE_OUT + [SINGLE_ROUTE_OUT[-1]] * 6 + list(reversed(SINGLE_ROUTE_OUT))
        started = time.time()
        step = 0
        while not steps or step < steps:
            now = timezone.now()
            records = []
            if demo_fleet:
                for dev, period, offset, speed, points in DEMO_ROUTES:
                    (lat, lon), moving = _at(points, period, offset, time.time() - started)
                    records.append(PositionRecord("protrack", dev, lat, lon, now, speed if moving else 0, None, moving))
            if device:
                lat, lon = route[step % len(route)]
                records.append(
                    PositionRecord(
                        provider, device,
                        lat + (random.random() - 0.5) * 0.0002, lon + (random.random() - 0.5) * 0.0002,
                        now, round(30 + random.random() * 40), None, True,
                    )
                )
            if url:
                body = json.dumps({"positions": [
                    {"provider": r.provider, "device_id": r.device_id, "lat": r.lat, "lon": r.lon,
                     "recorded_at": r.recorded_at.isoformat(), "speed_kph": r.speed_kph, "ignition": r.ignition}
                    for r in records
                ]}).encode()
                res = requests.post(
                    url, data=body, timeout=20,
                    headers={"Content-Type": "application/json", "X-Signature": sign(body, settings.GPS_WEBHOOK_SECRET)},
                )
                self.stdout.write(f"{step + 1}: {res.status_code} {res.text[:200]}")
            else:
                self.stdout.write(f"{step + 1}: {ingest_many(records)}")
            step += 1
            time.sleep(max(interval, 0.5))
