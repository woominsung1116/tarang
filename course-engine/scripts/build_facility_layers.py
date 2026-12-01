"""도로 시설 전국 레이어 data/facilities_korea/<이름>.json을 만든다: OSM 추출(collect_osm_facilities.py) + 공공데이터 원문(collect_facilities.py).

형식(모든 레이어 공통, tarang_course.facilities.PointLayer.load가 읽는다)
  {"generated", "layer", "description", "attribution": [...], "stats": {...}, "fields": ["lat", "lon", ...], "rows": [[...], ...]}

레이어
- speed_bumps: OSM traffic_calming(턱 종류만) + 경찰청 보호구역 시설물 도면(police) + 행정안전부 과속방지턱정보. 15m 안에 겹치면 한 점
  (먼저 들어간 점의 좌표: OSM → 경찰청 → 행정안전부 순)으로 합치고 sources에 모두 남긴다.
  공공 좌표는 주소 대표점인 행이 많다: 같은 좌표의 행은 한 점(count = 행 수, approx = true)으로, 10행 이상 몰린 좌표는 버린다
- crossings: OSM highway=crossing + 전국횡단보도표준데이터 + 경찰청 보호구역 시설물 도면(police). signals(보행 신호 유무: true/false/null), raised(고원식)
- cameras: 전국무인교통단속카메라표준데이터 + (50m 안에 공공 카메라가 없는) OSM speed_camera. speedLimitKmh가 null이면 속도 단속이 아니다(주정차 등)
- parking: 전국주차장정보표준데이터 + OSM amenity=parking·parking_entrance. public: 출발·도착 후보로 쓸 만한가(true/false/null=모름)
- signs: 전국도로안전표지표준데이터. signNo = 안전표지종별일련번호(329 비보호 좌회전, 214 좌회전금지, 216 유턴금지, 311 유턴, 224 최고속도제한 …)
- public_signals: 전국신호등표준데이터(신호등 한 개가 한 행). leftArrow = 신호등화순서에 녹색화살표가 있다
- oneway_roads: 전국일방통행도로표준데이터(시작점이 lat·lon, 끝점 endLat·endLon)
- stop_give_way, roundabouts, schools, barriers: OSM 그대로

carRoad: OSM 점이 GraphHopper가 쓰는 자동차 도로 위에 있는가. 공공데이터 점은 null(모름).
공공데이터는 같은 slug의 OpenAPI 전체 행(*_api, complete)이 있으면 그것, 없으면 포털 내려받기(5만 행 한도)를 쓴다.

사용: uv run --with pyproj python scripts/build_facility_layers.py   (pyproj는 서울 신호등·경찰청 시설물 TM 좌표 변환에 쓴다)
"""

import gzip
import json
import math
from collections import Counter, defaultdict
from datetime import UTC, datetime
from functools import cache
from pathlib import Path

import numpy as np
import shapely

from tarang_course.geo import OversizedGeometry, read_wkt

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


def merge_points(base: list[dict], extra: list[dict], radius_m: float, on_merge, among_extra: bool = True) -> int:
    """extra의 점을 base에 더한다. radius_m 안에 base 점이 있으면 on_merge(base 행, extra 행)만 부르고 버린다. 반환: 합쳐진 수.
    among_extra: extra끼리도 합친다(먼저 더한 extra 점이 base가 된다). 이미 시설 단위로 묶인 점(경찰청 도면)은 False."""
    grid = Grid()
    for r in base:
        grid.add(r["lat"], r["lon"], r)
    merged = 0
    for r in extra:
        hit = grid.nearest(r["lat"], r["lon"], radius_m)
        if hit is None:
            base.append(r)
            if among_extra:
                grid.add(r["lat"], r["lon"], r)
        else:
            on_merge(hit, r)
            merged += 1
    return merged


def add_source(hit: dict, r: dict) -> None:
    for s in r["sources"]:
        if s not in hit["sources"]:
            hit["sources"].append(s)


