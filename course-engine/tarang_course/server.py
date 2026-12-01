"""코스 서버. 계약: tarang-android/ARCHITECTURE.md 4.2(연습 장소는 4.4).

실행: uv run python -m tarang_course.server   (설정은 TARAANG_* 환경변수, Settings 참고)
"""

import asyncio
import hashlib
import hmac
import json
import logging
import math
import os
import re
import time
from collections import OrderedDict
from contextlib import asynccontextmanager
from collections.abc import Callable
from dataclasses import MISSING, dataclass, field, fields
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import engine, places, practice
from .engine import Features, Layers
from .geo import SignalIndex, haversine
from .graphhopper import GraphHopperClient, UpstreamUnavailable
from .signal_layer import load_signal_index, server_signals_file
from . import roads as roads_module
from .roads import ROAD_FILE, ROADS_DIR, RoadLayer, TiledRoadLayer, load_road_layer
from .zone_boundaries import BoundedZoneLayer, read_boundaries
from .zones import DEFAULT_BUFFER_M, ZONES_DIR, ZoneLayer, load_zone_layer

log = logging.getLogger("tarang_course")

COURSE_PARAMS = {"lat", "lon", "level", "count", "focus"}
ROUTE_PARAMS = {"fromLat", "fromLon", "toLat", "toLon"}
PLACE_PARAMS = {"lat", "lon", "limit"}
NO_COURSE = ("NO_COURSE", "이 위치에서 만들 수 있는 코스가 없습니다")
NO_ROUTE = ("NO_COURSE", "두 지점 사이 경로를 찾을 수 없습니다")
NO_PLACE = ("NO_PLACE", "근처에 추천할 연습 장소가 없습니다")
# focus에 쓸 수 있는 기술(ARCHITECTURE.md 4.1 skill 값)
FOCUS_SKILLS = {
    "RIGHT_TURN", "LEFT_TURN_SIGNALIZED", "LEFT_TURN_UNKNOWN", "U_TURN", "ROUNDABOUT", "MERGE", "SCHOOL_ZONE",
    "UNDERGROUND_PARKING",
}
MAX_FOCUS_CHARS = 120  # 기술 8개를 모두 적어도 105자
MIN_ROUTE_M = 200  # 이보다 가까우면 분해할 경로가 없다
MAX_ROUTE_M = 40_000  # 직선거리. 부산 끝에서 끝 정도. GraphHopper non_ch.max_waypoint_distance(50km)보다 작게
MAX_QUERY_CHARS = 200  # 정상 요청은 60자 안팎
MAX_BODY_BYTES = 1024  # GET만 받으므로 본문이 필요 없다
TILES_PATH = "/tiles/korea.pmtiles"
PROJECT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_DIR / "data"  # 선택 레이어 설정(금지 회전·공공 신호등·시설)은 이 폴더 아래 경로만 받는다
TILES_FILE = DATA_DIR / "tiles" / "korea.pmtiles"
WARMUP_YIELD_S = 0.2  # 데우기가 실제 요청을 기다리며 다시 보는 간격
WARMUP_MAX_POINTS = 8  # 데우기 지점 수 상한(지점마다 1·2·3단계 코스를 만든다)
LEFT_PENALTY_MAX_S = 600.0
TILES_MEDIA_TYPE = "application/vnd.pmtiles"
TILES_CACHE = "public, max-age=86400"  # 파일은 날짜별로 바꿔 끼운다. 하루면 갱신이 퍼진다
# GET은 단일 Range만, 구간은 이 크기까지. 한국 전체 파일(2026-11-23 빌드) 실측: 헤더+루트 디렉터리 424B(클라이언트는 첫 요청에
# 16KB를 읽는다), leaf 디렉터리 최대 10,696B, 타일 최대 304,285B(상위 0.1% 77KB). 클라이언트가 이웃 구간을 합쳐 읽어도 되게 3배 여유
TILES_MAX_RANGE_BYTES = 1 << 20
TILES_LOG_WINDOW_S = 60  # 타일 요청은 이 간격마다 집계 한 줄만 남긴다
RANGE_RE = re.compile(r"bytes=(\d+)-(\d*)")
HEALTH_CACHE_S = 5.0  # /healthz의 GraphHopper 확인 결과를 이만큼 재사용한다(헬스체크·외부 호출이 GraphHopper를 두드리지 않게)
LOG_DECIMALS = 2  # 로그의 좌표는 약 1km(소수 2자리)로만. 출발·도착 쌍은 집·회사가 될 수 있다
ORIGIN_DECIMALS = 3  # 약 100m. 앱도 이 자리수로 보낸다(ARCHITECTURE.md 7장 19)


@dataclass(frozen=True)
class Switch:
    """동작 스위치 하나(레이어가 아닌 설정). SWITCHES 표 하나에서 features_of, LayerSpec.required_by, 기동 로그·/internal/status의
    settings, 골든 끔 목록(tests/test_golden_responses.py), compose 시험(tests/test_layers.py)을 만든다."""

    setting: str  # Settings 필드. 환경변수는 TARAANG_ + 대문자
    feature: str | None  # 같은 값을 받는 engine.Features 칸. None이면 프로세스 전체 설정(엔진 묶음에 들지 않는다)
    default: Any  # 기본값(Settings 필드 기본값과 같다, tests/test_layers.py가 본다)
    layer: str = ""  # 켜려면 있어야 하는 레이어(LAYERS의 Settings 필드). 없이 켜면 기동 실패
    optional: bool = False  # 기본 끔 선택 스위치(켜면 응답이 바뀔 수 있다). 골든은 이것을 모두 끈 응답과 바이트까지 같다
    deploy: bool = False  # compose·.env.example로 넘긴다(기본 끔 "0")
    convert: Callable[[Any], Any] | None = None  # 설정 값 → Features 값(None이면 그대로)
    # 켜면 layer 폴더 안에 있어야 하는 파일(1행 이상). 없거나 0행이면 기동 실패(check_switch_files): 폴더만 있으면 조용히 꺼진 채 돈다
    files: tuple[str, ...] = ()


# 서버 스위치의 단일 출처. 새 스위치는 여기 한 줄과 Settings 필드(엔진이 쓰면 engine.Features 칸, 배포하면 compose·.env.example)에 더한다
SWITCHES: tuple[Switch, ...] = (
    Switch("nav_follow", "nav_follow", "required", convert=lambda v: v != "off"),
    Switch("compose_levels", "compose_levels", "1,2,3", convert=lambda v: compose_levels(v)),
    Switch("left_penalty_s", "left_penalty_s", 0.0, optional=True),
    Switch("speed_limits", "speed_limits", True),
    Switch("facility_ranking", "facility_ranking", False, "facilities_dir", optional=True, deploy=True),
    Switch("multi_lane_practice", "multi_lane_practice", False, optional=True, deploy=True),
    Switch("roundabout_practice", "roundabout_practice", False, "facilities_dir", optional=True, deploy=True, files=("roundabouts.json",)),
    Switch("practice_zones", "practice_zones", False, "practice_zones_file", optional=True, deploy=True),
    Switch("narrow_road_rules", None, False, optional=True),
    Switch("school_zone_buffer_m", None, float(DEFAULT_BUFFER_M)),
)


