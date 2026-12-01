"""1단계 연습 장소 레이어: 공영·대형 평면 주차장과 입구가 확인된 공영 지하주차장 → data/practice_places_korea.json.

근거와 규칙은 ../docs/research/PRACTICE_PLACES_20261201.md 3장 A·J·M, 5.5, 5.6. 서버는 tarang_course/places.py가 읽는다
(선택 레이어 TARAANG_PRACTICE_PLACES_FILE).

후보
- 표준데이터(전국주차장정보표준데이터 원문, data/public/facilities/raw/parking/<최근 날짜>/): 공영 + 노외 + 면수 STD_MIN_CAPACITY 이상.
- OSM(data/public/facilities/osm/parking.json): 평면(parking=surface), 넓이 OSM_MIN_AREA_M2 이상, 접근 허용(access ∉ BLOCKED_ACCESS),
  이름 있음(이름 없는 주차장은 누구 땅인지·어디인지 사용자에게 말할 수 없다).
- 공영 지하: OSM parking=underground 중 표준데이터 공영 노외가 UNDERGROUND_MATCH_M 안에 있고, 그 주차장의 parking_entrance 점이
  있는 곳만(대표점은 입구가 아니다, 시설 PROVENANCE 한계 7). 면수 하한은 두지 않는다(진출입 연습 장소다).

같은 주차장이 두 출처에 다 있으면 하나로 합친다: 위치는 OSM(주차장 면의 중심), 이름·면수·요금·운영 시간은 표준데이터.
표준데이터가 100면 미만·민영·부설이라고 하는 주차장은 OSM 넓이로 되살리지 않는다.

빼는 것(문서 3장 O·P·Q): 학교·대학 영역(OSM amenity=university|college|school|kindergarten 면)·군사 지역(landuse=military) 안이나
학교 이름, 이름에 폐쇄가 든 곳, 화물·택시 차고지와 "전용" 주차장, 주차타워·주차빌딩(평면이 아니다). OSM에만 있는 주차장은 운영 주체를 모르므로 마트·상가·아파트 이름과 OSM 상점 영역(shop=mall 등)
안, 어디인지 말하지 않는 이름("제2주차장")도 뺀다(표준데이터 공영 노외는 지자체가 운영한다: 이름의 "상가"·"아파트"는 위치 설명이다). 버린 사유별 건수는 stats에 남는다.

사용: uv run --with osmium python scripts/build_practice_places.py [--date YYYYMMDD] [--no-areas]
--no-areas: pbf를 읽지 않는다(학교·상점 영역 제외 없이, 확인용)
"""

import argparse
import gzip
import hashlib
import json
import math
import re
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

from tarang_course.places import HOURS_MAX, NAME_MAX, plain_text
from tarang_course.provenance import files_digest, sha256_file

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
RAW_PARKING = DATA / "public" / "facilities" / "raw" / "parking"
OSM_PARKING = DATA / "public" / "facilities" / "osm" / "parking.json"
PBF = DATA / "south-korea-latest.osm.pbf"
OUT = DATA / "practice_places_korea.json"

# 형식 버전. 파일 최상위 "taraangLayer": {"name": LAYER_NAME, "version": N, "builtFrom": {...}}(경계 레이어와 같은 방식).
# 서버(tarang_course.places)가 읽는 범위를 넘으면 기동 실패다. 형식을 바꾸면 버전과 파일 이름을 함께 올린다
LAYER_NAME = "practice_places"
FORMAT_VERSION = 1
FIELDS = ["id", "name", "kind", "lat", "lon", "entranceLat", "entranceLon", "capacity", "free", "schedule", "hours", "areaM2", "sources"]
STD_ATTRIBUTION = "공공데이터포털(data.go.kr) 전국주차장정보표준데이터"
OSM_ATTRIBUTION = "© OpenStreetMap contributors (ODbL)"
SURFACE, UNDERGROUND = "surface_lot", "underground_lot"

