"""Local demo only: sign in as a sample account automatically, no password.

Active only when ALL of these hold: DJANGO_DEBUG=true, ALLOW_DEMO_DATA=true and
DEMO_AUTO_LOGIN=owner|staff. It only ever signs in sample accounts made by
`demo_data seed` (is_demo=True), never a real person's account.
Add ?demo_as=owner or ?demo_as=staff to any page to switch role.
"""
from django.conf import settings
from django.contrib.auth import login

from accounts.models import Role, User

DEMO_ROLES = {"owner": Role.OWNER, "staff": Role.STAFF}


def demo_login_enabled() -> bool:
    return bool(settings.DEBUG and settings.ALLOW_DEMO_DATA and settings.DEMO_AUTO_LOGIN in DEMO_ROLES)


class DemoAutoLoginMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if demo_login_enabled() and not request.path.startswith(("/static/", "/sw.js", "/manifest")):
            wanted = request.GET.get("demo_as") or ""
            user = request.user
            if wanted in DEMO_ROLES and (not user.is_authenticated or user.role != DEMO_ROLES[wanted]):
                self._login(request, DEMO_ROLES[wanted])
            elif not user.is_authenticated:
                self._login(request, DEMO_ROLES[settings.DEMO_AUTO_LOGIN])
        return self.get_response(request)

    @staticmethod
    def _login(request, role):
        demo_user = User.objects.filter(is_demo=True, is_active=True, role=role).first()
        if demo_user is not None:
            login(request, demo_user, backend="django.contrib.auth.backends.ModelBackend")
