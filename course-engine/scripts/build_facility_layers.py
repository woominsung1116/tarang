"""도로 시설 전국 레이어 data/facilities_korea/<이름>.json을 만든다: OSM 추출(collect_osm_facilities.py) + 공공데이터 원문(collect_facilities.py).

형식(모든 레이어 공통, tarang_course.facilities.PointLayer.load가 읽는다)
  {"generated", "layer", "description", "attribution": [...], "stats": {...}, "fields": ["lat", "lon", ...], "rows": [[...], ...]}

레이어
- speed_bumps: OSM traffic_calming(턱 종류만) + 행정안전부 과속방지턱정보. 15m 안에 겹치면 한 점(OSM 좌표)으로 합치고 sources에 둘 다 남긴다.
  공공 좌표는 주소 대표점인 행이 많다: 같은 좌표의 행은 한 점(count = 행 수, approx = true)으로, 10행 이상 몰린 좌표는 버린다
- crossings: OSM highway=crossing + 전국횡단보도표준데이터. signals(보행 신호 유무: true/false/null), raised(고원식)
- cameras: 전국무인교통단속카메라표준데이터 + (50m 안에 공공 카메라가 없는) OSM speed_camera. speedLimitKmh가 null이면 속도 단속이 아니다(주정차 등)
- parking: 전국주차장정보표준데이터 + OSM amenity=parking·parking_entrance. public: 출발·도착 후보로 쓸 만한가(true/false/null=모름)
- signs: 전국도로안전표지표준데이터. signNo = 안전표지종별일련번호(329 비보호 좌회전, 214 좌회전금지, 216 유턴금지, 311 유턴, 224 최고속도제한 …)
- public_signals: 전국신호등표준데이터(신호등 한 개가 한 행). leftArrow = 신호등화순서에 녹색화살표가 있다
- oneway_roads: 전국일방통행도로표준데이터(시작점이 lat·lon, 끝점 endLat·endLon)
- stop_give_way, roundabouts, schools, barriers: OSM 그대로

carRoad: OSM 점이 GraphHopper가 쓰는 자동차 도로 위에 있는가. 공공데이터 점은 null(모름).
공공데이터는 같은 slug의 OpenAPI 전체 행(*_api, complete)이 있으면 그것, 없으면 포털 내려받기(5만 행 한도)를 쓴다.

사용: uv run --with pyproj python scripts/build_facility_layers.py   (pyproj는 서울 신호등 TM 좌표 변환에만 쓴다)
"""

import gzip
import json
import math
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "data" / "public" / "facilities"
RAW = PUBLIC / "raw"
OSM = PUBLIC / "osm"
OUT = ROOT / "data" / "facilities_korea"
KOREA_BBOX = (124.0, 33.0, 132.0, 39.0)  # tarang_course.regions.KOREA_BBOX
CAR_ROADS = {
    "motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential", "living_street",
    "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link",
}
BUMP_KINDS = {"hump", "bump", "table", "cushion", "yes", "mini_bumps", "dip"}  # rumble_strip·island·choker 등은 턱이 아니다
PLACEHOLDER_ROWS = 10  # 과속방지턱: 같은 좌표에 이 수 이상 몰린 행은 위치를 모르는 것으로 본다
MERGE_M = 15
CAMERA_MERGE_M = 50
ATTR_OSM = "© OpenStreetMap contributors (ODbL 1.0)"
ATTR_STD = "공공데이터포털(data.go.kr) {name}"