# 가설값(문서 7장 10): 초보가 빈 곳을 찾을 만한 크기
STD_MIN_CAPACITY = 100
OSM_MIN_AREA_M2 = 5000
# 문서의 private·customers·no에 허가·직원 전용을 더했다(둘 다 일반 차량이 들어갈 수 없다)
BLOCKED_ACCESS = {"private", "customers", "no", "permit", "employees"}
# OSM에만 있는 주차장은 공개가 확인된 것만 받는다: access가 아래 값이거나, 운영 주체가 공공(PUBLIC_OPERATOR_TAGS, pbf에서 읽는다)
PUBLIC_ACCESS = {"yes", "public", "permissive"}
# 정부 청사처럼 공공 기관 소유라도 출입이 막힌 곳이 있어 "public"·"municipal"만 공개로 본다
PUBLIC_OPERATOR_TAGS = {"operator:type": {"public"}, "ownership": {"public", "municipal"}}
NEXT_TO_CAMPUS_MIN_M = 30  # 주차장 면 크기를 모를 때(점) 학교 면과 닿았다고 보는 거리
# 보호구역(어린이·노인·장애인) 안의 장소는 뺀다: 경찰청 경계 폴리곤(v2)과 시설 점(표준데이터·경계 없는 경찰청 점) 둘레 이 반경.
# 서버 원 어림(TARAANG_SCHOOL_ZONE_BUFFER_M 기본 150)과 같다
PROTECTION_BUFFER_M = 150
BOUNDARIES = DATA / "public" / "zones" / "korea_zone_boundaries_v2.geojson"
STANDARD_ZONES = [DATA / "public" / "zones" / "korea_school_zones.geojson", DATA / "public" / "zones" / "korea_elderly_zones.geojson"]
UNDERGROUND_MATCH_M = 50  # OSM 지하주차장과 표준데이터 공영의 겹침(문서 5.5)
# 같은 주차장 판정: 표준데이터 점이 OSM 주차장 면의 등가 반지름(√(넓이/π)) + 여유 안. 대표점(주소)이 면 밖에 찍힌 경우를 여유로 받는다
MATCH_SLACK_M, MATCH_MAX_M = 50, 250
# 입구 점: 지하주차장 점에서 등가 반지름 + 여유 안. 입구는 면 가장자리나 조금 밖(램프)에 찍힌다
ENTRANCE_SLACK_M, ENTRANCE_MAX_M = 80, 200
ENTRANCE_KINDS = {None, "entrance", "underground"}  # 지하주차장 입구로 받는 parking_entrance의 parking 값(지상·주차빌딩 입구는 아니다)
KOREA = (33.0, 39.0, 124.0, 132.0)

# 이름으로 가리는 것. 분류마다 한 줄(문서 3장 O·P·Q와 평면이 아닌 구조)
NAME_CLOSED = re.compile(r"폐쇄|폐지|휴업")
NAME_CAMPUS = re.compile(r"대학|학교|캠퍼스|유치원|어린이집")
NAME_MULTISTOREY = re.compile(r"타워|빌딩|기계식|입체|복층")
NAME_UNDERGROUND = re.compile(r"지하")
NAME_RETAIL = re.compile(r"마트|백화점|아울렛|쇼핑|상가|아파트|홈플러스|코스트코|트레이더스")
# 승용차 일반 이용이 아닌 곳: 화물·택시·버스 차고지와 "전용"(버스전용·화물차전용·정기차량전용)
NAME_RESTRICTED = re.compile(r"화물|택시|차고지|전용|버스주차|버스공영")
# 어디인지 말하지 않는 이름("주차장", "제2주차장", "주차구역 D", "Parking 5"): OSM에만 있는 주차장은 이것으로 운영 주체도 알 수 없다
NAME_GENERIC = re.compile(r"(제?\s*\d+\s*)?(공영|공용|임시|유료)?\s*(주차장|주차구역|parking(\s*lot)?)\s*[a-z0-9]?", re.I)
# OSM 면 영역(pbf에서 읽는다). campus·military는 모든 후보에, retail은 OSM에만 있는 후보에 쓴다
CAMPUS_AMENITY = {"university", "college", "school", "kindergarten"}
RETAIL_SHOP = {"mall", "supermarket", "department_store", "wholesale"}
RESTRICTED_LANDUSE = {"military"}

DAY_COLUMNS = (  # (운영 요일 이름, 시작 칸, 종료 칸)
    ("평일", "WEEKDAY_OPER_OPEN_HHMM", "WEEKDAY_OPER_COLSE_HHMM"),
    ("토요일", "SAT_OPER_OPER_OPEN_HHMM", "SAT_OPER_CLOSE_HHMM"),
    ("공휴일", "HOLIDAY_OPER_OPEN_HHMM", "HOLIDAY_CLOSE_OPEN_HHMM"),
)
HHMM = re.compile(r"(\d{2}):(\d{2})")


