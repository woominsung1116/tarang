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

사용: uv run --with osmium python scripts/build_practice_places.py [--date YYYYMMDD] [--no-areas] [--min-capacity N] [--no-parks] [--out 파일]
--no-areas: pbf를 읽지 않는다(학교·상점 영역 제외 없이, 확인용)
--min-capacity N(기본 LAYER_MIN_CAPACITY 50, 2026-12-02 전에는 100): 표준데이터 면수 하한. 평면 확인 규칙(면수 × 20/25㎡)은 그대로다
--no-parks: 공원·하천 옆 OSM 주차장 면(park_lots, README 3-3장)을 넣지 않는다(운영 기본은 넣는다)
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
from tarang_course.roads import TiledRoadLayer
from tarang_course.provenance import files_digest, sha256_file

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
RAW_PARKING = DATA / "public" / "facilities" / "raw" / "parking"
OSM_PARKING = DATA / "public" / "facilities" / "osm" / "parking.json"
PBF = DATA / "south-korea-latest.osm.pbf"
OUT = DATA / "practice_places_korea.json"
ROADS = DATA / "roads_korea"  # 들어가는 자리(drive_in_point)를 찾는 도로 레이어(서버 기본 도로 레이어와 같다)

# 형식 버전. 파일 최상위 "taraangLayer": {"name": LAYER_NAME, "version": N, "builtFrom": {...}}(경계 레이어와 같은 방식).
# 서버(tarang_course.places)가 읽는 범위를 넘으면 기동 실패다. 형식을 바꾸면 버전과 파일 이름을 함께 올린다
LAYER_NAME = "practice_places"
FORMAT_VERSION = 1
# driveInLat·driveInLon(2026-12-02): 평면 주차장 면에서 가장 가까운 자동차 도로 점(DRIVE_IN_MAX_M 안, drive_in_point). 서버의 1단계
# 장소 시작 코스가 입구(entrance)가 없을 때 들어가는 자리로 쓴다. 더한 칸이라 옛 서버도 읽는다(형식 버전 그대로)
# nameFrom(2026-12-02): 이름의 근거 — std(표준데이터), osm(OSM 주차장 이름), park(그 주차장이 안에 든 공원 이름 + " 주차장"),
# river(하천 이름 + " 둔치 주차장", 하천 RIVERSIDE_M 안). 더한 칸이라 옛 서버도 읽는다
# aisleLoop(2026-12-02): 주차장 안 통로 순환 {"path": [[lat, lon], …], "lengthM"} 또는 null(aisle_loop). 들어가는 자리에서 출발해 OSM
# 주차장 통로(highway=service + service=parking_aisle)를 한 바퀴 돌고 들어가는 자리로 돌아온다. 더한 칸이라 옛 서버도 읽는다
FIELDS = ["id", "name", "kind", "lat", "lon", "entranceLat", "entranceLon", "capacity", "free", "schedule", "hours", "areaM2", "sources",
          "driveInLat", "driveInLon", "nameFrom", "aisleLoop"]  # fmt: skip
STD_ATTRIBUTION = "공공데이터포털(data.go.kr) 전국주차장정보표준데이터"
OSM_ATTRIBUTION = "© OpenStreetMap contributors (ODbL)"
SURFACE, UNDERGROUND = "surface_lot", "underground_lot"

