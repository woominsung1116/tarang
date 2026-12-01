"""경찰청 전국 보호구역 현황 원문을 실제 경계 레이어(data/public/zones/korea_zone_boundaries_v2.geojson)로 바꾼다.

원문: collect_facilities.py zone-list가 받은 data/public/zones/raw/police_zone_list/<YYYYMMDD>/<시군구코드>_p<쪽>.json.gz.
행마다 fturGeomVl(WKT)이 있다: GEOMETRYCOLLECTION(POINT(시설), POLYGON(구역)…) 또는 시설 점뿐인 MULTIPOINT.
좌표계는 응답에 적혀 있지 않다. 중부원점 TM(EPSG:5181)으로 읽고, 그 가정은 실행할 때마다 표준데이터의 시설 좌표와
대조해 확인한다(같은 시군구·같은 시설명. 중앙 거리가 CRS_CHECK_MAX_M를 넘으면 파일을 쓰지 않고 멈춘다).

출력 형식은 tarang_course/zone_boundaries.py가 읽는 그대로(형식 v2: 최상위 taraangLayer에 이름·버전·만든 근거, document): Feature마다 Polygon/MultiPolygon(lon, lat)과
properties {zoneKind, speedLimitKmh, zoneId, source, name, sggCd, address, memberNames, facilityLat, facilityLon}. 제한속도 필드는
원문에 없어 null이다. facilityLat·facilityLon은 원문의 시설 점(WGS84, 없으면 null), memberNames는 대표 관리번호로 이 경계를 같이
쓰는 시설(폴리곤 없는 행)의 이름, address는 도로명(없으면 지번) 주소다. 서버는 이것들로 표준데이터 시설과 그 시설의 경계를
짝짓는다(tarang_course.zone_boundaries.boundary_owners: 이름·시군구, 아니면 시설 점 거리).
경계도 대표 경계도 없이 시설 점만 있는 구역 가운데 표준데이터에 없는 곳은 점 Feature(geometrySource: "police_facility_point")로
같은 파일에 넣는다. 서버는 이것을 표준데이터 시설처럼 원 어림으로 쓴다(build 참고).

사용: uv run --with pyproj python scripts/build_zone_boundaries.py [--date YYYYMMDD]
"""

import argparse
import gzip
import json
import statistics
from collections import Counter
from pathlib import Path

import numpy as np
import shapely
import shapely.geometry

from tarang_course.geo import OversizedGeometry, read_wkt
from tarang_course.provenance import files_digest, git_commit
from tarang_course.zone_boundaries import BOUNDARY_FILE, FACILITY_POINT_SOURCE, FORMAT_VERSION, LAYER_NAME
from tarang_course.zones import Facility, facility_name_keys, load_zone_layer, region_key, same_facility

ROOT = Path(__file__).resolve().parents[1]
ZONES = ROOT / "data" / "public" / "zones"
RAW = ZONES / "raw" / "police_zone_list"
OUT = ZONES / BOUNDARY_FILE  # 형식을 바꾸면 이름도 바뀐다(옛 서버는 옛 이름만 읽는다)
REPORT = ZONES / "build_report_boundaries.json"
STANDARD_SCHOOL = ZONES / "korea_school_zones.geojson"
SOURCE = "경찰청_전국 보호구역 현황 (https://www.data.go.kr/data/15142010/openapi.do)"
SOURCE_CRS = 5181
KINDS = {"1": "child", "2": "elderly", "3": "disabled"}
KOREA_BBOX = (124.0, 33.0, 132.0, 39.0)  # lon/lat — tarang_course.regions.KOREA_BBOX와 같다
MIN_AREA_M2 = 1.0  # 이보다 작은 조각은 그리다 만 도형으로 보고 버린다
# 시설 점에서 이보다 먼 폴리곤 조각은 버린다(원문에 다른 구역의 조각이 붙어 있다. 리포트 dropped.farFragments에 조각 수)
FRAGMENT_MAX_M = 2000.0
CRS_CHECK_MAX_M = 150.0
CRS_CHECK_MIN_PAIRS = 20
# 경계 없는 구역이 표준데이터에 있는지: 이름·시군구가 맞는 표준데이터 시설이 이 거리 안. 2026-12-01 원문의 경계 없는 구역 893곳에서
# 이름·시군구가 맞는 가장 가까운 시설까지 거리가 50m 안 380 · 150m 안 745 · 300m 769 · 500m 774 · 1km 777곳으로 500m부터 거의
# 늘지 않는다(좌표 대조 p90 117.7m보다 넓게, 같은 이름의 다른 시설을 잡지 않을 만큼)
STANDARD_MATCH_M = 500.0
M_PER_DEG_LAT = 111_320.0


