"""gps-go.com adapter: placeholder.

gps-go.com (Shenzhen Chaowei Liankong Technology) publishes no API or webhook
documentation. Before this can be written, the vendor or reseller must supply:
  1. API base URL and authentication method.
  2. Whether positions can be pushed to a URL (webhook), and how it is signed.
  3. Position fields, time format and units, and the coordinate system
     (WGS-84 expected outside China; confirm by parking at a known spot).
  4. Rate limits and the fastest allowed polling interval.
  5. A test account or a sample response.

If gps-go.com can push to a URL, either point it at /gps/webhook/ in the
standard format (see webhook.py), or implement parse_push() here and it will
be served at /gps/gpsgo/<GPSGO_WEBHOOK_TOKEN>/. If it is pull-only, add a
poll() like protrack.poll() and call it from the poll_gps command.
"""
from __future__ import annotations

from tracking.ingest import PositionRecord

CONFIGURED = False


class NotImplementedYet(Exception):
    pass


def parse_push(body: bytes) -> list[PositionRecord]:
    raise NotImplementedYet("The gps-go.com adapter is waiting on vendor API documentation.")