# 가설값(문서 7장 10): 초보가 빈 곳을 찾을 만한 크기
STD_MIN_CAPACITY = 100
# 운영 레이어(main의 기본값, 2026-12-02 사용자 결정 "A50 + B"): 표준데이터 면수 하한 LAYER_MIN_CAPACITY, 공원·하천 옆 주차장(park_lots)
# 포함. build() 함수의 기본값(STD_MIN_CAPACITY, nature 없음)은 그대로다(시험이 한 규칙씩 본다)
LAYER_MIN_CAPACITY = 50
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
# 평면 주차장 확인(2026-12-02, verified_face): 표준데이터에는 지상·지하 구분이 없다(역삼1동문화센터 118면은 건물 지하, 역삼문화공원
# 제1호 247면은 OSM 평면 면적 814㎡로 공원 아래 지하). 그래서 평면(surface_lot)은 장소 점 FACE_MATCH_M 안에 OSM 주차장 면이 있고 그
# 면이 면수를 담을 만큼 넓을 때만 남긴다:
#   parking=surface이면 넓이 ≥ 면수 × SURFACE_M2_PER_SPACE, parking 태그가 없으면 ≥ 면수 × UNTAGGED_M2_PER_SPACE(지하·건물 주차장의
#   지상 윤곽일 수 있어 더 넓어야 한다). 면수를 모르면 넓이 ≥ OSM_MIN_AREA_M2.
# 코칭 가설값: 주차 구획 2.5 × 5m = 12.5㎡에 통로(구획 깊이만큼 양쪽이 나눠 쓴다)를 더하면 대당 20㎡ 안팎, 태그 없는 면은 25%를 더 요구
FACE_MATCH_M = 50
SURFACE_M2_PER_SPACE = 20
UNTAGGED_M2_PER_SPACE = 25
# --parks(실험, park_lots): 공원(leisure=park) 면 안이거나 맞닿은(PARK_TOUCH_M 안) OSM 주차장 면, 또는 하천(waterway=river 선,
# waterway=riverbank·natural=water 면) RIVER_NEAR_M 안의 면. 출입이 공개(access 없음·yes·public·permissive)이고 넓이 PARK_LOT_MIN_M2 이상,
# parking 태그는 surface이거나 없음. 이름은 면의 이름(어디인지 말하는 것), 없으면 그 면이 닿은 공원 이름 + " 주차장", 그것도 없으면 가장
# 가까운 하천 이름 + " 주차장"(PARK_NAME_SUFFIX). 근거 있는 이름이 하나도 없으면 뺀다(unnamed). 운영 시간은 모른다(schedule null, openNow null)
NATURE_KINDS = {"park", "water", "lake"}
RIVER_WATER = {"river", "canal", "stream", "oxbow"}  # natural=water 중 하천 물 면(water=*)
PARK_TOUCH_M = 5
RIVER_NEAR_M = 100
PARK_LOT_MIN_M2 = 2000
PARK_NAME_SUFFIX = " 주차장"
RIVER_NAME_SUFFIX = " 둔치 주차장"
# 공개 확인(2026-12-02, "KT 목동지점 주차장"이 access 빈 채로 공원에 맞닿아 들어왔다): park_lots 후보는 다음 중 하나여야 한다(이름 목록이
# 아니라 근거로 막는다). (1) OSM access=yes|public이거나 운영 주체가 공공(operator:type·ownership, 또는 operator가 PUBLIC_OPERATOR
# 꼴: 시·군·구·도청, 공단, 공사), (2) 표준데이터 공영 노외 점이 면에서 FACE_MATCH_M 안, (3) 면이 공원(leisure=park) 면 안에 완전히 든다
PARK_PUBLIC_ACCESS = {"yes", "public"}
PUBLIC_OPERATOR = re.compile(r"(특별시|광역시|특별자치시|특별자치도|[가-힣]+[시군구도])(청)?$|공단|공사|관리사업소")
# 하천 이름을 쓸 수 있는 거리: 면이 하천(선·물 면)에서 이 거리 안이면 "{하천} 둔치 주차장". 더 멀면(RIVER_NEAR_M 안이어도) 하천
# 이름을 쓰지 않는다: 100m 안 길 건너 건물 주차장이 "탄천 주차장"·"중랑천 주차장"이 되던 잘못(지도 점검)
RIVERSIDE_M = 30
# 주차장 안 통로 순환(aisle_loop, 코칭 가설값): 면(경계 AISLE_FACE_BUFFER_M 버퍼) 안에 길이의 AISLE_INSIDE_SHARE 이상이 드는 통로 way만
# 쓴다. 들어가는 자리에서 AISLE_ENTRY_LINK_M 안의 가장 가까운 통로 점을 시작으로, 같은 통로(사슬)를 두 번 지나지 않고 일방통행
# (oneway=yes·1·true 정방향, -1 역방향)을 지키며 시작점으로 돌아오는 순환 중 가장 긴 것(AISLE_MIN_M–AISLE_MAX_M, 탐색 AISLE_SEARCH_STATES 상태까지)
# 붐비는 자리(2026-12-02, busy_reason, 이름 목록이 아니라 OSM 근거): 첫 연습 장소로 맞지 않는 출퇴근·장날 주차장. 주차장 면(없으면 장소 점)
# BUSY_NEAR_M 안에 철도역·역 출입구(STATION_RAILWAY·public_transport=station, 점 또는 면 중심)가 있거나(환승·역세권), 시장(amenity=marketplace
# 점·면)이 있거나, 면에 park_ride(환승 주차장)가 yes·bus·train 등이면 뺀다. 표준데이터 월정기권(MONTH_CMMTKT)은 쓰지 않는다: 공영 노외의
# 22%(12,127행 중 2,611행)가 월정기권을 팔고 공원 주차장에도 있어 출퇴근 주차장을 가르지 못한다(README 3-3장)
BUSY_NEAR_M = 100
STATION_RAILWAY = {"station", "halt", "subway_entrance", "train_station_entrance"}  # 역과 역 출입구(역 점은 역사 중심이라 출입구가 더 가깝다)
AISLE_FACE_BUFFER_M = 10
AISLE_INSIDE_SHARE = 0.8
AISLE_ENTRY_LINK_M = 60
AISLE_MIN_M = 100
AISLE_MAX_M = 2000
AISLE_SEARCH_STATES = 20_000
# 들어가는 자리(drive_in_point): 확인한 면의 경계에서 이 거리 안의 자동차 도로(도로 레이어, 고속·자동차전용도로와 연결로 제외) 위 가장 가까운 점
DRIVE_IN_MAX_M = 30
DRIVE_IN_SKIP = {"motorway", "motorway_link", "trunk", "trunk_link"}  # 1단계 경로 모델이 막는 길: 여기서 주차장으로 들어갈 수 없다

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


def place(key, name, kind, lat, lon, entrance, capacity, free, sched, area, sources, name_from: str | None = None) -> dict:
    return {
        "id": place_id(key), "name": name, "kind": kind, "lat": round(lat, 6), "lon": round(lon, 6),
        "entranceLat": round(entrance["lat"], 6) if entrance else None, "entranceLon": round(entrance["lon"], 6) if entrance else None,
        "capacity": capacity, "free": free, "schedule": sched, "hours": hours_label(sched), "areaM2": area, "sources": sources,
        "driveInLat": None, "driveInLon": None, "nameFrom": name_from or ("std" if "std" in sources else "osm"), "aisleLoop": None,
    }  # fmt: skip