def haversine(lat1, lon1, lat2, lon2) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (lat1, lon1, lat2, lon2))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6_371_000 * math.asin(math.sqrt(h))


# --- 운영 시간·요금 ---


def _minutes(text: str) -> int | None:
    m = HHMM.fullmatch((text or "").strip())
    if m is None or int(m.group(1)) > 24 or int(m.group(2)) > 59:
        return None
    return int(m.group(1)) * 60 + int(m.group(2))


def day_hours(open_: str, close: str) -> list[str] | None:
    """한 요일의 [시작, 종료]("HH:MM", 종료는 24:00까지). 23:59·00:00 종료는 자정(24:00)이다. 시작=종료(대개 00:00–00:00)는
    24시간인지 휴무인지 원문이 말하지 않아 모름(None). 깨진 값도 모름."""
    o, c = _minutes(open_), _minutes(close)
    if o is None or c is None or o == c:
        return None
    if c in (0, 23 * 60 + 59):
        c = 24 * 60
    return [f"{o // 60:02d}:{o % 60:02d}", f"{c // 60:02d}:{c % 60:02d}"]


def schedule(row: dict) -> list:
    """[평일, 토요일, 공휴일]: 각각 [시작, 종료] | "closed"(운영 요일에 없다) | None(모름)."""
    days = set((row.get("OPER_DAY") or "").split("+"))
    return [day_hours(row.get(o, ""), row.get(c, "")) if name in days else "closed" for name, o, c in DAY_COLUMNS]


def hours_text(sched: list) -> str | None:
    """앱에 보이는 짧은 운영 시간. 모르는 요일은 적지 않고, 아무것도 모르면 None."""
    known = [(name, v) for (name, _, _), v in zip(DAY_COLUMNS, sched) if v is not None]
    if not known:
        return None
    values = [v for _, v in known]
    if len(known) == 3 and all(v == values[0] for v in values) and values[0] != "closed":
        return "24시간" if values[0] == ["00:00", "24:00"] else f"매일 {values[0][0]}-{values[0][1]}"
    return " · ".join(f"{name} 휴무" if v == "closed" else f"{name} {v[0]}-{v[1]}" for name, v in known)


def std_free(info: str | None) -> bool | None:
    return {"무료": True, "유료": False}.get((info or "").strip())


def osm_free(fee: str | None) -> bool | None:
    return {"no": True, "무료": True, "yes": False}.get((fee or "").strip())


def _int(text) -> int | None:
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return None


# --- 공간 조회 ---


class Grid:
    """점 격자(약 1km 칸). within(lat, lon, m)은 반경 안 항목을 가까운 순으로."""

    CELL = 0.01

    def __init__(self, items: list[dict]):
        self.cells: dict[tuple[int, int], list[dict]] = defaultdict(list)
        for it in items:
            self.cells[self._cell(it["lat"], it["lon"])].append(it)

    def _cell(self, lat, lon):
        return int(math.floor(lat / self.CELL)), int(math.floor(lon / self.CELL))

    def within(self, lat: float, lon: float, m: float) -> list[tuple[float, dict]]:
        ci, cj = self._cell(lat, lon)
        reach = 1 + int(m / 800)
        out = []
        for i in range(ci - reach, ci + reach + 1):
            for j in range(cj - reach, cj + reach + 1):
                for it in self.cells.get((i, j), ()):
                    d = haversine(lat, lon, it["lat"], it["lon"])
                    if d <= m:
                        out.append((d, it))
        return sorted(out, key=lambda x: (x[0], str(x[1].get("osm", ""))))


def inside(lat: float, lon: float, ring: list[tuple[float, float]]) -> bool:
    """점이 고리(위경도 다각형) 안인지(홀짝 규칙)."""
    hit = False
    for (la1, lo1), (la2, lo2) in zip(ring, ring[1:] + ring[:1]):
        if (la1 > lat) != (la2 > lat) and lon < lo1 + (lat - la1) * (lo2 - lo1) / (la2 - la1):
            hit = not hit
    return hit


