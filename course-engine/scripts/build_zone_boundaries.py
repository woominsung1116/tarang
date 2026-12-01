"""경찰청 전국 보호구역 현황 원문을 실제 경계 레이어(data/public/zones/korea_zone_boundaries.geojson)로 바꾼다.

원문: collect_facilities.py zone-list가 받은 data/public/zones/raw/police_zone_list/<YYYYMMDD>/<시군구코드>_p<쪽>.json.gz.
행마다 fturGeomVl(WKT)이 있다: GEOMETRYCOLLECTION(POINT(시설), POLYGON(구역)…) 또는 시설 점뿐인 MULTIPOINT.
좌표계는 응답에 적혀 있지 않다. 중부원점 TM(EPSG:5181)으로 읽고, 그 가정은 실행할 때마다 표준데이터의 시설 좌표와
대조해 확인한다(같은 시군구·같은 시설명. 중앙 거리가 CRS_CHECK_MAX_M를 넘으면 파일을 쓰지 않고 멈춘다).

출력 형식은 tarang_course/zone_boundaries.py가 읽는 그대로: Feature마다 Polygon/MultiPolygon(lon, lat)과
properties {zoneKind, speedLimitKmh, zoneId, source, name, sggCd, facilityLat, facilityLon}. 제한속도 필드는 원문에 없어 null이다.
facilityLat·facilityLon은 원문의 시설 점(WGS84, 없으면 null)이다. 서버는 이것으로 표준데이터 시설과 그 시설의 경계를 짝짓는다
(tarang_course.zone_boundaries.covered_facilities).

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

ROOT = Path(__file__).resolve().parents[1]
ZONES = ROOT / "data" / "public" / "zones"
RAW = ZONES / "raw" / "police_zone_list"
OUT = ZONES / "korea_zone_boundaries.geojson"
REPORT = ZONES / "build_report_boundaries.json"
STANDARD_SCHOOL = ZONES / "korea_school_zones.geojson"
SOURCE = "경찰청_전국 보호구역 현황 (https://www.data.go.kr/data/15142010/openapi.do)"
SOURCE_CRS = 5181
KINDS = {"1": "child", "2": "elderly", "3": "disabled"}
KOREA_BBOX = (124.0, 33.0, 132.0, 39.0)  # lon/lat — tarang_course.regions.KOREA_BBOX와 같다
MIN_AREA_M2 = 1.0  # 이보다 작은 조각은 그리다 만 도형으로 보고 버린다
CRS_CHECK_MAX_M = 150.0
CRS_CHECK_MIN_PAIRS = 20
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
    """(시설 점 | None, 구역 폴리곤 | None). 원문 좌표계 그대로. 읽을 수 없는 값은 (None, None)."""
    if not wkt:
        return None, None
    try:
        geom = shapely.from_wkt(wkt)
    except shapely.errors.GEOSException:
        return None, None
    parts = shapely.get_parts(geom) if geom.geom_type == "GeometryCollection" else [geom]
    points = [p for g in parts for p in shapely.get_parts(g) if p.geom_type == "Point"]
    polygons = [p for g in parts for p in polygons_in(shapely.make_valid(g)) if p.area >= MIN_AREA_M2]
    area = shapely.union_all(polygons) if polygons else None
    return (points[0] if points else None), area


def to_feature(row: dict, to_wgs84) -> tuple[dict | None, str]:
    """(Feature | None, 버린 까닭 | "")."""
    if row.get("useYn") != "Y":
        return None, "notInUse"
    kind = KINDS.get(str(row.get("fcltTypeCd")))
    if kind is None:
        return None, "unknownKind"
    point, area = split_geometry(row.get("fturGeomVl"))
    if area is None:
        return None, "noPolygon"
    geom = shapely.set_precision(shapely.transform(area, to_wgs84), 1e-6)
    if geom.is_empty:
        return None, "noPolygon"
    west, south, east, north = geom.bounds
    if not (KOREA_BBOX[0] <= west and east <= KOREA_BBOX[2] and KOREA_BBOX[1] <= south and north <= KOREA_BBOX[3]):
        return None, "outsideKorea"
    flon, flat = shapely.get_coordinates(shapely.transform(point, to_wgs84))[0] if point is not None else (None, None)
    props = {"zoneKind": kind, "speedLimitKmh": None, "zoneId": str(row["ptznMngNo"]), "source": SOURCE,
             "name": (row.get("trgtFcltNm") or "").strip(), "sggCd": str(row.get("sggCd") or ""),
             "facilityLat": None if flat is None else round(float(flat), 6), "facilityLon": None if flon is None else round(float(flon), 6)}
    return {"type": "Feature", "properties": props, "geometry": shapely.geometry.mapping(geom)}, ""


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
        point, _ = split_geometry(r.get("fturGeomVl"))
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
    features, dropped, seen = [], Counter(), set()
    for row in rows:
        feature, why = to_feature(row, to_wgs84)
        if feature is None:
            dropped[why] += 1
        elif feature["properties"]["zoneId"] in seen:
            dropped["duplicateZoneId"] += 1
        else:
            seen.add(feature["properties"]["zoneId"])
            features.append(feature)
    features.sort(key=lambda f: f["properties"]["zoneId"])
    OUT.write_text(json.dumps({"type": "FeatureCollection", "features": features}, ensure_ascii=False, separators=(",", ":")))
    report = {"raw": directory.name, "sourceCrs": f"EPSG:{SOURCE_CRS}", "rows": len(rows), "zones": len(features),
              "byKind": dict(Counter(f["properties"]["zoneKind"] for f in features)),
              "sggWithZones": len({f["properties"]["sggCd"] for f in features}),
              "dropped": dict(dropped), "crsCheck": check}
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=1))
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