class Faces:
    """OSM 주차장 면(osm_areas가 pbf에서 읽는다): {"osm", "parking", "ring": [(lat, lon), …]}. near(lat, lon, m)은 점에서 경계까지(안이면 0)
    m 안인 면을 (거리, 면, 넓이㎡) 가까운 순으로."""

    def __init__(self, faces: list[dict]):
        self.items = []
        for f in faces:
            lats, lons = [p[0] for p in f["ring"]], [p[1] for p in f["ring"]]
            self.items.append((f, (min(lats), max(lats), min(lons), max(lons))))
        self.grid: dict[tuple[int, int], list[int]] = defaultdict(list)
        for k, (_, (a, b, c, d)) in enumerate(self.items):
            for i in range(int(math.floor(a / Grid.CELL)), int(math.floor(b / Grid.CELL)) + 1):
                for j in range(int(math.floor(c / Grid.CELL)), int(math.floor(d / Grid.CELL)) + 1):
                    self.grid[(i, j)].append(k)

    def near(self, lat: float, lon: float, m: float) -> list[tuple[float, dict, float]]:
        kx, ky = 111_320.0 * math.cos(math.radians(lat)), 111_320.0
        ci, cj = int(math.floor(lat / Grid.CELL)), int(math.floor(lon / Grid.CELL))
        seen, out = set(), []
        for i in (ci - 1, ci, ci + 1):
            for j in (cj - 1, cj, cj + 1):
                for k in self.grid.get((i, j), ()):
                    if k in seen:
                        continue
                    seen.add(k)
                    f, (a, b, c, d) = self.items[k]
                    if not (a - m / ky <= lat <= b + m / ky and c - m / kx <= lon <= d + m / kx):
                        continue
                    xy = [((lo - lon) * kx, (la - lat) * ky) for la, lo in f["ring"]]
                    dist = 0.0 if inside(lat, lon, f["ring"]) else min(_segment_m(p, q) for p, q in zip(xy, xy[1:] + xy[:1]))
                    if dist <= m:
                        out.append((dist, f, ring_area_m2(xy)))
        return sorted(out, key=lambda x: (x[0], x[1]["osm"]))


def ring_area_m2(xy: list[tuple[float, float]]) -> float:
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(xy, xy[1:] + xy[:1]))) / 2


def verified_face(faces: Faces, lat: float, lon: float, capacity: int | None) -> dict | None:
    """평면 주차장 확인(FACE_MATCH_M 안의 OSM 주차장 면이 면수를 담을 만큼 넓다, 위 상수 설명). 확인한 면(가장 가까운 것), 없으면 None."""
    for _, face, area in faces.near(lat, lon, FACE_MATCH_M):
        tag = face["parking"]
        if tag not in ("surface", None):
            continue
        need = OSM_MIN_AREA_M2 if capacity is None else capacity * (SURFACE_M2_PER_SPACE if tag == "surface" else UNTAGGED_M2_PER_SPACE)
        if area >= need:
            return {**face, "areaM2": round(area)}
    return None


def drive_in_point(ring: list[tuple[float, float]], road_ways) -> tuple[float, float] | None:
    """면 경계(안이면 0)에서 DRIVE_IN_MAX_M 안의 자동차 도로(DRIVE_IN_SKIP 제외) 위에서 면에 가장 가까운 점. road_ways(위도 하한, 경도
    하한, 위도 상한, 경도 상한) → way 목록({"coords", "highway"}). 없으면 None."""
    import shapely
    from shapely.ops import nearest_points

    lats, lons = [p[0] for p in ring], [p[1] for p in ring]
    lat0, lon0 = sum(lats) / len(lats), sum(lons) / len(lons)
    kx, ky = 111_320.0 * math.cos(math.radians(lat0)), 111_320.0
    pad = DRIVE_IN_MAX_M / ky * 1.5
    face = shapely.Polygon([((lo - lon0) * kx, (la - lat0) * ky) for la, lo in ring])
    if not face.is_valid:
        face = face.buffer(0)
    best = None
    for w in road_ways(min(lats) - pad, min(lons) - pad * 1.3, max(lats) + pad, max(lons) + pad * 1.3):
        if w.get("highway") in DRIVE_IN_SKIP or len(w["coords"]) < 2:
            continue
        line = shapely.LineString([((lo - lon0) * kx, (la - lat0) * ky) for la, lo in w["coords"]])
        d = face.distance(line)
        if d <= DRIVE_IN_MAX_M and (best is None or d < best[0]):
            best = (d, nearest_points(line, face)[0])
    if best is None:
        return None
    x, y = best[1].x, best[1].y
    return round(lat0 + y / ky, 6), round(lon0 + x / kx, 6)


def hours_label(sched: list) -> str | None:
    """응답 hours: hours_text가 HOURS_MAX(계약 60자, 서버가 기동 때 확인)를 넘으면 null(모름)."""
    text = hours_text(sched)
    return text if text is None or len(text) <= HOURS_MAX else None