class ProtectionZones:
    """보호구역: 경계 고리(위경도) 안이거나 시설 점 PROTECTION_BUFFER_M 안이면 contains."""

    def __init__(self, rings: list[list[tuple[float, float]]], points: list[tuple[float, float]]):
        self.areas = Areas([("zone", r) for r in rings])
        self.points = Grid([{"lat": la, "lon": lo} for la, lo in points])
        self.sizes = {"rings": len(rings), "points": len(points)}

    def contains(self, lat: float, lon: float) -> bool:
        return "zone" in self.areas.kinds_at(lat, lon) or bool(self.points.within(lat, lon, PROTECTION_BUFFER_M))


def protection_zones(boundaries: Path = BOUNDARIES, standard: list[Path] = STANDARD_ZONES) -> ProtectionZones:
    """경계 레이어 v2(폴리곤 바깥 고리, 경계 없는 점 구역)와 표준데이터 시설 점."""
    rings, points = [], []
    for f in json.loads(boundaries.read_text())["features"]:
        g = f["geometry"]
        if g["type"] == "Point":
            points.append((g["coordinates"][1], g["coordinates"][0]))
        for poly in [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"] if g["type"] == "MultiPolygon" else []:
            rings.append([(la, lo) for lo, la in poly[0][:-1]])
    for path in standard:
        points += [(f["properties"]["lat"], f["properties"]["lon"]) for f in json.loads(path.read_text())["features"]]
    return ProtectionZones(rings, points)


class Areas:
    """제외 영역 (종류, 고리) 목록. kind_at(lat, lon) → 점이 든 영역 종류 집합."""

    def __init__(self, areas: list[tuple[str, list[tuple[float, float]]]]):
        self.by_cell: dict[tuple[int, int], list[tuple[str, list, tuple]]] = defaultdict(list)
        for kind, ring in areas:
            lats, lons = [p[0] for p in ring], [p[1] for p in ring]
            box = (min(lats), max(lats), min(lons), max(lons))
            for i in range(int(math.floor(box[0] / Grid.CELL)), int(math.floor(box[1] / Grid.CELL)) + 1):
                for j in range(int(math.floor(box[2] / Grid.CELL)), int(math.floor(box[3] / Grid.CELL)) + 1):
                    self.by_cell[(i, j)].append((kind, list(ring), box))

    def kinds_at(self, lat: float, lon: float) -> set[str]:
        cell = (int(math.floor(lat / Grid.CELL)), int(math.floor(lon / Grid.CELL)))
        return {
            kind for kind, ring, (a, b, c, d) in self.by_cell.get(cell, ()) if a <= lat <= b and c <= lon <= d and inside(lat, lon, ring)
        }


    def kinds_near(self, lat: float, lon: float, m: float) -> set[str]:
        """점이 든 영역, 또는 경계가 점에서 m 안인 영역의 종류."""
        kx, ky = 111_320.0 * math.cos(math.radians(lat)), 111_320.0
        reach = 1 + int(m / 800)
        ci, cj = int(math.floor(lat / Grid.CELL)), int(math.floor(lon / Grid.CELL))
        out = set()
        for i in range(ci - reach, ci + reach + 1):
            for j in range(cj - reach, cj + reach + 1):
                for kind, ring, (a, b, c, d) in self.by_cell.get((i, j), ()):
                    if kind in out or not (a - m / ky <= lat <= b + m / ky and c - m / kx <= lon <= d + m / kx):
                        continue
                    xy = [((lo - lon) * kx, (la - lat) * ky) for la, lo in ring]
                    if inside(lat, lon, ring) or any(_segment_m(p, q) <= m for p, q in zip(xy, xy[1:] + xy[:1])):
                        out.add(kind)
        return out


def _segment_m(p: tuple[float, float], q: tuple[float, float]) -> float:
    """원점(0, 0)에서 선분 pq까지 거리(m, 평면)."""
    dx, dy = q[0] - p[0], q[1] - p[1]
    t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, -(p[0] * dx + p[1] * dy) / (dx * dx + dy * dy)))
    return math.hypot(p[0] + t * dx, p[1] + t * dy)


def next_to_campus(areas: "Areas", p: dict) -> bool:
    """주차장 면(등가 반지름, 모르면 NEXT_TO_CAMPUS_MIN_M)이 학교 면에 닿는다: 학교 옆 주차장(줄인 학교 이름은 이름으로 못 거른다)."""
    return "campus" in areas.kinds_near(p["lat"], p["lon"], max(equivalent_radius_m(p["areaM2"]), NEXT_TO_CAMPUS_MIN_M))


