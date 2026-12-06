import hmac
import json

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.db import transaction
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from accounts.permissions import owner_required
from notifications.models import PushSubscription
from notifications.queue import apply_delivery_report


def _json_body(request):
    try:
        return json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None


@owner_required
@require_POST
def push_subscribe(request):
    """Save this browser for owner alerts. CSRF-protected (token sent in a header)."""
    data = _json_body(request) or {}
    endpoint = data.get("endpoint")
    keys = data.get("keys") or {}
    if not isinstance(endpoint, str) or not endpoint.startswith("https://") or len(endpoint) > 1000:
        return JsonResponse({"error": "Invalid subscription"}, status=400)
    if not isinstance(keys.get("p256dh"), str) or not isinstance(keys.get("auth"), str):
        return JsonResponse({"error": "Invalid subscription keys"}, status=400)
    with transaction.atomic():
        existing = PushSubscription.objects.select_for_update().filter(endpoint=endpoint).first()
        if existing and existing.user_id != request.user.pk:
            existing.delete()  # the browser now belongs to whoever signed in on it
            existing = None
        if existing:
            existing.p256dh, existing.auth = keys["p256dh"][:200], keys["auth"][:100]
            existing.save()
        else:
            PushSubscription.objects.create(
                user=request.user, endpoint=endpoint, p256dh=keys["p256dh"][:200], auth=keys["auth"][:100]
            )
    return JsonResponse({"ok": True})


@require_POST
def push_unsubscribe(request):
    data = _json_body(request) or {}
    endpoint = data.get("endpoint")
    deleted = 0
    if isinstance(endpoint, str):
        # Only ever the caller's own subscriptions.
        deleted, _ = PushSubscription.objects.filter(user=request.user, endpoint=endpoint).delete()
    return JsonResponse({"ok": True, "deleted": deleted})


@csrf_exempt
@login_not_required
@require_POST
def delivery_report(request):
    """Africa's Talking delivery reports: POST /notifications/dlr/?secret=<AT_DLR_SECRET>."""
    secret = settings.AT_DLR_SECRET
    given = request.GET.get("secret", "")
    if len(secret) < 16 or not hmac.compare_digest(given, secret):
        return JsonResponse({"error": "Forbidden"}, status=403)
    provider_id = request.POST.get("id", "")
    if not provider_id:
        return JsonResponse({"error": "Missing id"}, status=400)
    updated = apply_delivery_report(provider_id, request.POST.get("status", ""), request.POST.get("failureReason", ""))
    return JsonResponse({"ok": True, "updated": updated})