def build(
    std_rows: list[dict], osm_doc: dict, areas: list[tuple[str, list[tuple[float, float]]]],
    zones: ProtectionZones | None = None, public_osm: set[str] | None = None,
    faces: list[dict] | None = None, road_ways=None, min_capacity: int = STD_MIN_CAPACITY, nature: list[dict] | None = None,
    trace: dict | None = None, aisles: list[dict] | None = None, busy: list[dict] | None = None,
) -> dict:  # fmt: skip
    """원문 행·OSM 주차장 문서·제외 영역 → 레이어 문서(행 순서는 id 순, 같은 입력이면 같은 파일).
    zones: 보호구역(안의 장소는 inProtectionZone으로 뺀다). public_osm: 운영 주체가 공공인 OSM id(OSM 단독 행의 공개 확인).
    faces: OSM 주차장 면(osm_areas). 주면 평면 주차장은 verified_face로 확인된 것만 남긴다(아니면 notVerifiedSurface). None이면 확인하지
    않는다(pbf 없이 돌리는 --no-areas 확인용, stats.surfaceCheck가 false). road_ways: 도로 way 조회(drive_in_point). 없으면 들어가는 자리 없음.
    min_capacity: 표준데이터 면수 하한(실험 --min-capacity). nature: 공원·물(osm_areas)을 주면 park_lots를 더한다(실험 --parks)."""
    lots, entrance_rows = osm_rows(osm_doc)
    lot_grid, entrances = Grid(lots), Grid(entrance_rows)
    underground = Grid([lot for lot in lots if lot["parking"] == "underground"])
    excluded = Areas(areas)
    face_index = None if faces is None else Faces(faces)
    std_drop: Counter[str] = Counter()
    osm_drop: Counter[str] = Counter()
    used: set[str] = set()  # 표준데이터와 같은 주차장으로 본 OSM 주차장
    placed: set[str] = set()  # 그중 표준데이터와 합쳐 장소가 된 것
    private_std: list[dict] = []  # 민영·부설: 같은 자리 OSM 주차장을 되살리지 않는다
    public_std: list[dict] = []  # 공영 노외 점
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
        public_std.append({"lat": lat, "lon": lon})  # 공영 노외(park_lots의 공개 확인)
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
            reason = "nameTooLong"  # 상한 60자(서버 places.NAME_MAX, 사용자 문장에 들어간다). 자르면 다른 주차장 이름이 될 수 있다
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
        elif capacity is None or capacity < min_capacity:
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
        if p["kind"] == SURFACE and not surface_checked(p, face_index, road_ways, trace):
            std_drop["notVerifiedSurface"] += 1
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
        if not surface_checked(p, face_index, road_ways, trace):
            osm_drop["notVerifiedSurface"] += 1
            continue
        out[p["id"]] = p

    park_stats: Counter[str] = Counter()
    if nature is not None and faces is not None:
        taken = used | {p["id"] for p in out.values()}
        for p in park_lots(faces, nature, excluded, zones, private, park_stats, road_ways, Grid(public_std), public_osm):
            if p["id"] not in out and p["osmId"] not in taken:
                out[p["id"]] = {k: v for k, v in p.items() if k not in ("osmId", "trace")}  # _ring은 aisle_loop 뒤에 뺀다
                park_stats["kept"] += 1
                if trace is not None:
                    trace[p["id"]] = p["trace"]
            else:
                park_stats["sameAsPlace"] += 1

    aisle_index = Aisles(aisles) if aisles is not None else None
    busy_grid = Grid(busy) if busy is not None else None
    busy_drop: Counter[str] = Counter()
    for pid in list(out):
        p = out[pid]
        reason = busy_reason(p, busy_grid) if busy_grid is not None and p["kind"] == SURFACE else None
        if reason:
            busy_drop[reason] += 1
            del out[pid]
    for p in out.values():
        ring = p.pop("_ring", None)
        p.pop("_parkRide", None)
        entry = (p["entranceLat"], p["entranceLon"]) if p["entranceLat"] is not None else (p["driveInLat"], p["driveInLon"])
        if aisle_index is not None and ring is not None and entry[0] is not None and p["kind"] == SURFACE:
            p["aisleLoop"] = aisle_loop(ring, entry, aisle_index)
    rows = [out[k] for k in sorted(out)]
    kinds = Counter(p["kind"] for p in rows)
    stats = {
        "places": {SURFACE: kinds[SURFACE], UNDERGROUND: kinds[UNDERGROUND]},
        "std": {"rows": len(std_rows), "dropped": dict(std_drop)},
        "osm": {"parkingRows": len(lots), "entrances": len(entrance_rows), "dropped": dict(osm_drop)},
        "merged": merged,
        "sources": dict(Counter("+".join(p["sources"]) for p in rows)),
        "surfaceCheck": face_index is not None,  # 평면 주차장 확인(verified_face)을 했는지
        "driveIn": sum(1 for p in rows if p["driveInLat"] is not None),
        "aisleLoop": sum(1 for p in rows if p["aisleLoop"] is not None),
        **({"busyDropped": dict(busy_drop)} if busy is not None else {}),
        "minCapacity": min_capacity,
        **({"parks": dict(park_stats)} if nature is not None else {}),
    }
    return {
        "taraangLayer": {"name": LAYER_NAME, "version": FORMAT_VERSION},
        "description": "1단계 연습 장소(공영·대형 평면 주차장, 입구가 확인된 공영 지하주차장). 좌표는 주차장 대표점, 입구는 OSM parking_entrance",
        "attribution": [STD_ATTRIBUTION, OSM_ATTRIBUTION],
        "stats": stats,
        "fields": FIELDS,
        "rows": [[p[f] for f in FIELDS] for p in rows],
    }


class Nature:
    """공원·물 면과 하천 선(osm_areas). near(face_xy, lat0, lon0, kx, ky, kind, m)은 그 종류 중 면과 m 안(공원은 겹치거나 맞닿음)인 것을
    거리 순으로 (거리, 이름)."""

    def __init__(self, items: list[dict]):
        self.items = items
        self.grid: dict[tuple[int, int], list[int]] = defaultdict(list)
        for k, it in enumerate(items):
            lats, lons = [p[0] for p in it["line"]], [p[1] for p in it["line"]]
            for i in range(int(math.floor(min(lats) / Grid.CELL)), int(math.floor(max(lats) / Grid.CELL)) + 1):
                for j in range(int(math.floor(min(lons) / Grid.CELL)), int(math.floor(max(lons) / Grid.CELL)) + 1):
                    self.grid[(i, j)].append(k)

    def near(self, face, lat0: float, lon0: float, kx: float, ky: float, kinds: set[str], m: float) -> list[tuple[float, str, str]]:
        import shapely

        ci, cj = int(math.floor(lat0 / Grid.CELL)), int(math.floor(lon0 / Grid.CELL))
        seen, out = set(), []
        for i in (ci - 1, ci, ci + 1):
            for j in (cj - 1, cj, cj + 1):
                for k in self.grid.get((i, j), ()):
                    it = self.items[k]
                    if k in seen or it["kind"] not in kinds:
                        continue
                    seen.add(k)
                    xy = [((lo - lon0) * kx, (la - lat0) * ky) for la, lo in it["line"]]
                    geom = shapely.Polygon(xy) if it["closed"] and len(xy) >= 4 else shapely.LineString(xy)
                    if not geom.is_valid:
                        geom = geom.buffer(0)
                    d = face.distance(geom)
                    if d <= m:
                        out.append((d, it["name"], it["kind"]))
        return sorted(out)

    def containing(self, face, lat0: float, lon0: float, kx: float, ky: float, kind: str) -> list[str]:
        """면을 완전히 담는 kind 면들의 이름(없으면 빈 문자열)."""
        ci, cj = int(math.floor(lat0 / Grid.CELL)), int(math.floor(lon0 / Grid.CELL))
        out, seen = [], set()
        for i in (ci - 1, ci, ci + 1):
            for j in (cj - 1, cj, cj + 1):
                for k in self.grid.get((i, j), ()):
                    it = self.items[k]
                    if k in seen or it["kind"] != kind or not it["closed"]:
                        continue
                    seen.add(k)
                    if _nature_geom(it, lat0, lon0, kx, ky).buffer(1.0).contains(face):  # 1m: 좌표 반올림으로 경계를 살짝 넘는 면
                        out.append(it["name"])
        return out