def read_rows(directory: Path) -> list[dict]:
    rows = []
    for f in sorted(directory.glob("*_p*.json.gz")):
        body = json.loads(gzip.decompress(f.read_bytes()))["response"].get("body") or {}
        items = (body.get("items") or {}).get("item") or []
        rows.extend(items if isinstance(items, list) else [items])
    return rows


def polygons_in(geom) -> list:
    """geom 안의 Polygon을 모두. make_valid는 GeometryCollection 안에 MultiPolygon을 담아 돌려주기도 해서 끝까지 편다."""
    if geom.geom_type == "Polygon":
        return [geom]
    if geom.geom_type in ("MultiPolygon", "GeometryCollection"):
        return [p for g in shapely.get_parts(geom) for p in polygons_in(g)]
    return []


def split_geometry(wkt: str | None):
    """(시설 점 | None, 구역 폴리곤 | None). 원문 좌표계 그대로. 읽을 수 없는 값은 (None, None). 상한(geo.read_wkt)을 넘으면
    OversizedGeometry."""
    if not wkt:
        return None, None
    try:
        geom = read_wkt(wkt)
    except shapely.errors.GEOSException:
        return None, None
    parts = shapely.get_parts(geom) if geom.geom_type == "GeometryCollection" else [geom]
    points = [p for g in parts for p in shapely.get_parts(g) if p.geom_type == "Point"]
    polygons = [p for g in parts for p in polygons_in(shapely.make_valid(g)) if p.area >= MIN_AREA_M2]
    area = shapely.union_all(polygons) if polygons else None
    return (points[0] if points else None), area


def address(row: dict) -> str:
    return (row.get("roadNmAddr") or row.get("lotnoAddr") or "").strip()


def usable(row: dict) -> str:
    """쓸 수 있는 행이면 "", 아니면 버린 까닭."""
    if row.get("useYn") != "Y":
        return "notInUse"
    if KINDS.get(str(row.get("fcltTypeCd"))) is None:
        return "unknownKind"
    return ""


def in_korea(west: float, south: float, east: float, north: float) -> bool:
    return KOREA_BBOX[0] <= west and east <= KOREA_BBOX[2] and KOREA_BBOX[1] <= south and north <= KOREA_BBOX[3]


def near_pieces(point, area, counter: Counter | None = None):
    """area(원문 좌표계, m) 중 시설 점에서 FRAGMENT_MAX_M 안의 조각만. 시설 점이 없으면 그대로. 다 멀면 None. 버린 조각 수를 counter에."""
    if point is None or area is None:
        return area
    pieces = polygons_in(area)
    near = [p for p in pieces if p.distance(point) <= FRAGMENT_MAX_M]
    if counter is not None and len(near) < len(pieces):
        counter["farFragments"] += len(pieces) - len(near)
    return shapely.union_all(near) if near else None


def to_feature(row: dict, to_wgs84, counter: Counter | None = None) -> tuple[dict | None, str]:
    """(Feature | None, 버린 까닭 | ""). counter: 시설 점에서 먼 조각 수(farFragments)를 센다."""
    why = usable(row)
    if why:
        return None, why
    kind = KINDS[str(row.get("fcltTypeCd"))]
    try:
        point, area = split_geometry(row.get("fturGeomVl"))
    except OversizedGeometry:
        return None, "oversizedGeometry"
    area = near_pieces(point, area, counter)
    if area is None:
        return None, "noPolygon"
    geom = shapely.set_precision(shapely.transform(area, to_wgs84), 1e-6)
    if geom.is_empty:
        return None, "noPolygon"
    if not in_korea(*geom.bounds):
        return None, "outsideKorea"
    flon, flat = shapely.get_coordinates(shapely.transform(point, to_wgs84))[0] if point is not None else (None, None)
    props = {"zoneKind": kind, "speedLimitKmh": None, "zoneId": str(row["ptznMngNo"]), "source": SOURCE,
             "name": (row.get("trgtFcltNm") or "").strip(), "sggCd": str(row.get("sggCd") or ""), "address": address(row),
             "facilityLat": None if flat is None else round(float(flat), 6), "facilityLon": None if flon is None else round(float(flon), 6)}
    return {"type": "Feature", "properties": props, "geometry": shapely.geometry.mapping(geom)}, ""