def equivalent_radius_m(area_m2: int | None) -> float:
    return math.sqrt(area_m2 / math.pi) if area_m2 else 0.0


# --- 만들기 ---


def place_id(key: str) -> str:
    return "pp-" + hashlib.sha1(key.encode()).hexdigest()[:10]


def osm_rows(doc: dict) -> tuple[list[dict], list[dict]]:
    """OSM parking.json → (주차장, 입구)."""
    rows = [dict(zip(doc["fields"], r)) for r in doc["rows"]]
    lots = [r for r in rows if r["kind"] == "parking"]
    entrances = [r for r in rows if r["kind"] == "entrance"]
    return lots, entrances


def std_point(row: dict) -> tuple[float, float] | None:
    try:
        lat, lon = float(row.get("LATITUDE") or ""), float(row.get("LONGITUDE") or "")
    except ValueError:
        return None
    if not (KOREA[0] <= lat <= KOREA[1] and KOREA[2] <= lon <= KOREA[3]):
        return None
    return round(lat, 6), round(lon, 6)


def twin(grid: Grid, lat: float, lon: float, kinds: set | None = None) -> dict | None:
    """표준데이터 점과 같은 주차장인 OSM 주차장(면의 등가 반지름 + 여유 안에서 가장 가까운 것)."""
    for d, lot in grid.within(lat, lon, MATCH_MAX_M):
        if (kinds is None or lot["parking"] in kinds) and d <= min(MATCH_MAX_M, equivalent_radius_m(lot["areaM2"]) + MATCH_SLACK_M):
            return lot
    return None


def entrance_of(entrances: Grid, lot: dict) -> dict | None:
    reach = min(ENTRANCE_MAX_M, equivalent_radius_m(lot["areaM2"]) + ENTRANCE_SLACK_M)
    for _, e in entrances.within(lot["lat"], lot["lon"], reach):
        if e["parking"] in ENTRANCE_KINDS:
            return e
    return None


def place(key, name, kind, lat, lon, entrance, capacity, free, sched, area, sources) -> dict:
    return {
        "id": place_id(key), "name": name, "kind": kind, "lat": round(lat, 6), "lon": round(lon, 6),
        "entranceLat": round(entrance["lat"], 6) if entrance else None, "entranceLon": round(entrance["lon"], 6) if entrance else None,
        "capacity": capacity, "free": free, "schedule": sched, "hours": hours_label(sched), "areaM2": area, "sources": sources,
    }  # fmt: skip


def hours_label(sched: list) -> str | None:
    """응답 hours: hours_text가 HOURS_MAX(계약 60자, 서버가 기동 때 확인)를 넘으면 null(모름)."""
    text = hours_text(sched)
    return text if text is None or len(text) <= HOURS_MAX else None


