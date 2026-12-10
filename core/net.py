"""The caller's IP address, correct behind a reverse proxy."""
from django.conf import settings


def client_ip(request) -> str:
    """REMOTE_ADDR, or, behind DJANGO_TRUSTED_PROXY_COUNT proxies, the address
    the outermost trusted proxy saw. Entries further left in X-Forwarded-For
    are written by the client and are never trusted."""
    count = settings.TRUSTED_PROXY_COUNT
    if count > 0:
        forwarded = [p.strip() for p in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",") if p.strip()]
        if len(forwarded) >= count:
            return forwarded[-count]
    return request.META.get("REMOTE_ADDR", "")
