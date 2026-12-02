"""1단계 연습 장소 레이어(data/practice_places_korea.json, scripts/build_practice_places.py, 선택 레이어 TARAANG_PRACTICE_PLACES_FILE).

1단계 "연습 장소에서 시작하는 후보"(engine.place_start_candidates, 스위치 practice_place_courses)가 쓴다. 장소 목록 엔드포인트는 없다
(2026-12-02 사용자 결정: 주차장은 1단계 코스 생성 안에서만 쓴다). 근거·규칙은 ../docs/research/PRACTICE_PLACES_20261201.md 5.6, README 3-3장.

여기에는 읽기·검증(_place, 어기면 기동 실패), 반경 조회(near), 추천 순서(ranked: 평면 → 1km 안 → 운영 중 → 무료 → 면수 → 가까운 순),
코스가 쓸 장소 고르기(course_places)가 있다.
"""

import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .geo import haversine

LAYER_NAME = "practice_places"
SUPPORTED_VERSIONS = (1,)  # 이 서버가 읽는 형식(scripts/build_practice_places.FORMAT_VERSION)
SURFACE, UNDERGROUND = "surface_lot", "underground_lot"
RADIUS_M = 3000  # 가설값(문서 5.6)
SAME_ENTRY_M = 50  # course_places: 들어가는 자리가 이 거리 안이면 같은 곳으로 보고 한 번만 쓴다
NEAR_BAND_M = 1000  # 이 거리 안의 장소가 면수·운영·무료보다 먼저다(처음 운전하는 사람을 먼 큰 곳으로 보내지 않는다)
NAME_MAX = HOURS_MAX = 60  # 이름·운영 시간 글자 수 상한(빌드가 지킨다. 이름은 사용자 문장에 들어간다)
ID_RE = re.compile(r"pp-[A-Za-z0-9_-]{1,61}")  # id 형식(64자 이하, 코스 debug.practicePlace.id)
CAPACITY_RANGE = (1, 100_000)
KST = ZoneInfo("Asia/Seoul")
KOREA = (33.0, 39.0, 124.0, 132.0)
CELL_DEG = 0.05
REQUIRED_FIELDS = ("id", "name", "kind", "lat", "lon", "entranceLat", "entranceLon", "capacity", "free", "schedule", "hours", "sources")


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
    # 평면 주차장 면에서 가장 가까운 자동차 도로 점(빌드 drive_in_point, 선택 칸 driveInLat·driveInLon). 응답에는 싣지 않는다
    drive_in: tuple[float, float] | None = None
    # 주차장 안 통로 순환(빌드 aisle_loop, 선택 칸 aisleLoop): ((lat, lon), …) 들어가는 자리에서 시작해 들어가는 자리로 돌아온다, 길이 m
    aisle_path: tuple = ()
    aisle_m: int | None = None

    @property
    def target(self) -> tuple[float, float]:
        """접근 경로의 끝: 입구가 있으면 입구."""
        return self.entrance or (self.lat, self.lon)

    @property
    def course_entry(self) -> tuple[float, float] | None:
        """1단계 장소 시작 코스가 들어가는 자리: 입구(OSM parking_entrance), 없으면 들어가는 자리(driveIn). 둘 다
        없으면 None(그 장소로는 코스를 만들지 않는다)."""
        return self.entrance or self.drive_in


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

    def ranked(self, lat: float, lon: float, now: datetime | None = None) -> list[tuple[float, Place]]:
        """반경 RADIUS_M 안 장소를 추천 순(_rank)으로. now(없으면 지금 KST)는 운영 중 판단에 쓴다. course_places가
        쓰는 추천 순서의 단일 출처."""
        now = now or now_kst()
        return sorted(self.near(lat, lon, RADIUS_M), key=lambda dp: _rank(dp[0], dp[1], now))

    def course_places(
        self, lat: float, lon: float, n: int, now: datetime | None = None, radius_m: float = RADIUS_M, nearest: bool = False
    ) -> list[Place]:
        """1단계 코스가 쓰는 장소(engine.place_start_candidates): radius_m 안에서 평면 주차장이고 지금 닫혀 있지 않고 들어가는 자리
        (course_entry)가 있는 곳 n곳. 순서는 nearest면 가까운 순, 아니면 추천 순(ranked). 지하는 다음 메뉴라(연구 문서 4장) 1단계
        코스로 보내지 않고, 닫힌 곳에서 "먼저 연습하세요"라고 하지 않는다."""
        now = now or now_kst()
        found = self.near(lat, lon, radius_m)
        order = sorted(found, key=lambda dp: (dp[0], dp[1].id)) if nearest else sorted(found, key=lambda dp: _rank(dp[0], dp[1], now))
        out: list[Place] = []
        for _, p in order:
            if p.kind != SURFACE or open_now(p.schedule, now) is False or p.course_entry is None:
                continue
            # 같은 자리 두 번 보지 않는다: 들어가는 자리가 앞서 고른 곳과 SAME_ENTRY_M 안이면(같은 주차장이 표준·공원 행으로 둘 있는 경우 등) 건너뛴다
            if any(haversine(*p.course_entry, *q.course_entry) <= SAME_ENTRY_M for q in out):
                continue
            out.append(p)
            if len(out) == n:
                break
        return out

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
    """레이어 행 하나 → Place. 레이어 계약을 어기면 ValueError(기동 실패): id 형식, 이름 1–NAME_MAX자, hours str|None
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
    d_lat, d_lon = raw.get("driveInLat"), raw.get("driveInLon")  # 선택 칸(없는 옛 파일은 None)
    if (d_lat, d_lon) != (None, None) and not _in_korea(d_lat, d_lon):
        raise ValueError(f"들어가는 자리는 둘 다 null이거나 둘 다 한국 범위 안: {pid}")
    drive_in = None if d_lat is None else (float(d_lat), float(d_lon))
    aisle_path, aisle_m = _aisle(raw.get("aisleLoop"), pid)
    capacity = raw["capacity"]
    if capacity is not None and not (type(capacity) is int and CAPACITY_RANGE[0] <= capacity <= CAPACITY_RANGE[1]):
        raise ValueError(f"capacity는 {CAPACITY_RANGE[0]}–{CAPACITY_RANGE[1]:,} 정수나 null: {pid}")
    return Place(pid, name, raw["kind"], float(raw["lat"]), float(raw["lon"]), entrance, capacity, raw["free"], tuple(sched), hours,
                 tuple(raw["sources"]), drive_in, aisle_path, aisle_m)  # fmt: skip


AISLE_MAX_POINTS = 2000  # 통로 순환 점 수 상한(코스 경로 앞에 붙는다: 앱은 5,000점 넘는 코스를 버린다)


def _aisle(raw, pid: str) -> tuple[tuple, int | None]:
    """선택 칸 aisleLoop → (점들, 길이). null이면 ((), None). 깨졌으면 ValueError(기동 실패): 점 3–AISLE_MAX_POINTS개 모두 한국 범위,
    처음 = 끝, 길이 정수 1–10,000m."""
    if raw is None:
        return (), None
    path, length = raw.get("path") if isinstance(raw, dict) else None, raw.get("lengthM") if isinstance(raw, dict) else None
    if not (isinstance(path, list) and 3 <= len(path) <= AISLE_MAX_POINTS and all(isinstance(p, list) and len(p) == 2 and _in_korea(*p) for p in path)
            and path[0] == path[-1] and type(length) is int and 1 <= length <= 10_000):  # fmt: skip
        raise ValueError(f"aisleLoop 형식이 아닙니다: {pid}")
    return tuple((float(la), float(lo)) for la, lo in path), length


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


def now_kst() -> datetime:
    """지금 시각(KST). 시험은 이 함수를 바꿔 운영 중 판단을 고정한다."""
    return datetime.now(KST)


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