def build(
    std_rows: list[dict], osm_doc: dict, areas: list[tuple[str, list[tuple[float, float]]]],
    zones: ProtectionZones | None = None, public_osm: set[str] | None = None,
) -> dict:  # fmt: skip
    """원문 행·OSM 주차장 문서·제외 영역 → 레이어 문서(행 순서는 id 순, 같은 입력이면 같은 파일).
    zones: 보호구역(안의 장소는 inProtectionZone으로 뺀다). public_osm: 운영 주체가 공공인 OSM id(OSM 단독 행의 공개 확인)."""
    lots, entrance_rows = osm_rows(osm_doc)
    lot_grid, entrances = Grid(lots), Grid(entrance_rows)
    underground = Grid([lot for lot in lots if lot["parking"] == "underground"])
    excluded = Areas(areas)
    std_drop: Counter[str] = Counter()
    osm_drop: Counter[str] = Counter()
    used: set[str] = set()  # 표준데이터와 같은 주차장으로 본 OSM 주차장
    placed: set[str] = set()  # 그중 표준데이터와 합쳐 장소가 된 것
    private_std: list[dict] = []  # 민영·부설: 같은 자리 OSM 주차장을 되살리지 않는다
    out: dict[str, dict] = {}
    seen: set[tuple] = set()
    merged = 0

    for row in std_rows:
        point = std_point(row)
        if point is None:
            std_drop["noCoordinate"] += 1
            continue
        lat, lon = point
        name = plain_text(row.get("PRKPLCE_NM") or "")  # 서식·제어 문자를 뺀다(서버 places.plain_text와 같다)
        if row.get("PRKPLCE_SE") != "공영" or row.get("PRKPLCE_TYPE") == "부설":
            private_std.append({"lat": lat, "lon": lon})
        if row.get("PRKPLCE_SE") != "공영":
            std_drop["notPublic"] += 1
            continue
        if row.get("PRKPLCE_TYPE") != "노외":
            std_drop["notOffStreet"] += 1
            continue
        key = (row.get("PRKPLCE_NO"), name, lat, lon)
        if key in seen:
            std_drop["duplicate"] += 1
            continue
        seen.add(key)
        hole = underground.within(lat, lon, UNDERGROUND_MATCH_M)
        same = hole[0][1] if hole else twin(lot_grid, lat, lon)
        if same is not None:
            used.add(same["osm"])
        reason = None
        if len(name) > NAME_MAX:
            reason = "nameTooLong"  # 계약 60자(ARCHITECTURE.md 4.4). 자르면 다른 주차장 이름이 될 수 있다
        elif NAME_CLOSED.search(name):
            reason = "nameClosed"
        elif NAME_CAMPUS.search(name):
            reason = "nameCampus"
        elif NAME_RESTRICTED.search(name):
            reason = "nameRestricted"
        elif "campus" in (kinds := excluded.kinds_at(lat, lon)):
            reason = "inCampusArea"
        elif "military" in kinds:
            reason = "inRestrictedArea"
        elif same is not None and same["access"] in BLOCKED_ACCESS:
            reason = "accessBlocked"
        elif NAME_MULTISTOREY.search(name) or (same is not None and same["parking"] in ("multi-storey", "rooftop")):
            reason = "notSurface"
        if reason:
            std_drop[reason] += 1
            continue
        capacity, free, sched = _int(row.get("PRKCMPRT")), std_free(row.get("PARKINGCHRGE_INFO")), schedule(row)
        pid = f"std:{row.get('PRKPLCE_NO')}:{name}:{lat:.4f}:{lon:.4f}"
        if hole or NAME_UNDERGROUND.search(name):
            entrance = entrance_of(entrances, hole[0][1]) if hole else None
            if entrance is None:
                std_drop["undergroundNoEntrance"] += 1
                continue
            lot = hole[0][1]
            p = place(pid, name, UNDERGROUND, lot["lat"], lot["lon"], entrance, capacity, free, sched, lot["areaM2"], ["std", "osm"])
            placed.add(lot["osm"])
        elif capacity is None or capacity < STD_MIN_CAPACITY:
            std_drop["small"] += 1
            continue
        elif same is not None:
            merged += 1
            # 면(넓이 있음)과 겹치면 위치는 면의 중심, 점과 겹치면 표준데이터 위치 그대로(OSM 점이 같은 주차장의 다른 자리일 수 있다)
            at = (same["lat"], same["lon"]) if same["areaM2"] else (lat, lon)
            p = place(pid, name, SURFACE, *at, None, capacity, free, sched, same["areaM2"], ["std", "osm"])
            placed.add(same["osm"])
        else:
            p = place(pid, name, SURFACE, lat, lon, None, capacity, free, sched, None, ["std"])
        if zones is not None and zones.contains(p["lat"], p["lon"]):
            std_drop["inProtectionZone"] += 1
            continue
        if next_to_campus(excluded, p):
            std_drop["nextToCampus"] += 1
            continue
        out[p["id"]] = p

    private = Grid(private_std)
    for lot in lots:
        if lot["osm"] in used:
            if lot["osm"] not in placed:
                osm_drop["sameAsStandard"] += 1  # 표준 속성이 우선: 표준데이터가 빼거나(작다·학교 등) 장소로 받지 않은 같은 주차장
            continue
        name = plain_text(lot["name"] or "")
        kinds = excluded.kinds_at(lot["lat"], lot["lon"])
        if lot["parking"] == "underground":
            osm_drop["undergroundNotPublic"] += 1
            continue
        reason = None
        if lot["parking"] != "surface":
            reason = "notSurface"
        elif (lot["areaM2"] or 0) < OSM_MIN_AREA_M2:
            reason = "smallArea"
        elif lot["access"] in BLOCKED_ACCESS:
            reason = "accessBlocked"
        elif not name:
            reason = "unnamed"
        elif len(name) > NAME_MAX:
            reason = "nameTooLong"
        elif NAME_GENERIC.fullmatch(name):
            reason = "nameGeneric"
        elif NAME_CLOSED.search(name):
            reason = "nameClosed"
        elif NAME_CAMPUS.search(name):
            reason = "nameCampus"
        elif NAME_RESTRICTED.search(name):
            reason = "nameRestricted"
        elif NAME_RETAIL.search(name):
            reason = "nameRetail"
        elif "campus" in kinds:
            reason = "inCampusArea"
        elif "military" in kinds:
            reason = "inRestrictedArea"
        elif "retail" in kinds:
            reason = "inRetailArea"
        elif private.within(lot["lat"], lot["lon"], min(MATCH_MAX_M, equivalent_radius_m(lot["areaM2"]) + MATCH_SLACK_M)):
            reason = "privateStandardLot"
        elif zones is not None and zones.contains(lot["lat"], lot["lon"]):
            reason = "inProtectionZone"
        elif lot["access"] not in PUBLIC_ACCESS and lot["osm"] not in (public_osm or ()):
            reason = "notConfirmedPublic"  # 운영 주체를 모른다: 공개가 확인된 것만(이름으로 가리지 않는다)
        if reason:
            osm_drop[reason] += 1
            continue
        p = place(f"osm:{lot['osm']}", name, SURFACE, lot["lat"], lot["lon"], None, _int(lot["capacity"]), osm_free(lot["fee"]),
                  [None, None, None], lot["areaM2"], ["osm"])  # fmt: skip
        if next_to_campus(excluded, p):
            osm_drop["nextToCampus"] += 1
            continue
        out[p["id"]] = p

    rows = [out[k] for k in sorted(out)]
    kinds = Counter(p["kind"] for p in rows)
    stats = {
        "places": {SURFACE: kinds[SURFACE], UNDERGROUND: kinds[UNDERGROUND]},
        "std": {"rows": len(std_rows), "dropped": dict(std_drop)},
        "osm": {"parkingRows": len(lots), "entrances": len(entrance_rows), "dropped": dict(osm_drop)},
        "merged": merged,
        "sources": dict(Counter("+".join(p["sources"]) for p in rows)),
    }
    return {
        "taraangLayer": {"name": LAYER_NAME, "version": FORMAT_VERSION},
        "description": "1단계 연습 장소(공영·대형 평면 주차장, 입구가 확인된 공영 지하주차장). 좌표는 주차장 대표점, 입구는 OSM parking_entrance",
        "attribution": [STD_ATTRIBUTION, OSM_ATTRIBUTION],
        "stats": stats,
        "fields": FIELDS,
        "rows": [[p[f] for f in FIELDS] for p in rows],
    }


