"""1단계 연습 장소 추천(GET /v1/practice-places, 계약 tarang-android/ARCHITECTURE.md 4.4). 코스(경로)가 아니라 장소다.

레이어: data/practice_places_korea.json(scripts/build_practice_places.py, 선택 레이어 TARAANG_PRACTICE_PLACES_FILE). 근거·규칙은
../docs/research/PRACTICE_PLACES_20261201.md 5.6.

고르기: 요청 좌표 RADIUS_M 안 → 평면 주차장 먼저(지하는 다음 메뉴, 문서 4장) → 지금 운영 중(KST, 모름은 뒤로, 닫힘은 그 뒤) →
무료 → 면수 큰 순(모름은 뒤로) → 가까운 순. 가는 길은 내비로 가고 도착해서 연습한다(README 3-3): 앞 APPROACH_CHECKS곳만 출발지에서
입구(없으면 장소 점)까지 단계 맞춤 경로 모델(engine.level_route_model, 코스와 같은 좌회전 벌점·금지 회전 거르기)로 경로를 받아
1단계 조건(levels.violations)을 세고, 그 안에서 위반 있는 접근을 뒤로 보낸다(검사하지 않은 곳은 그 뒤, approach null). 운전자가
알아야 할 위반이 있으면 warnings에 한 줄(APPROACH_WARNING)만 준다. 검사하지 못한 접근(경로 엔진 무응답·마감·경로 없음·금지 회전)은
null이고 그 결과는 캐시하지 않는다(Recommendation.complete). 검사한 접근이 모두 경로 엔진 무응답이면 UpstreamUnavailable(서버 503).
"""

import asyncio
import json
import logging
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from . import engine
from .engine import Features, Layers, NoCourse
from .geo import haversine
from .graphhopper import RouteNotFound, UpstreamUnavailable  # noqa: F401 (scripts/measure_practice_places.py가 places.RouteNotFound를 쓴다)
from .levels import LEVELS

log = logging.getLogger("tarang_course")

LAYER_NAME = "practice_places"
SUPPORTED_VERSIONS = (1,)  # 이 서버가 읽는 형식(scripts/build_practice_places.FORMAT_VERSION)
SURFACE, UNDERGROUND = "surface_lot", "underground_lot"
RADIUS_M = 3000  # 가설값(문서 5.6)
# 접근 경로를 검사하는 상위 후보 수(응답당 GraphHopper 요청 상한). 21곳 실측에서 접근 93%가 1단계 위반이라(README 3-3) 고르는 기준이
# 아니라 안내로만 쓴다: 앞 두 곳만 본다
APPROACH_CHECKS = 2
MAX_PLACES = 5  # 응답 places 상한(limit 상한). 이만큼 만들어 캐시하고 응답 때 limit만큼 자른다
CACHE_TTL_S = 60.0  # 장소 응답 캐시 상한(openNow가 시각에 따라 바뀐다)
# 접근에 운전자가 알아야 할 위반(큰길·빠른 길·비보호 좌회전·유턴·회전교차로)이 있을 때 warnings 한 줄. README 3장 "사용자 문장"
APPROACH_WARNING = "가는 길에 큰길이나 어려운 회전이 있어요"
# 1단계 맞춤 모델로 갈 길이 없을 때(경로 없음, 받은 경로가 확인된 금지 회전을 한다): 위반으로 보고 이 한 줄을 준다
APPROACH_UNKNOWN_WARNING = "가는 길에 어려운 구간이 있을 수 있어요"
NEAR_BAND_M = 1000  # 이 거리 안의 장소가 면수·운영·무료보다 먼저다(처음 운전하는 사람을 먼 큰 곳으로 보내지 않는다)
NAME_MAX = HOURS_MAX = 60  # 이름·운영 시간 글자 수 상한(ARCHITECTURE.md 4.4, 빌드가 지킨다)
ID_RE = re.compile(r"pp-[A-Za-z0-9_-]{1,61}")  # ARCHITECTURE.md 4.4 id 형식(64자 이하)
CAPACITY_RANGE = (1, 100_000)
KST = ZoneInfo("Asia/Seoul")
STD_ATTRIBUTION = "공공데이터포털(data.go.kr) 전국주차장정보표준데이터"
OSM_ATTRIBUTION = "© OpenStreetMap contributors (ODbL)"
KOREA = (33.0, 39.0, 124.0, 132.0)
CELL_DEG = 0.05
REQUIRED_FIELDS = ("id", "name", "kind", "lat", "lon", "entranceLat", "entranceLon", "capacity", "free", "schedule", "hours", "sources")
LEVEL = LEVELS[1]


class NoPlace(NoCourse):
    """반경 안에 장소가 없다(서버는 404 NO_PLACE)."""


