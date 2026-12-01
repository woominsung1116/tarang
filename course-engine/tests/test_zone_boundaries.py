"""실제 보호구역 경계 조회와 원 어림 대체(zone_boundaries.py)."""

import asyncio
import json
import math

import numpy as np
import pytest
from conftest import make_gh_path
from shapely.geometry import Polygon, mapping
from test_zones import ModelClient

from tarang_course import engine
from tarang_course.analysis import SCHOOL_ZONE, analyze
from tarang_course.geo import SignalIndex
from tarang_course.zone_boundaries import (
    BOUNDARY_ATTRIBUTION,
    BOUNDARY_FILE,
    FORMAT_VERSION,
    SUPPORTED_VERSIONS,
    ESTIMATED,
    VERIFIED,
    BoundaryLayer,
    BoundedZoneLayer,
    covered_facilities,
    ZoneEntry,
    entries_with_fallback,
    load_boundaries,
    read_boundaries,
)
from tarang_course.zones import ATTRIBUTION as ZONES_ATTRIBUTION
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
    (tmp_path / BOUNDARY_FILE).write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"zoneKind": "child", "speedLimitKmh": 30, "zoneId": "z1", "source": "fixture"},
         "geometry": mapping(box(300, 420))}]}))
    layer = load_boundaries(tmp_path)
    assert len(layer) == 1 and layer.covers(*at(360, 0)) and not layer.covers(*at(900, 0))


# --- 서버 연결: 구역 레이어와 한 묶음(BoundedZoneLayer) ---


def test_zone_layer_entries_are_the_circle_estimate():
    """경계 없이(설정 꺼짐) 구역 레이어가 답하는 진입은 지금의 원 어림 그대로, 전부 ESTIMATED."""
    lat, lon = at(800, 0)
    zones = ZoneLayer([Facility(lat, lon, 30)], [], [], buffer_m=150)
    assert zones.zone_entries(PATH) == [ZoneEntry(e, ESTIMATED) for e in zones.school_entries(PATH)]


def two_schools() -> tuple[ZoneLayer, BoundaryLayer]:
    """학교 A(경계 300–420m 입력됨)와 학교 B(경계 없음, 800m 지점 원 어림)."""
    zones = ZoneLayer([Facility(*at(350, 60), 30), Facility(*at(800, 0), 30)], [], [], buffer_m=150)
    return zones, BoundaryLayer([box(300, 420)], ["child"], [30])


def test_bounded_layer_answers_entries_with_the_fallback_rule():
    zones, boundaries = two_schools()
    bounded = BoundedZoneLayer(zones, boundaries)
    assert bounded.zone_entries(PATH) == entries_with_fallback(PATH, zones, boundaries)
    assert [(z.confidence, round(z.entry.distance_m, -1)) for z in bounded.zone_entries(PATH)] == [(VERIFIED, 300), (ESTIMATED, 650)]


def test_bounded_layer_keeps_circle_avoidance_and_attribution():
    """경로 탐색 회피 영역과 기본 출처는 원 어림 레이어와 같다(회피 영역은 이번에 바꾸지 않는다)."""
    zones, boundaries = two_schools()
    bounded = BoundedZoneLayer(zones, boundaries)
    factors = {"school_zones": "0.5"}
    assert bounded.custom_model({}, factors, LAT0, LON0, 2000) == zones.custom_model({}, factors, LAT0, LON0, 2000)
    assert bounded.attribution == zones.attribution and bounded.buffer_m == zones.buffer_m and len(bounded) == len(zones)


def test_bounded_limits_follow_the_same_rule_as_entries():
    """경계 안은 경계 제한속도, 경계가 덮은 시설(학교 A)의 원은 구간을 만들지 않고, 경계 없는 시설(학교 B)은 원 그대로."""
    zones = ZoneLayer([Facility(*at(350, 60), 30), Facility(*at(800, 0), 30)], [], [], buffer_m=150)
    bounded = BoundedZoneLayer(zones, BoundaryLayer([box(300, 420)], ["child"], [20]))
    along = np.array([5.0 + 10 * i for i in range(100)])
    got = bounded.school_limits(PATH, along)
    assert set(got[(along > 300) & (along < 420)]) == {20}  # 경계 안
    assert set(got[(along > 200) & (along < 300)]) == {0}  # 학교 A의 원(약 212–488m)이지만 경계가 덮었다
    assert set(got[(along > 420) & (along < 500)]) == {0}
    assert set(got[(along > 660) & (along < 940)]) == {30}  # 학교 B의 원
    assert set(got[(along > 500) & (along < 640)]) == {0}
    # 진입 지점은 모두 구역 구간 안이다
    for z in bounded.zone_entries(PATH):
        assert got[np.searchsorted(along, z.entry.distance_m)] > 0
    # 제한속도가 비어 있는 경계는 30(도로교통법 제12조)
    blank = BoundedZoneLayer(ZoneLayer([], [], [], buffer_m=150), BoundaryLayer([box(300, 420)], ["child"], [None]))
    assert set(blank.school_limits(PATH, along)[(along > 300) & (along < 420)]) == {30}
    # 노인보호구역 경계는 어린이보호구역 제한속도에 쓰지 않는다
    elderly = BoundedZoneLayer(ZoneLayer([], [], [], buffer_m=150), BoundaryLayer([box(300, 420)], ["elderly"], [20]))
    assert not elderly.school_limits(PATH, along).any()