def _nature_geom(it: dict, lat0: float, lon0: float, kx: float, ky: float):
    import shapely

    xy = [((lo - lon0) * kx, (la - lat0) * ky) for la, lo in it["line"]]
    geom = shapely.Polygon(xy) if it["closed"] and len(xy) >= 4 else shapely.LineString(xy)
    return geom if geom.is_valid else geom.buffer(0)


def park_lots(
    faces: list[dict], nature: list[dict], excluded: "Areas", zones, private: Grid, stats: Counter, road_ways,
    public_std: Grid | None = None, public_osm: set[str] | None = None,
) -> list[dict]:  # fmt: skip
    """--parks(실험): 공원·하천 옆 OSM 주차장 면 → 장소(위 PARK_* 상수 설명). 빼는 규칙은 OSM 단독 장소와 같다(이름 분류, 학교·군사·상점
    영역, 보호구역, 학교 옆, 민영·부설 표준데이터 주차장 자리). 행에 osmId를 붙여 돌려준다(build가 이미 장소가 된 면을 거른다)."""
    import shapely

    places_ = Nature(nature)
    out = []
    for f in faces:
        if f["parking"] not in ("surface", None) or (f["access"] not in PUBLIC_ACCESS and f["access"] is not None):
            continue
        lats, lons = [p[0] for p in f["ring"]], [p[1] for p in f["ring"]]
        lat0, lon0 = sum(lats) / len(lats), sum(lons) / len(lons)
        kx, ky = 111_320.0 * math.cos(math.radians(lat0)), 111_320.0
        xy = [((lo - lon0) * kx, (la - lat0) * ky) for la, lo in f["ring"]]
        area = ring_area_m2(xy)
        if area < PARK_LOT_MIN_M2:
            continue
        face = shapely.Polygon(xy)
        if not face.is_valid:
            face = face.buffer(0)
        parks = places_.near(face, lat0, lon0, kx, ky, {"park"}, PARK_TOUCH_M)
        waters = places_.near(face, lat0, lon0, kx, ky, {"water", "river", "lake"}, RIVER_NEAR_M)
        if not parks and not waters:
            continue
        stats["matched"] += 1
        inside = places_.containing(face, lat0, lon0, kx, ky, "park")  # 면을 완전히 담는 공원 이름들
        lat, lon = round(lat0, 6), round(lon0, 6)
        own = f["name"] if f["name"] and not NAME_GENERIC.fullmatch(f["name"]) else None
        park_name = next((n for n in inside if n), None)
        water_name = next((n for d, n, k in waters if n and d <= RIVERSIDE_M and k in ("river", "water")), None)  # 하천만(호수 아님)
        name, name_from = (own, "osm") if own else (park_name + PARK_NAME_SUFFIX, "park") if park_name else \
            (water_name + RIVER_NAME_SUFFIX, "river") if water_name else (None, None)
        operator = f.get("operator") or ""
        public = (
            f["access"] in PARK_PUBLIC_ACCESS or f["osm"] in (public_osm or ()) or bool(PUBLIC_OPERATOR.search(operator))
            or (public_std is not None and bool(public_std.within(lat, lon, equivalent_radius_m(area) + FACE_MATCH_M)))
            or bool(inside)
        )  # fmt: skip
        kinds = excluded.kinds_at(lat, lon)
        reason = None
        if not public:
            reason = "notConfirmedPublic"
        elif not name:
            reason = "unnamed"
        elif len(name) > NAME_MAX:
            reason = "nameTooLong"
        elif NAME_CLOSED.search(name) or NAME_CAMPUS.search(name) or NAME_RESTRICTED.search(name) or NAME_RETAIL.search(name):
            reason = "nameExcluded"
        elif kinds & {"campus", "military", "retail"}:
            reason = "inExcludedArea"
        elif private.within(lat, lon, min(MATCH_MAX_M, equivalent_radius_m(area) + MATCH_SLACK_M)):
            reason = "privateStandardLot"
        elif zones is not None and zones.contains(lat, lon):
            reason = "inProtectionZone"
        if reason:
            stats[reason] += 1
            continue
        p = place(f"osm:{f['osm']}", name, SURFACE, lat, lon, None, _int(f["capacity"]), osm_free(f["fee"]), [None, None, None],
                  round(area), ["osm"], name_from)  # fmt: skip
        if next_to_campus(excluded, p):
            stats["nextToCampus"] += 1
            continue
        point = drive_in_point(f["ring"], road_ways) if road_ways is not None else None
        if point is not None:
            p["driveInLat"], p["driveInLon"] = point
        p["_ring"] = f["ring"]
        p["_parkRide"] = f.get("parkRide")
        stats["byPark" if parks else "byWater"] += 1
        stats["name_" + name_from] += 1
        out.append({**p, "osmId": f["osm"], "trace": {"osm": f["osm"], "faceAreaM2": round(area), "faceParking": f["parking"],
                                                        "by": "park" if parks else "water", "park": park_name, "water": water_name,
                                                        "nameFrom": name_from, "insidePark": bool(inside), "operator": operator or None,
                                                        "access": f["access"]}})  # fmt: skip
    return out


