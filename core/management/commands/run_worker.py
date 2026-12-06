import time
from datetime import datetime, timedelta, timezone

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from core.tasks import poll_gps, purge_positions, send_notifications


class Command(BaseCommand):
    help = (
        "Run the scheduled jobs in a loop: poll Protrack every 30 s, send queued "
        "messages every minute, purge old positions daily. Run it as a second process "
        "next to the web server (see Procfile)."
    )

    def add_arguments(self, parser):
        parser.add_argument("--poll-seconds", type=int, default=30)
        parser.add_argument("--once", action="store_true", help="Run each job once and exit.")

    def handle(self, *args, poll_seconds, once, **options):
        last_send = datetime.min.replace(tzinfo=timezone.utc)
        last_purge = datetime.min.replace(tzinfo=timezone.utc)
        while True:
            close_old_connections()
            now = datetime.now(timezone.utc)
            self._run("poll-gps", poll_gps)
            if once or now - last_send >= timedelta(minutes=1):
                self._run("send-notifications", send_notifications)
                last_send = now
            if once or now - last_purge >= timedelta(days=1):
                self._run("purge-positions", purge_positions)
                last_purge = now
            if once:
                return
            time.sleep(max(poll_seconds, 10))

    def _run(self, name, fn):
        try:
            result = fn()
            self.stdout.write(f"{datetime.now():%H:%M:%S} {name}: {result}")
        except Exception as exc:  # noqa: BLE001 - keep the worker alive
            self.stderr.write(f"{datetime.now():%H:%M:%S} {name} failed: {exc}")
