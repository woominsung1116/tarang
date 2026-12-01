"""경찰청 보호구역 현황 원문 → 실제 경계 레이어 변환(scripts/build_zone_boundaries.py). 좌표 변환기는 가짜를 쓴다."""

import gzip
import importlib.util
import json
from collections import Counter
from pathlib import Path

import numpy as np
import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build_zone_boundaries.py"
SQUARE = "POLYGON((0 0,100 0,100 100,0 100,0 0))"


@pytest.fixture(scope="module")
def bz():
    spec = importlib.util.spec_from_file_location("build_zone_boundaries", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def to_wgs84(xy):
    """원문 1m = 0.00001도, 원점 (129, 35)."""
    return np.column_stack([129 + xy[:, 0] * 1e-5, 35 + xy[:, 1] * 1e-5])


def row(**over):
    base = {"ptznMngNo": 264101008795, "trgtFcltNm": " 구서초등학교 ", "fcltTypeCd": "1", "useYn": "Y", "sggCd": "26410",
            "roadNmAddr": "부산광역시 금정구 구서중앙로 35", "fturGeomVl": f"GEOMETRYCOLLECTION(POINT(50 50),{SQUARE})"}
    return {**base, **over}


def test_zone_polygon_becomes_a_lon_lat_feature(bz):
    feature, why = bz.to_feature(row(), to_wgs84)
    assert why == ""
    assert feature["properties"] == {"zoneKind": "child", "speedLimitKmh": None, "zoneId": "264101008795", "source": bz.SOURCE,
                                     "name": "구서초등학교", "sggCd": "26410", "address": "부산광역시 금정구 구서중앙로 35",
                                     "facilityLat": pytest.approx(35.0005), "facilityLon": pytest.approx(129.0005)}
    assert feature["geometry"]["type"] == "Polygon"
    lons, lats = zip(*feature["geometry"]["coordinates"][0])
    assert (min(lons), max(lons), min(lats), max(lats)) == pytest.approx((129, 129.001, 35, 35.001))


@pytest.mark.parametrize("code, kind", [("1", "child"), ("2", "elderly"), ("3", "disabled")])
def test_facility_type_code_maps_to_zone_kind(bz, code, kind):
    assert bz.to_feature(row(fcltTypeCd=code), to_wgs84)[0]["properties"]["zoneKind"] == kind


@pytest.mark.parametrize("over, why", [
    ({"fturGeomVl": "MULTIPOINT((50 50))"}, "noPolygon"),  # 시설 점만 입력한 구역
    ({"fturGeomVl": None}, "noPolygon"),
    ({"fturGeomVl": "POLYGON((0 0,"}, "noPolygon"),  # 깨진 WKT
    ({"fturGeomVl": "POLYGON((0 0,0.1 0,0.1 0.1,0 0))"}, "noPolygon"),  # 그리다 만 조각
    ({"useYn": "N"}, "notInUse"),
    ({"fcltTypeCd": "9"}, "unknownKind"),
    ({"fturGeomVl": "POLYGON((900000 0,900100 0,900100 100,900000 0))"}, "outsideKorea"),
])
def test_rows_without_a_usable_boundary_are_dropped_with_a_reason(bz, over, why):
    assert bz.to_feature(row(**over), to_wgs84) == (None, why)


def test_several_polygons_of_one_zone_are_one_geometry(bz):
    wkt = f"GEOMETRYCOLLECTION(POINT(50 50),{SQUARE},POLYGON((50 50,150 50,150 150,50 150,50 50)),POLYGON((500 500,600 500,600 600,500 500)))"
    geometry = bz.to_feature(row(fturGeomVl=wkt), to_wgs84)[0]["geometry"]
    assert geometry["type"] == "MultiPolygon" and len(geometry["coordinates"]) == 2  # 겹친 둘은 하나로


def test_self_crossing_polygon_is_repaired_not_dropped(bz):
    bowtie = "POLYGON((0 0,100 100,100 0,0 100,0 0))"
    feature, why = bz.to_feature(row(fturGeomVl=bowtie), to_wgs84)
    assert why == "" and feature["geometry"]["type"] == "MultiPolygon"


def test_read_rows_takes_every_page_and_skips_empty_responses(bz, tmp_path):
    def page(name, body):
        (tmp_path / name).write_bytes(gzip.compress(json.dumps({"response": body}).encode()))

    page("26410_p001.json.gz", {"header": {"resultCode": "00"}, "body": {"items": {"item": [row(), row(ptznMngNo=2)]}, "totalCount": 3}})
    page("26410_p002.json.gz", {"header": {"resultCode": "00"}, "body": {"items": {"item": row(ptznMngNo=3)}, "totalCount": 3}})
    page("11110_p001.json.gz", {"header": {"resultCode": "03", "resultMsg": "조회된 데이터가 없습니다. : 0건"}})
    assert sorted(r["ptznMngNo"] for r in bz.read_rows(tmp_path)) == [2, 3, 264101008795]


def standard(tmp_path, entries):
    features = [{"properties": {"name": n, "address": a, "lat": lat, "lon": lon}} for n, a, lat, lon in entries]
    path = tmp_path / "standard.geojson"
    path.write_text(json.dumps({"features": features}))
    return path


def test_crs_check_measures_distance_to_the_same_named_facility(bz, tmp_path):
    # 시설 점 (50, 50) → (129.0005, 35.0005). 표준데이터는 북쪽으로 0.0001도(약 11m)
    path = standard(tmp_path, [("구서초등학교", "부산광역시 금정구 구서중앙로 35", 35.0006, 129.0005)])
    check = bz.crs_check([row()], to_wgs84, path)
    assert check["pairs"] == 1 and check["medianM"] == pytest.approx(11.1, abs=0.2) and check["within100mShare"] == 1.0


def test_crs_check_ignores_ambiguous_names_and_other_provinces(bz, tmp_path):
    path = standard(tmp_path, [("구서초등학교", "서울특별시 종로구 1", 37.5, 127.0),  # 다른 시도의 같은 이름
                               ("중앙초등학교", "부산광역시 a", 35.1, 129.0), ("중앙초등학교", "부산광역시 b", 35.2, 129.1)])
    rows = [row(), row(ptznMngNo=2, trgtFcltNm="중앙초등학교")]
    assert bz.crs_check(rows, to_wgs84, path)["pairs"] == 0


def test_crs_check_without_standard_data_says_so(bz, tmp_path):
    assert bz.crs_check([row()], to_wgs84, tmp_path / "missing.geojson")["pairs"] == 0


def test_polygon_that_make_valid_turns_into_a_multipolygon_inside_a_collection_is_kept(bz):
    # 꼬인 고리 + 되돌아오는 꼬리: make_valid가 GeometryCollection(MultiPolygon, LineString)을 준다(실제 원문 111401011499 같은 모양)
    bowtie_with_spike = "POLYGON((0 0,100 100,100 0,150 0,100 0,0 100,0 0))"
    _, area = bz.split_geometry(f"GEOMETRYCOLLECTION(POINT(50 50),{bowtie_with_spike})")
    assert area is not None and area.area == pytest.approx(5000)


def test_flatten_reaches_polygons_nested_in_collections(bz):
    import shapely

    nested = shapely.from_wkt("GEOMETRYCOLLECTION(MULTIPOLYGON(((0 0,10 0,10 10,0 0)),((20 0,30 0,30 10,20 0))),LINESTRING(0 0,1 1))")
    assert [p.geom_type for p in bz.polygons_in(nested)] == ["Polygon", "Polygon"]


def test_a_zone_without_a_facility_point_has_null_facility_coordinates(bz):
    """원문 시설 점은 표준데이터 시설과 경계를 짝짓는 데 쓴다(tarang_course.zone_boundaries.covered_facilities). 없으면 null."""
    feature, _ = bz.to_feature(row(fturGeomVl=SQUARE), to_wgs84)
    assert feature["properties"]["facilityLat"] is None and feature["properties"]["facilityLon"] is None


# --- 같은 경계를 쓰는 시설(대표 관리번호)과 경계 없는 구역(A3) ---

from tarang_course.zones import Facility  # noqa: E402


def lone(n, name, x=50, y=50, rprs=None, **over):
    """폴리곤 없이 시설 점만 있는 행. 시설 점 (x, y) → (129 + x·1e-5, 35 + y·1e-5)."""
    return row(ptznMngNo=n, trgtFcltNm=name, fturGeomVl=f"MULTIPOINT(({x} {y}))", rprsPtznMngNo=rprs, **over)


def test_rows_sharing_a_representative_boundary_become_member_names(bz):
    rows = [row(), lone(2, "구서초등학교병설유치원", rprs=264101008795), lone(3, "구서유치원", rprs=264101008795)]
    features, dropped = bz.build(rows, to_wgs84, {"child": [], "elderly": []})
    assert [f["geometry"]["type"] for f in features] == ["Polygon"]
    assert features[0]["properties"]["memberNames"] == ["구서초등학교병설유치원", "구서유치원"]
    assert dropped == {"sharesBoundary": 2}


def test_a_zone_with_only_a_facility_point_is_kept_as_a_point_unless_standard_data_has_it(bz):
    standard = {"child": [Facility(35.0005 + 300 / 111_320, 129.0005, 30, "장전유치원", "금정구")], "elderly": []}  # 300m 북쪽
    rows = [row(), lone(2, "새싹어린이집"), lone(3, "장전유치원"), lone(4, "장전유치원", sggCd="11110", roadNmAddr="서울특별시 종로구 1"),
            lone(5, "외딴초등학교", rprs=99)]  # 대표 관리번호의 경계가 없으면 혼자인 구역
    features, dropped = bz.build(rows, to_wgs84, standard)
    points = {f["properties"]["zoneId"]: f for f in features if f["geometry"]["type"] == "Point"}
    assert sorted(points) == ["2", "4", "5"]  # 3은 표준데이터에 있다(이름·시군구가 맞고 500m 안). 4는 시군구가 다르다
    assert points["2"]["geometry"]["coordinates"] == pytest.approx([129.0005, 35.0005])
    assert points["2"]["properties"]["geometrySource"] == "police_facility_point" == bz.FACILITY_POINT_SOURCE
    assert points["2"]["properties"]["address"] == "부산광역시 금정구 구서중앙로 35"
    assert dropped == {"inStandardData": 1}


def test_point_zones_are_checked_like_boundaries(bz):
    rows = [row(), lone(2, "a", useYn="N"), lone(3, "b", fcltTypeCd="9"), lone(4, "c", x=900000), row(ptznMngNo=5, fturGeomVl=None)]
    features, dropped = bz.build(rows, to_wgs84, {"child": [], "elderly": []})
    assert len(features) == 1 and dropped == {"notInUse": 1, "unknownKind": 1, "outsideKorea": 1, "noGeometry": 1}


def test_point_zones_load_as_circle_facilities(bz, tmp_path):
    """서버 로더(zone_boundaries.read_boundaries)가 점 Feature를 원 어림 시설로 읽는다."""
    from tarang_course.zone_boundaries import read_boundaries

    features, _ = bz.build([row(), lone(2, "새싹어린이집")], to_wgs84, {"child": [], "elderly": []})
    path = tmp_path / "b.geojson"
    path.write_text(json.dumps(bz.document(features, {"raw": "20261201"})))
    layer = read_boundaries(path)
    assert len(layer) == 1 and [f.name for f in layer.facilities] == ["새싹어린이집"]
    assert layer.names == [("구서초등학교",)]


# --- 형식 버전과 만든 근거(롤백: 새 형식은 새 파일 이름) ---


def test_output_is_the_versioned_file_the_server_reads(bz):
    from tarang_course.zone_boundaries import BOUNDARY_FILE

    assert bz.OUT.name == BOUNDARY_FILE == "korea_zone_boundaries_v2.geojson"


def test_document_carries_layer_name_version_and_what_it_was_built_from(bz, tmp_path):
    from tarang_course.zone_boundaries import FORMAT_VERSION, LAYER_NAME, format_version

    raw = tmp_path / "20261201"
    raw.mkdir()
    for name in ("11110_p001.json.gz", "11140_p001.json.gz"):
        (raw / name).write_bytes(gzip.compress(name.encode(), mtime=0))
    (raw / "manifest.json").write_text("{}")  # 원문 해시는 쪽 파일만 본다
    built = bz.built_from(raw)
    assert built["raw"] == "20261201" and len(built["rawSha256"]) == 64 and built["rawFiles"] == 2
    assert built["gitCommit"] is None or len(built["gitCommit"].removesuffix("+dirty")) == 40
    doc = bz.document([], built)
    assert doc["taraangLayer"] == {"name": LAYER_NAME, "version": FORMAT_VERSION, "builtFrom": built}
    assert format_version(doc) == FORMAT_VERSION
    (raw / "11140_p001.json.gz").write_bytes(gzip.compress(b"changed", mtime=0))
    assert bz.built_from(raw)["rawSha256"] != built["rawSha256"]


def test_oversized_boundary_shapes_are_dropped_and_counted(bz, tmp_path):
    from tarang_course.geo import WKT_MAX_VERTICES

    ring = ",".join(f"{50 + 40 * np.cos(t):.4f} {50 + 40 * np.sin(t):.4f}" for t in np.linspace(0, 2 * np.pi, WKT_MAX_VERTICES + 1))
    huge = row(ptznMngNo=7, fturGeomVl=f"GEOMETRYCOLLECTION(POINT(50 50),POLYGON(({ring})))")
    assert bz.to_feature(huge, to_wgs84) == (None, "oversizedGeometry")
    features, dropped = bz.build([row(), huge], to_wgs84, {"child": [], "elderly": []})
    assert len(features) == 1 and dropped == {"oversizedGeometry": 1}
    path = standard(tmp_path, [("구서초등학교", "부산광역시 금정구 구서중앙로 35", 35.0006, 129.0005)])
    assert bz.crs_check([huge], to_wgs84, path)["pairs"] == 0  # 대조에서도 버린다
    assert bz.crs_check([row()], to_wgs84, path)["pairs"] == 1


def test_polygon_pieces_far_from_the_facility_point_are_dropped_and_counted(bz):
    """경찰청 원문에는 시설에서 수 km 떨어진 폴리곤 조각이 섞여 있다. 시설 점에서 FRAGMENT_MAX_M(2km) 넘게 떨어진 조각은 버리고 센다."""
    far = "POLYGON((3000 3000,3100 3000,3100 3100,3000 3100,3000 3000))"  # 시설 점(50, 50)에서 약 4.2km
    counter = Counter()
    feature, why = bz.to_feature(row(fturGeomVl=f"GEOMETRYCOLLECTION(POINT(50 50),{SQUARE},{far})"), to_wgs84, counter)
    assert why == "" and feature["geometry"]["type"] == "Polygon"  # 가까운 조각만 남는다
    assert counter == {"farFragments": 1} and bz.FRAGMENT_MAX_M == 2000
    only_far, why = bz.to_feature(row(fturGeomVl=f"GEOMETRYCOLLECTION(POINT(50 50),{far})"), to_wgs84, counter)
    assert only_far is None and why == "noPolygon"  # 조각이 다 멀면 경계 없는 구역(점 Feature 후보)
    assert bz.to_feature(row(fturGeomVl=f"GEOMETRYCOLLECTION({SQUARE},{far})"), to_wgs84)[1] == ""  # 시설 점이 없으면 거르지 않는다
