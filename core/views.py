import csv
import hashlib
import hmac
import json
import logging
import os
from datetime import timedelta
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.core.paginator import Paginator
from django.db.models import Sum
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.templatetags.static import static
from django.utils import timezone
from django.views.decorators.cache import cache_control
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from accounts.forms import MyPhoneForm
from accounts.models import User
from accounts.permissions import owner_required
from core.formatting import nairobi_midnight
from core.forms import AppSettingsForm, AuditFilterForm, ReportFilterForm, TemplateForm
from core.models import AppSettings, AuditLog, MessageTemplate
from core.reports import build_report, period_bounds
from notifications import senders
from rentals.models import Client, Hire, Payment, Vehicle, VehicleStatus
from rentals.services import hires_with_summaries

log = logging.getLogger(__name__)


def dashboard(request):
    now = timezone.now()
    rows = hires_with_summaries(Hire.objects.open(), now=now)
    counts = {"active": 0, "due_back": 0, "overdue": 0}
    for _, s in rows:
        counts[s.state] = counts.get(s.state, 0) + 1
    attention = sorted([r for r in rows if r[1].state != "active"], key=lambda r: r[1].paid_until)
    vehicles = Vehicle.objects.exclude(status=VehicleStatus.ARCHIVED)
    ctx = {
        "on_hire": vehicles.filter(status=VehicleStatus.ON_HIRE).count(),
        "available": vehicles.filter(status=VehicleStatus.AVAILABLE).count(),
        "open_hires": len(rows),
        "due_back": counts["due_back"],
        "overdue": counts["overdue"],
        "paid_today": Payment.objects.filter(received_at__gte=nairobi_midnight(now)).aggregate(t=Sum("amount_minor"))["t"]
        or 0,
        "clients": Client.objects.count(),
        "attention": attention,
        "out_now": [r for r in rows if r[1].state == "active"],
    }
    fleet_total = vehicles.count()
    open_hires = len(rows)

    def pct(part, whole):
        return round(100 * part / whole) if whole else 0

    ctx.update(
        {
            "fleet_total": fleet_total,
            "on_hire_pct": pct(ctx["on_hire"], fleet_total),
            "available_pct": pct(ctx["available"], fleet_total),
            "due_back_pct": pct(ctx["due_back"], open_hires),
            "overdue_pct": pct(ctx["overdue"], open_hires),
        }
    )
    if request.user.is_owner:
        from tracking.models import VehicleGeoState
        from tracking.services import alert_count

        cfg = AppSettings.load()
        recent = now - timedelta(minutes=cfg.stale_after_minutes)
        tracked = vehicles.filter(gps_device_id__isnull=False)
        reporting = VehicleGeoState.objects.filter(vehicle__in=tracked, recorded_at__gte=recent).count()
        ctx.update(
            {
                "alerts": alert_count(),
                "gps_active": reporting,
                "stale": tracked.count() - reporting if tracked.exists() else 0,
            }
        )
    return render(request, "core/dashboard.html", ctx)


@owner_required
def reports(request):
    today = timezone.localdate()
    data = request.GET if request.GET.get("date_from") else {"date_from": today - timedelta(days=29), "date_to": today}
    form = ReportFilterForm(data)
    report, csv_query = None, ""
    if form.is_valid():
        d1, d2 = form.cleaned_data["date_from"], form.cleaned_data["date_to"]
        report = build_report(d1, d2)
        if request.GET.get("format") == "csv":
            return _report_csv(report, form)
        csv_query = urlencode({"date_from": d1.isoformat(), "date_to": d2.isoformat(), "format": "csv"})
    return render(request, "core/reports.html", {"form": form, "report": report, "csv_query": csv_query})


def _report_csv(report, form) -> HttpResponse:
    d1, d2 = form.cleaned_data["date_from"], form.cleaned_data["date_to"]
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="fleet-report-{d1}-to-{d2}.csv"'
    writer = csv.writer(response)
    writer.writerow(["Plate", "Vehicle", "Revenue (KES)", "Hires started", "Days charged", "Hours on hire", "Utilisation %", "Boundary breaches"])
    for r in report.rows:
        writer.writerow(
            [
                _csv_safe(r.vehicle.plate),
                _csv_safe(f"{r.vehicle.make} {r.vehicle.model}"),
                f"{r.revenue_minor / 100:.2f}",
                r.hires_started,
                r.days_charged,
                r.hours_on_hire,
                r.utilisation_pct,
                r.breaches,
            ]
        )
    return response


def _csv_safe(text: str) -> str:
    """Stop spreadsheet formula injection from user-entered text."""
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