@dataclass(frozen=True)
class Settings:
    """서버 설정의 단일 출처. 환경변수 이름은 TARAANG_ + 필드명 대문자."""

    host: str = "127.0.0.1"  # 에뮬레이터는 10.0.2.2로 호스트 루프백에 닿는다. 외부 공개는 TLS 리버스 프록시(Caddy) 뒤에서만
    port: int = 8000
    gh_url: str = "http://localhost:8989"
    gh_timeout_s: float = 3.0
    gh_max_concurrency: int = 8
    deadline_s: float = 6.0  # 앱 타임아웃(8초)보다 짧게
    # 생성 시작부터 이 시간이 지나면 내비 경유지 확인을 멈춘다. 남은 코스는 navMatch null(통과)로 주고 전체 상한(503)을 피한다
    nav_deadline_s: float = 4.0
    seeds: int = engine.DEFAULT_SEEDS
    cache_ttl_s: float = 600.0
    cache_max_entries: int = 256
    # 신호 레이어: 한국 전체(signals_korea.json)가 있으면 그것, 없으면 부산 합친 레이어 → 부산 OSM 신호
    signals_file: Path = field(default_factory=server_signals_file)
    zones_dir: Path = field(default_factory=lambda: ZONES_DIR)  # 보호구역·사고다발지역 GeoJSON, 없으면 구역 반영 안 함
    # 차로 수·제한속도: 한국 전체 타일 폴더(roads_korea/)가 있으면 그것, 없으면 금정구 파일. 둘 다 없으면 도로 조건을 보지 않음
    roads_file: Path = field(default_factory=lambda: ROADS_DIR if (ROADS_DIR / "index.json").exists() else ROAD_FILE)
    # 금지 회전 레이어(data/turn_restrictions_korea.json, facilities.TurnRules). 빈 값(기본)이면 쓰지 않는다. 주면 확인된(OSM) 금지
    # 회전을 하는 코스를 내지 않는다(engine.plan turn_rules)
    turns_file: str = ""
    # 공공 신호등 레이어(data/facilities_korea/public_signals.json). 빈 값(기본)이면 쓰지 않는다. 주면 그 차량 신호등 점을 신호
    # 레이어에 더해 "신호 있는 좌회전" 판정(30m 안 신호 점)에 쓴다
    extra_signals_file: str = ""
    # 신호 교차로 레이어(data/signals_crossroads.json: 교통안전 신호등 실시간 정보의 교차로 맵 정보, 서울·울산·제주). 빈 값(기본)이면
    # 쓰지 않는다. 주면 그 점을 신호 레이어에 더한다(extra_signals_file과 같은 판정)
    crossroad_signals_file: str = ""
    # 실제 보호구역 경계 레이어(data/public/zones/korea_zone_boundaries_v2.geojson: 경찰청 전국 보호구역 현황). 빈 값(기본)이면 쓰지
    # 않는다. 주면 경계가 있는 어린이보호구역 진입은 실제 경계로(SCHOOL_ZONE VERIFIED), 없는 곳은 지금처럼 원 어림(ESTIMATED)으로
    # 잡는다. speedLimits의 구역 구간도 같은 규칙이다(source는 zone_estimated 그대로). 경로 탐색 회피 영역(custom_model)은 원 어림이고
    # 경계 폴리곤은 쓰지 않는다. 다만 같은 파일의 경계 없는 경찰청 구역 점이 표준데이터 시설에 더해져 그 원도 회피 영역에 들어간다
    # (zone_boundaries.BoundedZoneLayer). 형식 버전을 모르는 파일이면 기동 실패(zone_boundaries.format_version)
    zone_boundaries_file: str = ""
    # 시설 레이어 폴더(data/facilities_korea). 빈 값(기본)이면 쓰지 않는다. 주면 코스에 선택 필드 facilities(과속방지턱·속도 단속
    # 카메라·신호 없는 횡단보도)를 싣는다
    facilities_dir: str = ""
    # 시설 순위 보탬(engine.facility_ranker): 1·2단계에서 같은 위반 안의 순서를 시설로 바꾼다(감속 시설 선호, 신호 없는 횡단보도가
    # 많은 길·속도 단속 카메라는 뒤로). 기본 끔. 켜려면 facilities_dir가 있어야 한다. 근거·실측은 README 3장
    facility_ranking: bool = False
    # 3단계 연습 길 유형(README 3장, docs/research/PRACTICE_PLACES_20261201.md 5.1·5.2). 모두 기본 끔.
    # multi_lane_practice: 편도 2차로 차선 변경 구간(300m 이상)이 든 코스를 먼저, 구성기 W1 일부를 그 사슬 끝으로
    multi_lane_practice: bool = False
    # roundabout_practice: 소형 회전교차로(1차로·mini) 통과 순환을 먼저 만들고 다차로 회전교차로 코스는 뒤로. facilities_dir 필요
    roundabout_practice: bool = False
    # practice_zones: 2단계 조건 충족 후보가 0개일 때만 10km 안 연습 구역(신호 잘 갖춘 격자 칸)에서 한 번 더 구성. practice_zones_file 필요
    practice_zones: bool = False
    # 2단계 연습 구역 표(data/practice_zones_korea.json, scripts/build_practice_zones.py). 빈 값(기본)이면 끔
    practice_zones_file: str = ""
    # 차량 내비에 코스를 넘기는 흐름인지. required(기본): 내비 일치도를 재서 고르고 경고한다. off: 타랑이 길 안내를 직접 하므로
    # 내비 일치를 보지 않는다(확인 요청 없음, "내비 안내가 코스와 다를 수 있어요" 경고 없음)
    nav_follow: str = "required"
    # 기동 직후 데우기 지점("위도,경도;위도,경도"). 빈 값(기본)이면 하지 않는다. 주면 서버가 뜬 뒤 뒤에서 그 지점의 1·2·3단계 코스를
    # 한 번씩 만들어 버린다: 갓 뜬 경로 엔진(JVM)은 처음 수십 요청이 몇 배 느려 기동 직후 첫 코스 요청이 마감을 넘겼다(README 2장)
    warmup: str = ""
    # 조건 기반 코스 구성(composer)을 쓰는 단계("1,2,3", 빈 값이면 끔). 근거는 README 3장
    compose_levels: str = "1,2,3"
    # 1단계 round_trip의 좌회전 벌점(초). 회전 비용을 아는 GraphHopper 그래프에서만: 다른 그래프는 요청을 거부한다
    left_penalty_s: float = 0.0
    # 좁은 길 규칙(roads.NARROW_ROAD_RULES). 차로·제한속도가 채워진 도로 타일용, 아직 채택하지 않았다
    narrow_road_rules: bool = False
    # 코스에 구간별 제한속도(선택 필드 speedLimits)를 싣는다. 차량 내비가 제한속도를 주지 않는 흐름에서 앱이 과속·보호구역
    # 속도 코칭에 쓴다. 도로·구역 레이어가 있을 때만 값이 생긴다
    speed_limits: bool = True
    # 제한속도(speedLimits)에만 쓰는 도로 타일 폴더. 빈 값(기본)이면 코스 선택에 쓰는 도로 레이어(roads_file)로 만든다.
    # 관측 제한속도가 더 많이 채워진 타일을 코스 선택에는 영향 없이 쓸 때 준다
    speed_roads_file: str = ""
    # 1단계 연습 장소 레이어(data/practice_places_korea.json, scripts/build_practice_places.py). 빈 값(기본)이면 GET /v1/practice-places가
    # 404 NO_PLACE다. 주면 기동 때 읽고 형식 버전을 모르거나 깨졌으면 기동 실패(places.from_document)
    practice_places_file: str = ""
    school_zone_buffer_m: float = float(DEFAULT_BUFFER_M)  # 시설 중심 원 반경. 300이면 부산대 앞 순환 코스가 막힌다
    # 동시에 만드는 서로 다른 (출발지, 단계) 수. 넘치면 바로 503으로 돌려보낸다. 생성 1건이 GraphHopper 요청
    # 24–48개 + 내비 확인 최대 240개이고 모든 생성이 GraphHopper 동시 요청 8개를 나눠 쓴다. 근거는 README 2장 부하 상한
    max_inflight: int = 4
    limit_concurrency: int = 64  # uvicorn 동시 연결 상한(넘으면 503)
    keep_alive_s: float = 5.0  # uvicorn keep-alive 유휴 연결 유지 시간
    # GraphHopper 탓 503은 키별로 잠깐 기억한다. 앱 재시도·여러 사용자가 죽은 경로 엔진에 요청을 쌓지 않게
    negative_ttl_s: float = 10.0
    # 접속자별 한도. 프록시(Caddy)가 덮어쓴 이 헤더의 값(접속자 IP)으로 센다. 헤더가 없는 직접 호출(로컬 개발·테스트)은 세지 않는다.
    # 접속자당 동시 생성 종류별 1개(코스 생성·연습 장소, slot_kind), client_window_s 동안 /v1 요청 client_max_requests개. 넘으면 429 RATE_LIMITED + Retry-After
    client_ip_header: str = "X-Real-IP"
    client_max_requests: int = 30
    client_window_s: float = 60.0
    client_table_max: int = 10_000  # 접속자 표 크기 상한(오래 안 온 접속자부터 지운다). 항목 하나 약 200B
    # 앱 벡터 지도용 한국 전체 PMTiles(GET /tiles/korea.pmtiles, 범위 요청). 없으면 404. 만들기는 deploy/README.md
    tiles_file: Path = field(default_factory=lambda: TILES_FILE)

    def __post_init__(self):
        if not self.gh_url.startswith(("http://", "https://")):
            raise ValueError("TARAANG_GH_URL은 http:// 또는 https:// 로 시작해야 합니다")
        url = urlsplit(self.gh_url)
        if url.username is not None or url.password is not None or "@" in url.netloc:
            raise ValueError("TARAANG_GH_URL에 사용자 정보(user:pass@)를 넣지 마세요")
        if not url.hostname:
            raise ValueError("TARAANG_GH_URL에 호스트가 없습니다")
        positive = (
            "port", "gh_timeout_s", "gh_max_concurrency", "deadline_s", "nav_deadline_s", "seeds", "cache_ttl_s",
            "cache_max_entries", "max_inflight", "limit_concurrency", "keep_alive_s", "negative_ttl_s",
            "client_max_requests", "client_window_s", "client_table_max",
        )
        for f in fields(self):
            value = getattr(self, f.name)
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError(f"TARAANG_{f.name.upper()}는 유한한 수여야 합니다")
        for name in positive:
            if getattr(self, name) <= 0:
                raise ValueError(f"TARAANG_{name.upper()}는 0보다 커야 합니다")
        try:
            points = warmup_points(self.warmup)
        except ValueError as e:
            raise ValueError('TARAANG_WARMUP은 "위도,경도;위도,경도" 꼴') from e
        if not all(33 <= lat <= 39 and 124 <= lon <= 132 for lat, lon in points):
            raise ValueError("TARAANG_WARMUP 좌표가 한국 범위 밖")
        if len(points) > WARMUP_MAX_POINTS:
            raise ValueError(f"TARAANG_WARMUP 지점은 {WARMUP_MAX_POINTS}개까지")
        try:
            levels = compose_levels(self.compose_levels)
        except ValueError as e:
            raise ValueError('TARAANG_COMPOSE_LEVELS는 "1,2,3" 꼴(1–3)') from e
        if not levels <= {1, 2, 3}:
            raise ValueError("TARAANG_COMPOSE_LEVELS는 1–3단계만")
        if not 0 <= self.left_penalty_s <= LEFT_PENALTY_MAX_S:
            raise ValueError(f"TARAANG_LEFT_PENALTY_S는 0–{LEFT_PENALTY_MAX_S:g}")
        for spec in LAYERS:  # 선택 레이어 검증은 표(LAYERS) 한 곳에서
            if spec.optional:
                data_path(getattr(self, spec.setting), spec.setting)  # 데이터 폴더 밖이면 ValueError
            for switch in spec.required_by:
                if getattr(self, switch) and not getattr(self, spec.setting):
                    # 레이어 없이 켜면 조용히 아무 일도 하지 않는다: 켠 줄 알고 돌지 않게 기동을 막는다
                    raise ValueError(f"TARAANG_{switch.upper()}은 TARAANG_{spec.setting.upper()}(레이어)가 있어야 합니다")
        if self.nav_follow not in ("required", "off"):
            raise ValueError("TARAANG_NAV_FOLLOW는 required 또는 off")
        if not 1 <= self.seeds <= 64:
            raise ValueError("TARAANG_SEEDS는 1–64")
        if not 30 <= self.school_zone_buffer_m <= 500:
            raise ValueError("TARAANG_SCHOOL_ZONE_BUFFER_M는 30–500")
        if self.gh_timeout_s >= self.deadline_s:
            raise ValueError("TARAANG_GH_TIMEOUT_S는 TARAANG_DEADLINE_S보다 짧아야 합니다")
        if self.nav_deadline_s >= self.deadline_s:
            raise ValueError("TARAANG_NAV_DEADLINE_S는 TARAANG_DEADLINE_S보다 짧아야 합니다")

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "Settings":
        """잘못된 값이면 시작할 때 바로 실패한다(ValueError)."""
        env = os.environ if env is None else env
        values: dict[str, Any] = {}
        for f in fields(cls):
            raw = env.get(f"TARAANG_{f.name.upper()}")
            if raw is None:
                continue
            kind = Path if f.default is MISSING else type(f.default)
            try:
                values[f.name] = parse_bool(raw) if kind is bool else kind(raw)
            except ValueError as e:
                raise ValueError(f"TARAANG_{f.name.upper()} 값이 {kind.__name__}가 아닙니다: {raw!r}") from e
        return cls(**values)