def point_feature(row: dict, to_wgs84) -> tuple[dict | None, str]:
    """폴리곤 없이 시설 점만 있는 구역 → 점 Feature(geometrySource: FACILITY_POINT_SOURCE). (Feature | None, 버린 까닭 | "")."""
    why = usable(row)
    if why:
        return None, why
    point, _ = split_geometry(row.get("fturGeomVl"))
    if point is None:
        return None, "noGeometry"
    lon, lat = (round(float(v), 6) for v in shapely.get_coordinates(shapely.transform(point, to_wgs84))[0])
    if not in_korea(lon, lat, lon, lat):
        return None, "outsideKorea"
    props = {"zoneKind": KINDS[str(row.get("fcltTypeCd"))], "speedLimitKmh": None, "zoneId": str(row["ptznMngNo"]), "source": SOURCE,
             "name": (row.get("trgtFcltNm") or "").strip(), "sggCd": str(row.get("sggCd") or ""), "address": address(row),
             "geometrySource": FACILITY_POINT_SOURCE, "memberNames": []}
    return {"type": "Feature", "properties": props, "geometry": {"type": "Point", "coordinates": [lon, lat]}}, ""


def in_standard(feature: dict, standard: list[Facility]) -> bool:
    """점 Feature의 구역이 표준데이터에 있는가: STANDARD_MATCH_M 안에 같은 시설(zones.same_facility: 이름이 맞고, NAME_ONLY_M보다
    멀면 시군구도 맞는)이 있다."""
    p = feature["properties"]
    lon, lat = feature["geometry"]["coordinates"]
    keys, region = facility_name_keys(p["name"]), region_key(p["address"])
    kx = M_PER_DEG_LAT * np.cos(np.radians(lat))
    for f in standard:
        if abs(f.lat - lat) * M_PER_DEG_LAT > STANDARD_MATCH_M:
            continue
        d = float(np.hypot((f.lon - lon) * kx, (f.lat - lat) * M_PER_DEG_LAT))
        if d <= STANDARD_MATCH_M and same_facility(keys, region, facility_name_keys(f.name), f.region, d):
            return True
    return False


def build(rows: list[dict], to_wgs84, standard: dict[str, list[Facility]]) -> tuple[list[dict], Counter]:
    """(Feature 목록, 버린 까닭별 행 수). 경계가 있는 구역은 폴리곤 Feature. 폴리곤 없는 행은
    - 대표 관리번호(rprsPtznMngNo)가 경계 있는 다른 구역이면 그 경계를 같이 쓰는 시설이다: 그 Feature의 memberNames에 이름을
      더한다(sharesBoundary). 서버는 이 이름까지 대조해 표준데이터 시설과 경계를 짝짓는다.
    - 아니면 경계 없는 구역이다. 표준데이터에 있으면 버리고(inStandardData: 서버가 이미 원 어림으로 쓴다), 없으면 점 Feature.
    standard: 종류(child·elderly) → 표준데이터 시설(장애인보호구역은 노인·장애인 표준데이터와 대조한다)."""
    features, dropped, by_zone, lone = [], Counter(), {}, []
    for row in rows:
        feature, why = to_feature(row, to_wgs84, dropped)
        if why == "noPolygon":
            lone.append(row)
        elif feature is None:
            dropped[why] += 1
        elif feature["properties"]["zoneId"] in by_zone:
            dropped["duplicateZoneId"] += 1
        else:
            feature["properties"]["memberNames"] = []
            by_zone[feature["properties"]["zoneId"]] = feature
            features.append(feature)
    for row in lone:
        rprs = str(row.get("rprsPtznMngNo") or "")
        if rprs != str(row["ptznMngNo"]) and rprs in by_zone:
            name = (row.get("trgtFcltNm") or "").strip()
            if name:
                by_zone[rprs]["properties"]["memberNames"].append(name)
            dropped["sharesBoundary"] += 1
            continue
        feature, why = point_feature(row, to_wgs84)
        if feature is None:
            dropped[why] += 1
        elif feature["properties"]["zoneId"] in by_zone:
            dropped["duplicateZoneId"] += 1
        elif in_standard(feature, standard["elderly" if feature["properties"]["zoneKind"] != "child" else "child"]):
            dropped["inStandardData"] += 1
        else:
            by_zone[feature["properties"]["zoneId"]] = feature
            features.append(feature)
    features.sort(key=lambda f: f["properties"]["zoneId"])
    return features, dropped


def built_from(directory: Path) -> dict:
    """이 레이어를 만든 원문(날짜 폴더 이름, 쪽 파일 해시)과 코드 커밋. 원문은 7MB 안팎이라 파일을 그대로 해시한다."""
    raw = files_digest(list(directory.glob("*_p*.json.gz")))
    return {"raw": directory.name, "rawSha256": raw["sha256"], "rawFiles": raw["files"], "gitCommit": git_commit(ROOT)}