def haversine(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(math.radians, (lat1, lon1, lat2, lon2))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6_371_000 * math.asin(math.sqrt(h))


class Grid:
    CELL = 0.001

    def __init__(self):
        self.cells = defaultdict(list)

    def add(self, lat, lon, item):
        self.cells[(math.floor(lat / self.CELL), math.floor(lon / self.CELL))].append((lat, lon, item))

    def nearest(self, lat, lon, radius_m):
        ci, cj = math.floor(lat / self.CELL), math.floor(lon / self.CELL)
        best = None
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                for plat, plon, item in self.cells.get((ci + di, cj + dj), ()):
                    d = haversine(lat, lon, plat, plon)
                    if d <= radius_m and (best is None or d < best[0]):
                        best = (d, item)
        return None if best is None else best[1]


def osm_rows(name: str) -> list[dict]:
    path = OSM / f"{name}.json"
    if not path.exists():
        return []
    doc = json.loads(path.read_text())
    return [dict(zip(doc["fields"], r)) for r in doc["rows"]]


def raw_rows(slug: str, rows_of=lambda doc: doc) -> tuple[list[dict], dict | None]:
    """가장 최근 원문 폴더의 행 전부와 manifest. 원문이 없으면 ([], None)."""
    base = RAW / slug
    dirs = sorted(p for p in base.iterdir() if (p / "manifest.json").exists()) if base.exists() else []
    if not dirs:
        return [], None
    manifest = json.loads((dirs[-1] / "manifest.json").read_text())
    rows = []
    for p in manifest["pages"]:
        rows += rows_of(json.loads(gzip.decompress((dirs[-1] / p["file"]).read_bytes())))
    return rows, {**manifest, "dir": dirs[-1].name}


def std_rows(slug: str) -> tuple[list[dict], dict | None]:
    """표준데이터: OpenAPI 전체 행(끝까지 받았을 때)이 있으면 그것, 없으면 포털 내려받기. 키는 대문자 컬럼 코드로 맞춘다."""
    rows, manifest = raw_rows(f"{slug}_api", lambda d: d["response"]["body"]["items"])
    if manifest and manifest.get("complete"):
        # OpenAPI는 camelCase(latitude, asortSn …), 포털 내려받기는 대문자 코드(LATITUDE, ASORT_SN …)
        def upper(k):
            return "".join("_" + c if c.isupper() else c.upper() for c in k)
        return [{upper(k): v for k, v in r.items()} for r in rows], {**manifest, "via": "openapi"}
    rows, manifest = raw_rows(slug)
    return rows, ({**manifest, "via": "portal_download"} if manifest else None)


def coord(row: dict, lat_key: str, lon_key: str) -> tuple[float, float] | None:
    try:
        lat, lon = float(row.get(lat_key) or 0), float(row.get(lon_key) or 0)
    except (TypeError, ValueError):
        return None
    if lat > 100 > lon:  # 위경도가 뒤바뀐 행
        lat, lon = lon, lat
    minlon, minlat, maxlon, maxlat = KOREA_BBOX
    return (round(lat, 6), round(lon, 6)) if minlat <= lat <= maxlat and minlon <= lon <= maxlon else None


def to_int(v) -> int | None:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def code(v) -> str | None:
    """코드 값 표기를 하나로: "02" → "2", "01+02" → "1+2". 숫자가 아니면 그대로."""
    v = (v or "").strip()
    if not v:
        return None
    parts = v.split("+")
    return "+".join(str(int(p)) if p.strip().isdigit() else p.strip() for p in parts)


def source_note(manifest: dict | None, name: str) -> dict | None:
    if manifest is None:
        return None
    return {"dataset": name, "publicDataPk": manifest.get("publicDataPk"), "retrieved": manifest.get("dir"),
            "via": manifest.get("via"), "rows": manifest.get("rows"), "reportedTotal": manifest.get("reportedTotal"),
            "truncated": manifest.get("truncated"), "complete": manifest.get("complete")}


def ref_dates(rows: list[dict], key: str = "REFERENCE_DATE") -> dict:
    years = Counter(str(r.get(key) or "")[:4] for r in rows)
    return dict(sorted(years.items(), key=lambda kv: -kv[1])[:5])


def write(name: str, description: str, attribution: list[str], fields: list[str], rows: list[dict], stats: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    doc = {
        "generated": datetime.now(UTC).strftime("%Y-%m-%d"), "layer": name, "description": description,
        "attribution": attribution, "stats": {"rows": len(rows), **stats}, "fields": fields,
        "rows": [[r.get(f) for f in fields] for r in rows],
    }
    path = OUT / f"{name}.json"
    path.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(f"{name}: {len(rows)}행 {path.stat().st_size // 1024}KB {json.dumps(stats, ensure_ascii=False)[:400]}")


def merge_points(base: list[dict], extra: list[dict], radius_m: float, on_merge) -> int:
    """extra의 점을 base에 더한다. radius_m 안에 base 점이 있으면 on_merge(base 행, extra 행)만 부르고 버린다. 반환: 합쳐진 수."""
    grid = Grid()
    for r in base:
        grid.add(r["lat"], r["lon"], r)
    merged = 0
    for r in extra:
        hit = grid.nearest(r["lat"], r["lon"], radius_m)
        if hit is None:
            base.append(r)
            grid.add(r["lat"], r["lon"], r)
        else:
            on_merge(hit, r)
            merged += 1
    return merged


def add_source(hit: dict, r: dict) -> None:
    for s in r["sources"]:
        if s not in hit["sources"]:
            hit["sources"].append(s)


def speed_bumps() -> None:
    osm = [{"lat": r["lat"], "lon": r["lon"], "sources": ["osm"], "kind": r["kind"], "carRoad": r["road"] in CAR_ROADS,
            "continuous": None, "count": 1, "approx": False} for r in osm_rows("speed_bumps") if r["kind"] in BUMP_KINDS]
    raw, manifest = raw_rows("speed_bumps_mois", lambda d: d["response"]["body"]["items"]["item"])
    partial = None
    if manifest is None:
        # 받는 중(manifest 없음): 지금까지 받은 페이지만 쓴다. 빠진 페이지 범위를 stats에 남긴다
        dirs = sorted(p for p in (RAW / "speed_bumps_mois").glob("*") if p.is_dir()) if (RAW / "speed_bumps_mois").exists() else []
        pages = sorted(dirs[-1].glob("page_*.json.gz")) if dirs else []
        total = None
        for f in pages:
            body = json.loads(gzip.decompress(f.read_bytes()))["response"]["body"]
            total = body["totalCount"]
            raw += body["items"]["item"]
        if pages:
            partial = {"pagesReceived": len(pages), "rowsReceived": len(raw), "reportedTotal": total, "retrieved": dirs[-1].name}
    # 좌표가 턱 위치가 아니라 주소(필지) 대표점인 행이 많다: 같은 좌표에 여러 행(많게는 1,900행)이 몰려 있다.
    # 같은 좌표의 행은 한 점으로 묶어 count에 개수를 적고 approx=true(주소 수준 위치)로 표시한다. PLACEHOLDER_ROWS 이상 몰린 좌표는 버린다
    shared = Counter((r.get("WGS84_LAT"), r.get("WGS84_LOT")) for r in raw)
    public, bad, placeholder, seen = [], 0, 0, set()
    for r in raw:
        c = coord(r, "WGS84_LAT", "WGS84_LOT")
        if c is None:
            bad += 1
            continue
        key = (r.get("WGS84_LAT"), r.get("WGS84_LOT"))
        if shared[key] >= PLACEHOLDER_ROWS:
            placeholder += 1
            continue
        if key in seen:
            continue
        seen.add(key)
        public.append({"lat": c[0], "lon": c[1], "sources": ["mois"], "kind": r.get("SPDMDB_SHP_SE") or None, "carRoad": None,
                       "continuous": {"Y": True, "N": False}.get(r.get("CNTNS_YN")), "count": shared[key], "approx": shared[key] > 1})
    rows = list(osm)

    def on_merge(hit, r):
        add_source(hit, r)
        if hit["continuous"] is None:
            hit["continuous"] = r["continuous"]

    merged = merge_points(rows, public, MERGE_M, on_merge)
    write("speed_bumps", "과속방지턱(OSM traffic_calming + 행정안전부 과속방지턱정보)",
          [ATTR_OSM] + (["행정안전부 과속방지턱정보, 공공데이터포털(data.go.kr)"] if public else []),
          ["lat", "lon", "sources", "kind", "carRoad", "continuous", "count", "approx"], rows,
          {"osm": len(osm), "moisPoints": len(public), "moisRows": len(raw), "moisNoCoordinate": bad,
           "moisDroppedPlaceholderCoordinate": placeholder, "moisApproxPoints": sum(r["approx"] for r in public),
           "mergedWithin15m": merged,
           "bySources": dict(Counter("+".join(r["sources"]) for r in rows)),
           "moisSource": source_note(manifest, "행정안전부_과속방지턱정보 조회서비스"), "moisPartial": partial,
           "moisReferenceYears": ref_dates(raw, "DAT_CRTR_YMD"),
           "moisBySido": dict(Counter(r.get("CTPV_NM") for r in raw).most_common(20))})


def crossings() -> None:
    osm = [{"lat": r["lat"], "lon": r["lon"], "sources": ["osm"], "signals": r["signals"], "raised": r["raised"],
            "carRoad": r["road"] in CAR_ROADS} for r in osm_rows("crossings")]
    raw, manifest = std_rows("crosswalks")
    public, bad = [], 0
    for r in raw:
        c = coord(r, "LATITUDE", "LONGITUDE")
        if c is None:
            bad += 1
            continue
        public.append({"lat": c[0], "lon": c[1], "sources": ["std"], "signals": {"Y": True, "N": False}.get(r.get("TFCLGHT_YN")),
                       "raised": {"Y": True, "N": False}.get(r.get("HIGHLAND_YN")), "carRoad": None})
    rows = list(osm)

    def on_merge(hit, r):
        add_source(hit, r)
        for k in ("signals", "raised"):
            if hit[k] is None:
                hit[k] = r[k]

    merged = merge_points(rows, public, MERGE_M, on_merge)
    write("crossings", "횡단보도(OSM highway=crossing + 전국횡단보도표준데이터). signals: 보행 신호 유무",
          [ATTR_OSM] + ([ATTR_STD.format(name="전국횡단보도표준데이터")] if public else []),
          ["lat", "lon", "sources", "signals", "raised", "carRoad"], rows,
          {"osm": len(osm), "std": len(public), "stdNoCoordinate": bad, "mergedWithin15m": merged,
           "signals": {str(k): v for k, v in Counter(r["signals"] for r in rows).items()},
           "stdSource": source_note(manifest, "전국횡단보도표준데이터"), "stdReferenceYears": ref_dates(raw)})


def cameras() -> None:
    raw, manifest = std_rows("cameras")
    rows, bad = [], 0
    for r in raw:
        c = coord(r, "LATITUDE", "LONGITUDE")
        if c is None:
            bad += 1
            continue
        rows.append({"lat": c[0], "lon": c[1], "sources": ["std"], "kind": code(r.get("REGLT_SE")),
                     "speedLimitKmh": to_int(r.get("LMTT_VE")) or None, "zone": code(r.get("PRTCAREA_TYPE")),
                     "sectionLengthM": to_int(r.get("OVRSPD_REGLT_SCTN_LT")) or None,
                     "direction": code(r.get("ROAD_ROUTE_DRC")), "place": (r.get("ITLPC") or "").strip() or None})
    n_std = len(rows)
    osm = [{"lat": r["lat"], "lon": r["lon"], "sources": ["osm"], "kind": None, "speedLimitKmh": to_int(r["maxspeed"]),
            "zone": None, "sectionLengthM": None, "direction": None, "place": None} for r in osm_rows("speed_cameras")]
    merged = merge_points(rows, osm, CAMERA_MERGE_M, add_source)
    write("cameras", "무인교통단속카메라(전국무인교통단속카메라표준데이터 + OSM speed_camera). speedLimitKmh null = 속도 단속 아님",
          [ATTR_STD.format(name="전국무인교통단속카메라표준데이터"), ATTR_OSM],
          ["lat", "lon", "sources", "kind", "speedLimitKmh", "zone", "sectionLengthM", "direction", "place"], rows,
          {"std": n_std, "stdNoCoordinate": bad, "osmAdded": len(osm) - merged, "osmMergedWithin50m": merged,
           "kind": dict(Counter(r["kind"] for r in rows).most_common()),
           "speedLimitKmh": dict(Counter(r["speedLimitKmh"] for r in rows).most_common(8)),
           "zone": dict(Counter(r["zone"] for r in rows).most_common()),
           "stdSource": source_note(manifest, "전국무인교통단속카메라표준데이터"), "stdReferenceYears": ref_dates(raw)})


def parking() -> None:
    raw, manifest = std_rows("parking")
    rows, bad = [], 0
    for r in raw:
        c = coord(r, "LATITUDE", "LONGITUDE")
        if c is None:
            bad += 1
            continue
        kind = r.get("PRKPLCE_TYPE") or None
        rows.append({"lat": c[0], "lon": c[1], "sources": ["std"], "kind": kind, "operator": r.get("PRKPLCE_SE") or None,
                     "capacity": to_int(r.get("PRKCMPRT")), "name": (r.get("PRKPLCE_NM") or "").strip() or None,
                     "access": None, "public": kind in ("노외", "부설")})  # 노상(길가 주차면)은 출발·도착 지점이 아니다
    n_std = len(rows)
    for r in osm_rows("parking"):
        access = r["access"]
        public = True if access in ("yes", "customers", "permissive", "public") else (False if access in ("private", "no", "permit", "residents") else None)
        rows.append({"lat": r["lat"], "lon": r["lon"], "sources": ["osm"], "kind": "entrance" if r["kind"] == "entrance" else (r["parking"] or "parking"),
                     "operator": None, "capacity": to_int(r["capacity"]), "name": r["name"], "access": access, "public": public})
    write("parking", "주차장(전국주차장정보표준데이터 + OSM amenity=parking·parking_entrance). 좌표는 대표점",
          [ATTR_STD.format(name="전국주차장정보표준데이터"), ATTR_OSM],
          ["lat", "lon", "sources", "kind", "operator", "capacity", "name", "access", "public"], rows,
          {"std": n_std, "stdNoCoordinate": bad, "osm": len(rows) - n_std,
           "public": {str(k): v for k, v in Counter(r["public"] for r in rows).items()},
           "stdKind": dict(Counter(r["kind"] for r in rows[:n_std]).most_common()),
           "stdSource": source_note(manifest, "전국주차장정보표준데이터"), "stdReferenceYears": ref_dates(raw)})


def signs() -> None:
    raw, manifest = std_rows("safety_signs")
    rows, bad = [], 0
    for r in raw:
        c = coord(r, "LATITUDE", "LONGITUDE")
        no = to_int(r.get("ASORT_SN"))
        if c is None or no is None:
            bad += 1
            continue
        rows.append({"lat": c[0], "lon": c[1], "signNo": no, "speedLimitKmh": to_int(r.get("LMTT_VE")) or None,
                     "desc": (r.get("SFLBL_DC") or "").strip() or None, "agency": r.get("INSTT_NM") or None})
    write("signs", "도로안전표지(전국도로안전표지표준데이터). signNo = 안전표지종별일련번호(도로교통법 시행규칙 별표 6)",
          [ATTR_STD.format(name="전국도로안전표지표준데이터")],
          ["lat", "lon", "signNo", "speedLimitKmh", "desc", "agency"], rows,
          {"noCoordinateOrNumber": bad, "agencies": len({r["agency"] for r in rows}),
           "signNo": {str(k): v for k, v in sorted(Counter(r["signNo"] for r in rows).items())
                      if k in (129, 132, 211, 214, 216, 224, 227, 228, 304, 311, 322, 324, 326, 327, 328, 329)},
           "byAgencyTop": dict(Counter(r["agency"] for r in rows).most_common(15)),
           "source": source_note(manifest, "전국도로안전표지표준데이터"), "referenceYears": ref_dates(raw)})


def public_signals() -> None:
    raw, manifest = std_rows("traffic_lights")
    rows, bad = [], 0
    for r in raw:
        c = coord(r, "LATITUDE", "LONGITUDE")
        if c is None:
            bad += 1
            continue
        order = (r.get("SGNASP_ORDR") or "").strip()
        rows.append({"lat": c[0], "lon": c[1], "sources": ["std"], "kind": code(r.get("TFCLGHT_SE")),
                     "leftArrow": ("화살표" in order) if order else None, "order": order or None,
                     "flashing": {"Y": True, "N": False}.get(r.get("OPRATN_YN")), "agency": r.get("INSTT_NM") or None})
    n_std = len(rows)
    seoul, seoul_manifest, seoul_bad = seoul_signals()
    rows += seoul
    write("public_signals", "신호등(전국신호등표준데이터 + 서울특별시 신호등(T-GIS), 신호등 한 개가 한 행). "
          "leftArrow: 표준데이터는 신호등화순서에 녹색화살표, 서울은 4색등(화살표 등화가 있는 차량등)이면 true, 3색 차량등이면 false, 그 밖은 null",
          [ATTR_STD.format(name="전국신호등표준데이터"), "서울특별시 신호등(T-GIS 보유), 공공데이터포털(data.go.kr), 공공누리 제1유형(출처표시)"],
          ["lat", "lon", "sources", "kind", "leftArrow", "order", "flashing", "agency"], rows,
          {"std": n_std, "seoul": len(seoul), "seoulNoCoordinate": seoul_bad,
           "seoulKind": dict(Counter(r["kind"] for r in seoul).most_common(8)), "seoulSource": seoul_manifest,
           "noCoordinate": bad, "agencies": len({r["agency"] for r in rows}),
           "leftArrow": {str(k): v for k, v in Counter(r["leftArrow"] for r in rows).items()},
           "kind": dict(Counter(r["kind"] for r in rows).most_common()),
           "bySido": dict(Counter(r.get("CTPRVN_NM") for r in raw).most_common(20)),
           "source": source_note(manifest, "전국신호등표준데이터"), "referenceYears": ref_dates(raw)})


def seoul_signals() -> tuple[list[dict], dict | None, int]:
    """서울특별시 신호등(T-GIS 보유) CSV(CP949). 좌표는 EPSG:5186(중부원점 TM, 가산 200,000/600,000): 강남구 개포동 행이 북위 37.49°에 떨어지는 것으로 확인."""
    import csv
    import io

    base = RAW / "seoul_signals"
    dirs = sorted(p for p in base.iterdir() if (p / "manifest.json").exists()) if base.exists() else []
    if not dirs:
        return [], None, 0
    from pyproj import Transformer

    manifest = json.loads((dirs[-1] / "manifest.json").read_text())
    table = list(csv.DictReader(io.StringIO((dirs[-1] / manifest["file"]).read_bytes().decode("cp949"))))
    to_wgs = Transformer.from_crs(5186, 4326, always_xy=True)
    rows, bad = [], 0
    for r in table:
        try:
            lon, lat = to_wgs.transform(float(r["X좌표"]), float(r["Y좌표"]))
        except ValueError:
            bad += 1
            continue
        if not (KOREA_BBOX[1] <= lat <= KOREA_BBOX[3] and KOREA_BBOX[0] <= lon <= KOREA_BBOX[2]):
            bad += 1
            continue
        kind = r["신호등종류"].strip()
        arrow = True if kind.startswith("4색등") else (False if kind.startswith(("3색등", "2색등")) else None)
        rows.append({"lat": round(lat, 6), "lon": round(lon, 6), "sources": ["seoul"], "kind": kind or None, "leftArrow": arrow,
                     "order": None, "flashing": None, "agency": "서울특별시"})
    return rows, {"dataset": manifest["dataset"], "publicDataPk": manifest["publicDataPk"], "retrieved": dirs[-1].name,
                  "referenceDate": manifest.get("referenceDate"), "rows": len(table)}, bad


def oneway_roads() -> None:
    raw, manifest = std_rows("oneway_roads")
    rows, bad = [], 0
    for r in raw:
        a, b = coord(r, "START_LATITUDE", "START_LONGITUDE"), coord(r, "END_LATITUDE", "END_LONGITUDE")
        if a is None or b is None:
            bad += 1
            continue
        rows.append({"lat": a[0], "lon": a[1], "endLat": b[0], "endLon": b[1], "name": r.get("ROAD_NM") or None,
                     "lanes": to_int(r.get("CARTRK_CO")), "widthM": to_int(r.get("ROAD_BT")), "lengthM": to_int(r.get("ROAD_ET"))})
    write("oneway_roads", "일방통행 도로 구간(전국일방통행도로표준데이터). 시작점→끝점이 통행 방향인지는 미확인: OSM oneway 검증용",
          [ATTR_STD.format(name="전국일방통행도로표준데이터")],
          ["lat", "lon", "endLat", "endLon", "name", "lanes", "widthM", "lengthM"], rows,
          {"noCoordinate": bad, "bySido": dict(Counter(r.get("CTPRVN_NM") for r in raw).most_common(8)),
           "source": source_note(manifest, "전국일방통행도로표준데이터")})


def passthrough() -> None:
    for name, desc, fields in (
        ("stop_give_way", "일시정지·양보 표지(OSM highway=stop|give_way)", ["lat", "lon", "kind", "direction", "carRoad"]),
        ("barriers", "차단기·문(OSM barrier=gate|lift_gate)", ["lat", "lon", "kind", "access", "carRoad"]),
        ("roundabouts", "회전교차로(OSM junction=roundabout 묶음의 중심·반지름, mini_roundabout)", ["lat", "lon", "kind", "radiusM"]),
        ("schools", "학교·유치원(OSM amenity=school|kindergarten 중심점). 보호구역 보강 후보", ["lat", "lon", "kind", "name"]),
    ):
        rows = osm_rows(name)
        for r in rows:
            if "road" in r:
                r["carRoad"] = r["road"] in CAR_ROADS
        stats = {"kind": dict(Counter(r["kind"] for r in rows).most_common())}
        if "carRoad" in fields:
            stats["carRoad"] = sum(r["carRoad"] for r in rows)
        write(name, desc, [ATTR_OSM], fields, rows, stats)


def main() -> None:
    speed_bumps()
    crossings()
    cameras()
    parking()
    signs()
    public_signals()
    oneway_roads()
    passthrough()


if __name__ == "__main__":
    main()