class TTLCache:
    """요청 키 → 응답. 만료 시간 + 최대 개수(LRU)."""

    def __init__(self, ttl_s: float, max_entries: int, clock=time.monotonic):
        self.ttl_s = ttl_s
        self.max_entries = max_entries
        self.clock = clock
        self._data: OrderedDict[tuple, tuple[float, Any]] = OrderedDict()

    def get(self, key: tuple) -> Any | None:
        hit = self._data.get(key)
        if hit is None:
            return None
        expires, value = hit
        if expires < self.clock():
            del self._data[key]
            return None
        self._data.move_to_end(key)
        return value

    def put(self, key: tuple, value: Any, ttl_s: float | None = None) -> None:
        """ttl_s: 이 항목만 더 짧게(None이면 ttl_s 그대로). 설정 TTL보다 길게는 두지 않는다."""
        ttl = self.ttl_s if ttl_s is None else min(ttl_s, self.ttl_s)
        self._data[key] = (self.clock() + ttl, value)
        self._data.move_to_end(key)
        while len(self._data) > self.max_entries:
            self._data.popitem(last=False)


class ClientLimiter:
    """접속자별 요청 창 + 진행 중인 생성 수. 접속자는 프로세스마다 새로 뽑는 salt의 HMAC으로만 다룬다(IP를 저장·기록하지 않는다)."""

    def __init__(self, max_requests: int, window_s: float, table_max: int, clock=time.monotonic):
        self.max_requests, self.window_s, self.table_max, self.clock = max_requests, window_s, table_max, clock
        self._salt = os.urandom(16)
        self.windows: OrderedDict[str, list[float]] = OrderedDict()  # 접속자 → [창 시작, 요청 수]
        # (접속자, 종류) → 진행 중인 생성 수(전역 max_inflight가 크기를 묶는다). 종류는 slot_kind: 코스 생성(코스·목표 경로)과 연습 장소를
        # 따로 센다(장소 요청이 코스 슬롯을 막아 429가 나면 앱은 10초 동안 코스까지 서버를 부르지 않는다)
        self.active: dict[tuple[str, str], int] = {}

    def client_id(self, raw: str | None) -> str | None:
        """프록시가 넣은 값. 쉼표로 여러 개면(직접 붙인 위조 앞부분) 마지막 값만 쓴다."""
        value = (raw or "").split(",")[-1].strip()
        if not value:
            return None
        return hmac.new(self._salt, value.encode(), hashlib.sha256).hexdigest()[:16]

    def __len__(self) -> int:
        return len(self.windows)

    def hit(self, cid: str) -> int | None:
        """요청 하나를 센다. 창 한도를 넘으면 다시 시도할 때까지 초(Retry-After), 아니면 None."""
        now = self.clock()
        entry = self.windows.get(cid)
        if entry is None or now - entry[0] >= self.window_s:
            entry = [now, 0]
        entry[1] += 1
        self.windows[cid] = entry
        self.windows.move_to_end(cid)
        while len(self.windows) > self.table_max:
            self.windows.popitem(last=False)
        if entry[1] > self.max_requests:
            return max(1, math.ceil(self.window_s - (now - entry[0])))
        return None


