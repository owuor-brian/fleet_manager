"""Polygon handling for the city boundary, without PostGIS.

Coordinates are GeoJSON order: [longitude, latitude], WGS-84. A city-sized
boundary is small enough that planar maths on degrees is accurate for a
point-in-polygon test. Points on the boundary line count as inside, matching
PostGIS ST_Covers in the previous version.
"""
from __future__ import annotations

from typing import Any

Ring = list[list[float]]
Polygon = list[Ring]
EPS = 1e-12


class BoundaryError(ValueError):
    pass


def extract_boundary(data: Any) -> dict:
    """Pull a polygon or multipolygon out of GeoJSON and return a MultiPolygon."""
    polygons: list[Polygon] = []

    def visit(g: Any) -> None:
        if not isinstance(g, dict):
            return
        kind = g.get("type")
        if kind == "FeatureCollection":
            for f in g.get("features") or []:
                visit(f)
        elif kind == "Feature":
            visit(g.get("geometry"))
        elif kind == "GeometryCollection":
            for sub in g.get("geometries") or []:
                visit(sub)
        elif kind == "Polygon":
            polygons.append(g.get("coordinates"))
        elif kind == "MultiPolygon":
            polygons.extend(g.get("coordinates") or [])

    visit(data)
    if not polygons:
        raise BoundaryError("The boundary must be a polygon.")
    clean = [_validate_polygon(p, i) for i, p in enumerate(polygons)]
    return {"type": "MultiPolygon", "coordinates": clean}


def _validate_polygon(polygon: Any, index: int) -> Polygon:
    if not isinstance(polygon, list) or not polygon:
        raise BoundaryError(f"Polygon {index + 1} has no rings.")
    rings = []
    for r, ring in enumerate(polygon):
        if not isinstance(ring, list) or len(ring) < 4:
            raise BoundaryError(f"Polygon {index + 1} ring {r + 1} needs at least 4 positions.")
        pts = []
        for pos in ring:
            if (
                not isinstance(pos, (list, tuple))
                or len(pos) < 2
                or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in pos[:2])
            ):
                raise BoundaryError("Every position must be [longitude, latitude].")
            lon, lat = float(pos[0]), float(pos[1])
            if not (-180 <= lon <= 180 and -90 <= lat <= 90):
                raise BoundaryError("A position is outside the valid longitude/latitude range.")
            pts.append([lon, lat])
        if pts[0] != pts[-1]:
            pts.append(list(pts[0]))
        if abs(_signed_area(pts)) < EPS:
            raise BoundaryError("The boundary is not a valid shape: it has no area.")
        if _self_intersects(pts):
            raise BoundaryError("The boundary is not a valid shape: its edges cross.")
        rings.append(pts)
    return rings


def _signed_area(ring: Ring) -> float:
    return sum(ring[i][0] * ring[i + 1][1] - ring[i + 1][0] * ring[i][1] for i in range(len(ring) - 1)) / 2


def _orient(a, b, c) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _on_segment(a, b, p) -> bool:
    return (
        abs(_orient(a, b, p)) <= EPS
        and min(a[0], b[0]) - EPS <= p[0] <= max(a[0], b[0]) + EPS
        and min(a[1], b[1]) - EPS <= p[1] <= max(a[1], b[1]) + EPS
    )


def _segments_cross(p1, p2, p3, p4) -> bool:
    d1, d2 = _orient(p3, p4, p1), _orient(p3, p4, p2)
    d3, d4 = _orient(p1, p2, p3), _orient(p1, p2, p4)
    if ((d1 > EPS and d2 < -EPS) or (d1 < -EPS and d2 > EPS)) and ((d3 > EPS and d4 < -EPS) or (d3 < -EPS and d4 > EPS)):
        return True
    return (
        _on_segment(p3, p4, p1) or _on_segment(p3, p4, p2) or _on_segment(p1, p2, p3) or _on_segment(p1, p2, p4)
    )


def _self_intersects(ring: Ring) -> bool:
    n = len(ring) - 1  # edges
    for i in range(n):
        for j in range(i + 1, n):
            if j == i + 1 or (i == 0 and j == n - 1):
                continue  # neighbouring edges share a corner
            if _segments_cross(ring[i], ring[i + 1], ring[j], ring[j + 1]):
                return True
    return False


def _in_ring(lon: float, lat: float, ring: Ring) -> int:
    """1 inside, 0 on the edge, -1 outside."""
    inside = False
    for i in range(len(ring) - 1):
        a, b = ring[i], ring[i + 1]
        if _on_segment(a, b, (lon, lat)):
            return 0
        if (a[1] > lat) != (b[1] > lat):
            x = a[0] + (lat - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            if x > lon:
                inside = not inside
    return 1 if inside else -1


def covers(multipolygon: dict, lat: float, lon: float) -> bool:
    """True when the point is inside the boundary or on its edge."""
    for polygon in multipolygon.get("coordinates") or []:
        outer = _in_ring(lon, lat, polygon[0])
        if outer < 0:
            continue
        if outer == 0:
            return True
        in_hole = False
        for hole in polygon[1:]:
            h = _in_ring(lon, lat, hole)
            if h == 0:
                return True
            if h > 0:
                in_hole = True
                break
        if not in_hole:
            return True
    return False