def busy_reason(p: dict, busy: Grid) -> str | None:
    """붐비는 자리(위 BUSY_NEAR_M 설명): parkAndRide(면에 park_ride), nearStation, nearMarket. 아니면 None. 면이 있으면 면 경계에서, 없으면
    장소 점에서 잰다."""
    if p.get("_parkRide") not in (None, "no"):
        return "parkAndRide"
    ring = p.get("_ring")
    reach = BUSY_NEAR_M + (max(haversine(p["lat"], p["lon"], la, lo) for la, lo in ring) if ring else 0.0)
    near = busy.within(p["lat"], p["lon"], reach)
    if not near:
        return None
    for kind in ("station", "market"):
        for d, it in near:
            if it["kind"] != kind:
                continue
            if ring is None:
                if d <= BUSY_NEAR_M:
                    return "nearStation" if kind == "station" else "nearMarket"
                continue
            kx, ky = 111_320.0 * math.cos(math.radians(it["lat"])), 111_320.0
            xy = [((lo - it["lon"]) * kx, (la - it["lat"]) * ky) for la, lo in ring]
            dist = 0.0 if inside(it["lat"], it["lon"], ring) else min(_segment_m(a, b) for a, b in zip(xy, xy[1:] + xy[:1]))
            if dist <= BUSY_NEAR_M:
                return "nearStation" if kind == "station" else "nearMarket"
    return None


class Aisles:
    """주차장 통로 way(osm_areas). near(위도 하한, 경도 하한, 위도 상한, 경도 상한)는 bbox가 겹치는 way."""

    def __init__(self, ways: list[dict]):
        self.ways = ways
        self.grid: dict[tuple[int, int], list[int]] = defaultdict(list)
        for k, w in enumerate(ways):
            lats, lons = [p[0] for p in w["line"]], [p[1] for p in w["line"]]
            for i in range(int(math.floor(min(lats) / Grid.CELL)), int(math.floor(max(lats) / Grid.CELL)) + 1):
                for j in range(int(math.floor(min(lons) / Grid.CELL)), int(math.floor(max(lons) / Grid.CELL)) + 1):
                    self.grid[(i, j)].append(k)

    def near(self, lat_lo: float, lon_lo: float, lat_hi: float, lon_hi: float) -> list[dict]:
        seen, out = set(), []
        for i in range(int(math.floor(lat_lo / Grid.CELL)), int(math.floor(lat_hi / Grid.CELL)) + 1):
            for j in range(int(math.floor(lon_lo / Grid.CELL)), int(math.floor(lon_hi / Grid.CELL)) + 1):
                for k in self.grid.get((i, j), ()):
                    if k not in seen:
                        seen.add(k)
                        out.append(self.ways[k])
        return out


ONEWAY_FORWARD, ONEWAY_BACKWARD = {"yes", "1", "true"}, {"-1", "reverse"}