class JsonFormatter(logging.Formatter):
    """한 줄 JSON 로그. 위치는 호출하는 쪽에서 소수점 3자리로 줄여 넘긴다."""

    def format(self, record: logging.LogRecord) -> str:
        out = {"ts": round(record.created, 3), "severity": record.levelname, "event": record.getMessage()}
        out.update(getattr(record, "fields", {}))
        if record.exc_info:
            out["exc"] = self.formatException(record.exc_info)
        return json.dumps(out, ensure_ascii=False)


def setup_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger("tarang_course")
    root.handlers[:] = [handler]
    root.setLevel(logging.INFO)
    root.propagate = False
    # uvicorn 기본 접근 로그는 쿼리스트링(위치)을 그대로 남긴다. 아래 미들웨어 로그로 대신한다
    logging.getLogger("uvicorn.access").disabled = True


def error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def rate_limited(retry_after_s: int) -> JSONResponse:
    resp = error(429, "RATE_LIMITED", "요청이 많아요. 잠시 후 다시 시도해 주세요")
    resp.headers["Retry-After"] = str(retry_after_s)
    return resp


def tile_range(header: str | None, size: int) -> tuple[int, int] | None:
    """`bytes=a-b` 또는 `bytes=a-` 하나만. 끝은 파일 끝으로 자르고, 길이가 TILES_MAX_RANGE_BYTES를 넘으면 None."""
    m = RANGE_RE.fullmatch((header or "").strip())
    if m is None:
        return None
    start = int(m.group(1))
    end = min(int(m.group(2)) if m.group(2) else size - 1, size - 1)
    if start >= size or end < start or end - start + 1 > TILES_MAX_RANGE_BYTES:
        return None
    return start, end


def count_tiles(stats: dict, nbytes: int) -> None:
    """타일 요청은 TILES_LOG_WINDOW_S마다 (요청 수, 바이트) 한 줄만 남긴다. 다음 창의 첫 요청이 앞 창을 쓴다."""
    now = time.monotonic()
    if now - stats["since"] >= TILES_LOG_WINDOW_S:
        if stats["requests"]:
            log.info("tiles", extra={"fields": {"requests": stats["requests"], "bytes": stats["bytes"], "window_s": TILES_LOG_WINDOW_S}})
        stats.update(since=now, requests=0, bytes=0)
    stats["requests"] += 1
    stats["bytes"] += nbytes


def parse_focus(raw: str) -> frozenset[str] | None:
    """쉼표로 나눈 기술 이름. 모르는 이름이 있으면 None(400). 빈 값은 focus 없음."""
    names = [n.strip() for n in raw.split(",") if n.strip()]
    if any(n not in FOCUS_SKILLS for n in names):
        return None
    return frozenset(names)


def slot_kind(key: tuple) -> str:
    """접속자당 동시 생성 1개를 세는 종류: 연습 장소("places")와 코스 생성(나머지: 코스·목표 경로 분해·목표 코스)."""
    return "places" if key[0] == "places" else "courses"


def url_host(url: str) -> str:
    """로그용 host:port. 경로·쿼리·사용자 정보는 남기지 않는다."""
    parts = urlsplit(url)
    port = parts.port or (443 if parts.scheme == "https" else 80)
    return f"{parts.hostname}:{port}"


def load_signals(path: Path, extra: Path | None = None, crossroads: Path | None = None) -> SignalIndex:
    """신호 레이어. extra(공공 신호등 레이어 public_signals.json, 설정 TARAANG_EXTRA_SIGNALS_FILE)를 주면 그 차량 신호등 점을,
    crossroads(신호 교차로 레이어 signals_crossroads.json, 설정 TARAANG_CROSSROAD_SIGNALS_FILE)를 주면 그 점을 더한다.
    둘 중 하나를 줬는데 파일이 없거나 깨졌으면 예외(기동 실패): 지정한 레이어가 조용히 꺼진 채 돌지 않게."""
    index = base_signals(path)
    if extra is not None:
        index = with_vehicle_signals(index, extra)
    if crossroads is not None:
        index = with_crossroad_signals(index, crossroads)
    return index


def base_signals(path: Path) -> SignalIndex:
    """기본 신호 레이어. 없으면 경고만 남기고 빈 레이어(신호 판정 없이 돈다)."""
    try:
        return load_signal_index(path)
    except FileNotFoundError:
        log.warning("signals_missing", extra={"fields": {"path": str(path)}})
        return SignalIndex([])


def with_vehicle_signals(index: SignalIndex, path: Path) -> SignalIndex:
    """공공 신호등 레이어의 차량 신호등 점을 더한다(출처 표기는 전국)."""
    more, more_attribution = vehicle_signal_points(path)
    attribution = list(index.attribution)
    attribution += [a for a in more_attribution if a not in attribution]
    return SignalIndex([list(p) for p in index.points] + more, attribution, list(index.attribution_areas))


def with_crossroad_signals(index: SignalIndex, path: Path) -> SignalIndex:
    """신호 교차로 레이어의 점을 더한다(출처 표기는 그 레이어의 범위 안 출발지에만)."""
    layer = load_signal_index(path)
    attribution = list(index.attribution)
    attribution += [a for a in layer.attribution if a not in attribution]
    points = [list(p) for p in index.points] + [list(p) for p in layer.points]
    return SignalIndex(points, attribution, list(index.attribution_areas) + list(layer.attribution_areas))


def vehicle_signal_points(path: Path) -> tuple[list[list[float]], list[str]]:
    """공공 신호등 레이어(신호등 한 개가 한 행)에서 차량 신호등 점만: leftArrow가 True·False인 행(3색·4색 차량등, 등화 순서를 아는 등).
    보행등·경보등·종류를 모르는 행(leftArrow null)은 "신호 있는 교차로"의 근거가 아니라 뺀다."""
    raw = json.loads(path.read_text())
    lat, lon, arrow = (raw["fields"].index(k) for k in ("lat", "lon", "leftArrow"))
    points = [[row[lat], row[lon]] for row in raw["rows"] if row[arrow] is not None]
    return points, [str(a) for a in raw.get("attribution", [])]


def load_zones(directory: Path, buffer_m: float) -> ZoneLayer | None:
    """한국 전체(korea_*.geojson)가 있으면 그것, 없으면 부산(busan_*.geojson)."""
    try:
        return load_zone_layer(directory, buffer_m, "korea")
    except FileNotFoundError:
        pass
    try:
        return load_zone_layer(directory, buffer_m, "busan")
    except FileNotFoundError:
        log.warning("zones_missing", extra={"fields": {"path": str(directory)}})
        return None


def with_boundaries(zones: ZoneLayer | None, buffer_m: float, path: Path | None) -> ZoneLayer | None:
    """경계 레이어를 구역 레이어와 한 묶음으로(BoundedZoneLayer). 설정이 비었으면 구역 레이어 그대로. 지정한 파일이 없거나
    깨졌거나 형식 버전을 모르면 예외(기동 실패). 구역 레이어가 없으면 시설 0개 레이어(원 어림·표준데이터 출처 없음)에 경계만 싣는다."""
    if path is None:
        return zones
    boundaries = read_boundaries(path)
    return BoundedZoneLayer(zones if zones is not None else ZoneLayer([], [], [], buffer_m, attribution=[]), boundaries)


def load_roads(path: Path) -> RoadLayer | TiledRoadLayer | None:
    try:
        return load_road_layer(path)
    except FileNotFoundError:
        log.warning("roads_missing", extra={"fields": {"path": str(path)}})
        return None


def parse_bool(raw: str) -> bool:
    if raw.strip().lower() in ("1", "true", "yes", "on"):
        return True
    if raw.strip().lower() in ("", "0", "false", "no", "off"):
        return False
    raise ValueError(raw)


def compose_levels(text: str) -> frozenset[int]:
    """ "1,2,3" → {1, 2, 3}. 빈 값은 빈 집합(구성 끔). 형식이 틀리면 ValueError."""
    return frozenset(int(x) for x in text.split(",") if x.strip())


