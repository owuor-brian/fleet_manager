from django import forms
from django.contrib.auth import password_validation
from django.contrib.auth.forms import AuthenticationForm

from accounts.models import Role, User
from core.formatting import normalise_kenyan_phone


class EmailAuthenticationForm(AuthenticationForm):
    username = forms.EmailField(
        label="Email", widget=forms.EmailInput(attrs={"autofocus": True, "autocomplete": "email"})
    )
    error_messages = {
        "invalid_login": "Wrong email or password.",
        "inactive": "This account is disabled. Ask the owner.",
    }

    def clean_username(self):
        return self.cleaned_data["username"].strip().lower()


def _clean_phone(value: str | None) -> str | None:
    if not value or not value.strip():
        return None
    phone = normalise_kenyan_phone(value)
    if not phone:
        raise forms.ValidationError("Enter a Kenyan mobile number, e.g. 0712 345 678.")
    return phone


class UserCreateForm(forms.ModelForm):
    password1 = forms.CharField(label="Password", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))
    password2 = forms.CharField(label="Repeat password", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    class Meta:
        model = User
        fields = ["email", "full_name", "phone", "role"]
        labels = {"full_name": "Name", "phone": "Phone (optional)"}
        help_texts = {"role": "Staff manage clients, hires and payments. Owners can do everything, including the map."}
        widgets = {"phone": forms.TextInput(attrs={"type": "tel", "placeholder": "0712 345 678"})}

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Someone already uses that email.")
        return email

    def clean_phone(self):
        return _clean_phone(self.cleaned_data.get("phone"))

    def clean(self):
        data = super().clean()
        p1, p2 = data.get("password1"), data.get("password2")
        if p1 and p2 and p1 != p2:
            self.add_error("password2", "The two passwords do not match.")
        elif p1:
            candidate = User(email=data.get("email") or "", full_name=data.get("full_name") or "")
            try:
                password_validation.validate_password(p1, candidate)
            except forms.ValidationError as exc:
                self.add_error("password1", exc)
        return data

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password1"])
        user.is_superuser = False
        if commit:
            user.save()
        return user


class UserEditForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["full_name", "phone", "role", "is_active"]
        labels = {"full_name": "Name", "is_active": "Can sign in"}
        widgets = {"phone": forms.TextInput(attrs={"type": "tel", "placeholder": "0712 345 678"})}

    def clean_phone(self):
        return _clean_phone(self.cleaned_data.get("phone"))

    def save(self, commit=True):
        user = super().save(commit=False)
        if user.role != Role.OWNER:
            user.is_superuser = False
        if commit:
            user.save()
        return user


class MyPhoneForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["phone"]
        labels = {"phone": "My phone for SMS alerts"}
        widgets = {"phone": forms.TextInput(attrs={"type": "tel", "placeholder": "0712 345 678"})}

    def clean_phone(self):
        return _clean_phone(self.cleaned_data.get("phone"))