# --- 원문 읽기 ---


def latest_raw(date: str | None) -> Path:
    days = sorted(p for p in RAW_PARKING.iterdir() if p.is_dir())
    if date:
        return RAW_PARKING / date
    if not days:
        raise SystemExit(f"{RAW_PARKING} 아래 원문이 없습니다(collect_facilities.py std)")
    return days[-1]


def read_std(day: Path) -> list[dict]:
    rows = []
    for page in sorted(day.glob("page_*.json.gz")):
        rows += json.loads(gzip.decompress(page.read_bytes()))
    return rows


def stitch_rings(ways: list[list[tuple[float, float]]]) -> list[list[tuple[float, float]]]:
    """멀티폴리곤 outer way들(끝점이 같은 것끼리, 방향 상관없이)을 이어 닫힌 고리로. 고리는 마지막 점(= 첫 점)을 뺀다.
    닫히지 않는 조각은 버린다."""
    pieces = [list(w) for w in ways if len(w) >= 2]
    rings = []
    while pieces:
        ring = pieces.pop(0)
        while ring[0] != ring[-1]:
            k = next((k for k, w in enumerate(pieces) if ring[-1] in (w[0], w[-1])), None)
            if k is None:
                break
            w = pieces.pop(k)
            ring += (w if w[0] == ring[-1] else w[::-1])[1:]
        if ring[0] == ring[-1] and len(ring) >= 4:
            rings.append(ring[:-1])
    return rings


