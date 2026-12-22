"""
Rules that once let a spot through: an airfield hidden behind a closer
heliport, a forest inside a training ground, a reserve just next door.
"""

from __future__ import annotations

import numpy as np

from app.scoring.aggregate import apply_hard_rules, build_warnings
from app.scoring.defaults import DEFAULT_CONFIG
from app.scoring.features import compute_features
from app.scoring.solitude import score_solitude
from app.services.osm_layers import build_layers
from app.services.spatial import LocalProjection

PROJ = LocalProjection(48.7, 9.15)


def _at(x: float, y: float) -> dict[str, float]:
    lat, lon = PROJ.to_latlon(x, y)
    return {"lat": float(lat), "lon": float(lon)}


def _way(osm_id: int, tags: dict[str, str], points: list[tuple[float, float]]) -> dict:
    return {"type": "way", "id": osm_id, "tags": tags, "geometry": [_at(x, y) for x, y in points]}


def _square(half: float, cx: float = 0.0) -> list[tuple[float, float]]:
    return [(cx - half, -half), (cx + half, -half), (cx + half, half), (cx - half, half), (cx - half, -half)]


def _rate(elements: list[dict], x: float = 0.0, y: float = 0.0):
    """(features, blocked, {warning code: level}) for one point."""
    features = compute_features(build_layers(elements, PROJ, DEFAULT_CONFIG), np.array([x]), np.array([y]))
    warnings = build_warnings(features, 0, DEFAULT_CONFIG)
    return features, bool(apply_hard_rules(features, DEFAULT_CONFIG)[0]), {w["code"]: w["level"] for w in warnings}


def test_a_closer_heliport_does_not_hide_an_airfield():
    heliport = {"type": "node", "id": 1, "tags": {"aeroway": "heliport", "name": "H"}, **_at(1200, 0)}
    airfield = {"type": "node", "id": 2, "tags": {"aeroway": "aerodrome", "name": "A"}, **_at(0, 1400)}
    assert not _rate([heliport])[1]
    _, blocked, codes = _rate([heliport, airfield])
    assert blocked
    assert codes["aerodrome_too_close"] == "danger" and codes["aerodrome_near"] == "info"


def test_military_area_is_blocked_even_under_a_smaller_forest():
    ground = _way(1, {"landuse": "military"}, _square(2000))
    forest = _way(2, {"natural": "wood"}, _square(300))
    features, blocked, codes = _rate([ground, forest])
    assert features["category"][0] == "forest"
    assert blocked and codes["military"] == "danger"
    assert not _rate([ground, forest], x=2500)[1]


def test_reserve_next_door_is_a_warning_not_a_block():
    reserve = _way(1, {"leisure": "nature_reserve", "name": "R"}, _square(500, cx=700))
    _, blocked, codes = _rate([reserve])  # 200 m from its edge
    assert not blocked and codes["protected_near"] == "warning"
    # Inside, the red warning says it already.
    _, blocked, codes = _rate([reserve], x=700)
    assert blocked and "protected_near" not in codes


def test_100_m_clearance_to_railways_and_federal_roads():
    line = [(-2000, 0), (2000, 0)]
    assert "railway_clearance" in _rate([_way(1, {"railway": "rail"}, line)], y=80)[2]
    assert "railway_near" in _rate([_way(1, {"railway": "rail"}, line)], y=120)[2]
    # Slip roads belong to their motorway.
    for highway in ("motorway", "motorway_link", "primary"):
        assert "federal_road_clearance" in _rate([_way(1, {"highway": highway}, line)], y=70)[2]
    codes = _rate([_way(1, {"highway": "tertiary"}, line)], y=70)[2]
    assert "road_near" in codes and "federal_road_clearance" not in codes


def test_figure_of_eight_reserve_keeps_both_halves():
    bow = _way(1, {"leisure": "nature_reserve"}, [(-500, -300), (500, 300), (500, -300), (-500, 300), (-500, -300)])
    assert _rate([bow], x=-400)[1] and _rate([bow], x=400)[1]


def test_without_a_strava_reading_the_component_is_left_out():
    features, _, _ = _rate([_way(1, {"highway": "tertiary"}, [(-2000, 0), (2000, 0)])], y=60)
    _, components = score_solitude(features, DEFAULT_CONFIG, 1.0, 1.0)
    assert "strava" not in components and "strava_distance" not in components


def test_a_track_around_a_meadow_is_a_line_but_a_square_is_an_area():
    loop = _square(400)
    assert abs(_rate([_way(1, {"highway": "track"}, loop)])[0]["d_path"][0] - 400) < 5
    assert abs(_rate([_way(1, {"highway": "tertiary"}, loop)])[0]["d_road"][0] - 400) < 5
    assert _rate([_way(1, {"highway": "pedestrian", "area": "yes"}, loop)])[0]["d_path"][0] == 0