def aisle_loop(ring: list[tuple[float, float]], entry: tuple[float, float], aisles: Aisles) -> dict | None:
    """주차장 안 통로 순환(위 AISLE_* 상수 설명): 들어가는 자리 → 가장 가까운 통로 점 S → 통로 순환 → S → 들어가는 자리.
    {"path": [[lat, lon], …], "lengthM": 정수(연결 선 포함)}, 통로가 없거나 순환이 없으면 None."""
    import shapely

    lats, lons = [p[0] for p in ring], [p[1] for p in ring]
    lat0, lon0 = sum(lats) / len(lats), sum(lons) / len(lons)
    kx, ky = 111_320.0 * math.cos(math.radians(lat0)), 111_320.0
    xy = lambda la, lo: ((lo - lon0) * kx, (la - lat0) * ky)  # noqa: E731
    face = shapely.Polygon([xy(la, lo) for la, lo in ring])
    if not face.is_valid:
        face = face.buffer(0)
    area = face.buffer(AISLE_FACE_BUFFER_M)
    pad = (AISLE_FACE_BUFFER_M + AISLE_ENTRY_LINK_M) / ky
    # 1) 면 안 통로 → 방향 있는 간선(점 단위)
    adj: dict[tuple, list[tuple]] = defaultdict(list)  # 점 → [(이웃 점, 무방향 간선 키)]
    undirected: dict[tuple, set] = defaultdict(set)
    for w in aisles.near(min(lats) - pad, min(lons) - pad * 1.3, max(lats) + pad, max(lons) + pad * 1.3):
        line = shapely.LineString([xy(la, lo) for la, lo in w["line"]])
        if line.length == 0 or line.intersection(area).length < AISLE_INSIDE_SHARE * line.length:
            continue
        pts = [tuple(pt) for pt in w["line"]]
        if w["oneway"] in ONEWAY_BACKWARD:
            pts = pts[::-1]
        both = w["oneway"] not in ONEWAY_FORWARD | ONEWAY_BACKWARD
        for a, b in zip(pts, pts[1:]):
            if a == b:
                continue
            key = (min(a, b), max(a, b))
            adj[a].append((b, key))
            if both:
                adj[b].append((a, key))
            undirected[a].add(b)
            undirected[b].add(a)
    if not undirected:
        return None
    # 2) 시작점 S: 들어가는 자리에서 가장 가까운 통로 점(AISLE_ENTRY_LINK_M 안)
    ex, ey = xy(*entry)
    dist = lambda p: math.hypot(xy(*p)[0] - ex, xy(*p)[1] - ey)  # noqa: E731
    start = min(undirected, key=dist)
    link = dist(start)
    if link > AISLE_ENTRY_LINK_M:
        return None
    # 3) 교차점(무방향 이웃 ≠ 2)과 S 사이를 사슬로 묶는다: 사슬 = (끝 점, 점 목록, 길이, 간선 키 집합)
    junction = {n for n, nb in undirected.items() if len(nb) != 2} | {start}
    seg = lambda a, b: math.hypot(xy(*a)[0] - xy(*b)[0], xy(*a)[1] - xy(*b)[1])  # noqa: E731
    chains: dict[tuple, list] = defaultdict(list)  # 교차점 → [(끝 교차점, 점 목록, 길이, 사슬 id)]
    for j in junction:
        for nxt, key in adj[j]:
            pts, keys, prev, cur = [j, nxt], {key}, j, nxt
            ok = True
            while cur not in junction:
                step = [(n, k) for n, k in adj[cur] if n != prev]
                if len(step) != 1:
                    ok = False  # 일방통행이 막혀 이어지지 않는 사슬
                    break
                prev, (cur, k) = cur, step[0]
                pts.append(cur)
                keys.add(k)
            if ok:
                cid = frozenset(keys)
                chains[j].append((cur, pts, sum(seg(a, b) for a, b in zip(pts, pts[1:])), cid))
    # 4) S에서 같은 사슬·같은 교차점을 다시 지나지 않고 S로 돌아오는 순환 중 가장 긴 것
    best: tuple[float, list] | None = None
    states = 0
    stack = [(start, [start], 0.0, frozenset(), frozenset({start}))]
    while stack and states < AISLE_SEARCH_STATES:
        node, path, length, used, visited = stack.pop()
        states += 1
        for end, pts, d, cid in chains[node]:
            if cid in used or length + d > AISLE_MAX_M:
                continue
            if end == start:
                total = length + d
                if total >= AISLE_MIN_M and (best is None or total > best[0]):
                    best = (total, path + pts[1:])
                continue
            if end in visited:
                continue
            stack.append((end, path + pts[1:], length + d, used | {cid}, visited | {end}))
    if best is None:
        return None
    loop = [list(entry), *([list(p) for p in best[1]]), list(entry)]
    return {"path": [[round(la, 6), round(lo, 6)] for la, lo in loop], "lengthM": round(best[0] + 2 * link)}


def surface_checked(p: dict, faces: Faces | None, road_ways, trace: dict | None = None) -> bool:
    """평면 장소 p를 확인하고(verified_face) 들어가는 자리(driveIn)를 채운다. faces가 None이면 확인하지 않는다(늘 True).
    trace(실험 --trace)를 주면 장소 id → 확인한 OSM 면(id·넓이·parking 태그)을 남긴다."""
    if faces is None:
        return True
    face = verified_face(faces, p["lat"], p["lon"], p["capacity"])
    if face is None:
        return False
    if trace is not None:
        trace[p["id"]] = {"osm": face["osm"], "faceAreaM2": face["areaM2"], "faceParking": face["parking"], "by": "surfaceCheck"}
    point = drive_in_point(face["ring"], road_ways) if road_ways is not None else None
    if point is not None:
        p["driveInLat"], p["driveInLon"] = point
    p["_ring"] = face["ring"]  # 통로 순환(aisle_loop)·붐비는 자리(busy_reason)용, 레이어에는 넣지 않는다
    p["_parkRide"] = face.get("parkRide")
    return True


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


