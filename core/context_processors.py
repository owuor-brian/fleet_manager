from django.conf import settings
from django.urls import reverse


def fleet(request):
    """Navigation and public map/push settings. Never secrets."""
    user = getattr(request, "user", None)
    is_owner = bool(user and user.is_authenticated and user.is_owner)
    alerts = 0
    if is_owner:
        from tracking.services import alert_count

        alerts = alert_count()
    nav = [
        ("dashboard", "Home", False),
        ("hires", "Hires", False),
        ("vehicles", "Vehicles", False),
        ("clients", "Clients", False),
        ("map", "Map", True),
        ("alerts", "Alerts", True),
        ("geofence", "Boundary", True),
        ("reports", "Reports", True),
        ("audit", "Audit log", True),
        ("settings", "Settings", True),
    ]
    path = getattr(request, "path", "")
    items = []
    for name, label, owner_only in nav:
        if owner_only and not is_owner:
            continue
        href = reverse(name)
        active = path == href if href == "/" else path.startswith(href)
        items.append({"name": name, "href": href, "label": label, "active": active})
    from core.demo_login import demo_login_enabled

    return {
        "demo_login": demo_login_enabled(),
        "is_owner": is_owner,
        "nav_items": items,
        "alert_count": alerts,
        "vapid_public_key": settings.VAPID_PUBLIC_KEY,
        "tile_url": settings.TILE_URL,
        "tile_attribution": settings.TILE_ATTRIBUTION,
    }