# --- 경찰청 보호구역 시설물 현황(15142023): 도형(CAD) 행 → 시설 점 ---
# 원문 한 행은 시설이 아니라 정비 사업 도면의 도형 하나다(data/public/facilities/PROVENANCE.md "보호구역 시설물 현황(경찰청)").
# 현황 도형만 계층별로 모아, 같은 계층·같은 도형은 한 번만 세고(유치원·학교가 한 도면을 두 관리번호로 받는다), 서로 가까운
# 도형을 한 시설로 묶어 묶음의 바운딩 박스 중심을 시설 점으로 쓴다.
POLICE_SLUG = "zone_facilities"
POLICE_CURRENT = "01"  # ptznFcltySttsCd: 01 현황, 02 제거, 03 개선(계층 이름과 맞춰 본 추정)
POLICE_KINDS = {"501": "speed_bump", "404": "raised_crossing", "403": "crossing", "201": "signal"}
# 도형 좌표계: 대부분 EPSG:5186(중부원점 GRS80). 금정구 과속방지턱 일부(첫 꼭짓점 기준 15행, 조각 기준 더 많다)는 5186으로 읽으면
# 182km 서쪽에 떨어지고 5187(동부원점)로 읽으면 제자리다. 한 MULTIPOLYGON 안에 두 좌표계 조각이 섞인 행도 있다(39행).
# 조각마다 구역 기준점(경찰청 보호구역 현황의 시설 점, EPSG:5181)에 가장 가까이 떨어지는 좌표계로 읽는다
POLICE_CRS = (5186, 5187)
ZONE_LIST_CRS = 5181
# 도형이 구역 기준점에서 이보다 멀면 어느 좌표계로도 그 구역의 도형이 아니다. 금정구 47,855행은 고른 좌표계로 모두 871m 안
# (서명초 도면이 구역 밖으로 넓다)
POLICE_ZONE_REACH_M = 1000
# 같은 시설로 묶는 도형 사이 간격(m, 도형 가장자리끼리). 금정구 현황 도형마다 가장 가까운 같은 계층 도형까지 간격을 재면
# 횡단보도·고원식횡단보도 줄무늬는 1.5m 안(0–0.5m 2,203 · 0.5–1m 2,761 · 1–1.5m 30, 1.5–2m 0)이고 그다음은 2m 넘게 떨어진
# 다른 횡단보도다. 과속방지턱 도형도 한 턱의 조각은 1m 안, 다른 턱은 2m 넘게 떨어진다
POLICE_PART_GAP_M = 1.5
# 신호기 기호(삼각형·원·빗금·글자)는 한 기호의 조각이 4m 안(3–4m 7, 4–7m 0)이고 이웃 신호기는 그보다 멀다
POLICE_SIGNAL_GAP_M = 4.0
ATTR_POLICE = "경찰청 전국 보호구역 시설물 현황, 공공데이터포털(data.go.kr)"


def police_kind(row: dict) -> str | None:
    """현황 도형이고 대상 계층이면 그 종류(POLICE_KINDS), 아니면 None. 계층 번호의 십의 자리 0 = 현황(1 제거, 2 개선)."""
    layer = (row.get("lyrNm") or "")[:3]
    if row.get("ptznFcltySttsCd") != POLICE_CURRENT or layer[1:2] != "0":
        return None
    return POLICE_KINDS.get(layer)


def _first_xy(geom) -> np.ndarray:
    return shapely.get_coordinates(geom)[:1]


def _wgs_at(transform, geom) -> tuple[float, float]:
    lon, lat = transform(_first_xy(geom))[0]
    return float(lat), float(lon)


def _groups(geoms: list, gap_m: float) -> list[list[int]]:
    """도형(lon, lat) 가운데 가장자리 간격이 gap_m 안인 것끼리 이어 묶는다(단일 연결). 등장방형 근사 평면(m)에서 잰다."""

    if not geoms:
        return []
    lat0 = float(np.mean([shapely.get_coordinates(g)[0, 1] for g in geoms]))
    k = np.array([111_320.0 * math.cos(math.radians(lat0)), 111_320.0])
    local = [shapely.transform(g, lambda c: c * k) for g in geoms]
    tree = shapely.STRtree(local)
    parent = list(range(len(local)))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    left, right = tree.query(local, predicate="dwithin", distance=gap_m)
    for a, b in zip(left.tolist(), right.tolist()):
        parent[find(a)] = find(b)
    out: dict[int, list[int]] = defaultdict(list)
    for i in range(len(local)):
        out[find(i)].append(i)
    return sorted(out.values())