@owner_required
def settings_page(request):
    app_settings = AppSettings.load()
    MessageTemplate.ensure_defaults()
    general = AppSettingsForm(instance=app_settings, prefix="general")
    phone_form = MyPhoneForm(instance=request.user, prefix="me")
    if request.method == "POST":
        section = request.POST.get("section")
        if section == "general":
            general = AppSettingsForm(request.POST, instance=app_settings, prefix="general")
            if general.is_valid():
                general.save()
                messages.success(request, "Settings saved.")
                return redirect("settings")
        elif section == "phone":
            phone_form = MyPhoneForm(request.POST, instance=request.user, prefix="me")
            if phone_form.is_valid():
                phone_form.save()
                messages.success(request, "Phone saved.")
                return redirect("settings")
        elif section == "template":
            tpl = MessageTemplate.objects.filter(pk=request.POST.get("key")).first()
            form = TemplateForm(request.POST, instance=tpl) if tpl else None
            if form and form.is_valid():
                form.save()
                messages.success(request, "Message saved.")
            else:
                messages.error(request, "Messages must be 1 to 480 characters.")
            return redirect("settings")
    templates = [(t, TemplateForm(instance=t, prefix=t.key)) for t in MessageTemplate.objects.all()]
    return render(
        request,
        "core/settings.html",
        {
            "general": general,
            "phone_form": phone_form,
            "templates": templates,
            "push_configured": bool(settings.VAPID_PUBLIC_KEY),
            "sms_configured": senders.sms_configured(),
            "has_push_device": request.user.push_subscriptions.exists(),
        },
    )


@owner_required
def audit_log(request):
    form = AuditFilterForm(request.GET or None)
    qs = AuditLog.objects.all()
    if form.is_valid():
        d = form.cleaned_data
        if d["entity"]:
            qs = qs.filter(entity=d["entity"])
        if d["actor"] == "system":
            qs = qs.filter(actor_kind="system")
        elif d["actor"]:
            qs = qs.filter(actor_id=d["actor"])
        if d["date_from"]:
            qs = qs.filter(at__gte=period_bounds(d["date_from"], d["date_from"])[0])
        if d["date_to"]:
            qs = qs.filter(at__lt=period_bounds(d["date_to"], d["date_to"])[1])
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    names = {u.pk: str(u) for u in User.objects.all()}
    entries = [(e, names.get(e.actor_id, "Unknown user") if e.actor_kind == "user" else "System") for e in page]
    query = request.GET.copy()
    query.pop("page", None)
    return render(
        request, "core/audit.html", {"form": form, "page": page, "entries": entries, "query": query.urlencode()}
    )


# ---------------------------------------------------------------------------
# PWA: manifest, service worker, offline page. Public, contain no data.
# ---------------------------------------------------------------------------
@login_not_required
@require_GET
@cache_control(max_age=3600, public=True)
def manifest(request):
    data = {
        "name": "Fleet Manager",
        "short_name": "Fleet",
        "description": "Vehicles, hires, payments and live tracking",
        "theme_color": "#0b2545",
        "background_color": "#f1f4f9",
        "display": "standalone",
        "orientation": "portrait",
        "start_url": "/",
        "scope": "/",
        "icons": [
            {"src": static("icons/icon-192.png"), "sizes": "192x192", "type": "image/png"},
            {"src": static("icons/icon-512.png"), "sizes": "512x512", "type": "image/png"},
            {"src": static("icons/icon-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
    }
    response = JsonResponse(data)
    response["Content-Type"] = "application/manifest+json"
    return response


SHELL_ASSETS = [
    "css/app.css",
    "js/app.js",
    "icons/icon-192.png",
    "icons/icon-512.png",
    "icons/icon.svg",
    "vendor/fonts/inter-latin-wght-normal.woff2",
    "vendor/fonts/instrument-serif-latin-400-italic.woff2",
    "vendor/fonts/instrument-serif-latin-400-normal.woff2",
]


@login_not_required
@require_GET
@cache_control(no_cache=True)
def service_worker(request):
    # In production the static URLs carry content hashes, so any asset change
    # gives the service worker a new cache name. In development they do not,
    # so the files' modification times stand in for the hashes.
    assets = "|".join(static(a) for a in SHELL_ASSETS)
    if settings.DEBUG:
        from django.contrib.staticfiles import finders

        for a in SHELL_ASSETS:
            path = finders.find(a)
            if path:
                assets += f"|{os.path.getmtime(path)}"
    body = render_to_string(
        "core/sw.js",
        {
            "cache_version": hashlib.sha256(assets.encode()).hexdigest()[:12],
            "assets": json.dumps([static(a) for a in SHELL_ASSETS]),
            "icon": static("icons/icon-192.png"),
        },
    )
    response = HttpResponse(body, content_type="application/javascript; charset=utf-8")
    response["Service-Worker-Allowed"] = "/"
    return response


@login_not_required
@require_GET
def offline(request):
    return render(request, "core/offline.html")


@login_not_required
@require_GET
def healthz(request):
    return JsonResponse({"ok": True})


# ---------------------------------------------------------------------------
# Scheduled jobs over HTTP, for hosts that cannot run the worker process.
# ---------------------------------------------------------------------------
@csrf_exempt
@login_not_required
@require_POST
def run_task(request, name):
    secret = settings.CRON_SECRET
    given = request.headers.get("X-Cron-Secret", "")
    if len(secret) < 16 or not hmac.compare_digest(given, secret):
        return JsonResponse({"error": "Forbidden"}, status=403)
    from core.tasks import TASKS

    task = TASKS.get(name)
    if task is None:
        return JsonResponse({"error": "Unknown task"}, status=404)
    try:
        return JsonResponse({"task": name, "result": task()})
    except Exception as exc:  # noqa: BLE001 - report the failure to the scheduler
        log.exception("Task %s failed", name)
        return JsonResponse({"task": name, "error": str(exc)}, status=502)