def data_path(value: str, name: str) -> Path | None:
    """선택 레이어 설정 값 → 경로(빈 값이면 None). 상대 경로는 프로젝트 폴더 기준. 데이터 폴더(DATA_DIR) 밖을 가리키면 ValueError:
    설정으로 서버가 아무 파일이나 읽게 하지 않는다."""
    if not value:
        return None
    path = (Path(value) if Path(value).is_absolute() else PROJECT_DIR / value).resolve()
    if not path.is_relative_to(DATA_DIR.resolve()):
        raise ValueError(f"TARAANG_{name.upper()}는 데이터 폴더({DATA_DIR.name}/) 아래 경로여야 합니다")
    return path


def warmup_points(text: str) -> list[tuple[float, float]]:
    """ "35.231,129.084;37.498,127.028" → [(35.231, 129.084), (37.498, 127.028)]. 형식이 틀리면 ValueError."""
    points = []
    for part in filter(None, (p.strip() for p in text.split(";"))):
        lat, lon = part.split(",")
        points.append((float(lat), float(lon)))
    return points


async def warm_up(app: FastAPI, settings: "Settings") -> None:
    """데우기: 지점마다 1·2·3단계 코스를 한 번씩 만들어 버린다(캐시에 넣지 않는다). 실패해도 서버는 그대로 돈다.
    건마다 실제 요청과 같은 레이어·스위치(app.state.layers·features: 다르면 데우기가 실제 요청이 읽을 타일·레이어를 데우지 못한다)와 마감(내비 확인 마감, 전체 상한)을 건다. 양보는 계획 사이에서만 한다: 다음 계획을
    시작하기 전에 실제 코스 요청이 만들어지는 중이면 끝날 때까지 기다린다(이미 시작한 계획은 끝까지 돈다)."""
    state = app.state
    started = time.monotonic()
    done = failed = 0
    for lat, lon in warmup_points(settings.warmup):
        for level in (1, 2, 3):
            while state.inflight:  # 실제 요청이 먼저다
                await asyncio.sleep(WARMUP_YIELD_S)
            try:
                await asyncio.wait_for(
                    engine.plan(
                        state.client, state.layers, lat, lon, level, engine.MAX_COUNT, settings.seeds,
                        nav_deadline=asyncio.get_running_loop().time() + settings.nav_deadline_s, features=state.features,
                    ),
                    timeout=settings.deadline_s,
                )
                done += 1
            except Exception:  # noqa: BLE001 (데우기는 어떤 실패에도 서버를 멈추지 않는다)
                failed += 1
    state.warm = True
    log.info("warmup_done", extra={"fields": {"plans": done, "failed": failed, "seconds": round(time.monotonic() - started, 1)}})


FACILITY_LAYERS = ("speed_bumps", "cameras", "crossings")  # 코스 facilities에 쓰는 레이어(facilities.py의 이름)


def load_facilities(directory: Path | None):
    """시설 레이어(코스 facilities용 레이어를 미리 읽는다). 설정이 비었으면 None. 지정한 폴더가 없으면 FileNotFoundError(기동 실패)."""
    if directory is None:
        return None
    from .facilities import FacilityStore

    if not directory.is_dir():
        raise FileNotFoundError(str(directory))
    store = FacilityStore(directory, directory / "no-turns-here.json")
    for name in FACILITY_LAYERS:
        store.layer(name)
    return store


def load_turn_rules(path: Path | None):
    """금지 회전 레이어. 설정이 비었으면 None(걸러내지 않는다). 지정한 파일이 없으면 FileNotFoundError(기동 실패)."""
    if path is None:
        return None
    from .facilities import TurnRules

    return TurnRules.load(path)


def _count(value) -> int:
    return len(value) if value is not None else 0


@dataclass(frozen=True)
class ServerLayers:
    """엔진(코스 생성)이 쓰지 않고 서버 엔드포인트만 쓰는 레이어. 칸은 LAYERS 표가 engine.Layers와 같은 방식으로 채운다."""

    practice_places: Any = None  # 연습 장소(places.PracticePlaces): GET /v1/practice-places


@dataclass(frozen=True)
class LayerSpec:
    """레이어 설정 하나. LAYERS 표 하나에서 설정 검증(Settings), 읽기(load_layers), 크기·파일(기동 로그와 /internal/status)을 만든다."""

    setting: str  # Settings 필드(경로). 환경변수는 TARAANG_ + 대문자(호스트 .env는 TARANG_ + 대문자, deploy/compose.base.yaml)
    into: str  # 채우는 engine.Layers(또는 ServerLayers) 칸. 같은 칸에 여럿이면 표 순서대로 앞 값에 더한다(신호 + 공공 신호등 + 신호 교차로)
    load: Callable[[Any, Path, "Settings"], Any]  # (그 칸의 지금 값, 경로, 설정) → 새 값
    size_key: str = ""  # 기동 로그·/internal/status layers의 크기 이름. 빈 값이면 따로 내지 않는다(앞 레이어에 더해진 것)
    size: Callable[[Any], int] = _count  # (그 칸의 값) → 크기. 0이면 그 레이어가 실리지 않은 것이다
    # True: 선택 레이어. 빈 값이면 끔, 데이터 폴더(data/) 아래 경로만, 지정했는데 없거나 깨졌으면 기동 실패(조용히 꺼진 채 돌지 않게).
    # False: 기본 레이어. 경로가 늘 있고, 파일이 없으면 경고만 남기고 그 기능 없이 뜬다
    optional: bool = True

    @property
    def required_by(self) -> tuple[str, ...]:
        """이 레이어가 있어야 켤 수 있는 스위치(SWITCHES의 layer). 없이 켜면 기동 실패."""
        return tuple(s.setting for s in SWITCHES if s.layer == self.setting)


def _facility_points(store) -> int:
    return sum(len(store.layer(name)) for name in FACILITY_LAYERS) if store is not None else 0


def _boundary_count(zones) -> int:
    return len(zones.boundaries) if isinstance(zones, BoundedZoneLayer) else 0


# 서버가 읽는 레이어의 단일 출처. 새 레이어는 여기 한 줄과 engine.Layers(엔진이 쓰지 않으면 ServerLayers) 칸, Settings 필드,
# (선택이면) compose·.env.example에 더한다(tests/test_layers.py가 서로 맞는지 본다)
LAYERS: tuple[LayerSpec, ...] = (
    LayerSpec("signals_file", "signals", lambda _, path, s: base_signals(path), "signals", optional=False),
    LayerSpec("extra_signals_file", "signals", lambda index, path, s: with_vehicle_signals(index, path)),
    LayerSpec("crossroad_signals_file", "signals", lambda index, path, s: with_crossroad_signals(index, path)),
    LayerSpec("zones_dir", "zones", lambda _, path, s: load_zones(path, s.school_zone_buffer_m), "zones", optional=False),
    LayerSpec(
        "zone_boundaries_file", "zones", lambda zones, path, s: with_boundaries(zones, s.school_zone_buffer_m, path),
        "zone_boundaries", _boundary_count,
    ),
    LayerSpec("roads_file", "roads", lambda _, path, s: load_roads(path), "road_ways", optional=False),
    LayerSpec("turns_file", "turn_rules", lambda _, path, s: load_turn_rules(path), "turn_rules"),
    LayerSpec("facilities_dir", "facilities", lambda _, path, s: load_facilities(path), "facilities", _facility_points),
    LayerSpec("speed_roads_file", "speed_roads", lambda _, path, s: load_road_layer(path), "speed_road_ways"),
    LayerSpec("practice_places_file", "practice_places", lambda _, path, s: places.read_places(path), "practice_places"),
    LayerSpec("practice_zones_file", "practice_zones", lambda _, path, s: load_practice_zones(path, s), "practice_zone_cells"),
)  # fmt: skip

# 2단계 연습 구역 표(practice_zones_file)가 읽은 입력 레이어. 표 머리 builtFrom.inputs에 설정마다 sha256을 적고(scripts/
# build_practice_zones.py), practice_zones를 켜면 기동 때 지금 설정의 파일과 비교한다(zone_inputs)
ZONE_INPUTS = ("signals_file", "extra_signals_file", "crossroad_signals_file", "turns_file", "roads_file")