def police_facilities(rows: list[dict], zone_refs: dict[str, tuple[float, float]], transforms: dict) -> tuple[dict[str, list[dict]], dict]:
    """경찰청 시설물 도형 행 → 종류별 시설 점 {"lat", "lon", "shapes"(도형 수), "zones"(관리번호), "labels"(글자)}와 집계.
    zone_refs: 관리번호 → 구역 기준점 (lat, lon). transforms: 좌표계 번호 → (원문 xy 배열 → lon·lat 배열)."""

    stats = Counter()
    shapes: dict[str, dict[tuple[str, str], dict]] = {kind: {} for kind in POLICE_KINDS.values()}
    for r in rows:
        kind = police_kind(r)
        if kind is None:
            continue
        stats["currentShapes"] += 1
        key = (r["lyrNm"], r.get("fturGeomVl") or "")
        zone = str(r.get("ptznMngNo"))
        if key in shapes[kind]:
            stats["duplicateShapes"] += 1
            if zone not in shapes[kind][key]["zones"]:
                shapes[kind][key]["zones"].append(zone)
            continue
        try:
            geom = read_wkt(key[1])
        except OversizedGeometry:
            stats["oversizedGeometry"] += 1
            continue
        except shapely.errors.GEOSException:
            stats["badGeometry"] += 1
            continue
        if geom is None or geom.is_empty:
            stats["badGeometry"] += 1
            continue
        ref = zone_refs.get(zone)
        if ref is None:
            stats["noZoneReference"] += 1
            continue
        # 조각마다 좌표계를 고른다: 과속방지턱 HATCH 일부는 한 MULTIPOLYGON 안에 중부원점 조각과 동부원점 조각이 함께 온다
        parts = []
        for part in shapely.get_parts(geom):
            if part.geom_type == "LineString" and part.length == 0:  # 시작점과 끝점이 같은 LINE(빗금의 점)
                part = shapely.Point(_first_xy(part)[0])
            crs, dist = min(((c, haversine(*ref, *_wgs_at(transforms[c], part))) for c in POLICE_CRS), key=lambda t: t[1])
            if dist > POLICE_ZONE_REACH_M:
                stats["farFromZoneParts"] += 1
                continue
            stats[f"crs{crs}"] += 1
            parts.append(shapely.transform(part, transforms[crs]))
        if not parts:
            stats["farFromZone"] += 1
            continue
        wgs = parts[0] if len(parts) == 1 else shapely.GeometryCollection(parts)
        shapes[kind][key] = {"geom": wgs, "zones": [zone], "label": (r.get("scrnExpsrCn") or "").strip()}
    points: dict[str, list[dict]] = {}
    for kind, items in shapes.items():
        items = list(items.values())
        gap = POLICE_SIGNAL_GAP_M if kind == "signal" else POLICE_PART_GAP_M
        points[kind] = []
        for group in _groups([it["geom"] for it in items], gap):
            west, south, east, north = shapely.total_bounds([items[i]["geom"] for i in group])
            points[kind].append({
                "lat": round((south + north) / 2, 7), "lon": round((west + east) / 2, 7), "shapes": len(group),
                "zones": sorted({z for i in group for z in items[i]["zones"]}),
                "labels": [items[i]["label"] for i in group if items[i]["label"]],
            })
        points[kind].sort(key=lambda p: (p["lat"], p["lon"]))
    summary = {k: v for k, v in stats.items() if not k.startswith("crs")}
    summary["byCrs"] = {k[3:]: v for k, v in sorted(stats.items()) if k.startswith("crs")}
    for k in ("duplicateShapes", "farFromZone", "farFromZoneParts", "noZoneReference", "badGeometry", "oversizedGeometry"):
        summary.setdefault(k, 0)
    summary["facilities"] = {k: len(v) for k, v in points.items()}
    return points, summary


def police_zone_refs(directory: Path, to_wgs84, stats: Counter | None = None) -> dict[str, tuple[float, float]]:
    """경찰청 보호구역 현황 원문(data/public/zones/raw/police_zone_list/<날짜>/)의 관리번호 → 시설 점(없으면 구역 중심) (lat, lon).
    상한(geo.read_wkt)을 넘는 도형은 건너뛰고 stats["oversizedGeometry"]로 센다."""

    refs = {}
    for f in sorted(directory.glob("*_p*.json.gz")):
        body = json.loads(gzip.decompress(f.read_bytes()))["response"].get("body") or {}
        items = (body.get("items") or {}).get("item") or []
        for r in items if isinstance(items, list) else [items]:
            try:
                geom = read_wkt(r.get("fturGeomVl") or "")
            except OversizedGeometry:
                if stats is not None:
                    stats["oversizedGeometry"] += 1
                continue
            except shapely.errors.GEOSException:
                continue
            if geom is None or geom.is_empty:
                continue
            parts = [p for p in shapely.get_parts(geom) for p in shapely.get_parts(p)]
            point = next((p for p in parts if p.geom_type == "Point"), None) or geom.centroid
            lon, lat = to_wgs84(shapely.get_coordinates(point))[0]
            refs[str(r["ptznMngNo"])] = (float(lat), float(lon))
    return refs


