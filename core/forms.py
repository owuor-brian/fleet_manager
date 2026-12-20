from django import forms

from accounts.models import User
from core.models import AppSettings, MessageTemplate

from core.formatting import AUDIT_ENTITY_PLURAL

AUDIT_ENTITIES = [
    "payments", "hires", "vehicles", "vehicle_rates", "clients", "breaches",
    "notifications", "geofences", "users", "app_settings", "message_templates",
]


class AppSettingsForm(forms.ModelForm):
    class Meta:
        model = AppSettings
        fields = [
            "company_name",
            "return_grace_minutes",
            "stale_after_minutes",
            "location_retention_days",
            "breach_min_points",
            "breach_min_seconds",
        ]
        labels = {
            "company_name": "Company name (used in SMS)",
            "return_grace_minutes": "Grace at final return (minutes)",
            "stale_after_minutes": "Tracker counts as stale after (minutes)",
            "location_retention_days": "Keep location history (days)",
            "breach_min_points": "Breach needs this many points outside",
            "breach_min_seconds": "…and this many seconds outside",
        }


class TemplateForm(forms.ModelForm):
    class Meta:
        model = MessageTemplate
        fields = ["body"]
        widgets = {"body": forms.Textarea(attrs={"rows": 3, "maxlength": 480})}


class AuditFilterForm(forms.Form):
    entity = forms.ChoiceField(
        label="What", required=False, choices=[("", "Everything")] + [(e, AUDIT_ENTITY_PLURAL.get(e, e)) for e in AUDIT_ENTITIES]
    )
    actor = forms.ChoiceField(label="Who", required=False)
    date_from = forms.DateField(label="From", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    date_to = forms.DateField(label="To", required=False, widget=forms.DateInput(attrs={"type": "date"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        people = [(str(u.pk), str(u)) for u in User.objects.order_by("full_name", "email")]
        self.fields["actor"].choices = [("", "Anyone"), ("system", "System")] + people


class ReportFilterForm(forms.Form):
    date_from = forms.DateField(label="From", widget=forms.DateInput(attrs={"type": "date"}))
    date_to = forms.DateField(label="To", widget=forms.DateInput(attrs={"type": "date"}))

    def clean(self):
        data = super().clean()
        if data.get("date_from") and data.get("date_to") and data["date_to"] < data["date_from"]:
            self.add_error("date_to", "The end date is before the start date.")
        return data