def osm_areas(pbf: Path) -> tuple[list[tuple[str, list[tuple[float, float]]]], list[dict], list[dict], list[dict], list[dict]]:
    """pbf를 한 번 읽어 (제외 영역, 주차장 면, 공원·물, 주차장 통로 {"line", "oneway"}, 붐비는 자리 {"kind": station|market, "lat", "lon"}).
    제외 영역: 학교·대학(campus), 군사 지역(military), 큰 상점(retail) 면. 주차장 면: amenity=parking 면({"osm", "parking", "access",
    "name", "capacity", "fee", "ring"}, build의 faces). 공원·물(--parks의 park_lots): leisure=park 면(park), natural=water·waterway=riverbank
    면(water), waterway=river 선(river) {"kind", "name", "line", "closed"}. 면은 닫힌 way와 멀티폴리곤(outer way를 이어 붙인 고리)."""
    import osmium

    def kind_of(tags) -> str | None:
        if tags.get("amenity") == "parking":
            return "parking"
        if tags.get("leisure") == "park":
            return "park"
        if tags.get("waterway") == "riverbank" or (tags.get("natural") == "water" and tags.get("water") in RIVER_WATER):
            return "water"
        if tags.get("natural") == "water":
            return "lake"  # 호수·저수지·연못: 옆 주차장 후보는 되지만 "둔치" 이름은 짓지 않는다
        if tags.get("waterway") == "river":
            return "river"
        if tags.get("highway") == "service" and tags.get("service") == "parking_aisle":
            return "aisle"
        if tags.get("railway") in STATION_RAILWAY or tags.get("public_transport") == "station":
            return "station"
        if tags.get("amenity") == "marketplace":
            return "market"
        return exclusion_kind(tags)

    areas, faces, nature, aisles, busy, relations, needed = [], [], [], [], [], [], set()
    for o in osmium.FileProcessor(str(pbf), osmium.osm.RELATION).with_filter(osmium.filter.EmptyTagFilter()):
        kind = kind_of(o.tags) if o.tags.get("type") == "multipolygon" else None
        if kind and kind not in ("river", "aisle", "station", "market"):
            ids = [m.ref for m in o.members if m.type == "w" and m.role in ("outer", "")]
            relations.append((kind, f"r{o.id}", face_tags(o.tags), ids))
            needed.update(ids)
    coords: dict[int, list[tuple[float, float]]] = {}
    for o in osmium.FileProcessor(str(pbf), osmium.osm.NODE | osmium.osm.WAY).with_locations():
        if not o.is_way():
            if o.tags and kind_of(o.tags) in ("station", "market") and o.location.valid():
                busy.append({"kind": kind_of(o.tags), "lat": round(o.location.lat, 6), "lon": round(o.location.lon, 6)})
            continue
        kind = kind_of(o.tags)
        if kind is None and o.id not in needed:
            continue
        line = [(round(n.lat, 6), round(n.lon, 6)) for n in o.nodes if n.location.valid()]
        if o.id in needed:
            coords[o.id] = line
        if kind and kind not in ("aisle", "station", "market") and len(line) >= 4 and line[0] == line[-1]:
            if kind == "parking":
                faces.append({"osm": f"w{o.id}", **face_tags(o.tags), "ring": line[:-1]})
            elif kind in NATURE_KINDS:
                nature.append({"kind": kind, "name": plain_text(o.tags.get("name") or ""), "line": line, "closed": True})
            else:
                areas.append((kind, line[:-1]))
        if kind in ("station", "market") and line:
            busy.append({"kind": kind, "lat": round(sum(p[0] for p in line) / len(line), 6), "lon": round(sum(p[1] for p in line) / len(line), 6)})
        if kind == "aisle" and len(line) >= 2:
            aisles.append({"line": line, "oneway": o.tags.get("oneway")})
        elif kind == "river" and len(line) >= 2:
            nature.append({"kind": kind, "name": plain_text(o.tags.get("name") or ""), "line": line, "closed": False})
    for kind, rid, tags, ids in relations:
        rings = stitch_rings([coords[i] for i in ids if i in coords])
        if kind == "parking":
            faces += [{"osm": rid, **tags, "ring": ring} for ring in rings]
        elif kind in NATURE_KINDS:
            nature += [{"kind": kind, "name": tags["name"] or "", "line": ring + ring[:1], "closed": True} for ring in rings]
        else:
            areas += [(kind, ring) for ring in rings]
    return areas, faces, nature, aisles, busy


def face_tags(tags) -> dict:
    """주차장 면과 공원·물 면(멀티폴리곤)에 남기는 태그."""
    return {"parking": tags.get("parking"), "access": tags.get("access"), "name": plain_text(tags.get("name") or "") or None,
            "capacity": tags.get("capacity"), "fee": tags.get("fee"), "operator": tags.get("operator"),
            "parkRide": tags.get("park_ride")}  # fmt: skip


def exclusion_kind(tags) -> str | None:
    if tags.get("amenity") in CAMPUS_AMENITY:
        return "campus"
    if tags.get("landuse") in RESTRICTED_LANDUSE:
        return "military"
    if tags.get("shop") in RETAIL_SHOP:
        return "retail"
    return None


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
    ap.add_argument("--min-capacity", type=int, default=LAYER_MIN_CAPACITY, help="표준데이터 면수 하한(운영 기본 50)")
    ap.add_argument("--no-parks", dest="parks", action="store_false", help="공원·하천 옆 OSM 주차장 면을 넣지 않는다(운영 기본은 넣는다)")
    ap.add_argument("--trace", type=Path, help="실험: 장소 id → 확인한 OSM 면(id·넓이·태그)을 이 파일에 남긴다(레이어에는 넣지 않는다)")
    args = ap.parse_args()
    started = time.time()
    day = latest_raw(args.date)
    std_rows = read_std(day)
    osm_doc = json.loads(OSM_PARKING.read_text())
    areas, faces, nature, aisles, busy = ([], None, None, None, None) if args.no_areas else osm_areas(PBF)
    print(f"std {len(std_rows)} · osm {len(osm_doc['rows'])} · areas {len(areas)} · faces {len(faces or [])} {time.time() - started:.0f}s",
          flush=True)  # fmt: skip
    zones = protection_zones()
    public = set() if args.no_areas else public_parking_ids(PBF)
    roads = TiledRoadLayer(ROADS) if (ROADS / "index.json").exists() else None

    def road_ways(lat_lo, lon_lo, lat_hi, lon_hi):
        layer = roads.layer_for(lat_lo, lon_lo, lat_hi, lon_hi) if roads is not None else None
        return [] if layer is None else layer.ways

    trace = {} if args.trace else None
    doc = build(std_rows, osm_doc, areas, zones=zones, public_osm=public, faces=faces, road_ways=road_ways, min_capacity=args.min_capacity,
                nature=nature if args.parks else None, trace=trace, aisles=aisles, busy=busy)  # fmt: skip
    if args.trace:
        args.trace.write_text(json.dumps(trace, ensure_ascii=False) + "\n")
    doc["taraangLayer"]["builtFrom"] = {
        "standard": {"folder": day.relative_to(ROOT).as_posix(),
                     **files_digest([p for p in day.iterdir() if p.is_file() and p.name != "manifest.json"])},
        "osmParking": {"file": OSM_PARKING.relative_to(ROOT).as_posix(), "sha256": sha256_file(OSM_PARKING)},
        "parkingFaces": None if faces is None else {"file": PBF.name, "faces": len(faces)},
        "driveInRoads": None if roads is None else {"folder": ROADS.relative_to(ROOT).as_posix(), "sha256": sha256_file(ROADS / "index.json")},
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