@cache
def police_points() -> tuple[dict[str, list[dict]], dict | None]:
    """원문이 있으면 (종류별 시설 점, stats용 집계), 없으면 ({}, None). pyproj가 필요하다."""
    rows, manifest = raw_rows(POLICE_SLUG, _items)
    zone_dirs = sorted(p for p in (ROOT / "data" / "public" / "zones" / "raw" / "police_zone_list").glob("*") if p.is_dir())
    if manifest is None or not zone_dirs:
        return {}, None
    from pyproj import Transformer

    def transform(crs):
        t = Transformer.from_crs(crs, 4326, always_xy=True)
        return lambda xy: np.column_stack(t.transform(xy[:, 0], xy[:, 1]))

    ref_stats = Counter()
    refs = police_zone_refs(zone_dirs[-1], transform(ZONE_LIST_CRS), ref_stats)
    points, summary = police_facilities(rows, refs, {c: transform(c) for c in POLICE_CRS})
    note = {"dataset": manifest.get("dataset"), "publicDataPk": manifest.get("publicDataPk"), "retrieved": manifest.get("dir"),
            "zones": manifest.get("zones"), "rows": manifest.get("rows"), **summary,
            "zoneRefs": {"retrieved": zone_dirs[-1].name, "zones": len(refs), "oversizedGeometry": ref_stats["oversizedGeometry"]}}
    return points, note


def _items(doc: dict) -> list[dict]:
    body = doc["response"].get("body") or {}  # 0건 응답(ERR_03)은 body가 없다
    items = (body.get("items") or {}).get("item") or []
    return items if isinstance(items, list) else [items]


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

    # 경찰청 도면 점을 행정안전부 점보다 먼저 합친다: 행정안전부 점은 주소 대표점(approx)이 많아, 겹치면 도면 위치를 남긴다
    found, police_note = police_points()
    police = [{"lat": p["lat"], "lon": p["lon"], "sources": ["police"], "kind": None, "carRoad": None, "continuous": None,
               "count": 1, "approx": False} for p in found.get("speed_bump", [])]
    police_merged = merge_points(rows, police, MERGE_M, on_merge, among_extra=False)
    merged = merge_points(rows, public, MERGE_M, on_merge)
    write("speed_bumps", "과속방지턱(OSM traffic_calming + 경찰청 보호구역 시설물 도면 + 행정안전부 과속방지턱정보)",
          [ATTR_OSM] + ([ATTR_POLICE] if police else []) + (["행정안전부 과속방지턱정보, 공공데이터포털(data.go.kr)"] if public else []),
          ["lat", "lon", "sources", "kind", "carRoad", "continuous", "count", "approx"], rows,
          {"osm": len(osm), "police": len(police), "policeMergedWithin15m": police_merged, "policeSource": police_note,
           "moisPoints": len(public), "moisRows": len(raw), "moisNoCoordinate": bad,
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
    # 경찰청 도면: 403 횡단보도(raised false) · 404 고원식횡단보도(raised true). 신호 유무는 채우지 않는다(null): 도면 신호기와
    # 맞대 추정해 보면 OSM 신호 태그와 어긋남이 커서(PROVENANCE) 근거로 쓰지 않는다
    found, police_note = police_points()
    police = [{"lat": p["lat"], "lon": p["lon"], "sources": ["police"], "signals": None, "raised": kind == "raised_crossing", "carRoad": None}
              for kind in ("raised_crossing", "crossing") for p in found.get(kind, [])]
    police_merged = merge_points(rows, police, MERGE_M, on_merge, among_extra=False)
    write("crossings", "횡단보도(OSM highway=crossing + 전국횡단보도표준데이터 + 경찰청 보호구역 시설물 도면). signals: 보행 신호 유무",
          [ATTR_OSM] + ([ATTR_STD.format(name="전국횡단보도표준데이터")] if public else []) + ([ATTR_POLICE] if police else []),
          ["lat", "lon", "sources", "signals", "raised", "carRoad"], rows,
          {"osm": len(osm), "std": len(public), "stdNoCoordinate": bad, "mergedWithin15m": merged,
           "police": len(police), "policeRaised": sum(p["raised"] for p in police), "policeMergedWithin15m": police_merged,
           "policeSource": police_note,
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
