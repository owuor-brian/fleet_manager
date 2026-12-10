import json
import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from accounts.permissions import owner_required
from core.net import client_ip
from rentals.services import BusinessRuleError
from tracking import services
from tracking.adapters import gpsgo
from tracking.adapters.webhook import PayloadError, parse_standard_payload, verify_signature
from tracking.ingest import ingest_many
from tracking.models import Breach, Geofence

log = logging.getLogger(__name__)


def _active_fence():
    fence = Geofence.objects.filter(active=True).first()
    return fence, (fence.geojson if fence else None)


def _map_config():
    return {
        "tile_url": settings.TILE_URL,
        "tile_attribution": settings.TILE_ATTRIBUTION,
        "live_url": reverse("map_live"),
        "alerts_url": reverse("alerts"),
        "poll_ms": 5000,
    }


@owner_required
def map_page(request):
    fence, geojson = _active_fence()
    vehicles = services.live_vehicles()
    return render(
        request,
        "tracking/map.html",
        {
            "fence": fence,
            "vehicles": vehicles,
            "map_config": _map_config(),
            "map_initial": {"vehicles": vehicles, "geofence": geojson, "alerts": services.alert_count()},
        },
    )


@owner_required
@require_GET
def live_json(request):
    """Polled by the map every few seconds so markers move without a reload (FR-G5)."""
    _, geojson = _active_fence()
    return JsonResponse({"vehicles": services.live_vehicles(), "geofence": geojson, "alerts": services.alert_count()})


@owner_required
def geofence_page(request):
    fence, geojson = _active_fence()
    if request.method == "POST":
        name = request.POST.get("name", "")
        raw = request.POST.get("geojson", "")
        try:
            data = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            data = None
        if not data:
            messages.error(request, "Draw the boundary first, or import a GeoJSON file.")
        else:
            try:
                services.set_geofence(request.user, name, data)
            except BusinessRuleError as exc:
                messages.error(request, " ".join(exc.messages))
            else:
                messages.success(request, "Boundary saved. New positions are checked against it from now on.")
                return redirect("geofence")
    return render(
        request, "tracking/geofence.html", {"fence": fence, "geojson": geojson, "map_config": _map_config()}
    )


@owner_required
def alerts_page(request):
    show_all = request.GET.get("all") == "1"
    qs = Breach.objects.select_related("vehicle", "hire__client").prefetch_related("notifications")
    if not show_all:
        qs = services.badge_breaches().select_related("vehicle", "hire__client").prefetch_related("notifications")
    return render(request, "tracking/alerts.html", {"breaches": qs.order_by("-opened_at")[:100], "show_all": show_all})


@owner_required
@require_POST
def breach_acknowledge(request, pk):
    breach = get_object_or_404(Breach, pk=pk)
    try:
        services.acknowledge_breach(request.user, breach, request.POST.get("note", ""))
    except BusinessRuleError as exc:
        messages.error(request, " ".join(exc.messages))
    else:
        if breach.closed_at:
            messages.success(request, "Alert acknowledged.")
        else:
            messages.success(request, "Acknowledged. The red badge clears once the vehicle is back inside.")
    return redirect("alerts")


def _client_ip(request) -> str:
    return client_ip(request)


@csrf_exempt
@login_not_required
@require_POST
def gps_webhook(request):
    """Signed webhook in the standard format (FR-G2). Rejects unsigned calls."""
    allowed = settings.GPS_WEBHOOK_ALLOWED_IPS
    if allowed and _client_ip(request) not in allowed:
        return JsonResponse({"error": "Forbidden"}, status=403)
    if not settings.GPS_WEBHOOK_SECRET:
        return JsonResponse({"error": "Webhook is not configured"}, status=503)
    body = request.body
    if not verify_signature(body, request.headers.get("X-Signature"), settings.GPS_WEBHOOK_SECRET):
        return JsonResponse({"error": "Invalid signature"}, status=401)
    try:
        data = json.loads(body.decode("utf-8"))
        positions = parse_standard_payload(data)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({"error": "Invalid JSON"}, status=400)
    except PayloadError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    outcomes = ingest_many(positions)
    return JsonResponse({"received": len(positions), "outcomes": outcomes})


@csrf_exempt
@login_not_required
@require_POST
def gpsgo_webhook(request, token):
    """Placeholder for gps-go.com pushes, protected by a long URL token (FR-G2)."""
    import hmac

    expected = settings.GPSGO_WEBHOOK_TOKEN
    if not expected or len(expected) < 24 or not hmac.compare_digest(str(token), expected):
        return JsonResponse({"error": "Forbidden"}, status=403)
    try:
        positions = gpsgo.parse_push(request.body)
    except gpsgo.NotImplementedYet as exc:
        return JsonResponse({"error": str(exc)}, status=501)
    return JsonResponse({"received": len(positions), "outcomes": ingest_many(positions)})
