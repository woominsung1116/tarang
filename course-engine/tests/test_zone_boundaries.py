"""실제 보호구역 경계 조회와 원 어림 대체(zone_boundaries.py)."""

import json
import math

import pytest
from shapely.geometry import Polygon, mapping

from tarang_course.zone_boundaries import ESTIMATED, VERIFIED, BoundaryLayer, entries_with_fallback, load_boundaries
from tarang_course.zones import Facility, ZoneLayer

LAT0, LON0 = 35.2300, 129.0800
M_LAT = 1 / 111_320.0
M_LON = 1 / (111_320.0 * math.cos(math.radians(LAT0)))


def at(north_m: float, east_m: float) -> list[float]:
    return [LAT0 + north_m * M_LAT, LON0 + east_m * M_LON]


def box(south_m: float, north_m: float, half_width_m: float = 20) -> Polygon:
    """경로(북쪽으로 뻗은 직선)를 덮는 직사각형 구역, (lon, lat)."""
    corners = [at(south_m, -half_width_m), at(south_m, half_width_m), at(north_m, half_width_m), at(north_m, -half_width_m)]
    return Polygon([(lon, lat) for lat, lon in corners])


PATH = [at(0, 0), at(1000, 0)]


def test_entry_is_where_the_route_crosses_the_real_boundary():
    layer = BoundaryLayer([box(300, 420)], ["child"], [30])
    entries = layer.school_entries(PATH)
    assert len(entries) == 1
    assert entries[0].distance_m == pytest.approx(300, abs=5)
    assert entries[0].speed_limit_kmh == 30


def test_other_zone_kinds_do_not_make_school_entries():
    layer = BoundaryLayer([box(300, 420)], ["elderly"], [30])
    assert layer.school_entries(PATH) == []
    assert len(layer.school_entries(PATH, kind="elderly")) == 1


def test_missing_speed_limit_defaults_to_30_and_lower_limit_wins_inside_one_stretch():
    layer = BoundaryLayer([box(300, 420), box(400, 500)], ["child", "child"], [None, 20])
    entries = layer.school_entries(PATH)
    assert [(round(e.distance_m, -1), e.speed_limit_kmh) for e in entries] == [(300, 20)]


def test_fallback_keeps_circle_estimate_only_where_no_boundary_is_entered():
    lat_a, lon_a = at(350, 60)  # 실제 경계가 입력된 학교(경계는 300–420m 구간)
    lat_b, lon_b = at(800, 0)  # 경계가 없는 학교: 반경 150m 원 어림
    zones = ZoneLayer([Facility(lat_a, lon_a, 30), Facility(lat_b, lon_b, 30)], [], [], buffer_m=150)
    boundaries = BoundaryLayer([box(300, 420)], ["child"], [30])
    got = entries_with_fallback(PATH, zones, boundaries)
    assert [(z.confidence, round(z.entry.distance_m, -1)) for z in got] == [(VERIFIED, 300), (ESTIMATED, 650)]


def test_without_boundary_layer_result_is_the_circle_estimate():
    lat, lon = at(800, 0)
    zones = ZoneLayer([Facility(lat, lon, 30)], [], [], buffer_m=150)
    got = entries_with_fallback(PATH, zones, None)
    assert [z.confidence for z in got] == [ESTIMATED]
    assert [z.entry for z in got] == zones.school_entries(PATH)
    assert entries_with_fallback(PATH, None, None) == []


def test_load_boundaries_reads_geojson_and_missing_file_means_none(tmp_path):
    assert load_boundaries(tmp_path) is None
    (tmp_path / "korea_zone_boundaries.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"zoneKind": "child", "speedLimitKmh": 30, "zoneId": "z1", "source": "fixture"},
         "geometry": mapping(box(300, 420))}]}))
    layer = load_boundaries(tmp_path)
    assert len(layer) == 1 and layer.covers(*at(360, 0)) and not layer.covers(*at(900, 0))