def layer_path(spec: LayerSpec, settings: "Settings") -> Path | None:
    value = getattr(settings, spec.setting)
    return data_path(value, spec.setting) if spec.optional else Path(value)


def file_digest(path: Path | None) -> str | None:
    """파일 sha256. 폴더(도로 타일 roads_korea/)는 그 index.json(타일 목록·만든 날짜). 꺼져 있거나 없으면 None."""
    if path is None:
        return None
    path = path / "index.json" if path.is_dir() else path
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def zone_inputs(settings: "Settings") -> dict[str, str | None]:
    """연습 구역 표 입력 레이어(ZONE_INPUTS)마다 지금 설정이 가리키는 파일의 sha256(꺼져 있거나 없으면 None)."""
    specs = {spec.setting: spec for spec in LAYERS}
    return {name: file_digest(layer_path(specs[name], settings)) for name in ZONE_INPUTS}


def load_practice_zones(path: Path, settings: "Settings"):
    """연습 구역 표. 스위치(practice_zones)가 켜져 있으면 표를 만든 입력 레이어(builtFrom.inputs)가 지금 설정의 파일과 같아야 한다.
    다르면 ValueError(기동 실패): 다른 신호·도로로 잰 순환 수로 구역을 고르지 않게."""
    zones = practice.PracticeZones.load(path)
    if settings.practice_zones:
        built = (zones.meta.get("builtFrom") or {}).get("inputs")
        if not isinstance(built, dict):
            raise ValueError("연습 구역 표에 입력 레이어 해시(builtFrom.inputs)가 없습니다. scripts/build_practice_zones.py로 다시 만드세요")
        now = zone_inputs(settings)
        stale = [name for name in ZONE_INPUTS if built.get(name) != now[name]]
        if stale:
            raise ValueError(f"연습 구역 표를 만든 레이어가 지금 설정과 다릅니다({', '.join(stale)}). scripts/build_practice_zones.py로 다시 만드세요")
    return zones


def load_layers(settings: "Settings", bundle: type = Layers):
    """LAYERS 표 순서대로 읽어 한 묶음(bundle: engine.Layers 또는 ServerLayers)으로. 그 묶음의 칸을 채우는 줄만 읽는다.
    선택 레이어가 비었으면 그 칸은 기본값(없음) 그대로."""
    values = {f.name: getattr(bundle(), f.name) for f in fields(bundle)}
    for spec in LAYERS:
        path = layer_path(spec, settings) if spec.into in values else None
        if path is not None:
            values[spec.into] = spec.load(values[spec.into], path, settings)
    return bundle(**values)


def layer_sizes(*bundles) -> dict[str, int]:
    """읽어 둔 레이어 크기(기동 로그와 /internal/status). 0이면 그 레이어가 실리지 않은 것이다."""
    owner = {f.name: b for b in bundles for f in fields(b)}
    return {spec.size_key: spec.size(getattr(owner[spec.into], spec.into)) for spec in LAYERS if spec.size_key}


def layer_files(settings: "Settings") -> dict[str, str]:
    """레이어 설정마다 읽은 파일(데이터 폴더 기준 상대 경로, 밖이면 파일 이름만). 빈 값은 끔."""
    out = {}
    for spec in LAYERS:
        path = layer_path(spec, settings)
        if path is None:
            out[spec.setting] = ""
            continue
        path = path.resolve() if path.is_absolute() else (PROJECT_DIR / path).resolve()
        out[spec.setting] = path.relative_to(DATA_DIR.resolve()).as_posix() if path.is_relative_to(DATA_DIR.resolve()) else path.name
    return out


def check_switch_files(settings: "Settings") -> None:
    """켠 스위치가 쓰는 레이어 폴더 안 파일(Switch.files)이 있고 1행 이상인지. 아니면 ValueError(기동 실패)."""
    from .facilities import PointLayer

    specs = {spec.setting: spec for spec in LAYERS}
    for s in SWITCHES:
        if not (s.files and getattr(settings, s.setting)):
            continue
        folder = layer_path(specs[s.layer], settings)
        for name in s.files:
            path = folder / name if folder is not None else None
            if path is None or not path.is_file() or len(PointLayer.load(path)) == 0:
                raise ValueError(f"TARAANG_{s.setting.upper()}은 TARAANG_{s.layer.upper()} 안에 {name}(1행 이상)이 있어야 합니다")


def features_of(settings: "Settings") -> Features:
    """설정 → 엔진 스위치 묶음(SWITCHES 표의 feature 칸). 모든 요청 경로(코스·목표 코스·연습 장소·데우기)가 이것 하나를 쓴다."""
    values = {}
    for s in SWITCHES:
        if s.feature:
            value = getattr(settings, s.setting)
            values[s.feature] = s.convert(value) if s.convert else value
    return Features(**values)


def switch_values(settings: "Settings") -> dict[str, Any]:
    """기동 로그·/internal/status에 남기는 스위치 값(SWITCHES 표 전부)."""
    return {s.setting: getattr(settings, s.setting) for s in SWITCHES}