def document(features: list[dict], built: dict) -> dict:
    """경계 레이어 파일 내용. 서버(zone_boundaries.format_version)는 taraangLayer의 이름·버전을 보고 읽을 수 있는지 가린다."""
    return {"type": "FeatureCollection", "taraangLayer": {"name": LAYER_NAME, "version": FORMAT_VERSION, "builtFrom": built},
            "features": features}


def crs_check(rows: list[dict], to_wgs84, standard: Path = STANDARD_SCHOOL) -> dict:
    """원문 시설 점을 SOURCE_CRS로 읽은 좌표와 표준데이터 시설 좌표의 거리(같은 시도·같은 시설명이 한 번씩만 나오는 것끼리)."""
    if not standard.exists():
        return {"pairs": 0, "note": f"{standard.name} 없음: 대조하지 못함"}
    named: dict[tuple[str, str], list] = {}
    for f in json.loads(standard.read_text())["features"]:
        p = f["properties"]
        named.setdefault(((p.get("address") or "")[:2], p.get("name") or ""), []).append((p["lat"], p["lon"]))
    ours: dict[tuple[str, str], list] = {}
    for r in rows:
        try:
            point, _ = split_geometry(r.get("fturGeomVl"))
        except OversizedGeometry:
            continue
        if point is not None:
            ours.setdefault(((r.get("roadNmAddr") or r.get("lotnoAddr") or "")[:2], (r.get("trgtFcltNm") or "").strip()), []).append(point)
    dist = []
    for key, points in ours.items():
        if len(points) == 1 and len(named.get(key, [])) == 1 and key[1]:
            lon, lat = shapely.get_coordinates(shapely.transform(points[0], to_wgs84))[0]
            slat, slon = named[key][0]
            kx = M_PER_DEG_LAT * np.cos(np.radians(slat))
            dist.append(float(np.hypot((lon - slon) * kx, (lat - slat) * M_PER_DEG_LAT)))
    if not dist:
        return {"pairs": 0, "note": "이름이 맞는 시설이 없다"}
    dist.sort()
    return {"pairs": len(dist), "medianM": round(statistics.median(dist), 1), "p90M": round(dist[int(len(dist) * 0.9)], 1),
            "within100mShare": round(sum(d <= 100 for d in dist) / len(dist), 3)}


def main() -> None:
    from pyproj import Transformer

    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--date", help="원문 날짜 폴더(기본: 가장 최근)")
    args = ap.parse_args()
    directory = RAW / args.date if args.date else max(p for p in RAW.iterdir() if p.is_dir())
    transformer = Transformer.from_crs(SOURCE_CRS, 4326, always_xy=True)

    def to_wgs84(xy):
        lon, lat = transformer.transform(xy[:, 0], xy[:, 1])
        return np.column_stack([lon, lat])

    rows = read_rows(directory)
    check = crs_check(rows, to_wgs84)
    if check["pairs"] >= CRS_CHECK_MIN_PAIRS and check["medianM"] > CRS_CHECK_MAX_M:
        raise SystemExit(f"좌표계 가정(EPSG:{SOURCE_CRS})이 표준데이터와 맞지 않는다: {check}")
    zone_layer = load_zone_layer(ZONES, region="korea")
    features, dropped = build(rows, to_wgs84, {"child": zone_layer.school, "elderly": zone_layer.elderly})
    built = built_from(directory)
    OUT.write_text(json.dumps(document(features, built), ensure_ascii=False, separators=(",", ":"), allow_nan=False))
    polygons = [f for f in features if f["geometry"]["type"] != "Point"]
    points = [f for f in features if f["geometry"]["type"] == "Point"]
    report = {"raw": directory.name, "output": OUT.name, "formatVersion": FORMAT_VERSION, "builtFrom": built,
              "sourceCrs": f"EPSG:{SOURCE_CRS}", "rows": len(rows), "zones": len(polygons),
              "byKind": dict(Counter(f["properties"]["zoneKind"] for f in polygons)),
              "pointZones": len(points), "pointZonesByKind": dict(Counter(f["properties"]["zoneKind"] for f in points)),
              "zonesWithMemberNames": sum(bool(f["properties"]["memberNames"]) for f in polygons),
              "sggWithZones": len({f["properties"]["sggCd"] for f in features}),
              "dropped": dict(dropped), "crsCheck": check}
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=1))
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
