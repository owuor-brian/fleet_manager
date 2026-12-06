from django.contrib import messages
from django.db.models import Q
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from accounts.permissions import owner_required
from rentals import services
from rentals.forms import (
    ClientForm,
    HireForm,
    PaymentForm,
    RateForm,
    ReasonForm,
    ReturnForm,
    SettleForm,
    VehicleForm,
    now_local_input,
)
from rentals.models import Client, Hire, Payment, Vehicle, VehicleStatus
from rentals.services import BusinessRuleError

HIRE_TABS = [("open", "Open"), ("due_back", "Due back"), ("overdue", "Overdue"), ("returned", "Returned")]


def _error_text(exc: Exception) -> str:
    if hasattr(exc, "messages"):
        return " ".join(exc.messages)
    return str(exc)


def _safe_next(request, fallback: str) -> str:
    nxt = request.POST.get("next") or request.GET.get("next")
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return nxt
    return fallback


# ---------------------------------------------------------------------------
# Vehicles
# ---------------------------------------------------------------------------
def vehicle_list(request):
    show_archived = request.GET.get("archived") == "1"
    vehicles = Vehicle.objects.all()
    if not show_archived:
        vehicles = vehicles.exclude(status=VehicleStatus.ARCHIVED)
    now = timezone.now()
    rows = [(v, v.current_rate_minor(at=now)) for v in vehicles]
    alert_ids = set()
    if request.user.is_owner:
        from tracking.services import badge_breaches

        alert_ids = set(badge_breaches().values_list("vehicle_id", flat=True))
    return render(
        request,
        "rentals/vehicle_list.html",
        {"rows": rows, "show_archived": show_archived, "alert_ids": alert_ids},
    )


@owner_required
def vehicle_edit(request, pk=None):
    vehicle = get_object_or_404(Vehicle, pk=pk) if pk else None
    form = VehicleForm(request.POST or None, instance=vehicle)
    if request.method == "POST" and form.is_valid():
        try:
            saved = services.save_vehicle(request.user, form.save(commit=False))
        except BusinessRuleError as exc:
            form.add_error(None, _error_text(exc))
        else:
            messages.success(request, f"{saved.plate} saved.")
            return redirect("vehicles")
    return render(request, "rentals/vehicle_form.html", {"form": form, "vehicle": vehicle})


@owner_required
def vehicle_rate(request, pk):
    vehicle = get_object_or_404(Vehicle, pk=pk)
    form = RateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            services.set_rate(request.user, vehicle, form.cleaned_data["amount"])
        except BusinessRuleError as exc:
            form.add_error("amount", _error_text(exc))
        else:
            messages.success(request, f"Daily rate for {vehicle.plate} updated.")
            return redirect("vehicles")
    return render(
        request,
        "rentals/vehicle_rate.html",
        {"form": form, "vehicle": vehicle, "history": vehicle.rates.all(), "current": vehicle.current_rate_minor()},
    )


# ---------------------------------------------------------------------------
# Clients
# ---------------------------------------------------------------------------
def client_list(request):
    term = request.GET.get("q", "").strip()
    clients = Client.objects.all()
    if term:
        clients = clients.filter(
            Q(full_name__icontains=term)
            | Q(phone__icontains=term)
            | Q(national_id__icontains=term)
            | Q(licence_number__icontains=term)
        )
    return render(request, "rentals/client_list.html", {"clients": clients, "q": term})


def client_edit(request, pk=None):
    client = get_object_or_404(Client, pk=pk) if pk else None
    form = ClientForm(request.POST or None, instance=client)
    if request.method == "POST" and form.is_valid():
        try:
            saved = services.save_client(request.user, form.save(commit=False))
        except BusinessRuleError as exc:
            form.add_error(None, _error_text(exc))
        else:
            messages.success(request, f"{saved.full_name} saved.")
            fallback = reverse("clients")
            nxt = _safe_next(request, fallback)
            if nxt != fallback and not client:
                sep = "&" if "?" in nxt else "?"
                nxt = f"{nxt}{sep}client={saved.pk}"
            return redirect(nxt)
    return render(
        request, "rentals/client_form.html", {"form": form, "client": client, "next": _safe_next(request, "")}
    )


# ---------------------------------------------------------------------------
# Hires
# ---------------------------------------------------------------------------
def hire_list(request):
    tab = request.GET.get("state", "open")
    if tab not in dict(HIRE_TABS):
        tab = "open"
    term = request.GET.get("q", "").strip()
    if tab == "returned":
        qs = Hire.objects.filter(Q(returned_at__isnull=False) | Q(cancelled_at__isnull=False))
    else:
        qs = Hire.objects.open()
    if term:
        qs = qs.filter(
            Q(vehicle__plate__icontains=term) | Q(client__full_name__icontains=term) | Q(client__phone__icontains=term)
        )
    if tab == "returned":
        latest = qs.order_by(Coalesce("returned_at", "cancelled_at").desc()).values_list("pk", flat=True)[:100]
        qs = Hire.objects.filter(pk__in=list(latest))
    rows = services.hires_with_summaries(qs)
    if tab in ("due_back", "overdue"):
        rows = [r for r in rows if r[1].state == tab]
    if tab == "returned":
        rows.sort(key=lambda r: r[0].returned_at or r[0].cancelled_at, reverse=True)
    else:
        rows.sort(key=lambda r: r[1].paid_until)
    return render(request, "rentals/hire_list.html", {"rows": rows, "tab": tab, "tabs": HIRE_TABS, "q": term})


