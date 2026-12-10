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
        ("Main", "dashboard", "Dashboard", "home", False),
        ("Fleet", "hires", "Hires", "key", False),
        ("Fleet", "vehicles", "Vehicles", "car", False),
        ("Fleet", "clients", "Clients", "users", False),
        ("Tracking", "map", "Live map", "map", True),
        ("Tracking", "alerts", "Alerts", "bell", True),
        ("Tracking", "geofence", "Boundary", "shape", True),
        ("Admin", "reports", "Reports", "chart", True),
        ("Admin", "audit", "Audit log", "list", True),
        ("Admin", "settings", "Settings", "cog", True),
        ("Account", "account", "My account", "user", False),
    ]
    path = getattr(request, "path", "")
    items = []
    sections = []
    for section, name, label, icon, owner_only in nav:
        if owner_only and not is_owner:
            continue
        href = reverse(name)
        active = path == href if href == "/" else path.startswith(href)
        item = {"name": name, "href": href, "label": label, "icon": icon, "active": active}
        items.append(item)
        if not sections or sections[-1]["title"] != section:
            sections.append({"title": section, "items": []})
        sections[-1]["items"].append(item)
    from core.demo_login import demo_login_enabled

    return {
        "demo_login": demo_login_enabled(),
        "is_owner": is_owner,
        "nav_items": items,
        "nav_sections": sections,
        "alert_count": alerts,
        "vapid_public_key": settings.VAPID_PUBLIC_KEY,
        "tile_url": settings.TILE_URL,
        "tile_attribution": settings.TILE_ATTRIBUTION,
    }