def exclusion_areas(pbf: Path) -> list[tuple[str, list[tuple[float, float]]]]:
    """pbf의 학교·대학(campus), 군사 지역(military), 큰 상점(retail) 면: 닫힌 way와 멀티폴리곤(outer way를 이어 붙인 고리)."""
    import osmium

    def kind_of(tags) -> str | None:
        if tags.get("amenity") in CAMPUS_AMENITY:
            return "campus"
        if tags.get("landuse") in RESTRICTED_LANDUSE:
            return "military"
        if tags.get("shop") in RETAIL_SHOP:
            return "retail"
        return None

    areas, relations, needed = [], [], set()
    for o in osmium.FileProcessor(str(pbf), osmium.osm.RELATION).with_filter(osmium.filter.EmptyTagFilter()):
        kind = kind_of(o.tags) if o.tags.get("type") == "multipolygon" else None
        if kind:
            ids = [m.ref for m in o.members if m.type == "w" and m.role in ("outer", "")]
            relations.append((kind, ids))
            needed.update(ids)
    coords: dict[int, list[tuple[float, float]]] = {}
    for o in osmium.FileProcessor(str(pbf), osmium.osm.NODE | osmium.osm.WAY).with_locations():
        if not o.is_way():
            continue
        kind = kind_of(o.tags)
        if kind is None and o.id not in needed:
            continue
        line = [(round(n.lat, 6), round(n.lon, 6)) for n in o.nodes if n.location.valid()]
        if o.id in needed:
            coords[o.id] = line
        if kind and len(line) >= 4 and line[0] == line[-1]:
            areas.append((kind, line[:-1]))
    for kind, ids in relations:
        areas += [(kind, ring) for ring in stitch_rings([coords[i] for i in ids if i in coords])]
    return areas


def public_parking_ids(pbf: Path) -> set[str]:
    """amenity=parking 중 운영 주체가 공공(PUBLIC_OPERATOR_TAGS)인 OSM id("n…"·"w…"·"r…", parking.json의 osm 칸과 같은 꼴)."""
    import osmium

    out = set()
    for o in osmium.FileProcessor(str(pbf)).with_filter(osmium.filter.TagFilter(("amenity", "parking"))):
        if any(o.tags.get(k) in values for k, values in PUBLIC_OPERATOR_TAGS.items()):
            prefix = "n" if o.is_node() else "w" if o.is_way() else "r"
            out.add(f"{prefix}{o.id}")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--date", help="원문 날짜 폴더(YYYYMMDD, 기본 가장 최근)")
    ap.add_argument("--no-areas", action="store_true", help="pbf 학교·상점 영역을 읽지 않는다")
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args()
    started = time.time()
    day = latest_raw(args.date)
    std_rows = read_std(day)
    osm_doc = json.loads(OSM_PARKING.read_text())
    areas = [] if args.no_areas else exclusion_areas(PBF)
    print(f"std {len(std_rows)} · osm {len(osm_doc['rows'])} · areas {len(areas)} {time.time() - started:.0f}s", flush=True)
    zones = protection_zones()
    public = set() if args.no_areas else public_parking_ids(PBF)
    doc = build(std_rows, osm_doc, areas, zones=zones, public_osm=public)
    doc["taraangLayer"]["builtFrom"] = {
        "standard": {"folder": day.relative_to(ROOT).as_posix(),
                     **files_digest([p for p in day.iterdir() if p.is_file() and p.name != "manifest.json"])},
        "osmParking": {"file": OSM_PARKING.relative_to(ROOT).as_posix(), "sha256": sha256_file(OSM_PARKING)},
        "exclusionAreas": None if args.no_areas else {"file": PBF.name, "areas": dict(Counter(k for k, _ in areas)),
                                                       "publicOperatorParking": len(public)},
        "protectionZones": {"boundaries": {"file": BOUNDARIES.relative_to(ROOT).as_posix(), "sha256": sha256_file(BOUNDARIES)},
                            "standard": [p.relative_to(ROOT).as_posix() for p in STANDARD_ZONES], **zones.sizes,
                            "bufferM": PROTECTION_BUFFER_M},
    }  # fmt: skip
    doc["generated"] = datetime.now(UTC).strftime("%Y-%m-%d")
    args.out.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(json.dumps(doc["stats"], ensure_ascii=False))
    print(f"-> {args.out} {args.out.stat().st_size} bytes {time.time() - started:.0f}s")


if __name__ == "__main__":
    main()