def hire_new(request):
    vehicles = Vehicle.objects.filter(status=VehicleStatus.AVAILABLE).order_by("plate")
    now = timezone.now()
    vehicle_rates = {str(v.pk): v.current_rate_minor(at=now) for v in vehicles}
    initial = {"start_at": now_local_input(), "received_at": now_local_input(), "with_payment": True}
    if request.GET.get("client"):
        initial["client"] = request.GET["client"]
    if request.GET.get("vehicle"):
        initial["vehicle"] = request.GET["vehicle"]
    form = HireForm(request.POST or None, initial=initial, vehicles=vehicles)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            hire = services.create_hire(
                request.user, vehicle=d["vehicle"], client=d["client"], start_at=d["start_at"], notes=d["notes"]
            )
        except BusinessRuleError as exc:
            form.add_error(None, _error_text(exc))
        else:
            messages.success(request, f"Hire started: {hire.vehicle.plate} with {hire.client.full_name}.")
            if d["with_payment"]:
                try:
                    services.log_payment(
                        request.user,
                        hire,
                        amount_minor=d["amount"],
                        method=d["method"],
                        reference=d["reference"],
                        received_at=d["received_at"],
                    )
                except BusinessRuleError as exc:
                    # The hire exists; the payment can be retried on its page.
                    messages.error(request, f"The payment was not saved: {_error_text(exc)}")
            return redirect("hire_detail", pk=hire.pk)
    return render(
        request,
        "rentals/hire_new.html",
        {"form": form, "vehicle_rates": vehicle_rates, "no_vehicles": not vehicles.exists()},
    )


def _hire_context(request, hire, **extra):
    summary = services.summarise_hire(hire)
    payments = list(hire.payments.select_related("logged_by").order_by("-received_at", "-logged_at"))
    reversed_ids = {p.reverses_payment_id for p in payments if p.reverses_payment_id}
    ctx = {
        "hire": hire,
        "s": summary,
        "payments": payments,
        "reversed_ids": reversed_ids,
        "payment_form": PaymentForm(initial={"received_at": now_local_input()}),
        "return_form": ReturnForm(initial={"returned_at": now_local_input()}),
        "settle_form": SettleForm(),
        "reason_form": ReasonForm(),
        "hire_js": {
            "start_at": hire.start_at.isoformat(),
            "grace_minutes": summary.grace_minutes,
            "rate": hire.daily_rate_minor,
            "total_paid": summary.total_paid_minor,
        },
    }
    ctx.update(extra)
    return ctx


def hire_detail(request, pk):
    hire = get_object_or_404(Hire.objects.select_related("vehicle", "client"), pk=pk)
    return render(request, "rentals/hire_detail.html", _hire_context(request, hire))


@require_POST
def hire_payment(request, pk):
    hire = get_object_or_404(Hire.objects.select_related("vehicle", "client"), pk=pk)
    form = PaymentForm(request.POST)
    if form.is_valid():
        d = form.cleaned_data
        try:
            services.log_payment(
                request.user,
                hire,
                amount_minor=d["amount"],
                method=d["method"],
                reference=d["reference"],
                received_at=d["received_at"],
            )
        except BusinessRuleError as exc:
            form.add_error(None, _error_text(exc))
        else:
            messages.success(request, "Payment saved.")
            return redirect("hire_detail", pk=hire.pk)
    return render(request, "rentals/hire_detail.html", _hire_context(request, hire, payment_form=form), status=400)


@require_POST
def hire_return(request, pk):
    hire = get_object_or_404(Hire, pk=pk)
    form = ReturnForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Enter the return date and time.")
        return redirect("hire_detail", pk=hire.pk)
    try:
        h = services.close_hire(request.user, hire, form.cleaned_data["returned_at"])
    except BusinessRuleError as exc:
        messages.error(request, _error_text(exc))
    else:
        messages.success(request, f"Return recorded. {h.days_charged} day{'s' if h.days_charged != 1 else ''} charged.")
    return redirect("hire_detail", pk=hire.pk)


@require_POST
@owner_required
def hire_settle(request, pk):
    hire = get_object_or_404(Hire, pk=pk)
    form = SettleForm(request.POST)
    if not form.is_valid():
        messages.error(request, "A settlement note is required.")
        return redirect("hire_detail", pk=hire.pk)
    try:
        services.settle_hire(request.user, hire, form.cleaned_data["note"])
    except BusinessRuleError as exc:
        messages.error(request, _error_text(exc))
    else:
        messages.success(request, "Settlement recorded.")
    return redirect("hire_detail", pk=hire.pk)


@require_POST
@owner_required
def hire_cancel(request, pk):
    hire = get_object_or_404(Hire, pk=pk)
    form = ReasonForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Give a reason. It is kept in the audit log.")
        return redirect("hire_detail", pk=hire.pk)
    try:
        services.cancel_hire(request.user, hire, form.cleaned_data["reason"])
    except BusinessRuleError as exc:
        messages.error(request, _error_text(exc))
    else:
        messages.success(request, "Hire cancelled. The vehicle is available again.")
    return redirect("hire_detail", pk=hire.pk)


@require_POST
@owner_required
def payment_reverse(request, pk):
    payment = get_object_or_404(Payment, pk=pk)
    form = ReasonForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Give a reason. It is kept in the audit log.")
        return redirect("hire_detail", pk=payment.hire_id)
    try:
        services.reverse_payment(request.user, payment, form.cleaned_data["reason"])
    except BusinessRuleError as exc:
        messages.error(request, _error_text(exc))
    else:
        messages.success(request, "Payment reversed. The original stays on record.")
    return redirect("hire_detail", pk=payment.hire_id)