def test_read_boundaries_fails_on_missing_or_broken_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        read_boundaries(tmp_path / "none.geojson")
    broken = tmp_path / "broken.geojson"
    broken.write_text('{"type": "FeatureCollection", "features": [')
    with pytest.raises(ValueError):
        read_boundaries(broken)
    no_geometry = tmp_path / "no_geometry.geojson"
    no_geometry.write_text(json.dumps({"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {}}]}))
    with pytest.raises(KeyError):
        read_boundaries(no_geometry)


# --- 분석·응답 ---


def north_gh_path(n_turns: int) -> dict:
    """make_gh_path: (35.0, 129.0)에서 북쪽 100m 간격 점 n_turns+2개, 끝에 출발점으로 돌아온다."""
    return make_gh_path([2] * n_turns, distance=2 * 100 * (n_turns + 1))


def north_box(south_m: float, north_m: float) -> Polygon:
    corners = [(129.0 - 0.0003, 35.0 + south_m / M_PER_DEG), (129.0 + 0.0003, 35.0 + south_m / M_PER_DEG),
               (129.0 + 0.0003, 35.0 + north_m / M_PER_DEG), (129.0 - 0.0003, 35.0 + north_m / M_PER_DEG)]  # fmt: skip
    return Polygon(corners)


M_PER_DEG = 111_195


def school_layer(meters: list[float]) -> ZoneLayer:
    return ZoneLayer([Facility(35.0 + m / M_PER_DEG, 129.0, 30) for m in meters], [], [], buffer_m=150)


def school_confidences(analysis) -> list[str]:
    return [m.confidence for m in analysis.maneuvers if m.skill == SCHOOL_ZONE]


def test_analysis_marks_boundary_entries_verified_and_circle_entries_estimated():
    gh = north_gh_path(8)  # 0 → 900m 북쪽, 다시 0으로
    zones = school_layer([800])  # 경계 없는 학교: 650m부터 원 어림
    bounded = BoundedZoneLayer(zones, BoundaryLayer([north_box(100, 180)], ["child"], [30]))
    assert school_confidences(analyze(gh, SignalIndex([]), zones)) == [ESTIMATED]
    # 갈 때 100m, 원 어림 650m, 돌아올 때 경계 다시
    assert school_confidences(analyze(gh, SignalIndex([]), bounded)) == [VERIFIED, ESTIMATED, VERIFIED]


def generate(zones) -> dict:
    client = ModelClient({0: make_gh_path([2] * 8, distance=2000)})  # north_gh_path(8)과 같은 선, 1단계 목표 거리 안
    return asyncio.run(engine.generate(client, engine.Layers(zones=zones), 35.0, 129.0, 1, 1, seeds=1))


def test_course_attribution_and_estimate_note_follow_what_the_route_used():
    zones = school_layer([800])
    off = generate(zones)
    assert off["attributions"] == [ZONES_ATTRIBUTION, engine.NOTE_OSM]
    assert any("어림한 범위" in n for n in off["courses"][0]["debug"]["notes"])
    # 경계 진입 + 원 어림 진입: 경계 출처를 더하고 어림 안내도 남긴다
    mixed = generate(BoundedZoneLayer(zones, BoundaryLayer([north_box(100, 180)], ["child"], [30])))
    assert mixed["attributions"] == [ZONES_ATTRIBUTION, BOUNDARY_ATTRIBUTION, engine.NOTE_OSM]
    assert any("어림한 범위" in n for n in mixed["courses"][0]["debug"]["notes"])
    # 학교가 경계로만 잡히면(원 어림 진입이 없으면) 어림 안내를 붙이지 않는다
    verified_only = generate(BoundedZoneLayer(zones, BoundaryLayer([north_box(100, 180), north_box(700, 950)], ["child"] * 2, [30] * 2)))
    (c,) = verified_only["courses"]
    assert {m["confidence"] for m in c["maneuvers"] if m["skill"] == SCHOOL_ZONE} == {VERIFIED}
    assert not any("어림한 범위" in n for n in c["debug"]["notes"])
    assert verified_only["attributions"] == [ZONES_ATTRIBUTION, BOUNDARY_ATTRIBUTION, engine.NOTE_OSM]
    # 경계 레이어가 켜져 있어도 이 경로가 경계에 들지 않으면 경계 출처는 없다
    untouched = generate(BoundedZoneLayer(zones, BoundaryLayer([north_box(5000, 5100)], ["child"], [30])))
    assert untouched["attributions"] == off["attributions"]
    assert untouched["courses"][0]["maneuvers"] == off["courses"][0]["maneuvers"]


def test_route_notes_and_attribution_follow_the_same_rule():
    zones = school_layer([800])
    gh = north_gh_path(8)
    a = analyze(gh, SignalIndex([]), zones)
    assert engine.route_attribution(a, SignalIndex([]), zones, None) == [ZONES_ATTRIBUTION]
    assert any("어림한 범위" in n for n in engine.route_notes(a, SignalIndex([]), zones, None))
    bounded = BoundedZoneLayer(zones, BoundaryLayer([north_box(100, 180), north_box(700, 950)], ["child"] * 2, [30] * 2))
    b = analyze(gh, SignalIndex([]), bounded)
    assert engine.route_attribution(b, SignalIndex([]), bounded, None) == [ZONES_ATTRIBUTION, BOUNDARY_ATTRIBUTION]
    assert not any("어림한 범위" in n for n in engine.route_notes(b, SignalIndex([]), bounded, None))


def test_speed_limits_put_zone_spans_where_the_entries_are():
    """켬: 구역 구간이 진입과 같은 규칙. source는 앱이 아는 zone_estimated 그대로(CourseJson은 "zone"을 estimated로 읽는다)."""
    zones = ZoneLayer([Facility(*at(350, 60), 30), Facility(*at(800, 0), 30)], [], [], buffer_m=150)
    bounded = BoundedZoneLayer(zones, BoundaryLayer([box(300, 420)], ["child"], [20]))
    assert engine.speed_limits(PATH, None, bounded) == [
        {"fromM": 300, "toM": 420, "kmh": 20, "source": "zone_estimated"},
        {"fromM": 650, "toM": 950, "kmh": 30, "source": "zone_estimated"},
    ]
    # 끔(원 어림 레이어 그대로): 학교 A의 원 구간이 남는다
    assert engine.speed_limits(PATH, None, zones) == [
        {"fromM": 210, "toM": 490, "kmh": 30, "source": "zone_estimated"},
        {"fromM": 650, "toM": 950, "kmh": 30, "source": "zone_estimated"},
    ]


def sl_path() -> list[list[float]]:
    from test_speed_limits import PATH as SL_PATH  # 정북 1km 직선(129.0 경선, 35.0에서)

    return SL_PATH


def only_boundaries(*boxes, limits=None) -> BoundedZoneLayer:
    return BoundedZoneLayer(ZoneLayer([], [], [], buffer_m=150), BoundaryLayer(list(boxes), ["child"] * len(boxes), limits or [30] * len(boxes)))


def test_short_boundary_crossing_keeps_its_zone_span():
    """실제 경계를 10m만 지나도 구역 구간이 남는다(30m 미만 조각 병합에서 지킨다). 진입 지점이 그 구간 안이다."""
    from test_speed_limits import way

    from tarang_course.roads import RoadLayer

    bounded = only_boundaries(north_box(300, 312))
    out = engine.speed_limits(sl_path(), RoadLayer([way(1, 0, 1000, 50, "osm")]), bounded)
    assert out == [
        {"fromM": 0, "toM": 300, "kmh": 50, "source": "observed"},
        {"fromM": 300, "toM": 310, "kmh": 30, "source": "zone_estimated"},
        {"fromM": 310, "toM": 1000, "kmh": 50, "source": "observed"},
    ]
    (e,) = bounded.zone_entries(sl_path())
    assert any(s["fromM"] <= e.entry.distance_m <= s["toM"] and s["source"] == "zone_estimated" for s in out)


def test_observed_limit_at_or_below_the_zone_value_stays_observed_inside_a_boundary():
    from test_speed_limits import way

    from tarang_course.roads import RoadLayer

    out = engine.speed_limits(sl_path(), RoadLayer([way(1, 0, 1000, 30, "osm")]), only_boundaries(north_box(300, 420)))
    assert out == [{"fromM": 0, "toM": 1000, "kmh": 30, "source": "observed"}]


def test_a_circle_touching_a_boundary_is_covered_so_only_the_boundary_makes_a_span():
    """학교(400m, 원 250–550m)에 맞닿은 경계(460–600m): 시설 중심에서 buffer_m + COVERED_M 안이라 덮였다. 구간은 경계만."""
    zones = ZoneLayer([Facility(35.0 + 400 / M_PER_DEG, 129.0, 30)], [], [], buffer_m=150)
    bounded = BoundedZoneLayer(zones, BoundaryLayer([north_box(460, 600)], ["child"], [30]))
    assert engine.speed_limits(sl_path(), None, bounded) == [{"fromM": 460, "toM": 600, "kmh": 30, "source": "zone_estimated"}]


# --- 독립 점검 수정 ---


def test_capped_speed_limits_do_not_spread_a_boundary_over_the_road():
    """8km 관측 50km/h 도로에 12m 폭 경계 67개: 60구간 상한을 맞추느라 경계 값이 도로 전체로 번지면 안 된다."""
    from test_speed_limits import north, way

    from tarang_course.roads import RoadLayer

    path = [north(0), north(8000)]
    boxes = [north_box(100 + 119 * k, 112 + 119 * k) for k in range(67)]
    out = engine.speed_limits(path, RoadLayer([way(1, 0, 8000, 50, "osm")]), only_boundaries(*boxes))
    assert out is not None and len(out) <= engine.SPEED_LIMITS_MAX
    zone_m = sum(s["toM"] - s["fromM"] for s in out if s["source"] == "zone_estimated")
    assert zone_m <= 67 * 20  # 경계 안(조각마다 표본 1–2개)보다 길지 않다
    assert sum(s["toM"] - s["fromM"] for s in out if s["source"] == "observed") >= 8000 - 67 * 20 - 10


def test_short_piece_right_after_a_boundary_takes_the_next_value_not_the_zone():
    """경계(300–360m) 바로 뒤 20m 관측 조각은 구역 값이 아니라 뒤 값으로 메운다(구역이 경계 밖으로 번지지 않게)."""
    from test_speed_limits import way

    from tarang_course.roads import RoadLayer

    roads = RoadLayer([way(1, 0, 380, 50, "osm"), way(2, 380, 1000, 30, "default_5030")])
    out = engine.speed_limits(sl_path(), roads, only_boundaries(north_box(300, 360)))
    assert out == [
        {"fromM": 0, "toM": 300, "kmh": 50, "source": "observed"},
        {"fromM": 300, "toM": 360, "kmh": 30, "source": "zone_estimated"},
        {"fromM": 360, "toM": 1000, "kmh": 30, "source": "estimated"},
    ]


def test_a_facility_near_a_boundary_is_covered_by_its_centre_not_by_its_circle_entry():
    """학교(400m, 원 250–550m)에서 200m 북쪽에 경계(600–700m). 원 진입(250m)은 경계에서 350m라 예전 판정은 같은 학교를
    ESTIMATED·VERIFIED로 두 번 잡았다. 시설 중심에서 buffer_m + COVERED_M 안이면 덮인 것: 진입·구간 모두 경계만."""
    zones = ZoneLayer([Facility(35.0 + 400 / M_PER_DEG, 129.0, 30)], [], [], buffer_m=150)
    boundaries = BoundaryLayer([north_box(600, 700)], ["child"], [30])
    bounded = BoundedZoneLayer(zones, boundaries)
    assert [(z.confidence, round(z.entry.distance_m, -1)) for z in bounded.zone_entries(sl_path())] == [(VERIFIED, 600)]
    assert entries_with_fallback(sl_path(), zones, boundaries) == bounded.zone_entries(sl_path())
    assert engine.speed_limits(sl_path(), None, bounded) == [{"fromM": 600, "toM": 700, "kmh": 30, "source": "zone_estimated"}]
    # 덮였는지는 한 함수가 정한다
    assert covered_facilities(zones.school, boundaries, zones.buffer_m).tolist() == [True]


def test_where_a_covered_circle_overlaps_a_boundary_the_lower_limit_wins():
    """표준데이터 시설 제한속도 20, 경계는 제한속도 없음(30): 겹치는 곳은 20. 진입 제한속도도 같은 규칙."""
    zones = ZoneLayer([Facility(35.0 + 350 / M_PER_DEG, 129.0, 20)], [], [], buffer_m=150)  # 원 200–500m
    bounded = BoundedZoneLayer(zones, BoundaryLayer([north_box(300, 600)], ["child"], [None]))
    along = np.array([5.0 + 10 * i for i in range(100)])
    kmh, real = bounded.zone_limits(sl_path(), along)
    assert set(kmh[(along > 300) & (along < 500)]) == {20}  # 겹침
    assert set(kmh[(along > 500) & (along < 600)]) == {30}  # 경계만
    assert not kmh[along < 300].any()  # 덮인 원의 경계 밖 부분은 구역이 아니다
    (e,) = bounded.zone_entries(sl_path())
    assert e.confidence == VERIFIED and e.entry.speed_limit_kmh == 20


def feature(geometry: dict, kind: str = "child", kmh=None) -> dict:
    return {"type": "Feature", "properties": {"zoneKind": kind, "speedLimitKmh": kmh, "zoneId": "z", "source": "fixture"}, "geometry": geometry}


def write(tmp_path, features, layer: dict | None = None, text: str | None = None):
    """경계 파일(기본 v2 머리). layer=False면 머리 없는 옛 파일(v1)."""
    p = tmp_path / "b.geojson"
    doc = {"type": "FeatureCollection", "features": features}
    if layer is not False:
        doc = {"type": "FeatureCollection", "taraangLayer": layer or {"name": "zone_boundaries", "version": 2}, "features": features}
    p.write_text(text if text is not None else json.dumps(doc))
    return p


# --- 형식 버전(롤백: 옛 서버는 옛 파일 이름만 읽는다) ---


def test_new_format_has_its_own_file_name_so_old_servers_keep_reading_the_old_file():
    assert BOUNDARY_FILE == "korea_zone_boundaries_v2.geojson"
    assert FORMAT_VERSION == 2 and SUPPORTED_VERSIONS == (1, 2)


def test_v1_file_without_a_header_still_reads_but_may_hold_only_polygons(tmp_path):
    poly = mapping(box(300, 420))
    assert len(read_boundaries(write(tmp_path, [feature(poly)], layer=False))) == 1
    with pytest.raises(ValueError, match="v1"):  # 점 Feature는 v2부터다
        read_boundaries(write(tmp_path, [feature(poly), police_point()], layer=False))


@pytest.mark.parametrize("layer, why", [
    ({"name": "zone_boundaries", "version": 3}, "v3"),
    ({"name": "zone_boundaries", "version": 0}, "v0"),
    ({"name": "zone_boundaries", "version": "2"}, "버전"),
    ({"name": "speed_bumps", "version": 2}, "speed_bumps"),
])
def test_a_version_outside_the_supported_range_fails_with_the_reason(tmp_path, layer, why):
    with pytest.raises(ValueError, match=why):
        read_boundaries(write(tmp_path, [feature(mapping(box(300, 420)))], layer=layer))


def test_nan_or_infinity_in_the_file_fails(tmp_path):
    poly = json.dumps(feature(mapping(box(300, 420))))
    for bad in ("NaN", "Infinity", "-Infinity"):
        text = '{"type":"FeatureCollection","taraangLayer":{"name":"zone_boundaries","version":2},"features":[' + poly + ","
        text += police_point_text(bad) + "]}"
        with pytest.raises(ValueError):
            read_boundaries(write(tmp_path, [], text=text))


def police_point_text(lat: str) -> str:
    return json.dumps(police_point()).replace("35.23]", f"{lat}]")


@pytest.mark.parametrize("where", ["polygon", "point"])
def test_coordinates_outside_korea_fail(tmp_path, where):
    poly = mapping(box(300, 420))
    if where == "polygon":
        features = [feature(mapping(Polygon([(10, 10), (10.1, 10), (10.1, 10.1)])))]
    else:
        features = [feature(poly), police_point(lat=10.0, lon=10.0)]
    with pytest.raises(ValueError, match="한국 범위"):
        read_boundaries(write(tmp_path, features))


def test_read_boundaries_keeps_only_child_polygons_and_plausible_limits(tmp_path):
    poly = mapping(box(300, 420))
    layer = read_boundaries(write(tmp_path, [feature(poly, kmh=20), feature(poly, kmh=5), feature(poly, kmh=130), feature(poly, "elderly")]))
    assert len(layer) == 3 and set(layer.kinds) == {"child"}  # 노인보호구역은 싣지 않는다(쓰지 않는다)
    assert layer.speed_limits == [20, None, None]  # 10–120 밖은 모름


def test_read_boundaries_rejects_no_child_polygon_or_a_non_polygon(tmp_path):
    poly = mapping(box(300, 420))
    with pytest.raises(ValueError):
        read_boundaries(write(tmp_path, [feature(poly, "elderly")]))
    with pytest.raises(ValueError):
        read_boundaries(write(tmp_path, []))
    with pytest.raises(ValueError):
        read_boundaries(write(tmp_path, [feature(poly), feature({"type": "Point", "coordinates": [129.08, 35.23]})]))



# --- 재점검 수정 ---


def test_a_short_gap_between_two_pieces_of_the_same_boundary_value_is_bridged():
    """경계 100–200m와 220–320m 사이 20m 관측 조각: 같은 구역 안이 쪼개지면 앱(SchoolZoneSpeedRule)이 안내를 다시 낸다. 잇는다."""
    from test_speed_limits import way

    from tarang_course.roads import RoadLayer

    out = engine.speed_limits(sl_path(), RoadLayer([way(1, 0, 1000, 50, "osm")]), only_boundaries(north_box(100, 200), north_box(220, 320)))
    assert out == [
        {"fromM": 0, "toM": 100, "kmh": 50, "source": "observed"},
        {"fromM": 100, "toM": 320, "kmh": 30, "source": "zone_estimated"},
        {"fromM": 320, "toM": 1000, "kmh": 50, "source": "observed"},
    ]


def test_covers_reaches_the_full_radius_east_and_west_in_the_north():
    """북위 38.5°에서 경계가 동쪽 345m: 반경 350m 안이다(후보를 고르는 사각형이 경도 방향으로 좁으면 놓친다)."""
    lat, lon = 38.5, 128.5
    dlon = 345 / (111_320.0 * math.cos(math.radians(lat)))
    edge = lon + dlon
    poly = Polygon([(edge, lat - 0.0005), (edge + 0.0005, lat - 0.0005), (edge + 0.0005, lat + 0.0005), (edge, lat + 0.0005)])
    assert BoundaryLayer([poly], ["child"], [None]).covers(lat, lon, radius_m=350)


def test_a_facility_is_covered_by_its_own_boundary_not_by_a_neighbours():
    """경계의 원문 시설 점이 FACILITY_MATCH_M 안인 시설만 그 경계로 덮인다. 다른 시설이 차지한 경계(그 시설의 점이 맞는 경계)는
    56m 옆 이웃 시설의 원을 지우지 않는다. 시설 점이 없는 경계는 거리 규칙(시설 중심에서 원 반경 + COVERED_M)."""
    near = Facility(35.0 + 400 / M_PER_DEG, 129.0, 30)  # 경계 A의 시설 점과 100m
    neighbour = Facility(35.0 + 900 / M_PER_DEG, 129.0, 30)  # 경계 B에서 56m. B의 임자는 owner
    owner = Facility(35.0 + 1250 / M_PER_DEG, 129.0, 30)  # 경계 B의 시설 점과 50m
    by_distance = Facility(35.0 + 1900 / M_PER_DEG, 129.0, 30)  # 시설 점 없는 경계 C에서 100m
    boundaries = BoundaryLayer(
        [north_box(380, 450), north_box(956, 1300), north_box(2000, 2050)], ["child"] * 3, [None] * 3,
        facility_points=[(35.0 + 500 / M_PER_DEG, 129.0), (35.0 + 1200 / M_PER_DEG, 129.0), None],
    )
    assert covered_facilities([near, neighbour, owner, by_distance], boundaries, 150).tolist() == [True, False, True, True]


def test_a_boundary_no_facility_claims_still_covers_the_school_it_drifted_from():
    """원문 시설 점이 표준데이터 좌표와 200m 어긋난 그 시설의 경계: 점 근처(FACILITY_MATCH_M)에 다른 시설이 없으면 임자 없는 경계라
    거리 규칙으로 덮는다(같은 학교를 원 어림과 실제 경계로 두 번 알리지 않게)."""
    school = Facility(35.0 + 400 / M_PER_DEG, 129.0, 30)
    boundaries = BoundaryLayer([north_box(450, 600)], ["child"], [None], facility_points=[(35.0 + 600 / M_PER_DEG, 129.0)])
    assert covered_facilities([school], boundaries, 150).tolist() == [True]


def test_an_uncovered_circle_touching_another_schools_boundary_is_one_span():
    """시설 F1(300m, 원 150–450m)은 경계가 없고, 맞닿은 경계(440–600m)는 F2(650m)의 것이다. 같은 30km/h 구역이 맞닿으면 한 구간."""
    f1, f2 = Facility(35.0 + 300 / M_PER_DEG, 129.0, 30), Facility(35.0 + 650 / M_PER_DEG, 129.0, 30)
    boundaries = BoundaryLayer([north_box(440, 600)], ["child"], [None], facility_points=[(35.0 + 600 / M_PER_DEG, 129.0)])
    bounded = BoundedZoneLayer(ZoneLayer([f1, f2], [], [], buffer_m=150), boundaries)
    assert [z.confidence for z in bounded.zone_entries(sl_path())] == [ESTIMATED, VERIFIED]  # 다른 학교: 둘 다 알린다
    assert engine.speed_limits(sl_path(), None, bounded) == [{"fromM": 150, "toM": 600, "kmh": 30, "source": "zone_estimated"}]


def test_read_boundaries_reads_facility_points(tmp_path):
    poly = mapping(box(300, 420))
    with_point = feature(poly) | {"properties": feature(poly)["properties"] | {"facilityLat": 35.23, "facilityLon": 129.08}}
    layer = read_boundaries(write(tmp_path, [with_point, feature(poly)]))
    assert layer.facility_points == [(35.23, 129.08), None]


# --- 이름·시군구 대조(covered_facilities)와 경계 없는 경찰청 구역 ---


def named(m: float, name: str, region: str = "") -> Facility:
    return Facility(35.0 + m / M_PER_DEG, 129.0, 30, name, region)


def test_a_neighbour_close_to_the_facility_point_is_not_covered_when_the_boundary_names_another_facility():
    """솔유치원이 성모어린이집 경계의 원문 시설 점에서 132m(FACILITY_MATCH_M 안): 경계 이름이 성모어린이집이고 그 이름의 시설이
    근처에 있으면 경계는 성모어린이집의 것이다. 솔유치원의 원은 지우지 않는다."""
    owner, neighbour = named(400, "성모어린이집"), named(532, "솔유치원")
    boundaries = BoundaryLayer([north_box(350, 450)], ["child"], [None], facility_points=[(35.0 + 400 / M_PER_DEG, 129.0)],
                               names=[("성모어린이집",)])
    assert covered_facilities([owner, neighbour], boundaries, 150).tolist() == [True, False]


def test_the_same_school_is_covered_by_its_named_boundary_even_when_the_facility_point_drifted():
    """학교 A의 원문 시설 점이 표준데이터 좌표와 250m 어긋났고 그 점 근처에 다른 시설 B가 있다(거리만 보면 B의 경계).
    경계 이름이 A(정식 이름 "서울A초등학교")면 A의 경계다: A는 덮이고 B는 덮이지 않는다."""
    a, b = named(300, "가람초교"), named(560, "다솜어린이집")
    boundaries = BoundaryLayer([north_box(330, 520)], ["child"], [None], facility_points=[(35.0 + 550 / M_PER_DEG, 129.0)],
                               names=[("서울가람초등학교",)])
    assert covered_facilities([a, b], boundaries, 150).tolist() == [True, False]


def test_a_name_match_needs_the_boundary_within_reach_and_beyond_150m_the_same_district():
    """시군구 표기는 자료마다 어긋난다(같은 도로명 주소가 표준데이터 의창구, 경찰청 성산구). 경계에서 150m 안이면 이름만으로,
    그보다 멀면(원 반경 + COVERED_M 안) 시군구까지 맞아야 이름 임자다."""
    far = named(0, "가람초등학교")  # 경계에서 원 반경 + COVERED_M(350m) 밖
    boundaries = BoundaryLayer([north_box(900, 1000)], ["child"], [None], facility_points=[None], names=[("가람초등학교",)],
                               regions=["종로구"])
    assert covered_facilities([far], boundaries, 150).tolist() == [False]
    box_ = BoundaryLayer([north_box(600, 700)], ["child"], [None], facility_points=[None], names=[("가람초등학교",)], regions=["종로구"])
    close_other_gu, far_other_gu, owner = named(560, "가람초등학교", "중구"), named(400, "가람초등학교", "중구"), named(400, "가람초등학교", "종로구")
    assert covered_facilities([close_other_gu, owner], box_, 150).tolist() == [True, True]  # 40m: 표기 차이로 본다
    # 200m 떨어진 다른 구의 같은 이름은 임자가 아니다. 이름 임자가 따로 있으면 경계를 차지하지 못한다
    assert covered_facilities([far_other_gu, named(650, "가람초등학교", "종로구")], box_, 150).tolist() == [False, True]
    assert covered_facilities([owner], box_, 150).tolist() == [True]


def test_without_names_the_distance_rules_are_unchanged():
    near = Facility(35.0 + 400 / M_PER_DEG, 129.0, 30)
    boundaries = BoundaryLayer([north_box(380, 450)], ["child"], [None], facility_points=[(35.0 + 500 / M_PER_DEG, 129.0)],
                               names=[()])
    assert covered_facilities([near], boundaries, 150).tolist() == [True]


def test_read_boundaries_reads_names_members_and_district(tmp_path):
    poly = mapping(box(300, 420))
    f = feature(poly)
    f["properties"] |= {"name": "재동초등학교", "memberNames": ["재동초등학교병설유치원", "운현유치원"], "address": "서울특별시 종로구 북촌로4길 7"}
    layer = read_boundaries(write(tmp_path, [f, feature(poly)]))
    assert layer.names == [("재동초등학교", "재동초등학교병설유치원", "운현유치원"), ()]
    assert layer.regions == ["종로구", ""]


def police_point(lat=35.23, lon=129.08, kind="child", name="새싹유치원"):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": {"zoneKind": kind, "speedLimitKmh": None, "zoneId": "p", "source": "fixture", "name": name,
                           "address": "부산광역시 금정구 장전로 1", "geometrySource": "police_facility_point"}}


def test_read_boundaries_takes_police_facility_points_as_circle_facilities(tmp_path):
    poly = mapping(box(300, 420))
    layer = read_boundaries(write(tmp_path, [feature(poly), police_point(), police_point(kind="elderly")]))
    assert len(layer) == 1  # 폴리곤만 경계
    assert layer.facilities == [Facility(35.23, 129.08, 30, "새싹유치원", "금정구")]  # 노인보호구역 점은 싣지 않는다
    bare = {"type": "Feature", "geometry": {"type": "Point", "coordinates": [129.08, 35.23]}, "properties": feature(poly)["properties"]}
    with pytest.raises(ValueError):  # 표시 없는 점은 여전히 깨진 파일
        read_boundaries(write(tmp_path, [feature(poly), bare]))


def test_police_points_without_a_boundary_are_announced_as_circle_estimates():
    """경계 없는 경찰청 구역(표준데이터에도 없는 곳)은 표준데이터 시설과 같은 원 어림으로 진입·제한속도·회피 영역에 들어간다."""
    police = Facility(35.0 + 700 / M_PER_DEG, 129.0, 30, "새싹유치원")
    boundaries = BoundaryLayer([north_box(100, 200)], ["child"], [30], facilities=[police])
    bounded = BoundedZoneLayer(ZoneLayer([], [], [], buffer_m=150), boundaries)
    assert [z.confidence for z in bounded.zone_entries(sl_path())] == [VERIFIED, ESTIMATED]
    assert police in bounded.school
    # 경로 탐색 회피 영역(custom_model)은 원 어림이다: 경계 폴리곤은 넣지 않고, 경찰청 점 구역의 원은 더한다(server.Settings 주석)
    factors = {"school_zones": "0.5"}
    plain = ZoneLayer([], [], [], buffer_m=150).custom_model({}, factors, 35.0, 129.0, 2000)
    avoid = bounded.custom_model({}, factors, 35.0, 129.0, 2000)
    assert len(avoid.get("areas", {}).get("features", [])) == len(plain.get("areas", {}).get("features", [])) + 1
    assert [z.confidence for z in entries_with_fallback(sl_path(), ZoneLayer([], [], [], buffer_m=150), boundaries)] == [VERIFIED, ESTIMATED]


def test_a_facility_at_the_same_site_as_the_name_owner_shares_its_boundary(monkeypatch):
    """표준데이터가 학교와 병설유치원을 한 좌표로 싣는다("유달초등학교"·"유달병설유치원"). 경계 이름은 학교라 이름 임자는 학교뿐이지만
    같은 자리(SAME_SITE_M 안)의 유치원도 그 경계를 쓴다. 132m 옆 다른 시설은 아니다."""
    from tarang_course import zone_boundaries

    school, kinder, neighbour = named(400, "유달초등학교"), named(400.5, "유달병설유치원"), named(532, "솔유치원")
    boundaries = BoundaryLayer([north_box(350, 450)], ["child"], [None], facility_points=[(35.0 + 400 / M_PER_DEG, 129.0)],
                               names=[("유달초등학교",)])
    assert covered_facilities([school, kinder, neighbour], boundaries, 150).tolist() == [True, True, False]
    monkeypatch.setattr(zone_boundaries, "SAME_SITE_M", 0.1)  # 규칙이 없으면 유치원의 원이 다시 나온다
    assert covered_facilities([school, kinder, neighbour], boundaries, 150).tolist() == [True, False, False]
