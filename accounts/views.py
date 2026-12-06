from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.views import LogoutView
from django.shortcuts import get_object_or_404, redirect, render

from accounts.forms import UserCreateForm, UserEditForm
from accounts.models import OwnerRequiredError, User
from accounts.permissions import owner_required


class FleetLogoutView(LogoutView):
    """Signs out and tells the browser to drop anything it cached for this site."""

    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        response["Clear-Site-Data"] = '"cache"'
        return response


def account(request):
    """Everyone: who am I, change my password."""
    form = SetPasswordForm(request.user, request.POST or None)
    for field in form.fields.values():
        field.widget.attrs["autocomplete"] = "new-password"
    if request.method == "POST" and form.is_valid():
        form.save()
        update_session_auth_hash(request, form.user)
        messages.success(request, "Password changed.")
        return redirect("account")
    return render(request, "accounts/account.html", {"form": form})


@owner_required
def people(request):
    return render(request, "accounts/people.html", {"people": User.objects.order_by("-is_active", "full_name", "email")})


@owner_required
def person_new(request):
    form = UserCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        messages.success(request, f"{user} can now sign in with {user.email}. Give them the password in person.")
        return redirect("people")
    return render(request, "accounts/person_form.html", {"form": form, "person": None})


@owner_required
def person_edit(request, pk):
    person = get_object_or_404(User, pk=pk)
    form = UserEditForm(request.POST or None, instance=person)
    password_form = SetPasswordForm(person)
    if request.method == "POST" and form.is_valid():
        try:
            form.save()
        except OwnerRequiredError:
            form.add_error(None, "There must always be at least one active owner.")
        else:
            messages.success(request, f"{person} updated.")
            return redirect("people")
    return render(request, "accounts/person_form.html", {"form": form, "person": person, "password_form": password_form})


@owner_required
def person_password(request, pk):
    person = get_object_or_404(User, pk=pk)
    if request.method != "POST":
        return redirect("person_edit", pk=pk)
    password_form = SetPasswordForm(person, request.POST)
    if password_form.is_valid():
        password_form.save()
        if person.pk == request.user.pk:
            update_session_auth_hash(request, person)
        messages.success(request, f"New password set for {person}.")
        return redirect("people")
    return render(
        request,
        "accounts/person_form.html",
        {"form": UserEditForm(instance=person), "person": person, "password_form": password_form},
        status=400,
    )