@dataclass(frozen=True)
class Place:
    id: str
    name: str
    kind: str
    lat: float
    lon: float
    entrance: tuple[float, float] | None
    capacity: int | None
    free: bool | None
    schedule: tuple  # [평일, 토요일, 공휴일]: [시작, 종료] | "closed" | None
    hours: str | None
    sources: tuple[str, ...]

    @property
    def target(self) -> tuple[float, float]:
        """접근 경로의 끝: 입구가 있으면 입구."""
        return self.entrance or (self.lat, self.lon)


class PracticePlaces:
    """읽어 둔 연습 장소. near()는 반경 안 장소를 (거리, 장소)로."""

    def __init__(self, items: list[Place]):
        self.items = items
        self.cells: dict[tuple[int, int], list[Place]] = {}
        for p in items:
            self.cells.setdefault(self._cell(p.lat, p.lon), []).append(p)

    @staticmethod
    def _cell(lat: float, lon: float) -> tuple[int, int]:
        return int(lat // CELL_DEG), int(lon // CELL_DEG)

    def __len__(self) -> int:
        return len(self.items)

    def near(self, lat: float, lon: float, radius_m: float) -> list[tuple[float, Place]]:
        ci, cj = self._cell(lat, lon)
        reach = 1 + int(radius_m / 4000)  # 0.05° 칸은 위도로 약 5.5km, 경도로 4km 이상(한국 범위)
        out = []
        for i in range(ci - reach, ci + reach + 1):
            for j in range(cj - reach, cj + reach + 1):
                for p in self.cells.get((i, j), ()):
                    d = haversine(lat, lon, p.lat, p.lon)
                    if d <= radius_m:
                        out.append((d, p))
        return out


def _day(value) -> bool:
    return value is None or value == "closed" or (
        isinstance(value, list) and len(value) == 2 and all(isinstance(t, str) and _minutes(t) is not None for t in value)
    )


def _minutes(text: str) -> int | None:
    try:
        h, m = text.split(":")
        return int(h) * 60 + int(m) if len(h) == 2 and len(m) == 2 and 0 <= int(h) <= 24 and 0 <= int(m) <= 59 else None
    except ValueError:
        return None


def _in_korea(lat, lon) -> bool:
    return all(type(v) in (int, float) for v in (lat, lon)) and KOREA[0] <= lat <= KOREA[1] and KOREA[2] <= lon <= KOREA[3]


def plain_text(text: str) -> str:
    """서식 문자(Unicode Cf: 방향 제어·폭 없는 문자 등, 화면에서 글자 순서를 뒤집거나 숨긴다)와 제어문자(Cc)를 빼고 양끝 공백을 뗀다."""
    return "".join(ch for ch in text if unicodedata.category(ch) not in ("Cc", "Cf")).strip()


def _place(raw: dict) -> Place:
    """레이어 행 하나 → Place. 계약(ARCHITECTURE.md 4.4)을 어기면 ValueError(기동 실패): id 형식, 이름 1–NAME_MAX자, hours str|None
    NAME_MAX자 이하, free bool|None, 면수 정수 1–100,000|None, 입구는 둘 다 null이거나 둘 다 한국 범위. 이름·hours는 plain_text로 거른다."""
    pid = raw["id"]
    if not (isinstance(pid, str) and ID_RE.fullmatch(pid)):
        raise ValueError(f"id 형식이 아닙니다: {pid!r}")
    if not _in_korea(raw["lat"], raw["lon"]):
        raise ValueError(f"한국 범위 밖 좌표: {pid}")
    if raw["kind"] not in (SURFACE, UNDERGROUND):
        raise ValueError(f"모르는 kind {raw['kind']!r}: {pid}")
    name = plain_text(raw["name"]) if isinstance(raw["name"], str) else ""
    if not 1 <= len(name) <= NAME_MAX:
        raise ValueError(f"name은 1–{NAME_MAX}자 문자열: {pid}")
    hours = raw["hours"]
    if hours is not None and not isinstance(hours, str):
        raise ValueError(f"hours는 문자열이나 null: {pid}")
    hours = plain_text(hours) or None if hours is not None else None
    if hours is not None and len(hours) > HOURS_MAX:
        raise ValueError(f"hours는 {HOURS_MAX}자까지: {pid}")
    if raw["free"] is not None and type(raw["free"]) is not bool:
        raise ValueError(f"free는 true·false·null: {pid}")
    sched = raw["schedule"]
    if not (isinstance(sched, list) and len(sched) == 3 and all(_day(d) for d in sched)):
        raise ValueError(f"schedule 형식이 아닙니다: {pid}")
    e_lat, e_lon = raw["entranceLat"], raw["entranceLon"]
    if (e_lat, e_lon) != (None, None) and not _in_korea(e_lat, e_lon):
        raise ValueError(f"입구는 둘 다 null이거나 둘 다 한국 범위 안: {pid}")
    entrance = None if e_lat is None else (float(e_lat), float(e_lon))
    capacity = raw["capacity"]
    if capacity is not None and not (type(capacity) is int and CAPACITY_RANGE[0] <= capacity <= CAPACITY_RANGE[1]):
        raise ValueError(f"capacity는 {CAPACITY_RANGE[0]}–{CAPACITY_RANGE[1]:,} 정수나 null: {pid}")
    return Place(pid, name, raw["kind"], float(raw["lat"]), float(raw["lon"]), entrance, capacity, raw["free"], tuple(sched), hours,
                 tuple(raw["sources"]))  # fmt: skip


def from_document(doc: dict) -> PracticePlaces:
    """레이어 문서 → PracticePlaces. 형식 버전을 모르거나 행이 깨졌으면 ValueError(까닭을 적는다: 서버는 기동에 실패한다)."""
    meta = doc.get("taraangLayer")
    if not isinstance(meta, dict):
        raise ValueError("연습 장소 파일에 형식 머리(taraangLayer)가 없습니다")
    if meta.get("name") != LAYER_NAME:
        raise ValueError(f"연습 장소 파일이 아닙니다: taraangLayer.name={meta.get('name')!r}")
    version = meta.get("version")
    if type(version) is not int or version not in SUPPORTED_VERSIONS:
        raise ValueError(f"연습 장소 파일 형식 v{version}은 이 서버가 읽지 못합니다(v{SUPPORTED_VERSIONS[0]}–v{SUPPORTED_VERSIONS[-1]})")
    fields = doc.get("fields") or []
    missing = [f for f in REQUIRED_FIELDS if f not in fields]
    if missing:
        raise ValueError(f"연습 장소 파일에 없는 필드: {missing}")
    return PracticePlaces([_place(dict(zip(fields, row))) for row in doc["rows"]])


def read_places(path: Path) -> PracticePlaces:
    """파일이 없으면 FileNotFoundError, 깨졌으면 ValueError(둘 다 기동 실패)."""
    return from_document(json.loads(path.read_text()))


def _day_schedule(schedule, day: datetime):
    """그날의 일정: 평일·토요일은 [시작, 종료] | "closed" | None, 일요일(원문의 공휴일 운영)은 None(모름)."""
    return None if day.weekday() == 6 else schedule[0 if day.weekday() < 5 else 1]


def _covers(day, t: int, after_midnight: bool) -> bool:
    """[시작, 종료] 구간이 그날의 t분을 덮는가. after_midnight: 전날 시작해 자정을 넘긴 구간의 자정 뒤 부분(t < 종료)만 본다."""
    if not isinstance(day, list):
        return False
    o, c = _minutes(day[0]), _minutes(day[1])
    if after_midnight:
        return o > c and t < c
    return o <= t < c if o < c else t >= o


def open_now(schedule, now: datetime) -> bool | None:
    """지금(KST) 운영 중인지. 자정을 넘긴 구간(시작 > 종료)의 자정 뒤는 전날 일정으로 본다(월 22:00–06:00이면 화 01시는 운영 중).
    그날(일요일 = 원문의 공휴일 운영, 시각 모르는 날)을 모르면 None. 서버는 공휴일 달력이 없어 평일 공휴일도 평일로 계산한다
    (README 3-3). 전날을 모르면 자정 뒤 부분은 보지 않는다."""
    local = now.astimezone(KST)
    t = local.hour * 60 + local.minute
    today = _day_schedule(schedule, local)
    if _covers(_day_schedule(schedule, local - timedelta(days=1)), t, True) or _covers(today, t, False):
        return True
    if local.weekday() == 6 or today is None:
        return None
    return False


def _rank(d: float, p: Place, now: datetime) -> tuple:
    """평면 먼저 → 거리 구간(NEAR_BAND_M 안 → RADIUS_M 안) → 지금 운영 중 → 무료 → 면수 큰 순 → 가까운 순."""
    third = {True: 0, None: 1, False: 2}
    return (p.kind != SURFACE, d > NEAR_BAND_M, third[open_now(p.schedule, now)], third[p.free], p.capacity is None, -(p.capacity or 0),
            round(d), p.id)  # fmt: skip


async def approach(
    client, layers: Layers, features: Features, origin: tuple[float, float], target: tuple[float, float]
) -> dict[str, Any] | None:
    """출발지 → target 길의 1단계 검사(engine.level1_approach: 코스와 같은 경로 모델·좌회전 벌점·금지 회전 거르기) → 응답 approach.
    상태는 셋이다: 통과(levelOk true), 위반(levelOk false), 검사 불가(None).
    - 경로가 없거나 받은 경로가 확인된 금지 회전을 하면 1단계 모델로 갈 길이 없다는 뜻이라 위반이다(distanceM null,
      APPROACH_UNKNOWN_WARNING). 결정적인 결과라 캐시해도 된다.
    - 분석 실패(우리 버그)는 None. 경로 엔진 무응답(UpstreamUnavailable)은 그대로 올리고 마감은 recommend가 끊는다(둘 다 일시 실패).

    warnings는 한 줄뿐이다: 운전자가 알아야 할 위반(engine.APPROACH_WARN_SKILLS)이 있으면 APPROACH_WARNING. 가는 길은 내비가
    안내하고, 실측 접근 93%가 위반이라 위반 하나하나를 늘어놓지 않는다(README 3-3). 신호 좌회전 초과 등 엔진 사정은 levelOk에만 남는다."""
    a = await engine.level1_approach(client, layers, features, origin, target)
    if a is None:
        return None
    if a.distance_m is None:
        return {"distanceM": None, "levelOk": False, "warnings": [APPROACH_UNKNOWN_WARNING]}
    return {"distanceM": a.distance_m, "levelOk": a.level_ok, "warnings": [APPROACH_WARNING] if a.hard else []}


@dataclass(frozen=True)
class Recommendation:
    """추천 상위 MAX_PLACES곳(캐시하는 값). 응답은 body(limit)."""

    origin: tuple[float, float]
    places: tuple[tuple[dict[str, Any], tuple[str, ...]], ...]  # (응답 장소, 출처) 추천 순
    complete: bool  # 검사한 접근에 일시 실패(경로 엔진 무응답·마감·분석 실패)가 없다(False면 서버가 캐시하지 않는다)

    def body(self, limit: int) -> dict[str, Any]:
        """앞 limit곳 응답. 출처 표기는 그 장소들의 출처로 만든다."""
        chosen = self.places[:limit]
        attributions = ([STD_ATTRIBUTION] if any("std" in sources for _, sources in chosen) else []) + [OSM_ATTRIBUTION]
        return {"origin": {"lat": self.origin[0], "lon": self.origin[1]}, "places": [p for p, _ in chosen], "attributions": attributions}


async def recommend(
    client, layers: Layers, store: PracticePlaces, lat: float, lon: float,
    now: datetime | None = None, approach_timeout_s: float = 4.0, features: Features = Features(),
) -> Recommendation:  # fmt: skip
    """반경 안이 비었으면 NoPlace. 검사한 접근이 모두 경로 엔진 무응답이면 UpstreamUnavailable."""
    now = now or datetime.now(KST)
    found = store.near(lat, lon, RADIUS_M)
    if not found:
        raise NoPlace("no practice place nearby")
    ranked = sorted(found, key=lambda dp: _rank(dp[0], dp[1], now))
    checked = ranked[:APPROACH_CHECKS]
    tasks = [asyncio.create_task(approach(client, layers, features, (lat, lon), p.target)) for _, p in checked]
    done, pending = await asyncio.wait(tasks, timeout=approach_timeout_s)
    for t in pending:
        t.cancel()
    down = [t.exception() for t in done if isinstance(t.exception(), UpstreamUnavailable)]
    if down and len(down) == len(tasks):
        raise down[0]
    for t in done:
        if t.exception() is not None and not isinstance(t.exception(), UpstreamUnavailable):
            raise t.exception()
    results = {p.id: (t.result() if t in done and t.exception() is None else None) for (_, p), t in zip(checked, tasks)}
    # 검사한 곳 안에서 통과 → 위반 → 검사 불가 순. 검사하지 않은 곳은 그 뒤: 모르는 접근이 위반 있는 접근보다 낫다는 근거가 없다
    def state(pid: str) -> int:
        r = results.get(pid)
        return 2 if r is None else 0 if r["levelOk"] else 1

    order = sorted(range(len(ranked)), key=lambda i: (i >= APPROACH_CHECKS, state(ranked[i][1].id)))
    chosen = [ranked[i] for i in order][:MAX_PLACES]
    return Recommendation(
        (lat, lon), tuple((_json(d, p, now, results.get(p.id)), p.sources) for d, p in chosen),
        complete=all(r is not None for r in results.values()),
    )  # fmt: skip


def _json(d: float, p: Place, now: datetime, approach_: dict | None) -> dict[str, Any]:
    return {
        "id": p.id, "name": p.name, "kind": p.kind, "lat": p.lat, "lon": p.lon,
        "entrance": {"lat": p.entrance[0], "lon": p.entrance[1]} if p.entrance else None,
        "capacity": p.capacity, "free": p.free, "openNow": open_now(p.schedule, now), "hours": p.hours,
        "distanceM": round(d), "approach": approach_,
    }  # fmt: skip