def create_app(settings: Settings | None = None, client: GraphHopperClient | None = None) -> FastAPI:
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.client = client or GraphHopperClient(settings.gh_url, settings.gh_timeout_s, settings.gh_max_concurrency)
        # 좁은 길 규칙은 도로 레이어를 읽기 전에 정한다(프로세스 전체에 적용되는 값이다)
        roads_module.NARROW_ROAD_RULES = settings.narrow_road_rules
        # 지정한 선택 레이어가 없거나 깨졌으면 여기서 예외가 나 서버가 뜨지 않는다(조용히 꺼진 채 돌지 않는다)
        check_switch_files(settings)
        app.state.layers = load_layers(settings)
        app.state.server_layers = load_layers(settings, ServerLayers)
        app.state.features = features_of(settings)
        app.state.cache = TTLCache(settings.cache_ttl_s, settings.cache_max_entries)
        app.state.failures = TTLCache(settings.negative_ttl_s, settings.cache_max_entries)
        app.state.inflight = {}
        app.state.limiter = ClientLimiter(settings.client_max_requests, settings.client_window_s, settings.client_table_max)
        app.state.clients = app.state.limiter
        app.state.tile_stats = {"since": time.monotonic(), "requests": 0, "bytes": 0}
        app.state.health = (-math.inf, False)  # (확인 시각, GraphHopper 정상)
        app.state.warm = not settings.warmup  # 데우기가 끝났는지(/healthz warm). 데우기를 하지 않으면 늘 True
        warm_task = asyncio.create_task(warm_up(app, settings)) if settings.warmup else None
        log.info(
            "startup",
            extra={
                "fields": {
                    **layer_sizes(app.state.layers, app.state.server_layers),
                    **layer_files(settings),
                    **switch_values(settings),
                    "warmup_points": len(warmup_points(settings.warmup)),
                    "graphhopper": url_host(settings.gh_url),
                }
            },
        )
        yield
        if warm_task is not None:
            warm_task.cancel()
            await asyncio.gather(warm_task, return_exceptions=True)
        await app.state.client.aclose()

    # 공개 API 문서 화면은 열지 않는다. 계약은 ARCHITECTURE.md가 단일 출처다
    app = FastAPI(title="타랑 코스 서버", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.exception_handler(RequestValidationError)
    async def on_validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        names = sorted({str(e["loc"][-1]) for e in exc.errors() if e.get("loc")})
        return error(400, "INVALID_ARGUMENT", f"잘못된 입력: {', '.join(names)}")

    @app.exception_handler(StarletteHTTPException)
    async def on_http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return error(exc.status_code, "INVALID_ARGUMENT", "지원하지 않는 요청입니다")

    @app.middleware("http")
    async def guard_and_log(request: Request, call_next):
        started = time.perf_counter()
        length = request.headers.get("content-length") or "0"
        request.state.client = None
        retry_after = None
        if request.url.path.startswith("/v1/"):
            limiter = request.app.state.limiter
            request.state.client = limiter.client_id(request.headers.get(settings.client_ip_header))
            if request.state.client is not None:
                retry_after = limiter.hit(request.state.client)
        if len(request.url.query) > MAX_QUERY_CHARS or not length.isdigit() or int(length) > MAX_BODY_BYTES:
            response = error(400, "INVALID_ARGUMENT", "요청이 너무 큽니다")
        elif retry_after is not None:
            log.warning("client_limited", extra={"fields": {"path": request.url.path, "reason": "window"}})
            response = rate_limited(retry_after)
        else:
            try:
                response = await call_next(request)
            except Exception as exc:
                # 여기서 끝내야 보안 헤더·JSON 로그가 붙는다. 밖으로 새면 서버가 평문 스택트레이스 로그와 헤더 없는 500을 낸다
                log.error("unhandled", exc_info=exc, extra={"fields": {"path": request.url.path}})
                response = error(500, "INTERNAL", "서버 오류")
        response.headers["X-Content-Type-Options"] = "nosniff"
        tiles = request.url.path == TILES_PATH
        # 타일만 캐시를 허용한다(코스 응답은 위치가 담겨 저장하지 않게)
        response.headers["Cache-Control"] = TILES_CACHE if tiles and response.status_code < 400 else "no-store"
        if tiles and response.status_code < 400:
            # 지도 한 화면이 범위 요청 수십 개라 성공한 타일 요청은 줄마다 남기지 않는다(실패만 남긴다)
            return response
        # 쿼리스트링(위치)은 남기지 않는다
        log.info(
            "request",
            extra={
                "fields": {
                    "method": request.method,
                    "path": request.url.path,
                    "status": response.status_code,
                    "ms": round((time.perf_counter() - started) * 1000, 1),
                }
            },
        )
        return response

    @app.api_route(TILES_PATH, methods=["GET", "HEAD"])
    async def korea_tiles(request: Request):
        """고정 파일 하나라 경로 조작 여지가 없다. GET은 단일 Range(TILES_MAX_RANGE_BYTES까지)만 받아 206으로 답한다.
        Range 없는 GET(파일 전체 692MB)·여러 구간·너무 큰 구간은 416. HEAD는 그대로 받는다."""
        path = settings.tiles_file
        if not path.is_file():
            return error(404, "NOT_FOUND", "지도 타일이 없습니다")
        size = path.stat().st_size
        if request.method == "GET":
            span = tile_range(request.headers.get("range"), size)
            if span is None:
                resp = error(416, "INVALID_ARGUMENT", "지도 타일은 구간을 나눠 요청해야 합니다")
                resp.headers["Content-Range"] = f"bytes */{size}"
                return resp
            count_tiles(request.app.state.tile_stats, span[1] - span[0] + 1)
        return FileResponse(path, media_type=TILES_MEDIA_TYPE, headers={"Cache-Control": TILES_CACHE})

    @app.get("/healthz")
    async def healthz(request: Request) -> dict[str, Any]:
        state = request.app.state
        checked_at, ok = state.health
        now = time.monotonic()
        if now - checked_at >= HEALTH_CACHE_S:
            ok = await state.client.healthy()
            state.health = (now, ok)
        return {"status": "ok", "graphhopper": "ok" if ok else "down"}

    @app.get("/internal/status")
    async def internal_status(request: Request):
        """운영 확인용(레이어 크기, 데우기 여부, 켜진 설정). 컨테이너 안(루프백)에서 직접 부를 때만 답한다: 프록시를 거친 요청
        (접속자 IP 헤더가 있다)과 다른 호스트의 요청에는 없는 경로(404)다. 공개 /healthz에는 상태만 둔다."""
        host = request.client.host if request.client else ""
        if host not in ("127.0.0.1", "::1") or request.headers.get(settings.client_ip_header) is not None:
            return error(404, "NOT_FOUND", "없는 경로입니다")
        state = request.app.state
        return {"layers": layer_sizes(state.layers, state.server_layers), "files": layer_files(settings), "settings": switch_values(settings), "warm": state.warm}

    @app.get("/v1/courses")
    async def courses(
        request: Request,
        lat: Annotated[float, Query(ge=33, le=39)],
        lon: Annotated[float, Query(ge=124, le=132)],
        level: Annotated[int, Query(ge=1, le=4)],
        count: Annotated[int, Query(ge=1, le=5)] = 3,
        focus: Annotated[str, Query(max_length=MAX_FOCUS_CHARS)] = "",
    ):
        if not _params_ok(request, COURSE_PARAMS):
            return error(400, "INVALID_ARGUMENT", "모르는 인자나 중복 인자가 있습니다")
        skills = parse_focus(focus)
        if skills is None:
            return error(400, "INVALID_ARGUMENT", "잘못된 입력: focus")
        # 생성·캐시·로그 모두 반올림한 출발지만 쓴다
        lat, lon = round(lat, ORIGIN_DECIMALS), round(lon, ORIGIN_DECIMALS)
        # count는 키에 넣지 않는다. 최대 개수(engine.MAX_COUNT)로 한 번 만들고 count만큼 잘라 준다
        key = ("courses", lat, lon, level, tuple(sorted(skills)))
        fields_ = {"lat": round(lat, LOG_DECIMALS), "lon": round(lon, LOG_DECIMALS), "level": level, "count": count, "focus": len(skills)}

        async def make() -> engine.Plan:
            state = request.app.state
            nav_deadline = asyncio.get_running_loop().time() + settings.nav_deadline_s
            return await engine.plan(
                state.client, state.layers, lat, lon, level, engine.MAX_COUNT, settings.seeds,
                focus=skills, nav_deadline=nav_deadline, features=state.features,
            )

        result = await _serve(request.app.state, key, make, fields_, request.state.client)
        if isinstance(result, JSONResponse):
            return result
        return engine.render(result, count)

    @app.get("/v1/route-skills")
    async def route_skills(
        request: Request,
        fromLat: Annotated[float, Query(ge=33, le=39)],  # noqa: N803 (계약의 쿼리 이름)
        fromLon: Annotated[float, Query(ge=124, le=132)],  # noqa: N803
        toLat: Annotated[float, Query(ge=33, le=39)],  # noqa: N803
        toLon: Annotated[float, Query(ge=124, le=132)],  # noqa: N803
    ):
        if not _params_ok(request, ROUTE_PARAMS):
            return error(400, "INVALID_ARGUMENT", "모르는 인자나 중복 인자가 있습니다")
        origin = (round(fromLat, ORIGIN_DECIMALS), round(fromLon, ORIGIN_DECIMALS))
        destination = (round(toLat, ORIGIN_DECIMALS), round(toLon, ORIGIN_DECIMALS))
        gap = haversine(*origin, *destination)
        if gap < MIN_ROUTE_M:
            return error(400, "INVALID_ARGUMENT", "출발지와 도착지가 너무 가까워요")
        if gap > MAX_ROUTE_M:
            return error(400, "INVALID_ARGUMENT", "출발지와 도착지가 너무 멀어요(직선 40km 이내)")
        key = ("route", origin, destination)
        fields_ = {"from": [round(x, LOG_DECIMALS) for x in origin], "to": [round(x, LOG_DECIMALS) for x in destination]}

        async def make() -> dict:
            state = request.app.state
            return await engine.route_skills(state.client, state.layers, origin, destination)

        return await _serve(request.app.state, key, make, fields_, request.state.client, NO_ROUTE)

    @app.get("/v1/goal-course")
    async def goal_course(
        request: Request,
        fromLat: Annotated[float, Query(ge=33, le=39)],  # noqa: N803 (계약의 쿼리 이름)
        fromLon: Annotated[float, Query(ge=124, le=132)],  # noqa: N803
        toLat: Annotated[float, Query(ge=33, le=39)],  # noqa: N803
        toLon: Annotated[float, Query(ge=124, le=132)],  # noqa: N803
    ):
        """목표 경로 → 4단계 편도 코스 1개(4.1 코스 형식). 인자·검증·오류·캐시는 /v1/route-skills와 같다."""
        if not _params_ok(request, ROUTE_PARAMS):
            return error(400, "INVALID_ARGUMENT", "모르는 인자나 중복 인자가 있습니다")
        origin = (round(fromLat, ORIGIN_DECIMALS), round(fromLon, ORIGIN_DECIMALS))
        destination = (round(toLat, ORIGIN_DECIMALS), round(toLon, ORIGIN_DECIMALS))
        gap = haversine(*origin, *destination)
        if gap < MIN_ROUTE_M:
            return error(400, "INVALID_ARGUMENT", "출발지와 도착지가 너무 가까워요")
        if gap > MAX_ROUTE_M:
            return error(400, "INVALID_ARGUMENT", "출발지와 도착지가 너무 멀어요(직선 40km 이내)")
        key = ("goal", origin, destination)
        fields_ = {"from": [round(x, LOG_DECIMALS) for x in origin], "to": [round(x, LOG_DECIMALS) for x in destination]}

        async def make() -> dict:
            state = request.app.state
            nav_deadline = asyncio.get_running_loop().time() + settings.nav_deadline_s
            return await engine.goal_course(state.client, state.layers, origin, destination, nav_deadline, features=state.features)

        return await _serve(request.app.state, key, make, fields_, request.state.client, NO_ROUTE)

    @app.get("/v1/practice-places")
    async def practice_places(
        request: Request,
        lat: Annotated[float, Query(ge=33, le=39)],
        lon: Annotated[float, Query(ge=124, le=132)],
        limit: Annotated[int, Query(ge=1, le=5)] = 3,
    ):
        """1단계 연습 장소(ARCHITECTURE.md 4.4). 입력 검증은 /v1/courses와 같다. 레이어가 꺼져 있거나 근처에 없으면 404 NO_PLACE.
        캐시·같은 키 합류·동시 생성 상한은 코스와 같다(_serve). limit은 키에 넣지 않는다: 상위 places.MAX_PLACES곳을 만들어 두고
        limit만큼 잘라 준다. openNow가 시각에 따라 바뀌어 places.CACHE_TTL_S(60초)까지만 캐시하고, 접근 경로를 다 검사하지 못한
        결과는 캐시하지 않는다."""
        if not _params_ok(request, PLACE_PARAMS):
            return error(400, "INVALID_ARGUMENT", "모르는 인자나 중복 인자가 있습니다")
        store = request.app.state.server_layers.practice_places
        if store is None:
            return error(404, *NO_PLACE)
        lat, lon = round(lat, ORIGIN_DECIMALS), round(lon, ORIGIN_DECIMALS)
        key = ("places", lat, lon)
        fields_ = {"lat": round(lat, LOG_DECIMALS), "lon": round(lon, LOG_DECIMALS), "limit": limit}

        async def make() -> places.Recommendation:
            state = request.app.state
            return await places.recommend(
                state.client, state.layers, store, lat, lon, approach_timeout_s=settings.nav_deadline_s, features=state.features
            )

        result = await _serve(
            request.app.state, key, make, fields_, request.state.client, NO_PLACE, cache_if=lambda r: r.complete, ttl_s=places.CACHE_TTL_S
        )
        if isinstance(result, JSONResponse):
            return result
        return result.body(limit)

    def _params_ok(request: Request, allowed: set[str]) -> bool:
        keys = [k for k, _ in request.query_params.multi_items()]
        return not (set(keys) - allowed) and len(keys) == len(set(keys))

    async def _serve(state, key: tuple, make, fields_: dict, client: str | None = None, not_found: tuple[str, str] = NO_COURSE,
                     cache_if: Callable[[Any], bool] = lambda _: True, ttl_s: float | None = None):  # fmt: skip
        """캐시 → 같은 키 합류 → 접속자당 동시 생성 종류별 1개 → 동시 생성 상한 → 생성. 오류는 4.2 오류 형식 응답으로 바꾼다.
        not_found: 결과가 없을 때(engine.NoCourse) 404의 (코드, 문구). cache_if: 결과를 캐시할지(기본 늘). ttl_s: 캐시 TTL 상한(None이면 설정값)."""
        cached = state.cache.get(key)
        if cached is not None:
            log.info("cache_hit", extra={"fields": {"kind": key[0], **fields_}})
            return cached
        if state.failures.get(key) is not None:
            log.info("negative_cache_hit", extra={"fields": {"kind": key[0], **fields_}})
            return error(503, "UPSTREAM_UNAVAILABLE", "경로 엔진에 연결할 수 없습니다")
        slot = (client, slot_kind(key)) if client is not None else None
        if key not in state.inflight and slot is not None and state.limiter.active.get(slot):
            # 한 접속자가 서로 다른 좌표로 전역 생성 슬롯을 독점하지 못하게. 같은 키 합류는 새 생성이 아니라 허용
            log.warning("client_limited", extra={"fields": {"kind": key[0], "reason": "concurrent"}})
            return rate_limited(2)
        if key not in state.inflight and len(state.inflight) >= settings.max_inflight:
            log.warning("busy", extra={"fields": {"kind": key[0], **fields_, "inflight": len(state.inflight)}})
            return error(503, "UPSTREAM_UNAVAILABLE", "잠시 후 다시 시도해 주세요")
        try:
            return await asyncio.shield(_once(state, key, make, slot, cache_if, ttl_s))
        except UpstreamUnavailable as e:
            log.warning("upstream_unavailable", extra={"fields": {"kind": key[0], **fields_, "reason": type(e).__name__}})
            state.failures.put(key, True)
            return error(503, "UPSTREAM_UNAVAILABLE", "경로 엔진에 연결할 수 없습니다")
        except TimeoutError:
            # 우리 전체 상한(deadline_s). 경로 엔진 고장이 아니라 붐빈 것이라 실패를 기억하지 않는다
            log.warning("deadline_exceeded", extra={"fields": {"kind": key[0], **fields_}})
            return error(503, "UPSTREAM_UNAVAILABLE", "잠시 후 다시 시도해 주세요")
        except engine.AnalysisFailed:
            # 우리 버그. 앱은 503만 다시 시도하므로 500으로 답해 재시도 폭주를 막는다(스택트레이스는 로그에만)
            log.error("analysis_failed", extra={"fields": {"kind": key[0], **fields_}})
            return error(500, "INTERNAL", "서버 오류")
        except engine.NoCourse:
            log.info("no_course", extra={"fields": {"kind": key[0], **fields_}})
            return error(404, *not_found)

    def _once(state, key: tuple, make, client: tuple[str, str] | None = None, cache_if: Callable[[Any], bool] = lambda _: True,
              ttl_s: float | None = None) -> asyncio.Task:  # fmt: skip
        """같은 키의 동시 요청은 생성 작업 하나를 함께 기다린다. 앱 재시도가 GraphHopper 요청을 불리지 않게. client: (접속자, 종류) 슬롯."""
        task = state.inflight.get(key)
        if task is None:
            task = asyncio.create_task(_make_and_cache(state, key, make, cache_if, ttl_s))
            state.inflight[key] = task
            task.add_done_callback(lambda _: state.inflight.pop(key, None))
            if client is not None:
                active = state.limiter.active
                active[client] = active.get(client, 0) + 1

                def release(_):
                    left = active.get(client, 1) - 1
                    if left > 0:
                        active[client] = left
                    else:
                        active.pop(client, None)

                task.add_done_callback(release)
        return task

    async def _make_and_cache(state, key: tuple, make, cache_if: Callable[[Any], bool], ttl_s: float | None):
        result = await asyncio.wait_for(make(), timeout=settings.deadline_s)
        if cache_if(result):
            state.cache.put(key, result, ttl_s)
        return result

    return app


def main() -> None:
    import uvicorn

    settings = Settings.from_env()
    setup_logging()
    uvicorn.run(
        create_app(settings),
        host=settings.host,
        port=settings.port,
        access_log=False,
        limit_concurrency=settings.limit_concurrency,
        timeout_keep_alive=settings.keep_alive_s,
    )


setup_logging()
app = create_app()

if __name__ == "__main__":
    main()
