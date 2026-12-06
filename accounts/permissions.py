"""Server-side role checks (FR-R4). Hiding a button is never the only guard."""
from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied


def owner_required(view):
    """Only an active Owner may use this view. Staff get 403."""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        user = request.user
        if not user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not user.is_owner:
            raise PermissionDenied("Only the owner can do this.")
        return view(request, *args, **kwargs)

    return wrapper


def require_owner(user) -> None:
    """For service functions: raise unless ``user`` is an active Owner."""
    if user is None or not getattr(user, "is_authenticated", False) or not user.is_owner:
        raise PermissionDenied("Only the owner can do this.")


def require_member(user) -> None:
    if user is None or not getattr(user, "is_authenticated", False) or not user.is_active:
        raise PermissionDenied("Not allowed.")
