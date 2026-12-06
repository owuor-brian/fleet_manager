from django import forms
from django.utils import timezone

from core.formatting import is_valid_mpesa_code, normalise_kenyan_phone, normalise_reference, parse_kes
from rentals.models import Client, GpsProvider, PaymentMethod, Vehicle, VehicleStatus

DATETIME_LOCAL = "%Y-%m-%dT%H:%M"


def now_local_input() -> str:
    return timezone.localtime().strftime(DATETIME_LOCAL)


class DateTimeLocalField(forms.DateTimeField):
    widget = forms.DateTimeInput(attrs={"type": "datetime-local"}, format=DATETIME_LOCAL)


class KesField(forms.CharField):
    """Amount in KES as typed ('4,000' or '4000.50'); cleaned to integer cents."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("max_length", 20)
        super().__init__(*args, **kwargs)
        self.widget.attrs.update({"inputmode": "decimal", "placeholder": "4,000", "autocomplete": "off"})

    def clean(self, value):
        value = super().clean(value)
        if value in (None, ""):
            return None
        minor = parse_kes(value)
        if minor is None:
            raise forms.ValidationError("Enter the amount in KES, e.g. 4,000.")
        return minor


class VehicleForm(forms.ModelForm):
    class Meta:
        model = Vehicle
        fields = ["plate", "make", "model", "colour", "year", "status", "gps_provider", "gps_device_id", "notes"]
        labels = {"gps_provider": "Tracker platform", "gps_device_id": "Tracker IMEI / device ID"}
        widgets = {
            "plate": forms.TextInput(attrs={"placeholder": "KDA 123A", "autocapitalize": "characters"}),
            "make": forms.TextInput(attrs={"placeholder": "Toyota"}),
            "model": forms.TextInput(attrs={"placeholder": "Axio"}),
            "year": forms.NumberInput(attrs={"inputmode": "numeric", "min": 1980, "max": 2100}),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        on_hire = self.instance.pk and self.instance.status == VehicleStatus.ON_HIRE
        choices = [c for c in VehicleStatus.choices if c[0] != VehicleStatus.ON_HIRE]
        if on_hire:
            self.fields["status"].choices = [(VehicleStatus.ON_HIRE, "On hire")]
            self.fields["status"].disabled = True
            self.fields["status"].help_text = "Changes when the hire is returned."
        else:
            self.fields["status"].choices = choices
        self.fields["gps_provider"].choices = [("", "No tracker")] + [
            (GpsProvider.PROTRACK, "Protrack"),
            (GpsProvider.GPSGO, "gps-go.com (not connected yet)"),
        ]

    def clean_plate(self):
        plate = " ".join(self.cleaned_data["plate"].upper().split())
        if not 3 <= len(plate) <= 12:
            raise forms.ValidationError("Plates are 3 to 12 characters, e.g. KDA 123A.")
        return plate

    def clean_year(self):
        year = self.cleaned_data.get("year")
        if year is not None and not 1980 <= year <= 2100:
            raise forms.ValidationError("Enter a year between 1980 and 2100.")
        return year

    def clean(self):
        data = super().clean()
        provider = data.get("gps_provider") or None
        device = (data.get("gps_device_id") or "").strip() or None
        if bool(provider) != bool(device):
            if provider:
                self.add_error("gps_device_id", "Enter the tracker's IMEI or device ID, or choose No tracker.")
            else:
                self.add_error("gps_provider", "Choose the tracker platform for this device ID.")
        data["gps_provider"] = provider
        data["gps_device_id"] = device
        for f in ("make", "model", "colour", "notes"):
            if isinstance(data.get(f), str):
                data[f] = data[f].strip()
        return data


class RateForm(forms.Form):
    amount = KesField(label="New daily rate (KES)", help_text="Applies to new hires from now. Hires already running keep their rate.")


class ClientForm(forms.ModelForm):
    class Meta:
        model = Client
        fields = ["full_name", "phone", "national_id", "licence_number", "notes"]
        labels = {
            "full_name": "Full name",
            "phone": "Mobile number",
            "national_id": "National ID",
            "licence_number": "Driving licence",
        }
        help_texts = {"phone": "Boundary warnings are sent here by SMS."}
        widgets = {
            "phone": forms.TextInput(attrs={"type": "tel", "placeholder": "0712 345 678", "autocomplete": "off"}),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }

    def clean_full_name(self):
        name = " ".join(self.cleaned_data["full_name"].split())
        if not name:
            raise forms.ValidationError("Enter the client's name.")
        return name

    def clean_phone(self):
        phone = normalise_kenyan_phone(self.cleaned_data["phone"])
        if not phone:
            raise forms.ValidationError(
                "Enter a Kenyan mobile number, e.g. 0712 345 678. It is needed for boundary warnings."
            )
        return phone


class PaymentFieldsMixin(forms.Form):
    amount = KesField(label="Amount (KES)", required=False)
    method = forms.ChoiceField(label="Method", choices=PaymentMethod.choices, initial=PaymentMethod.MPESA)
    reference = forms.CharField(
        label="Reference",
        max_length=40,
        required=False,
        help_text="The M-Pesa confirmation code, or the bank or Airtel transaction reference.",
        widget=forms.TextInput(attrs={"autocapitalize": "characters", "autocomplete": "off"}),
    )
    received_at = DateTimeLocalField(label="Received at", required=False)

    def payment_required(self) -> bool:
        return True

    def clean_reference(self):
        return normalise_reference(self.cleaned_data.get("reference"))

    def clean(self):
        data = super().clean()
        if not self.payment_required():
            return data
        if not data.get("amount"):
            self.add_error("amount", "Enter the amount received, e.g. 4,000.")
        if not data.get("reference"):
            self.add_error("reference", "The payment reference is required.")
        elif data.get("method") == PaymentMethod.MPESA and not is_valid_mpesa_code(data["reference"]):
            self.add_error("reference", "M-Pesa codes are 10 letters and digits, e.g. QGH7K2LM9P.")
        if not data.get("received_at"):
            data["received_at"] = timezone.now()
        return data


class PaymentForm(PaymentFieldsMixin):
    pass


class HireForm(PaymentFieldsMixin):
    vehicle = forms.ModelChoiceField(
        queryset=Vehicle.objects.none(), label="Vehicle", empty_label="Choose an available vehicle"
    )
    start_at = DateTimeLocalField(label="Start")
    client = forms.ModelChoiceField(queryset=Client.objects.all(), label="Client", empty_label="Choose a client")
    with_payment = forms.BooleanField(label="Record the first payment now", required=False, initial=True)
    notes = forms.CharField(label="Notes", required=False, max_length=500, widget=forms.TextInput(attrs={"placeholder": "Optional"}))

    field_order = ["vehicle", "start_at", "client", "with_payment", "amount", "method", "reference", "received_at", "notes"]

    def __init__(self, *args, vehicles=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["vehicle"].queryset = vehicles if vehicles is not None else Vehicle.objects.none()

    def payment_required(self) -> bool:
        return bool(self.cleaned_data.get("with_payment"))


class ReturnForm(forms.Form):
    returned_at = DateTimeLocalField(label="Returned at")


class ReasonForm(forms.Form):
    reason = forms.CharField(label="Reason", widget=forms.Textarea(attrs={"rows": 3}), max_length=500)


class SettleForm(forms.Form):
    note = forms.CharField(
        label="How was it settled?",
        help_text="For example: refunded KES 2,000 by M-Pesa, code QGH7K2LM9P.",
        widget=forms.Textarea(attrs={"rows": 3}),
        max_length=500,
    )
