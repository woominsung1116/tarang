"""경찰청 보호구역 시설물 현황(도형 행) → 시설 점(scripts/build_facility_layers.py). 좌표 변환기는 가짜를 쓴다."""

import importlib.util
from pathlib import Path

import numpy as np
import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build_facility_layers.py"
M = 1e-5  # 가짜 변환: 원문 1m = 0.00001도


@pytest.fixture(scope="module")
def fl():
    spec = importlib.util.spec_from_file_location("build_facility_layers", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fake(lon0: float):
    return lambda xy: np.column_stack([lon0 + xy[:, 0] * M, 35 + xy[:, 1] * M])


# 5186은 (0, 0)이 (129, 35), 5187은 (0, 0)이 (127, 35)로 떨어지는 가짜. 구역 기준점은 (35.0, 129.0) 근처
TRANSFORMS = {5186: fake(129.0), 5187: fake(127.0)}
REFS = {"z1": (35.0, 129.0), "z2": (35.0, 129.0)}


def shape_row(layer="403_노면표시 현황_횡단보도", wkt="LINESTRING(0 0,0 4)", zone="z1", status="01", **over):
    return {"ptznMngNo": zone, "lyrNm": layer, "fturGeomVl": wkt, "ptznFcltySttsCd": status, **over}


def stripes(x0: float, n: int = 6, gap: float = 1.0) -> list[str]:
    """횡단보도 줄무늬: 폭 0.45m, 길이 4m, 간격 gap."""
    return [f"POLYGON(({x} 0,{x + 0.45} 0,{x + 0.45} 4,{x} 4,{x} 0))" for x in (x0 + k * (0.45 + gap) for k in range(n))]


@pytest.mark.parametrize(
    "layer, status, kind",
    [
        ("501_도로부속물 현황_과속방지턱", "01", "speed_bump"),
        ("404_노면표시 현황_고원식횡단보도", "01", "raised_crossing"),
        ("403_노면표시 현황_횡단보도", "01", "crossing"),
        ("201_신호기(경보등) 현황_신호기", "01", "signal"),
        ("423_노면표시 개선_횡단보도", "03", None),  # 개선
        ("511_도로부속물 제거_과속방지턱", "02", None),  # 제거
        ("403_노면표시 현황_횡단보도", "02", None),  # 계층은 현황인데 상태가 제거
        ("202_신호기(경보등) 현황_경보등", "01", None),  # 대상 아님
        ("301_안전표지 현황", "01", None),
    ],
)
def test_only_current_shapes_of_the_four_target_layers_count(fl, layer, status, kind):
    assert fl.police_kind(shape_row(layer=layer, status=status)) == kind


def test_stripes_of_one_crosswalk_become_one_point_and_a_separate_crosswalk_another(fl):
    rows = [shape_row(wkt=w) for w in stripes(0)] + [shape_row(wkt=w) for w in stripes(20)]
    points, stats = fl.police_facilities(rows, REFS, TRANSFORMS)
    crossings = points["crossing"]
    assert len(crossings) == 2 and [c["shapes"] for c in crossings] == [6, 6]
    # 점은 도형 묶음의 바운딩 박스 중심: 첫 횡단보도 x 0–7.7m, y 0–4m
    first = min(crossings, key=lambda c: c["lon"])
    assert (first["lat"], first["lon"]) == pytest.approx((35 + 2 * M, 129 + 3.85 * M), abs=1e-7)


def test_the_same_drawing_under_two_zone_numbers_counts_once(fl):
    """유치원과 이웃 학교가 한 도면을 같이 쓰면 같은 도형이 두 관리번호로 온다."""
    rows = [shape_row(wkt=w, zone=z) for w in stripes(0) for z in ("z1", "z2")]
    points, stats = fl.police_facilities(rows, REFS, TRANSFORMS)
    assert len(points["crossing"]) == 1 and points["crossing"][0]["shapes"] == 6
    assert points["crossing"][0]["zones"] == ["z1", "z2"]
    assert stats["duplicateShapes"] == 6


def test_a_shape_drawn_in_the_east_origin_is_read_in_the_crs_that_lands_near_its_zone(fl):
    """과속방지턱 일부는 동부원점(5187)으로 그려졌다. 구역 기준점에 가까이 떨어지는 좌표계로 읽는다."""
    bump = "POLYGON((0 0,6 0,6 3.6,0 3.6,0 0))"
    east = f"POLYGON(({200000} 0,{200006} 0,{200006} 3.6,{200000} 3.6,{200000} 0))"  # 5186이면 2도 동쪽, 5187이면 (129, 35)
    rows = [shape_row(layer="501_도로부속물 현황_과속방지턱", wkt=bump), shape_row(layer="501_도로부속물 현황_과속방지턱", wkt=east, zone="z2")]
    points, stats = fl.police_facilities(rows, REFS, TRANSFORMS)
    assert len(points["speed_bump"]) == 1  # 둘이 같은 자리: 한 턱
    assert stats["byCrs"] == {"5186": 1, "5187": 1}


def test_a_shape_far_from_its_zone_in_every_crs_is_dropped(fl):
    rows = [shape_row(wkt="LINESTRING(500000 0,500000 4)"), shape_row(wkt="LINESTRING(0 0,0 4)", zone="unknown")]
    points, stats = fl.police_facilities(rows, REFS, TRANSFORMS)
    assert points["crossing"] == [] and stats["farFromZone"] == 1 and stats["noZoneReference"] == 1


def test_a_zero_length_line_is_a_dot_that_joins_its_neighbours(fl):
    """고원식횡단보도 빗금 일부는 시작점과 끝점이 같은 LINE이다(공덕초 도면 8천여 행). 점으로 읽어 묶음에 넣는다."""
    layer = "404_노면표시 현황_고원식횡단보도"
    rows = [shape_row(layer=layer, wkt="LINESTRING(0 0,0 4)"), shape_row(layer=layer, wkt="LINESTRING(1 2,1 2)"),
            shape_row(layer=layer, wkt="LINESTRING(2 0,2 4)")]
    points, _ = fl.police_facilities(rows, REFS, TRANSFORMS)
    assert [p["shapes"] for p in points["raised_crossing"]] == [3]


def test_signal_symbol_parts_within_the_signal_gap_are_one_signal(fl):
    layer = "201_신호기(경보등) 현황_신호기"
    rows = [shape_row(layer=layer, wkt="LINESTRING(0 0,0 1,1 0.5,0 0)"), shape_row(layer=layer, wkt="POINT(3 0)", scrnExpsrCn="3(노)"),
            shape_row(layer=layer, wkt="POINT(30 0)")]
    points, _ = fl.police_facilities(rows, REFS, TRANSFORMS)
    signals = sorted(points["signal"], key=lambda p: p["lon"])
    assert [s["shapes"] for s in signals] == [2, 1]
    assert signals[0]["labels"] == ["3(노)"] and signals[1]["labels"] == []


def test_each_part_of_a_multi_part_shape_is_read_in_its_own_crs(fl):
    """과속방지턱 HATCH 일부는 한 MULTIPOLYGON 안에 중부원점 조각과 동부원점 조각이 함께 온다(같은 턱을 두 좌표계로 그린 것).
    조각마다 구역에 가까이 떨어지는 좌표계로 읽는다: 한 조각만 잘못 읽어도 묶음 중심이 수십 km 밖으로 간다."""
    wkt = "MULTIPOLYGON(((0 0,6 0,6 3.6,0 3.6,0 0)),((200000 0,200006 0,200006 3.6,200000 3.6,200000 0)))"
    points, stats = fl.police_facilities([shape_row(layer="501_도로부속물 현황_과속방지턱", wkt=wkt)], REFS, TRANSFORMS)
    (bump,) = points["speed_bump"]
    assert (bump["lat"], bump["lon"]) == pytest.approx((35 + 1.8 * M, 129 + 3 * M), abs=1e-7)
    assert stats["byCrs"] == {"5186": 1, "5187": 1}


# --- 레이어에 더하기(기존 OSM·공공 점과 15m 규칙으로 합친다) ---


@pytest.fixture
def layers(fl, monkeypatch):
    """원문 읽기를 가짜로 바꾸고 write가 받은 (fields, rows, stats)를 모은다."""
    out = {}
    monkeypatch.setattr(fl, "write", lambda name, desc, attr, fields, rows, stats: out.update({name: (attr, rows, stats)}))
    monkeypatch.setattr(fl, "std_rows", lambda slug: ([], None))
    return out


def east(m: float) -> float:
    return 129.0 + m / (111_320.0 * 0.8192)


def test_police_bumps_join_the_speed_bump_layer_before_the_address_level_public_points(fl, layers, monkeypatch):
    monkeypatch.setattr(fl, "osm_rows", lambda name: [{"lat": 35.0, "lon": 129.0, "kind": "hump", "road": "residential"}] if name == "speed_bumps" else [])
    mois = [{"WGS84_LAT": "35.0", "WGS84_LOT": str(east(108)), "SPDMDB_SHP_SE": "원호형", "CNTNS_YN": "N"},
            {"WGS84_LAT": "35.0", "WGS84_LOT": str(east(108)), "SPDMDB_SHP_SE": "원호형", "CNTNS_YN": "N"}]  # 한 좌표 2행: approx
    monkeypatch.setattr(fl, "raw_rows", lambda slug, rows_of=None: (mois, {"dir": "x"}) if slug == "speed_bumps_mois" else ([], None))
    police = {"speed_bump": [{"lat": 35.0, "lon": east(10)}, {"lat": 35.0, "lon": east(100)}]}
    monkeypatch.setattr(fl, "police_points", lambda: (police, {"dataset": "경찰청"}))
    fl.speed_bumps()
    attr, rows, stats = layers["speed_bumps"]
    assert [(r["sources"], r["approx"]) for r in rows] == [(["osm", "police"], False), (["police", "mois"], False)]
    assert rows[1]["lon"] == pytest.approx(east(100))  # 공공 주소 대표점이 아니라 경찰청 도면 위치
    assert stats["police"] == 2 and stats["policeMergedWithin15m"] == 1 and stats["policeSource"] == {"dataset": "경찰청"}
    assert fl.ATTR_POLICE in attr


def test_police_crossings_join_with_raised_from_the_drawing_layer(fl, layers, monkeypatch):
    osm = [{"lat": 35.0, "lon": 129.0, "signals": True, "raised": None, "road": "residential"}]
    monkeypatch.setattr(fl, "osm_rows", lambda name: osm if name == "crossings" else [])
    police = {"crossing": [{"lat": 35.0, "lon": east(50)}], "raised_crossing": [{"lat": 35.0, "lon": east(5)}]}
    monkeypatch.setattr(fl, "police_points", lambda: (police, {"dataset": "경찰청"}))
    fl.crossings()
    attr, rows, stats = layers["crossings"]
    assert [(r["sources"], r["signals"], r["raised"], r["carRoad"]) for r in rows] == [
        (["osm", "police"], True, True, True),  # 고원식이 OSM 점에 합쳐져 raised를 채운다
        (["police"], None, False, None),  # 신호 유무는 모른다(도면 신호기로 추정하지 않는다: PROVENANCE)
    ]
    assert stats["police"] == 2 and stats["policeRaised"] == 1 and stats["policeMergedWithin15m"] == 1


def test_without_police_raw_data_the_layers_are_as_before(fl, layers, monkeypatch):
    monkeypatch.setattr(fl, "osm_rows", lambda name: [{"lat": 35.0, "lon": 129.0, "signals": None, "raised": None, "road": "residential"}])
    monkeypatch.setattr(fl, "police_points", lambda: ({}, None))
    fl.crossings()
    attr, rows, stats = layers["crossings"]
    assert len(rows) == 1 and stats["police"] == 0 and fl.ATTR_POLICE not in attr


def test_police_points_merge_into_existing_points_but_not_into_each_other(fl, layers, monkeypatch):
    """도면 점은 이미 시설 단위로 묶였다: 한 교차로의 두 횡단보도(10m)는 둘로 남긴다. 15m 규칙은 기존 OSM·공공 점과만."""
    monkeypatch.setattr(fl, "osm_rows", lambda name: [])
    police = {"crossing": [{"lat": 35.0, "lon": 129.0}, {"lat": 35.0, "lon": east(10)}]}
    monkeypatch.setattr(fl, "police_points", lambda: (police, {"dataset": "경찰청"}))
    fl.crossings()
    attr, rows, stats = layers["crossings"]
    assert len(rows) == 2 and stats["policeMergedWithin15m"] == 0


# --- 도형 크기 상한(geo.read_wkt) ---


def many_vertices(n: int) -> str:
    return "LINESTRING(" + ",".join(f"{k * 0.001:.3f} 0" for k in range(n)) + ")"


def test_oversized_shapes_are_dropped_and_counted(fl):
    from tarang_course.geo import WKT_MAX_CHARS, WKT_MAX_VERTICES

    rows = [shape_row(wkt=many_vertices(WKT_MAX_VERTICES + 1)), shape_row(wkt="POINT(0 0)" + " " * WKT_MAX_CHARS), shape_row()]
    points, stats = fl.police_facilities(rows, REFS, TRANSFORMS)
    assert stats["oversizedGeometry"] == 2 and len(points["crossing"]) == 1
    assert fl.police_facilities([shape_row()], REFS, TRANSFORMS)[1]["oversizedGeometry"] == 0  # 늘 집계에 있다


def test_oversized_zone_reference_shapes_are_skipped_and_counted(fl, tmp_path):
    import gzip
    import json
    from collections import Counter

    from tarang_course.geo import WKT_MAX_VERTICES

    items = [{"ptznMngNo": 1, "fturGeomVl": "POINT(0 0)"}, {"ptznMngNo": 2, "fturGeomVl": many_vertices(WKT_MAX_VERTICES + 1)}]
    (tmp_path / "11110_p001.json.gz").write_bytes(gzip.compress(json.dumps({"response": {"body": {"items": {"item": items}}}}).encode()))
    stats = Counter()
    refs = fl.police_zone_refs(tmp_path, lambda xy: np.column_stack([129 + xy[:, 0] * M, 35 + xy[:, 1] * M]), stats)
    assert list(refs) == ["1"] and stats["oversizedGeometry"] == 1
