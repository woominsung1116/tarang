"""후보 생성 → 분석 → 채점 → 선택. 결과는 ARCHITECTURE.md 4.1 코스 JSON.

선택 규칙: 단계 조건 위반 정도(합계)가 적은 순, 같으면 짧은 순. 조건을 모두 만족하는 후보가 있으면
그것이 먼저 오고, 모자라면 위반이 적은 후보로 채운다. 위반이 있는 코스는 warnings에 쉬운 말로 알리고
dataNotes에 대체 선택임을 밝힌다. 쉬운 코스라고 조용히 주장하지 않는다.

warnings·dataNotes는 초보 운전자에게 그대로 보이는 문장이다. 데이터 출처 표기(레이어 출처, OSM)는 dataNotes에 섞지 않고
응답의 attributions에 따로 둔다(사용자 안내와 법적 표기를 앱이 따로 보여 줄 수 있게). 단계 기준 같은 기계용 내용은 코스의 debug에만
넣는다(앱은 모르는 필드를 무시한다, ARCHITECTURE.md 7장 16).
"""

import asyncio
import hashlib
import json
import logging
import math
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

import shapely

from .analysis import (
    LEFT_TURN_SIGNALIZED,
    LEFT_TURN_UNKNOWN,
    RIGHT_TURN,
    ROUNDABOUT,
    SCHOOL_ZONE,
    SIGNAL_RADIUS_M,
    U_TURN,
    Analysis,
    analyze,
    pick_waypoints,
    waypoint_candidates,
)
from .composer import Constraints, compose_loops, compose_nav_loops, distinct_loops
from .facilities import calming_hits, calming_near, course_hits
from .geo import SignalIndex, haversine, path_length, route_match
from .graphhopper import GraphHopperClient, RouteNotFound, UpstreamUnavailable
from .levels import (
    CALMING_COVERAGE_MIN,
    FACILITY_PREFS,
    LEVELS,
    MORE_THAN_LEVEL,
    MULTI_LANE_FILL_MIN,
    MULTI_LANE_FIRSTS,
    MULTI_LANE_MIN_M,
    MULTI_LANE_RANK,
    MULTI_LANE_ROUNDABOUT_RANK,
    PRACTICE_LEVEL,
    PRACTICE_RADIUS_M,
    PRACTICE_ZONE_LEVEL,
    PRACTICE_ZONE_MAX_M,
    PRACTICE_ZONE_MIN_LOOPS,
    QUIET_LEFT,
    SMALL_ROUNDABOUT_RANK,
    LevelSpec,
    Violation,
    user_message,
    violations,
)
from .navnet import NavNet
from .practice import lane_change_runs, lane_fill, ring_reach, roundabout_passes, roundabouts_near
from .practice_graph import SEARCH_RADIUS_M, build_chains, ways_near
from .roads import FAST_ROAD, MAJOR_ROAD, WIDE_ROAD, NationalWide, RoadLayer
from .zone_boundaries import BOUNDARY_ATTRIBUTION
from .zones import ESTIMATED, VERIFIED, ZoneLayer

log = logging.getLogger(__name__)

SCHEMA_VERSION = 1
DEFAULT_SEEDS = 24  # 번들 코스(build_demo_courses)와 같은 후보 수. 16이면 부산대 앞 3단계 딱 맞는 코스(s23)를 놓친다

NOTE_UNKNOWN_LEFT = "신호등 정보가 없는 좌회전은 어려운 쪽으로 보고 골랐어요"
NOTE_OSM = "도로 데이터 © OpenStreetMap contributors (ODbL)"
# 목표 경로(서버가 고른 코스가 아님)에 신호 정보 없는 좌회전이 있을 때만 붙인다(goal_course)
NOTE_GOAL_UNKNOWN_LEFT = "이 길의 신호 정보 없는 좌회전은 어려운 쪽으로 봤어요"
WARN_NAV_DIFFERS = "내비 안내가 코스와 다를 수 있어요 — 화면의 코스 선을 따라가 주세요"
# 경유지 2개로 이은 내비 경로와 코스의 일치도(geo.route_match)가 이 값 이상이어야 "코스대로 도는 코스".
# 코드 리뷰 실측: 경유지 3개 중 가운데를 빼면 순환의 40–45%, 고르게 1/3·2/3에 두어도 12–28%를 지름길로 건너뛴다
NAV_MIN_MATCH = 0.95
# 조건에 딱 맞는 코스는 내비 일치가 이 이상이면 경고(WARN_NAV_DIFFERS)와 함께 위반 있는 코스보다 먼저 준다. 앱 주행 화면에
# 코스 선과 차 위치가 지도로 보인다. 실측(21곳 1단계 구성 순환 37개): 일치 ≥ 0.80이면 내비가 덮지 못한 코스가 258–438m
# (블록 변 1–2개), 0.76–0.79는 428–857m, 0.70 미만은 최대 830m라 0.80에서 끊는다
NAV_FOLLOW_MIN = 0.8
NAV_MAX_PAIRS = 16  # 코스 하나에 시험하는 경유지 후보 쌍 상한
NAV_BATCH = 4  # 경유지 후보를 한 번에 시험하는 수
NAV_CHECK_FACTOR = 3  # 경유지를 확인하는 코스 수 상한 = 이 값 × count
# 자체 최단 경로(navnet)로 경유지 후보의 일치도를 먼저 예측하고 GraphHopper에는 예측 1위만 보낸다. 실측(21곳 × 1–3단계 986코스):
# 16쌍을 다 재면 내비가 따라가는 코스 335개, 예측 1위 + (미달이면) 예측 ≥ 0.9인 다음 4쌍만 재면 334개, 코스당 요청 12.3 → 1.1개
NAV_PREDICT_RETRY_MIN = 0.9
NAV_PREDICT_FIRST = 9  # 먼저 예측하는 경유지 후보 수(회전 기준 1 + analysis.FRACTION_PAIRS 8)
NAV_VERIFY_EXTRA = 4
# 예측 1위의 실측이 예측과 이보다 크게 다르면(도로 레이어와 GraphHopper 그래프가 어긋난 곳) 예측을 버리고 나머지 쌍을 원래 순서로 잰다
NAV_PREDICT_TOLERANCE = 0.1
# 예측용 도로망 반경 = 단계의 구역 반경(순환이 출발지에서 벗어나는 최대 거리, LevelSpec.zone_radius_m) + 이 여유
NAV_NET_MARGIN_M = 300
# 예측 일치도가 이보다 낮은 코스는 GraphHopper로 재지 않고 예측값을 그대로 쓴다(확인 코스 수 상한에도 세지 않는다). 실측(같은 986코스):
# 예측 최고값 < 0.7인 191코스 가운데 실측이 NAV_MIN_MATCH 이상이거나 조건 충족 + NAV_FOLLOW_MIN 이상인 코스는 0개(실측 최고 0.857)
NAV_PREDICT_SKIP = 0.7
NAV_SCAN_FACTOR = 8  # 예측까지 해 보는 코스 수 상한 = 이 값 × count(예측은 요청이 없지만 코스당 수 ms의 계산이다)
# 조건 기반 코스 구성(composer)을 쓰는 단계의 기본값(plan의 compose_levels가 None일 때). 서버는 설정 TARAANG_COMPOSE_LEVELS
# (server.Settings.compose_levels)를 plan에 넘긴다. 실측으로 좋아진 단계만(README 3장): 1단계(한적한 길 순환), 2·3단계(신호
# 좌회전을 넣은 내비 추종 순환)
COMPOSE_LEVELS = frozenset({1, 2, 3})
# 좌회전 벌점(초)의 기본값(plan의 left_penalty_s가 None일 때): 0(끔). 서버 설정 TARAANG_LEFT_PENALTY_S. 회전 비용을 아는 그래프
# (GraphHopper turn_costs 프로필)에서만 쓴다: 1단계 round_trip이 좌회전을 피하게 한다. 회전 비용이 없는 그래프는 요청을 거부한다
LEFT_PENALTY_S = 0.0
EASY_RANGE_M = (1000, 1700)  # 1단계에서 먼저 권하는 코스 길이
EASY_TURNS = 4  # 1단계에서 먼저 권하는 회전 수 상한(블록 한 바퀴 = 우회전 4번)
SAME_COURSE_MATCH = 0.8  # 두 코스의 경로 겹침(geo.route_match)이 이 이상이면 같은 코스로 보고 하나만 낸다
COMPOSED_SEED_BASE = 1000  # 구성한 순환의 seed(코스 id). round_trip seed(0–71)와 겹치지 않는다
COMPOSED_WIDE_SEED_BASE = 1500  # 다시 찾기(wide)로 구성한 순환의 seed
COMPOSED_ZONE_SEED_BASE = 2000  # 2단계 연습 구역(Features.practice_zones)에서 구성한 순환의 seed
# 1단계 연습 장소에서 시작하는 후보(Features.practice_place_courses, README 3장 "연습 장소에서 시작하는 후보"): 요청 좌표 직선
# PLACE_START_RADIUS_M 안의 연습 장소(평면·닫히지 않음·들어가는 자리 있음) 가까운 순 PLACE_START_TRIES곳마다 들어가는 자리를 중심으로
# 1단계 구성기를 한 번 돌려(_composed) 조건 충족 순환 중 가장 앞 1개를 후보로 둔다. 순환 시작 교차로는 들어가는 자리 PLACE_START_MAX_M
# 안이어야 한다(장소에서 시작하는 코스). 요청 좌표 → 시작점 길은 코스 밖이고(내비가 안내), 연습 장소 접근 검사(level1_approach)로 본다
PLACE_START_RADIUS_M = 3000  # 연습 장소 접근 반경(places.RADIUS_M)과 같다
PLACE_START_TRIES = 2
PLACE_START_MAX_M = 200
# 코스는 들어가는 자리에서 시작해 들어가는 자리로 돌아온다(join_routes): 순환 시작 교차로가 이보다 멀면 들어가는 자리 → 시작 교차로,
# 시작 교차로 → 들어가는 자리 연결(1단계 모델, 경로 요청 2개)을 앞뒤에 붙이고 이은 코스 전체로 회전·1단계 조건을 다시 센다
PLACE_ENTRY_SNAP_M = 30
PLACE_LOOP_TRIES = 2  # 장소마다 이어 보는 순환 수(앞 순환이 연결 뒤 위반이면 다음 순환)
PLACE_SEED_BASE = 3000  # 장소 i의 구성 순환 seed = PLACE_SEED_BASE + i × PLACE_SEED_STEP + (순환 번호 × 2 + 간격 번호)
PLACE_SEED_STEP = 500
# 사용자 문장(60자 이하). 이름이 길면 이름 없이. 이름은 자르지 않는다: 자르면 다른 주차장 이름이 될 수 있다
PLACE_START_WARNINGS = ("{name}에서 먼저 천천히 연습한 뒤 출발해요", "주차장에서 먼저 천천히 연습한 뒤 출발해요")
# 장소에 주차장 안 통로 순환(Place.aisle_path)이 있으면 코스 경로 맨 앞에 붙이고(들어가는 자리 → 통로 한 바퀴 → 들어가는 자리 →
# 시작점까지 연결 → 1단계 순환) 이 문장을 쓴다
PLACE_AISLE_WARNINGS = ("{name}에서 표시된 길로 안을 한 바퀴 천천히 돈 뒤 출발해요", "주차장에서 표시된 길로 안을 한 바퀴 천천히 돈 뒤 출발해요")
PLACE_START_WARNING_MAX = 60


def place_start_warning(name: str, aisle: bool = False) -> str:
    """연습 장소에서 시작하는 코스의 사용자 문장 한 줄(PLACE_START_WARNING_MAX자 이하, 앞 꼴부터). aisle: 통로 순환을 붙인 코스."""
    forms = PLACE_AISLE_WARNINGS if aisle else PLACE_START_WARNINGS
    return next(t.format(name=name) for t in forms if len(t.format(name=name)) <= PLACE_START_WARNING_MAX)


def aisle_prefix(c: "Candidate") -> tuple[list[list[float]], float]:
    """통로 순환을 붙인 장소 코스의 경로 앞부분(들어가는 자리 → 통로 한 바퀴 → 들어가는 자리)과 그 길이. 없으면 ([], 0)."""
    aisle = c.features.get("aisle")
    if not aisle:
        return [], 0.0
    return list(aisle["path"]), float(aisle["lengthM"])


# 구성한 순환을 GraphHopper로 확정할 때 경유지 간격. 100m는 촘촘해 지름길을 막고, 200m는 일방통행·도로 레이어와 GraphHopper 그래프의
# 작은 어긋남을 덜 탄다. 실측(21곳) 엄격 충족 출발지 100m 12곳·200m 11곳, 둘 다 쓰면 13곳이라 앞 간격으로 조건에 맞게 확정하지 못한 순환만 다음 간격으로 다시 보낸다
COMPOSE_SPACINGS_M = (100, 200)
# 확정 순서: 순환을 COMPOSE_WAVE개씩, 먼저 200m 간격(구간 수가 절반이라 GraphHopper 일이 절반)으로 보내고 따라가지 못한 순환만
# 100m로 다시 보낸다. 조건에 맞는 순환이 고를 개수만큼 모이면 멈춘다. 순환은 자체 최단 경로로 예측한 내비 일치도가 높은 것부터
COMPOSE_WAVE = 6
# 구성 범위(1단계 실측, README 3장): 순환 길이 하한은 목표의 이 비율(1단계 700m: 블록 한 바퀴. round_trip 코스의 하한 0.5배보다 짧다),
# 시작 교차로는 요청 좌표에서 이 거리 안(반경 1km를 넘기지 않는다)
COMPOSE_MIN_SHARE = 0.35
COMPOSE_START_MAX_M = 1000
COMPOSE_SEARCH_LIMIT = 24  # 깊이 우선 탐색(compose_loops)으로 찾는 순환 수. 내비 일치 예측에 순환당 수 ms가 든다
COMPOSE_MAX_ROUTES = 24  # 확정 요청 상한(생성 1건). 주엽 1단계: 상한이 없으면 따라가지 못할 순환 36개를 72요청으로 모두 확정하고 다 버렸다
# 설계한 순환으로 조건에 맞는 후보가 이만큼 모이면 깊이 우선 탐색을 하지 않는다(앱 기본 count 3. 서버는 5개를 만들지만 탐색 계산이 크다)
COMPOSE_ENOUGH = 3
COMPOSE_NAV_STARTS = 12
COMPOSE_NAV_FIRSTS = 24  # 그 시작 교차로마다 보는 W1 후보 수
# 1단계 다시 찾기(내비 확인 뒤 1위가 "조건 충족 + 내비가 따라감"이 아닐 때만): (시작 교차로 수, W1 후보 수). 실측: 잠실·삼산·영통이
# 이 넓이에서 내비 일치 1.0인 순환을 찾는다((24, 24)는 삼산, (12, 60)은 영통·삼산을 놓친다)
COMPOSE_WIDE_NAV = (24, 60)
# 2·3단계 구성(신호 좌회전을 넣은 내비 추종 순환): 도로 그래프 반경, 시작 교차로 거리 상한·수, W1 후보 수
COMPOSE_WIDE_RADIUS_M = 1500
COMPOSE_WIDE_START_MAX_M = 600
COMPOSE_WIDE_STARTS = 4
COMPOSE_WIDE_FIRSTS = 24  # 내비가 따라가는 순환(compose_nav_loops)을 찾는 시작 교차로 수
COMPOSE_PREDICT_PAIRS = 9  # 순환 순서를 정할 때 예측하는 경유지 후보 수(3등분 + analysis.FRACTION_PAIRS)
# 확정 경로가 구성한 순환을 따라갔는지: 길이 차이가 이 비율 이하이고, 경로 겹침(geo.route_match, 25m 안)이 COMPOSE_MIN_MATCH 이상.
# 길이만 보면 엉뚱한 곳의 같은 길이 경로도 통과한다
COMPOSE_LENGTH_TOLERANCE = 0.25
COMPOSE_MIN_MATCH = 0.8
START_NOTE_M = 100  # 구성한 순환이 요청 좌표에서 이보다 먼 곳에서 시작하면 코스 경고로 알린다
COMPOSE_TIMEOUT_S = 1.5  # 구성한 순환 확정 요청 전체 상한(응답 마감 6초 안에 내비 확인 시간을 남긴다)
# 한적한 길을 고르게 하는 맞춤 모델 덧붙임(큰길 강한 감점). 구성한 순환 확정에만 쓴다
QUIET_PRIORITY = [
    {"if": "road_class == PRIMARY || road_class == SECONDARY || road_class == TERTIARY", "multiply_by": "0.05"},
    {"if": "lanes >= 3", "multiply_by": "0.1"},
]
# 레이어는 있는데 이 지역에 자료가 없거나 모자랄 때(한국 전체 레이어에서 부산 밖은 공공 신호·노드링크가 없다)
NOTE_NO_SIGNALS = "이 지역은 신호등 정보가 없어 좌회전을 모두 신호 정보 없는 쪽으로 봤어요"
NOTE_ROAD_SPEED_SPARSE = "이 지역은 도로 제한속도 정보가 부족해요"
SIGNAL_CHECK_M = 1500  # 출발지에서 이 반경 안에 신호 점이 하나도 없으면 NOTE_NO_SIGNALS
# 경로 길이 중 관측 제한속도(OSM·표준노드링크)가 있는 비율이 이보다 낮으면 NOTE_ROAD_SPEED_SPARSE.
# 부산대 앞 번들 코스(금정구, 노드링크 결합)는 0.44 안팎이고, 노드링크가 없는 곳은 OSM maxspeed 채움률(전국 길이 기준 약 9%)만 남는다
ROAD_SPEED_MIN_SHARE = 0.3
NOTE_SCHOOL_ESTIMATE = "어린이보호구역은 학교·유치원 등 시설 주변 {m}m로 어림한 범위예요"


MAX_COUNT = 5  # API count 상한(ARCHITECTURE.md 4.2). 서버는 이만큼 만들어 두고 count로 자른다


# 동기 계산(도로 그래프 만들기, 순환 구성, 내비 경로 예측, 경로 분석)은 이 스레드 하나에서 돈다. async 함수 안에서 바로 돌리면
# 그동안 이벤트 루프가 멈춰 /healthz·/tiles 응답까지 밀린다(실측: 생성 중 /healthz 최대 917ms). 스레드가 하나라 계산끼리는
# 차례로 돈다(공유 캐시를 동시에 고치지 않는다. 도로 타일 캐시는 이벤트 루프 쪽 조회와 겹칠 수 있어 따로 잠근다: roads.TiledRoadLayer)
_CPU = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tarang-cpu")


async def _cpu(fn, *args):
    """동기 계산 fn(*args)를 계산 스레드에서 돌리고 결과를 기다린다."""
    return await asyncio.get_running_loop().run_in_executor(_CPU, fn, *args)


@dataclass(frozen=True)
class Layers:
    """코스를 만들 때 읽는 데이터 레이어 묶음. 서버는 기동 때 server.LAYERS 표로 한 번 채워 모든 경로(/v1/courses, /v1/goal-course,
    /v1/route-skills, 데우기)에 같은 묶음을 넘긴다. None은 "그 레이어 없음"(그 기능을 쓰지 않는다)."""

    signals: SignalIndex = field(default_factory=lambda: SignalIndex([]))  # 신호(+ 공공 신호등·신호 교차로 점)
    zones: ZoneLayer | None = None  # 보호구역·사고다발지역 원 어림(+ 실제 경계면 zone_boundaries.BoundedZoneLayer)
    roads: RoadLayer | None = None  # 차로 수·제한속도(코스 선택)
    turn_rules: Any = None  # 금지 회전(facilities.TurnRules): 확인된 금지 회전을 하는 코스를 내지 않는다(prohibited_turn)
    facilities: Any = None  # 시설(facilities.FacilityStore): 코스 선택 필드 facilities, 시설 순위 보탬
    speed_roads: Any = None  # 제한속도(speedLimits)에만 쓰는 도로 레이어. None이면 roads
    practice_zones: Any = None  # 2단계 연습 구역 표(practice.PracticeZones, data/practice_zones_korea.json). Features.practice_zones가 쓴다
    # 1단계 연습 장소(places.PracticePlaces, data/practice_places_korea.json): GET /v1/practice-places, Features.practice_place_courses
    practice_places: Any = None


@dataclass(frozen=True)
class Features:
    """동작 스위치 묶음(레이어가 아닌 설정). 기본값이 서버 기본값과 같다(server.features_of가 설정에서 만든다)."""

    nav_follow: bool = True  # 내비 일치도를 재서 고르고 경고한다(끄면 타랑이 길 안내를 직접 하는 흐름)
    compose_levels: frozenset[int] = COMPOSE_LEVELS  # 조건 기반 구성(composer)을 쓰는 단계
    left_penalty_s: float = LEFT_PENALTY_S  # 1단계 round_trip 좌회전 벌점(초)
    speed_limits: bool = True  # 코스에 선택 필드 speedLimits를 싣는다
    facility_ranking: bool = False  # 시설 순위 보탬(facility_ranker, 1·2단계). 시설 레이어가 있어야 뜻이 있다
    # 연습 길 유형(README 3장 "연습 길 유형", 모두 기본 끔. 끄면 응답이 켜기 전과 바이트까지 같다)
    multi_lane_practice: bool = False  # F: 3단계 편도 2차로 차선 변경 구간(도로 레이어가 있어야 뜻이 있다)
    roundabout_practice: bool = False  # K: 3단계 소형 회전교차로 통과 순환(시설 레이어 roundabouts + 도로 레이어)
    practice_zones: bool = False  # D: 2단계 조건 충족 후보가 없을 때 가까운 연습 구역에서 구성(Layers.practice_zones)
    practice_place_courses: bool = False  # 1단계 연습 장소에서 시작하는 후보(place_start_candidates, Layers.practice_places)
    # 1단계 큰길(편도 3차로 이상) 판정에 전국 차로 레이어(Layers.speed_roads = roads_korea_v3)도 쓴다(level1_layers, roads.NationalWide)
    wide_road_national: bool = False


class NoCourse(Exception):
    pass


class AnalysisFailed(Exception):
    """GraphHopper 응답은 형식 검사를 통과했는데 우리 분석이 실패했다(우리 버그). 서버는 500 INTERNAL로 답한다."""


@dataclass(frozen=True)
class Candidate:
    seed: int
    analysis: Analysis
    violations: list[Violation]
    # 구성한 순환(composer)만: 시작·끝 교차로와 요청 좌표에서의 직선거리. 코스는 거기서 시작해 거기서 끝난다(destination)
    start: tuple[float, float] | None = None
    start_offset_m: float = 0.0
    chords: int = 0  # 구성한 순환의 지름길 수(composer.Loop.chords). 적을수록 경유지 2개 내비가 순환을 따라가기 쉽다
    via: tuple = ()  # 내비가 따라가게 설계한 순환의 경유지 후보 쌍들(composer.Loop.via). 내비 확인에서 먼저 시험한다
    # 순위 키(RANK_KEYS)가 쓰는 미리 잰 값(선택 스위치를 켰을 때만 채운다. 없는 키는 순서를 바꾸지 않는 값으로 읽는다):
    # "facility" 시설 순위 보탬(facility_ranker): (알려진 위험 시설 규칙에 걸린 수, 감속 시설 선호를 못 채웠으면 1)
    features: dict[str, Any] = field(default_factory=dict)
    # 확정한 GraphHopper 경로 응답(장소 시작 후보만 _composed(keep_raw=True)에서 채운다: 들어가는 자리 연결과 이어 다시 분석, join_routes)
    raw: Any = field(default=None, repr=False, compare=False)

    @property
    def penalty(self) -> int:
        return sum(v.amount for v in self.violations)


def score(spec: LevelSpec, seed: int, analysis: Analysis) -> Candidate:
    stretches = analysis.road.stretches if analysis.road is not None else None
    return Candidate(seed, analysis, violations(spec, analysis.skill_counts, stretches, analysis.quiet_lefts))


def school_entries(c: Candidate) -> int:
    return c.analysis.skill_counts.get(SCHOOL_ZONE, 0)


# 조건에 딱 맞는 코스가 없을 때 대체 코스를 고르는 위반 가중치(초보에게 위험한 정도). 없는 종류는 1.
# 유턴·큰길과 만나는 비보호 좌회전·회전교차로(한 번의 조작이 어렵다) 4 > 큰길 구간(빠르고 넓은 길을 달린다) 2 >
# 신호 좌회전 초과·한적한 좌회전 초과·하한 부족(신호 좌회전, 3단계의 2단계에 없는 기술)·기술 수 부족 1.
# 근거: 광주 상무 1단계에서 유턴 등을 무조건 먼저 피하는 순서(이전 규칙)는
# 유턴 1 + 넓은 길 1구간(가중 6) 대신 신호 좌회전 5곳 + 넓은 길 2구간(가중 7)을 골랐다. 좌회전 3번 더와 큰길 1구간 더가 유턴 1번보다 가볍지 않다
FALLBACK_WEIGHTS = {U_TURN: 4, LEFT_TURN_UNKNOWN: 4, ROUNDABOUT: 4, MAJOR_ROAD: 2, WIDE_ROAD: 2, FAST_ROAD: 2}


def rank_violations(c: Candidate) -> list[Violation]:
    """순위·고르기에 쓰는 위반: 코스 위반 + 시작점까지 가는 길의 1단계 위반(연습 장소에서 시작하는 후보만, features["approachViolations"]).
    응답의 violations·문장은 코스 기준 그대로다(course_json은 c.violations만 쓴다). 그 밖의 후보는 c.violations 그대로(같은 객체)."""
    extra = c.features.get("approachViolations")
    return c.violations + extra if extra else c.violations


def fallback_cost(c: Candidate) -> int:
    """위반을 가중치로 더한 값. 조건에 딱 맞는 코스는 0이라 늘 먼저다."""
    return sum(FALLBACK_WEIGHTS.get(v.skill, 1) * v.amount for v in rank_violations(c))


def missing_focus(c: Candidate, focus: frozenset[str]) -> int:
    return sum(1 for skill in focus if not c.analysis.skill_counts.get(skill))


def min_shortage(c: Candidate, spec: LevelSpec) -> int:
    """단계가 기술마다 요구하는 횟수(spec.min_counts)에서 모자란 합계. 3단계의 min_counts는 2단계 조건(levels.L2_REQUIRED)이라,
    0이면 2단계 조건을 채운 코스다."""
    return sum(max(need - c.analysis.skill_counts.get(skill, 0), 0) for skill, need in spec.min_counts.items())


def _turns(c: Candidate) -> int:
    return sum(1 for m in c.analysis.maneuvers if m.skill != SCHOOL_ZONE)


def _lefts(c: Candidate) -> int:
    return c.analysis.skill_counts.get(LEFT_TURN_UNKNOWN, 0) + c.analysis.skill_counts.get(LEFT_TURN_SIGNALIZED, 0)


def _big_road(c: Candidate) -> bool:
    road = c.analysis.road
    return road is not None and any(road.stretches.get(k, 0) for k in (WIDE_ROAD, MAJOR_ROAD))


# 순위 키 표: 이름 → (후보, 단계, focus) → 비교 값(작을수록 먼저). 단계마다 쓰는 키와 순서는 levels.LevelSpec.rank_keys 한 곳에 있다
RANK_KEYS: dict[str, Any] = {
    "fallback_cost": lambda c, spec, focus: fallback_cost(c),
    "penalty": lambda c, spec, focus: sum(v.amount for v in rank_violations(c)),
    "missing_focus": lambda c, spec, focus: missing_focus(c, focus),
    # 3단계: 벗어난 정도(가중 위반·위반 합계)가 같으면 2단계 조건(신호 좌회전 하한)을 채운 코스 → 덜 모자란 코스. 신호 좌회전 1 +
    # 유턴(벗어남 1)이 신호 좌회전 2(벗어남 1)를 앞서면 대체 코스가 2단계보다 쉬워 보인다(2026-12-02 운영 UX 스튜디오).
    # 그다음 큰길 구간(편도 3차로 이상·제한속도 모르는 간선)이 든 코스 → 나머지. 신호 좌회전이 있으면 큰길 여부를 보지 않는다
    "min_shortage": lambda c, spec, focus: min_shortage(c, spec),
    "no_big_road": lambda c, spec, focus: 0 if c.analysis.skill_counts.get(LEFT_TURN_SIGNALIZED) or _big_road(c) else 1,
    # 1단계: 어린이보호구역을 지나지 않는 코스가 먼저(21곳 실측: 강남역 1위만 바뀌고 나빠진 곳 없음) → 좌회전이 적은 코스
    # → 회전 EASY_TURNS(4)곳 이하인 단순한 순환(우회전만으로 도는 블록 한 바퀴가 1단계에 가장 맞다) → EASY_RANGE_M(1.0–1.7km) → 회전이 적은 코스
    # 연습 장소에서 시작하는 후보는 위반이 같으면 지금 위치 코스 뒤(levels.RANK_L1). 끄면 모두 False
    "place_start": lambda c, spec, focus: "practicePlace" in c.features,
    "school_any": lambda c, spec, focus: school_entries(c) > 0,
    "lefts": lambda c, spec, focus: _lefts(c),
    "many_turns": lambda c, spec, focus: _turns(c) > EASY_TURNS,
    "outside_easy_range": lambda c, spec, focus: not EASY_RANGE_M[0] <= c.analysis.distance_m <= EASY_RANGE_M[1],
    "turns": lambda c, spec, focus: _turns(c),
    # 시설 순위 보탬(1·2단계, 켰을 때만 값이 있다): 회전 난이도 다음, 길이 선호 앞(README 3장 "시설 순위 보탬")
    "facility": lambda c, spec, focus: c.features.get("facility", (0, 0)),
    # 연습 길 유형(3단계, 켰을 때만 단계 키에 들어간다: levels.MULTI_LANE_RANK 등). 값은 plan이 features에 미리 잰다
    "lane_change": lambda c, spec, focus: 0 if c.features.get("laneChangeM", 0) >= MULTI_LANE_MIN_M else 1,
    "small_roundabout": lambda c, spec, focus: 0 if c.features.get("smallRoundabouts", 0) else 1,
    "multi_lane_roundabout": lambda c, spec, focus: 1 if c.features.get("multiLaneRoundabouts", 0) else 0,
    "outside_target": lambda c, spec, focus: not spec.distance_ok(c.analysis.distance_m),
    "school_entries": lambda c, spec, focus: school_entries(c),
    # 같으면 지름길 없는 순환이 먼저(실측 구성 순환 46개: 지름길 0개 내비 일치 평균 0.80·0.80 이상 8/17, 2개 이상 0.72·6/28),
    # 그다음 요청 좌표에서 가까운 코스
    "chords": lambda c, spec, focus: c.chords,
    "start_offset": lambda c, spec, focus: round(c.start_offset_m / 100),
    "distance": lambda c, spec, focus: c.analysis.distance_m,
    "seed": lambda c, spec, focus: c.seed,
}


def select(spec: LevelSpec, candidates: list[Candidate], count: int, focus: frozenset[str] = frozenset()) -> list[Candidate]:
    """거리 이상치와 중복 경로를 빼고 단계의 순위 키(spec.rank_keys, 이름 → RANK_KEYS) 순으로 count개. 키는 늘 가중 위반
    (fallback_cost) → 위반 합계 → 빠진 focus 기술 수로 시작해 조건에 딱 맞는 코스(위반 0)가 늘 먼저다.

    focus(목표 경로에서 뽑은 기술)는 단계 조건 다음 기준이다. 단계 조건을 넘어서 고르지 않는다."""
    seen = set()
    pool = []
    for c in candidates:
        # 구성한 순환은 블록 한 바퀴(목표의 COMPOSE_MIN_SHARE배)부터 받는다
        composed_ok = c.start is not None and COMPOSE_MIN_SHARE * spec.target_m <= c.analysis.distance_m <= 1.5 * spec.target_m
        if not (spec.distance_ok(c.analysis.distance_m) or composed_ok):
            continue
        # seed가 달라도 같은 경로가 나오는 일이 잦다(같은 경로면 id 해시도 같다)
        key = (path_hash(c.analysis.path), tuple(m.skill for m in c.analysis.maneuvers))
        if key in seen:
            continue
        seen.add(key)
        pool.append(c)
    keys = [RANK_KEYS[k] for k in spec.rank_keys]
    pool.sort(key=lambda c: tuple(k(c, spec, focus) for k in keys))
    return pool[:count]


def route_warnings(a: Analysis) -> list[str]:
    """경로 자체에 대한 경고(단계와 무관): 신호등 정보 없는 좌회전, 어린이보호구역."""
    out = []
    quiet = a.quiet_lefts
    unknown_left = a.skill_counts.get(LEFT_TURN_UNKNOWN, 0) - quiet
    if unknown_left:
        out.append(f"신호등 정보가 없는 좌회전 {unknown_left}곳 — 출발 전에 지도에서 확인해 주세요")
    if quiet:
        out.append(f"한적한 길의 신호 없는 좌회전 {quiet}곳 — 마주 오는 차를 보고 천천히 도세요")
    school = [m for m in a.maneuvers if m.skill == SCHOOL_ZONE]
    if school:
        where = "어린이보호구역을" if len(school) == 1 else f"어린이보호구역 {len(school)}곳을"
        kmh = min(m.speed_limit_kmh or 30 for m in school)
        out.append(f"{where} 지나요 — 시속 {kmh} 이하로 천천히")
    return out


def course_warnings(c: Candidate) -> list[str]:
    """신호등 정보 없는 좌회전은 단계가 허용해도 항상 맨 앞에 알린다. 다음은 어린이보호구역, 나머지는 단계 조건에서 벗어난 점."""
    return route_warnings(c.analysis) + [m for m in map(user_message, c.violations) if m]


def course_title(a: Analysis, level: int) -> str:
    """주로 달리는 도로 이름 1–2개 + 코스 성격. 예: '금강로·부산대학로 우회전 순환'.

    성격은 단계 말을 넘지 않는다: "회전 기술 조합"은 3단계 이상 말이라, 1·2단계 대체 코스에 유턴·회전교차로가 들어도
    쓰지 않는다(1단계는 단계 이름 "출발·정지 연습", 2단계는 좌회전 기준 이름). 단계 조건에서 벗어난 점은 경고가 알린다."""
    streets = [s for s, _ in sorted(a.street_lengths.items(), key=lambda kv: -kv[1])][:2]
    counts = a.skill_counts
    if (counts.get(U_TURN) or counts.get(ROUNDABOUT)) and level == 1:
        kind = "출발·정지 연습"
    elif (counts.get(U_TURN) or counts.get(ROUNDABOUT)) and level >= 3:
        kind = "회전 기술 조합"
    elif counts.get(LEFT_TURN_UNKNOWN):
        kind = "좌·우회전 순환"
    elif counts.get(LEFT_TURN_SIGNALIZED, 0) >= 2:
        kind = "신호 좌회전 연습"
    elif counts.get(LEFT_TURN_SIGNALIZED):
        kind = "좌·우회전 순환"
    elif counts.get(RIGHT_TURN):
        kind = "우회전 순환"
    else:
        kind = "직진 순환"
    return f"{'·'.join(streets)} {kind}" if streets else f"근처 {kind}"


def maneuvers_json(a: Analysis) -> list[dict[str, Any]]:
    return [
        {
            "index": i,
            "skill": m.skill,
            "street": m.street,
            "lat": m.lat,
            "lon": m.lon,
            "distanceFromStartM": m.distance_from_start_m,
            "confidence": m.confidence,
        }
        for i, m in enumerate(a.maneuvers)
    ]


def path_hash(path: list[list[float]]) -> str:
    """경로 지문 8자리. 같은 출발지·단계·seed라도 데이터·엔진이 바뀌어 경로가 달라지면 id가 바뀐다(ARCHITECTURE.md 4.1)."""
    rounded = [[round(lat, 5), round(lon, 5)] for lat, lon in path]
    return hashlib.sha1(json.dumps(rounded, separators=(",", ":")).encode()).hexdigest()[:8]


def course_json(
    c: Candidate, level: int, lat: float, lon: float, waypoints: list[list[float]], nav_match: float | None, start_warning: str | None = None
) -> dict[str, Any]:
    a = c.analysis
    warnings = course_warnings(c)
    if c.start_offset_m > START_NOTE_M:
        # 시작점까지 누가 안내하는지는 말하지 않는다: 앱의 기본 시작 방식은 차량 내비에 코스를 보내지 않는다. 직선거리라 늘 "약",
        # 1km가 넘으면(2단계 연습 구역은 10km까지) km 한 자리
        m = c.start_offset_m
        away = f"{m / 1000:.1f}km" if m > 1000 else f"{round(m, -1):.0f}m"
        warnings.append(f"코스는 지금 위치에서 약 {away} 떨어진 곳에서 시작해요")
    if start_warning:
        warnings.append(start_warning)  # 시작점까지 가는 길의 1단계 검사(연습 구역 코스, plan)
    place = c.features.get("practicePlace")
    if place is not None:
        warnings.append(place_start_warning(place["name"], "aisle" in c.features))  # 이름은 레이어가 거른 값(places._place: 60자, 서식 문자 뺌)
    if nav_match is not None and nav_match < NAV_MIN_MATCH:
        warnings.append(WARN_NAV_DIFFERS)
    # 통로 순환(장소 코스만): 경로 앞에 붙이고 진행 거리를 그만큼 민다. 거리 범위·순위는 도로 순환(a)로 판정했고 통로 길이는 debug에 둔다
    prefix, offset = aisle_prefix(c)
    maneuvers = maneuvers_json(a)
    if prefix:
        for m in maneuvers:
            m["distanceFromStartM"] = round(m["distanceFromStartM"] + offset, 1)
    return {
        "id": f"L{level}-{lat:.4f}-{lon:.4f}-s{c.seed}-{path_hash(a.path)}",
        "level": level,
        "title": course_title(a, level),
        "distanceM": a.distance_m + round(offset),
        # 4.1 선택 필드(내비 목적지). 구성한 순환은 요청 좌표가 아니라 순환의 시작점에서 끝난다
        **({"destination": {"lat": c.start[0], "lon": c.start[1]}} if c.start is not None else {}),
        "path": [*prefix, *a.path[1:]] if prefix else a.path,
        "waypoints": waypoints,
        "maneuvers": maneuvers,
        "skillCounts": dict(sorted(a.skill_counts.items())),
        "warnings": warnings,
        "debug": {
            "seed": c.seed,
            **({"composed": {"startOffsetM": round(c.start_offset_m)}} if c.start is not None else {}),
            "penalty": c.penalty,
            "violations": [v.as_debug() for v in c.violations],
            "navMatch": nav_match,
            **({"road": a.road.as_debug()} if a.road is not None else {}),
            **({"practice": practice} if (practice := practice_debug(c)) else {}),
            # 연습 장소에서 시작하는 코스: 장소 id, 들어가는 자리가 OSM 입구였는지, 시작점까지 길의 1단계 위반(순위에만 쓴다), 통로·도로 길이
            **({"practicePlace": {"id": place["id"], "entrance": place["entrance"],
                                  "approachViolations": [v.as_debug() for v in c.features.get("approachViolations", [])],
                                  **({"aisleM": c.features["aisle"]["lengthM"], "roadM": a.distance_m} if "aisle" in c.features else {}),
                                  **({"entryLink": c.features["entryLink"]} if "entryLink" in c.features else {})}}
               if place else {}),
        },
    }


def practice_debug(c: Candidate) -> dict[str, Any] | None:
    """연습 길 유형 값(켰을 때만 PracticeSetup.tag가 매긴다): 편도 2차로 구간 [{fromM, toM}], 지나는 소형·다차로 회전교차로 수.
    maneuver를 새로 만들지 않고 debug에만 둔다(차선 변경은 응답 계약의 기술 목록에 없다). 값이 없으면 None."""
    f = c.features
    out = {
        **({"laneChange": [{"fromM": a, "toM": b} for a, b in f["laneChange"]]} if "laneChange" in f else {}),
        **({"smallRoundabouts": f["smallRoundabouts"]} if "smallRoundabouts" in f else {}),
        **({"multiLaneRoundabouts": f["multiLaneRoundabouts"]} if "multiLaneRoundabouts" in f else {}),
    }
    return out or None


SPEED_LIMITS_MAX = 60  # 코스 speedLimits 구간 수 상한. 넘으면 짧은 조각을 더 크게 묶는다
SPEED_PIECE_MIN_M = 30  # 이보다 짧은 조각은 이웃 구간에 붙인다(교차로 안에서 잠깐 다른 way에 붙는 표본 등)
SPEED_SOURCES = {2: "observed", 1: "estimated"}  # roads.SPEED_OBSERVED·SPEED_ESTIMATED → 계약 값
SPEED_MIN_PLAUSIBLE_KMH = 20  # 이보다 낮은 값(표준노드링크에 10km/h인 이면도로가 섞여 있다)은 믿지 않고 모름으로 둔다
# 어린이보호구역 구간. 시설 중심 원 어림이고, 보호구역 경계 레이어(TARAANG_ZONE_BOUNDARIES_FILE)를 켜면 실제 경계 안 구간도 이 값이다:
# 앱(CourseJson.speedLimitSpans)은 모르는 source를 estimated로 읽어 보호구역 속도 안내(ZONE_ESTIMATED만 본다)를 잃는다.
# 계약(ARCHITECTURE.md 4.1)에 "zone"이 추가되면 실제 경계 구간(BoundaryLayer.school_limits)을 "zone"으로 바꾼다
SPEED_ZONE = "zone_estimated"
REAL_ZONE = "real_zone"  # speed_limits 안에서만 쓰는 표시(실제 경계 안 구역 표본). 응답에는 나가지 않는다


def speed_limits(path: list[list[float]], roads, zones: ZoneLayer | None) -> list[dict[str, Any]] | None:
    """코스의 구간별 제한속도(4.1 선택 필드 speedLimits): [{"fromM", "toM", "kmh", "source"}], 진행 거리 오름차순·겹침 없음.
    모르는 구간은 뺀다(코스 전체를 덮지 않는다). 하나도 모르면 None(필드를 싣지 않는다).

    source: observed(도로 타일의 관측값: OSM maxspeed·표준노드링크), estimated(5030 어림값: 이면도로 30·간선 50 등),
    zone_estimated(어린이보호구역 안: 관측값이 더 낮지 않으면 구역 제한속도. 구역 범위는 zones.school_limits가 답한다: 원 어림,
    경계 레이어를 켜면 SCHOOL_ZONE 진입과 같은 규칙). 경로는 roads.SAMPLE_M(10m) 간격 표본으로 way에
    붙인다(분석의 큰길·빠른 길 판정과 같은 매칭). 같은 값이 이어지면 합치고 SPEED_PIECE_MIN_M보다 짧은 조각은 이웃에 붙인다."""
    from .roads import SAMPLE_M

    total = path_length(path)
    if total < SAMPLE_M:
        return None
    # 레이어가 이 조회를 모르면(도로 속성만 주는 다른 구현 등) 그 근거 없이 만든다
    road_samples = getattr(roads, "speed_samples", None)
    zone_limits = getattr(zones, "zone_limits", None)
    if road_samples is not None:
        kmh, source = road_samples(path)
        kmh, source, n = [int(v) for v in kmh], [SPEED_SOURCES.get(int(v)) for v in source], len(kmh)
        source = [s if k >= SPEED_MIN_PLAUSIBLE_KMH else None for k, s in zip(kmh, source)]
    else:
        n = len(range(SAMPLE_M // 2, int(math.ceil(total)), SAMPLE_M))
        kmh, source = [0] * n, [None] * n
    if n == 0:
        return None
    if zone_limits is not None:
        mids = [SAMPLE_M / 2 + SAMPLE_M * i for i in range(n)]
        zone_kmh_at, real_at = zone_limits(path, mids)
        real = [False] * n
        for i, zone_kmh in enumerate(zone_kmh_at):
            zone_kmh = int(zone_kmh)
            # 관측값이 구역 값 이하면 관측값을 둔다(더 확실한 근거)
            if zone_kmh and not (source[i] == "observed" and kmh[i] <= zone_kmh):
                kmh[i], source[i], real[i] = zone_kmh, SPEED_ZONE, bool(real_at[i])
    else:
        real = [False] * n
    # 실제 경계 안 구역 표본은 (kmh, source, REAL_ZONE): 짧아도 이웃에 붙이지 않고(SCHOOL_ZONE 진입이 가리키는 곳과 같게), 이웃을
    # 메우는 값으로도 쓰지 않는다(구역이 경계 밖으로 번지지 않게). 원 어림만 있으면(경계 레이어 꺼짐) 이 표시가 없어 예전과 같다
    values = [((k, s, REAL_ZONE) if r else (k, s)) if s is not None and k > 0 else None for k, s, r in zip(kmh, source, real)]
    minimum = SPEED_PIECE_MIN_M
    runs = _merge_runs(values, minimum // SAMPLE_M)
    # 조각 길이 기준이 표본 수를 넘으면 더 키워도 결과가 같다(모든 조각이 이미 짧다). 그래도 넘치면(값 구간이 모름 틈으로
    # 갈려 서로 붙지 못할 때) 모름을 값으로 메우지 않고 가장 짧은 값 구간부터 모름으로 돌려 상한을 지킨다. 상한을 맞출 때는 짧은 실제
    # 경계 조각도 지키지 않는다(이웃 값으로 바뀐다. 경계 값이 이웃으로 번지지는 않는다)
    while _known_runs(runs) > SPEED_LIMITS_MAX and minimum // SAMPLE_M <= n:
        minimum *= 2
        runs = _merge_runs(values, minimum // SAMPLE_M, keep_real_zone=False)
    if _known_runs(runs) > SPEED_LIMITS_MAX:
        runs = _drop_shortest_runs(runs, SPEED_LIMITS_MAX)
    out: list[dict[str, Any]] = []
    for a, b, v in runs:
        if v is None:
            continue
        to_m = min(b * SAMPLE_M, round(total)) if b < n else round(total)
        last = out[-1] if out else None
        if last is not None and last["toM"] == a * SAMPLE_M and (last["kmh"], last["source"]) == v[:2]:
            last["toM"] = to_m  # 실제 경계 구간과 같은 값의 원 어림 구간(경계가 없는 이웃 시설)이 맞닿으면 한 구간
        else:
            out.append({"fromM": a * SAMPLE_M, "toM": to_m, "kmh": v[0], "source": v[1]})
    return out or None


def _merge_runs(values: list, min_len: int, keep_real_zone: bool = True) -> list[tuple[int, int, Any]]:
    """같은 값이 이어진 구간 [시작, 끝) 목록. min_len 표본보다 짧은 구간은 이웃(앞 구간, 없으면 뒤 구간)의 값으로 바꿔 붙인다.
    모름(None)인 짧은 틈도 양옆 값이 같으면 메운다. 긴 모름 구간은 그대로 둔다.

    실제 경계 안 구역 값(REAL_ZONE 표시)은 메우는 값으로 쓰지 않는다(앞이 그 값이면 뒤 값). 단 keep_real_zone이면 양옆이 같은 그
    값인 짧은 틈은 그 값으로 잇고(한 구역 안이 쪼개지면 앱 보호구역 속도 안내가 구역을 나간 것으로 보고 다시 나간다), 그 값의 짧은
    구간도 그대로 둔다. 상한을 맞출 때(keep_real_zone=False)는 잇지 않는다(긴 틈을 이어 구역이 도로로 번지지 않게)."""
    runs: list[list] = []
    for i, v in enumerate(values):
        if runs and runs[-1][2] == v:
            runs[-1][1] = i + 1
        else:
            runs.append([i, i + 1, v])
    changed = True
    while changed and len(runs) > 1:
        changed = False
        for k, (a, b, v) in enumerate(runs):
            if b - a >= min_len or (keep_real_zone and _real_zone(v)):
                continue
            prev_v = runs[k - 1][2] if k > 0 else None
            next_v = runs[k + 1][2] if k + 1 < len(runs) else None
            if v is None and prev_v != next_v:
                continue  # 서로 다른 값 사이의 모름 틈은 그대로 둔다
            if keep_real_zone and prev_v == next_v and _real_zone(prev_v):
                fill = prev_v  # 같은 구역 값 사이의 짧은 틈: 잇는다
            else:
                fill = next((x for x in (prev_v, next_v) if x is not None and not _real_zone(x)), None)
            if fill is None or fill == v:
                continue
            runs[k][2] = fill
            merged: list[list] = []
            for r in runs:
                if merged and merged[-1][2] == r[2]:
                    merged[-1][1] = r[1]
                else:
                    merged.append(r)
            runs = merged
            changed = True
            break
    return [(a, b, v) for a, b, v in runs]


def _real_zone(v) -> bool:
    return v is not None and REAL_ZONE in v


def _known_runs(runs: list[tuple[int, int, Any]]) -> int:
    return sum(1 for r in runs if r[2] is not None)


def _drop_shortest_runs(runs: list[tuple[int, int, Any]], keep: int) -> list[tuple[int, int, Any]]:
    """값 구간을 keep개만 남긴다: 짧은 것부터(같으면 뒤의 것부터) 모름으로 돌리고 이어진 모름은 합친다."""
    known = sorted((i for i, r in enumerate(runs) if r[2] is not None), key=lambda i: (runs[i][1] - runs[i][0], -i))
    dropped = set(known[: max(len(known) - keep, 0)])
    out: list[list] = []
    for i, (a, b, v) in enumerate(runs):
        v = None if i in dropped else v
        if out and out[-1][2] == v:
            out[-1][1] = b
        else:
            out.append([a, b, v])
    return [(a, b, v) for a, b, v in out]


FACILITY_MAX = 40  # 코스 facilities의 종류별 항목 수 상한(진행 거리순 앞에서부터)


def course_facilities(path: list[list[float]], store) -> dict[str, list[dict[str, Any]]] | None:
    """코스가 지나는 시설(4.1 선택 필드 facilities): 과속방지턱, 속도 단속 카메라, 신호 없는 횡단보도. 각 항목은 진행 거리순
    {lat, lon, alongM}(카메라는 speedLimitKmh도, 고원식 횡단보도는 raised: true). store는 facilities.FacilityStore. 하나도 없으면 None(필드를 싣지 않는다).

    "있는 것만 안다": 목록에 없다고 그 시설이 없는 것은 아니다. 거르기는 facilities.course_hits(시설 순위 보탬과 같은 규칙):
    좌표가 주소 대표점인 과속방지턱(approx)과 옆길(보행로·service 길) 위의 점, 제한속도를 모르는 카메라(주정차 단속 등)는 뺀다."""

    def item(hit, **more) -> dict[str, Any]:
        return {"lat": hit.row["lat"], "lon": hit.row["lon"], "alongM": round(hit.along_m), **more}

    hits = course_hits(path, store)
    out = {
        "speedBumps": [item(h) for h in hits["speedBumps"]],
        "speedCameras": [item(h, speedLimitKmh=h.row["speedLimitKmh"]) for h in hits["speedCameras"]],
        # 고원식이면 선택 필드 "raised": true(앱 계약 4.1, 불리언만). 아니면 키를 싣지 않는다
        "unsignalizedCrossings": [item(h, **({"raised": True} if h.row.get("raised") is True else {})) for h in hits["unsignalizedCrossings"]],
    }
    out = {k: sorted(v, key=lambda x: x["alongM"])[:FACILITY_MAX] for k, v in out.items() if v}
    return out or None


def facility_ranker(spec: LevelSpec, store, lat: float, lon: float):
    """시설 순위 보탬 함수(Analysis → Candidate.facility_rank), 단계에 규칙이 없거나(3·4단계) 시설 레이어가 없으면 None.

    규칙은 levels.FACILITY_PREFS(코칭 가설값). 레이어에 없는 시설은 "모름"이라 없음을 근거로 순위를 바꾸지 않는다:
    위험(신호 없는 횡단보도 km당 기준 초과, 속도 단속 카메라)은 알려진 시설이 있을 때만 뒤로 보내고, 감속 시설 선호는 출발지에서
    구역 반경 안 감속 시설이 CALMING_COVERAGE_MIN점 이상인 지역(레이어가 채워진 곳)에서만 켠다. 비교는 한 요청의 후보끼리만이다."""
    prefs = FACILITY_PREFS.get(spec.level)
    if prefs is None or store is None:
        return None
    calming_on = prefs.calming_min > 0 and calming_near(store, lat, lon, spec.zone_radius_m) >= CALMING_COVERAGE_MIN

    def rank(a: Analysis) -> tuple[int, int]:
        hits = course_hits(a.path, store)
        km = max(a.distance_m, 1.0) / 1000
        hazards = 0
        if prefs.crossings_per_km_max is not None and len(hits["unsignalizedCrossings"]) / km > prefs.crossings_per_km_max:
            hazards += 1
        if prefs.avoid_speed_cameras and hits["speedCameras"]:
            hazards += 1
        return hazards, int(calming_on and len(calming_hits(hits)) < prefs.calming_min)

    return rank


@dataclass(frozen=True)
class PracticeSetup:
    """한 요청의 연습 길 유형 설정(practice_setup이 만든다). 꺼져 있으면 spec이 그대로이고 tag가 후보를 바꾸지 않는다."""

    spec: LevelSpec  # 순위 키를 더한 단계(켰을 때만)
    lane: bool = False  # F 편도 2차로: 켰고 출발지 주변 차로 채움이 MULTI_LANE_FILL_MIN 이상
    lane_fill: float | None = None  # 출발지 PRACTICE_RADIUS_M 안 후보 등급 도로 차로 채움(F를 켰을 때만 잰다)
    roundabout: bool = False  # K 소형 회전교차로: 켰고 회전교차로 레이어가 있다
    roundabouts: tuple = ()  # 출발지 구역 반경 안 회전교차로(practice.Roundabout, 후보 값 매기기)
    small_near: tuple = ()  # 그중 출발지 PRACTICE_RADIUS_M 안 소형(구성 순환을 먼저 만든다)

    @property
    def active(self) -> bool:
        return self.lane or self.roundabout

    def tag(self, c: Candidate, roads) -> Candidate:
        """후보에 순위 값(features)을 매긴다: laneChange·laneChangeM(F), smallRoundabouts·multiLaneRoundabouts(K)."""
        if not self.active:
            return c
        more: dict[str, Any] = {}
        if self.lane:
            runs = lane_change_runs(c.analysis.path, roads)
            more |= {"laneChange": runs, "laneChangeM": max((b - a for a, b in runs), default=0)}
        if self.roundabout:
            small, multi = roundabout_passes(c.analysis.path, list(self.roundabouts))
            more |= {"smallRoundabouts": small, "multiLaneRoundabouts": multi}
        return replace(c, features={**c.features, **more})


def practice_setup(spec: LevelSpec, layers: Layers, features: Features, lat: float, lon: float) -> PracticeSetup:
    """연습 길 유형을 이 요청에 켤지 정한다(동기 계산). 3단계(PRACTICE_LEVEL)만, 도로 레이어가 있어야 한다.

    F(features.multi_lane_practice): 출발지 PRACTICE_RADIUS_M 안 후보 등급 도로의 차로 채움(practice.lane_fill)이 MULTI_LANE_FILL_MIN
    이상일 때만 켠다("모름"을 근거로 쓰지 않는다: 차로를 모르는 길이 많은 곳에서 아는 몇 구간이 코스를 고르지 않게). 순위 키
    lane_change를 큰길 구간 키 앞에 넣는다.
    K(features.roundabout_practice): 시설 레이어의 회전교차로(roundabouts)가 있어야 한다. 순위 키 multi_lane_roundabout(같은 위반 안 맨
    앞, 다차로를 지나면 뒤로)과 small_roundabout(신호 좌회전 키 다음)을 넣고, 출발지 PRACTICE_RADIUS_M 안 소형을 구성기에 넘긴다."""
    roads = layers.roads
    if spec.level != PRACTICE_LEVEL or roads is None or not (features.multi_lane_practice or features.roundabout_practice):
        return PracticeSetup(spec)
    out = PracticeSetup(spec)
    if features.multi_lane_practice:
        fill = lane_fill(ways_near(roads, lat, lon, PRACTICE_RADIUS_M), lat, lon, PRACTICE_RADIUS_M)
        lane = fill is not None and fill >= MULTI_LANE_FILL_MIN
        out = replace(out, lane=lane, lane_fill=fill, spec=out.spec.with_rank_key(*MULTI_LANE_RANK) if lane else out.spec)
    if features.roundabout_practice and layers.facilities is not None:
        found = roundabouts_near(layers.facilities.layer("roundabouts"), lambda la, lo, r: ways_near(roads, la, lo, r), lat, lon, spec.zone_radius_m)
        small = tuple(r for r in found if r.small and haversine(lat, lon, r.lat, r.lon) <= PRACTICE_RADIUS_M)
        keyed = out.spec.with_rank_key(*MULTI_LANE_ROUNDABOUT_RANK).with_rank_key(*SMALL_ROUNDABOUT_RANK)
        out = replace(out, roundabout=True, roundabouts=tuple(found), small_near=small, spec=keyed)
    return out


def prohibited_turn(path: list[list[float]], turn_rules) -> bool:
    """경로가 확인된 출처(OSM 회전 제한)의 금지 회전을 하는가. 표준노드링크 출처는 코드 뜻이 추정이라 쓰지 않는다. 순환 코스(plan)와
    목표 코스(goal_course)가 같은 규칙을 쓴다."""
    return turn_rules is not None and any(h.row["confidence"] == "VERIFIED" for h in turn_rules.violations(path))


@dataclass(frozen=True)
class RouteModel:
    """단계 맞춤 경로 모델(level_route_model): GraphHopper custom_model과 받은 경로를 거를 금지 회전 레이어."""

    custom_model: dict[str, Any]
    turn_rules: Any = None

    def illegal(self, path: list[list[float]]) -> bool:
        """확인된 금지 회전을 하는 경로(prohibited_turn)는 내지 않는다."""
        return prohibited_turn(path, self.turn_rules)


# 1단계로 가는 길(연습 장소 접근, 연습 구역 시작점까지)에서 운전자가 알아야 할 위반: 큰길·빠른 길·비보호 좌회전·유턴·회전교차로
APPROACH_WARN_SKILLS = frozenset(MORE_THAN_LEVEL) | {LEFT_TURN_UNKNOWN}
START_APPROACH_WARNING = "시작점까지 가는 길에 큰길이나 어려운 회전이 있어요"
START_APPROACH_UNKNOWN = "시작점까지 가는 길에 어려운 구간이 있을 수 있어요"


@dataclass(frozen=True)
class Approach:
    """출발지 → 목적지 길의 1단계 검사(level1_approach). distance_m None: 1단계 모델로 갈 길이 없다(경로 없음·확인된 금지 회전)."""

    distance_m: int | None
    level_ok: bool
    hard: bool  # 운전자가 알아야 할 위반(APPROACH_WARN_SKILLS)이 있다
    violations: tuple = ()  # 1단계 위반(levels.Violation). 경로 없음·금지 회전이면 비어 있다(distance_m None)


def level1_layers(layers: Layers, features: Features) -> Layers:
    """1단계 검사에 쓰는 레이어 묶음. features.wide_road_national을 켰고 도로 레이어와 차로 레이어(speed_roads, roads_korea_v3)가 다
    있으면 도로 레이어의 큰길(편도 3차로 이상) 판정만 차로 레이어와 합친다(roads.NationalWide: 어느 한쪽이라도 큰길이면 큰길). 다른 판정은
    그대로다. 1단계 순환(plan)·연습 장소 접근·연습 구역 시작점까지 길·연습 장소 코스가 함께 쓴다. 끄면 layers 그대로(같은 객체)."""
    if not features.wide_road_national or layers.roads is None or layers.speed_roads is None or isinstance(layers.roads, NationalWide):
        return layers
    return replace(layers, roads=NationalWide(layers.roads, layers.speed_roads))


async def level1_approach(client, layers: Layers, features: Features, origin, target) -> Approach | None:
    """연습 장소에서 시작하는 후보(place_start_candidates)와 연습 구역 시작점까지 길(plan)이 함께 쓰는 1단계 검사. 1단계 경로 모델(level_route_model)로
    받아 1단계 조건을 센다. 경로가 없거나 확인된 금지 회전을 하면 위반(distance_m None). 분석 실패(우리 버그)는 None.
    경로 엔진 무응답(UpstreamUnavailable)은 그대로 올린다. 보호구역 areas는 넣지 않는다(정해진 목적지까지 가는 길이라 크게 돈다)."""
    spec = LEVELS[1]
    layers = level1_layers(layers, features)
    model = level_route_model(spec, layers, features)
    try:
        path = await client.route([origin, target], custom_model=model.custom_model)
    except RouteNotFound:
        return Approach(None, False, True)
    try:
        a = await _cpu(analyze, path, layers.signals, layers.zones, layers.roads)
        if model.illegal(a.path):
            return Approach(None, False, True)
    except Exception:  # noqa: BLE001 (분석 실패는 우리 버그: 기록하고 검사하지 못한 것으로)
        log.exception("approach_analysis_failed")
        return None
    found = violations(spec, a.skill_counts, a.road.stretches if a.road is not None else None, a.quiet_lefts)
    return Approach(a.distance_m, not found, any(v.kind == "max" and v.skill in APPROACH_WARN_SKILLS for v in found), tuple(found))


def level_route_model(spec: LevelSpec, layers: Layers, features: Features) -> RouteModel:
    """단계 맞춤 경로 모델의 단일 출처. 순환 코스(plan)와 1단계 시작점까지 접근 검사(level1_approach)가 함께 쓴다.

    custom_model은 단계 모델에 1단계 좌회전 벌점(features.left_penalty_s > 0, 회전 비용을 아는 그래프에서만)을 더한 것이고, 벌점이
    없으면 단계 모델 그대로(같은 객체)다. 받은 경로는 확인된 금지 회전(layers.turn_rules)으로 거른다(RouteModel.illegal)."""
    model = spec.custom_model
    if features.left_penalty_s > 0 and spec.level == 1:
        model = {**model, "turn_penalty": [{"if": "change_angle < -25", "add": str(features.left_penalty_s)}]}
    return RouteModel(model, layers.turn_rules)


def fallback_note(levels: str, strict: int) -> str:
    """조건에 딱 맞는 코스가 모자라 가까운 코스로 채웠다는 한 줄. levels는 "1" 또는 "1·2·3"."""
    if strict == 0:
        return f"{levels}단계 조건에 딱 맞는 코스가 없어 가장 가까운 코스를 골랐어요"
    return f"{levels}단계 조건에 딱 맞는 코스가 {strict}개뿐이라 가장 가까운 코스로 채웠어요"


def school_note(courses: list[dict[str, Any]], zones: ZoneLayer | None) -> list[str]:
    """보호구역을 원 어림(ESTIMATED)으로 지나는 코스가 있으면 범위가 어림이라는 한 줄. 실제 경계(VERIFIED) 진입만 있으면 붙이지 않는다."""
    if zones is None or not any(m["skill"] == SCHOOL_ZONE and m["confidence"] == ESTIMATED for c in courses for m in c["maneuvers"]):
        return []
    return [NOTE_SCHOOL_ESTIMATE.format(m=round(zones.buffer_m))]


def data_notes(spec: LevelSpec, chosen: list[Candidate], extra: list[str] = ()) -> list[str]:
    """엔진 사정 설명(코스 debug.notes): 비보호 간주, 대체 선택, extra(보호구역 범위·지역 자료 부족 등). 응답 dataNotes에는 넣지 않는다."""
    notes = [NOTE_UNKNOWN_LEFT]
    strict = sum(1 for c in chosen if not c.violations)
    if strict < len(chosen):
        notes.append(fallback_note(str(spec.level), strict))
    notes += extra
    return notes


def zone_attribution(zones: ZoneLayer | None, analyses: list[Analysis]) -> list[str]:
    """구역 레이어 출처. 실제 경계로 잡은 보호구역 진입(VERIFIED)이 있으면 경계 출처(경찰청 전국 보호구역 현황)를 더한다."""
    if zones is None:
        return []
    verified = any(m.skill == SCHOOL_ZONE and m.confidence == VERIFIED for a in analyses for m in a.maneuvers)
    return zones.attribution + ([BOUNDARY_ATTRIBUTION] if verified else [])


def attributions(attribution: list[str]) -> list[str]:
    """응답 attributions: 신호·구역·도로 레이어 출처(그 지역에 해당하는 것) + 도로망 출처(OSM, 항상 맨 끝)."""
    return [*attribution, NOTE_OSM]


async def _candidates(
    client: GraphHopperClient,
    signals: SignalIndex,
    zones: ZoneLayer | None,
    roads: RoadLayer | None,
    spec: LevelSpec,
    lat: float,
    lon: float,
    models: list[dict[str, Any]],
    target_m: int | None = None,
    first_seed: int = 0,
) -> tuple[list[Candidate], int, int]:
    """seed별 round_trip(models[i], seed = first_seed + i, 목표 거리 target_m, 없으면 단계 목표) → 분석·채점.
    반환: (후보, GraphHopper 오류 수, 경로 없음 수). seed가 코스 id에 들어가므로 추가 탐색은 first_seed로 겹치지 않게 한다.

    응답 형식은 GraphHopperClient가 끝까지 검사하므로 분석 중 예외는 우리 버그다. 나머지 seed로 응답하되 기록하고,
    후보가 하나도 없으면 AnalysisFailed(500)로 올린다. GraphHopper 탓(503)과 섞지 않는다."""
    results = await asyncio.gather(
        *(client.round_trip(lat, lon, target_m or spec.target_m, first_seed + i, model) for i, model in enumerate(models)),
        return_exceptions=True,
    )
    upstream_errors = sum(1 for r in results if isinstance(r, UpstreamUnavailable))
    route_errors = sum(1 for r in results if isinstance(r, RouteNotFound))
    for r in results:
        if isinstance(r, BaseException) and not isinstance(r, (UpstreamUnavailable, RouteNotFound)):
            raise r

    def analyzed() -> tuple[list[Candidate], int]:
        candidates, analysis_errors = [], 0
        for seed, r in enumerate(results, start=first_seed):
            # 거리 이상치(목표의 몇 배를 도는 round_trip)는 어차피 고르지 않는다(select). 분석하지 않는다: 멀리 나간 경로 하나가
            # 넓은 범위의 도로 레이어를 새로 읽게 해 첫 요청이 느려졌다(상계: 타일 9장)
            if isinstance(r, BaseException) or not spec.distance_ok(round(r["distance"])):
                continue
            try:
                analysis = analyze(r, signals, zones, roads)
            except Exception:
                if not analysis_errors:
                    log.error("analysis_failed", extra={"fields": {"seed": seed}}, exc_info=True)
                analysis_errors += 1
                continue
            candidates.append(score(spec, seed, analysis))
        return candidates, analysis_errors

    candidates, analysis_errors = await _cpu(analyzed)
    if analysis_errors and not candidates:
        raise AnalysisFailed(f"{analysis_errors} seeds failed in analysis")
    return candidates, upstream_errors, route_errors


def _has_strict(spec: LevelSpec, candidates: list[Candidate]) -> bool:
    return any(not c.violations for c in select(spec, candidates, len(candidates)))


def loop_nav_match(net: NavNet, loop) -> float:
    """구성한 순환(composer.Loop)을 경유지 2개 내비가 얼마나 따라갈지 예측(자체 최단 경로, 0–1). 확정 전 순서를 정하는 데만 쓴다."""
    ring = [list(p) for p in (*loop.points, loop.start)]
    pairs = _with_via(waypoint_candidates(ring)[:COMPOSE_PREDICT_PAIRS], loop.via)
    return max((route_match(ring, r) for r in net.routes(loop.start, pairs) if r is not None), default=0.0)


def _with_via(pairs: list[list[list[float]]], via) -> list[list[list[float]]]:
    """설계한 경유지 쌍들(via)이 있으면 후보 맨 앞에 둔다."""
    return [*([list(a), list(b)] for a, b in via or ()), *pairs]


def _open_quiet_chains(model: dict[str, Any], blocked_ids, usable=lambda c: c.quiet):
    """composer에 줄 사슬 허용 판정: usable(기본: 한적한 길)이고, 확정 모델(model)이 막는 구역(blocked_ids, 사고다발지역)을 지나지 않는다.

    GraphHopper는 막힌 구역에 걸친 길을 쓰지 않아 그 길을 지나는 순환은 확정에서 돌아가는 경로가 되어 버려진다
    (실측: 노원 1단계 확정 23개 중 22개, 둔산 24개 모두). 구성 단계에서 미리 뺀다."""
    shapes = [shapely.geometry.shape(f["geometry"]) for f in model.get("areas", {}).get("features", []) if f.get("id") in blocked_ids]
    if not shapes:
        return usable
    area = shapely.union_all(shapes)
    shapely.prepare(area)
    open_: dict[int, bool] = {}

    def allowed(c) -> bool:
        if not usable(c):
            return False
        if id(c) not in open_:
            open_[id(c)] = not area.intersects(shapely.LineString([(lon, lat) for lat, lon in c.points]))
        return open_[id(c)]

    return allowed


def _nav_bucket(match: float) -> int:
    """0 내비가 따라감, 1 대체로 따라감(경고와 함께 고를 수 있다), 2 따라가지 못함."""
    return 0 if match >= NAV_MIN_MATCH else 1 if match >= NAV_FOLLOW_MIN else 2


@dataclass
class Design:
    """설계한 순환(design_loops). more: 깊이 우선 탐색 순환을 더 찾는 함수(1단계만, 아니면 None)."""

    model: dict[str, Any]  # 확정 모델(구역 차단 포함)
    loops: list
    more: Any
    chains: dict


def design_loops(
    spec: LevelSpec, signals: SignalIndex, zones: ZoneLayer | None, roads, turn_rules, lat: float, lon: float, wide: bool = False,
    lane: bool = False, rings: tuple = (), expired=None,
) -> Design | None:  # fmt: skip
    """도로 그래프 → 설계한 순환(동기 계산, GraphHopper 없이). 그 지역을 모르면 None. _composed가 확정 전에, 연습 구역 표
    (scripts/build_practice_zones.py)가 칸마다 쓴다. 인자 뜻은 _composed와 같다."""
    quiet_level = not spec.min_counts and not spec.min_distinct_skills  # 1단계: 한적한 길만. 2·3단계: 신호 좌회전을 넣는다
    radius = SEARCH_RADIUS_M if quiet_level else COMPOSE_WIDE_RADIUS_M
    ways = ways_near(roads, lat, lon, radius)
    if not ways:
        return None
    model = spec.custom_model if not quiet_level else {**spec.custom_model, "priority": spec.custom_model["priority"] + QUIET_PRIORITY}
    hard = {z: v for z, v in spec.zone_factors.items() if float(v) == 0}
    if zones is not None and hard:
        model = zones.custom_model(model, hard, lat, lon, spec.zone_radius_m)
    chains = build_chains(ways, lat, lon, radius)
    forbidden = None
    if turn_rules is not None:
        # 확인된(OSM) 금지 회전은 설계 단계에서 피한다(확정 뒤에도 plan이 한 번 더 걸러낸다)
        def forbidden(p, into: float, out: float) -> bool:
            rule = turn_rules.prohibited(p[0], p[1], into, out)
            return rule is not None and not rule.estimated

    if quiet_level:
        k = Constraints(
            min_m=COMPOSE_MIN_SHARE * spec.target_m, max_m=1.2 * spec.target_m, max_lefts=spec.max_counts.get(QUIET_LEFT, 0),
            start_max_m=COMPOSE_START_MAX_M, limit=COMPOSE_SEARCH_LIMIT, max_start_chains=80,
        )  # fmt: skip
        allowed = _open_quiet_chains(model, hard, lambda c: c.calm)
        # 내비가 따라가게 설계한 순환(세 구간 최단 경로)이 먼저. 깊이 우선 탐색 순환(more)은 그것으로 모자랄 때만 찾는다(계산이 크다:
        # 깊이 우선 탐색 순환만 쓰면 확정에서 유턴·좌회전이 생겨 21곳 1단계 미충족이 2 → 5칸이었다)
        loops = compose_nav_loops(
            chains, allowed, roads.junction_quiet, lat, lon, replace(k, limit=2 * COMPOSE_WAVE),
            *(COMPOSE_WIDE_NAV if wide else (COMPOSE_NAV_STARTS, COMPOSE_NAV_FIRSTS)), forbidden=forbidden, expired=expired,
        )  # fmt: skip

        def more() -> list:
            return distinct_loops(compose_loops(chains, allowed, roads.junction_quiet, lat, lon, k), loops)
    else:
        # 2·3단계: 고속도로·연결로와 막힌 구역만 빼고, 좌회전은 신호 교차로(신호 좌회전)나 한적한 교차로에서만. 내비 추종 순환만 만든다
        k = Constraints(
            min_m=0.5 * spec.target_m, max_m=1.2 * spec.target_m, max_lefts=spec.max_counts.get(QUIET_LEFT, 0),
            start_max_m=COMPOSE_WIDE_START_MAX_M, limit=2 * COMPOSE_WAVE,
            min_lefts=1 if spec.min_distinct_skills >= 2 else 0,
            min_signal_lefts=spec.min_counts.get(LEFT_TURN_SIGNALIZED, 0), max_signal_lefts=spec.max_counts.get(LEFT_TURN_SIGNALIZED, 99),
        )  # fmt: skip
        allowed = _open_quiet_chains(model, hard, lambda c: not c.expressway)
        nodes = {p for cs in chains.values() for c in cs for p in (c.start, c.end)} if rings else set()
        ring_nodes = [
            ((r.lat, r.lon), around) for r in rings
            if (around := frozenset(p for p in nodes if haversine(r.lat, r.lon, *p) <= ring_reach(r.radius_m)))
        ]  # fmt: skip
        loops = compose_nav_loops(
            chains, allowed, roads.junction_quiet, lat, lon, k, COMPOSE_WIDE_STARTS, COMPOSE_WIDE_FIRSTS,
            signal=lambda la, lo: signals.near(la, lo, SIGNAL_RADIUS_M), forbidden=forbidden, expired=expired,
            rings=ring_nodes or None, prefer_lane=(MULTI_LANE_MIN_M, MULTI_LANE_FIRSTS) if lane else None,
        )  # fmt: skip
    return Design(model, loops, more if quiet_level else None, chains)


async def _composed(
    client: GraphHopperClient,
    signals: SignalIndex,
    zones: ZoneLayer | None,
    roads: RoadLayer | None,
    spec: LevelSpec,
    lat: float,
    lon: float,
    deadline: float | None = None,
    net: NavNet | None = None,
    enough: int = MAX_COUNT,
    turn_rules=None,
    wide: bool = False,
    lane: bool = False,
    rings: tuple = (),
    seed_base: int | None = None,
    keep_raw: bool = False,
) -> tuple[list[Candidate], dict[str, int]]:
    """조건 기반 구성: 연습 그래프(practice_graph) → 제약 있는 순환(composer) → GraphHopper로 확정 → 기존 분석으로 채점.

    반환: (후보, 통계). 도로 레이어가 없거나 그 지역을 모르면 후보 없음. 확정 경로가 구성한 순환을 따라가지 않았으면
    (길이 차이 COMPOSE_LENGTH_TOLERANCE 초과, 또는 겹침 COMPOSE_MIN_MATCH 미만) 버린다.
    확정은 COMPOSE_WAVE개씩: net이 있으면 예측 내비 일치도가 높은 순환부터, 조건에 맞는 후보가 enough개 모이면 멈춘다.
    내비가 따라가지 못할 것으로 예측한 순환은 조건에 맞는 후보가 하나도 없을 때만 확정한다.
    wide(1단계 다시 찾기): 설계한 순환을 더 넓게(시작 교차로 COMPOSE_WIDE_NAV[0]곳 × W1 COMPOSE_WIDE_NAV[1]개) 찾고 깊이 우선 탐색은
    하지 않는다. seed는 COMPOSED_WIDE_SEED_BASE부터라 앞서 구성한 후보와 겹치지 않는다. seed_base를 주면 그 값부터(연습 구역).
    연습 길 유형(2·3단계 구성만, PracticeSetup): lane이면 W1 후보 앞 MULTI_LANE_FIRSTS개를 편도 2차로 사슬 끝 교차로로 채우고,
    rings(practice.Roundabout, 소형)가 있으면 그 회전교차로를 지나 나가는 순환을 먼저 만든다(composer.compose_nav_loops)."""
    stats = {"loops": 0, "routes": 0, "mismatch": 0, "route_errors": 0, "timed_out": 0, "skipped": 0}
    clock = asyncio.get_running_loop()
    if roads is None:
        return [], stats
    if deadline is not None and clock.time() >= deadline:
        stats["skipped"] = 1  # 마감이 이미 지났다: 계산을 시작하지 않는다
        return [], stats
    limit = clock.time() + COMPOSE_TIMEOUT_S if deadline is None else min(clock.time() + COMPOSE_TIMEOUT_S, deadline)
    # 구성 계산이 쓸 수 있는 시간(벽시계). 보통 0.05–0.3초라 걸리지 않는다. 넘기면 그때까지 찾은 순환만 쓴다
    stop_at = time.monotonic() + max(limit - clock.time(), 0.0)

    def expired() -> bool:
        return time.monotonic() >= stop_at

    made = await _cpu(design_loops, spec, signals, zones, roads, turn_rules, lat, lon, wide, lane, rings, expired)
    if made is None:
        return [], stats
    model, loops, more = made.model, made.loops, made.more
    designed = len(loops)  # 설계한 순환은 구성상 내비가 따라간다(예측을 건너뛴다)
    out: list[Candidate] = []

    async def confirm(indexes: list[int], spacing: int) -> list[int]:
        """순환들을 spacing 간격 경유지로 확정해 out에 더한다. 반환: 조건에 맞게 확정하지 못한 순환(경로 없음·따라가지 않음·위반)."""
        # 긴 순환(2·3단계)은 경유지 24개가 한 바퀴를 다 덮게 간격을 늘린다
        tasks = [
            asyncio.ensure_future(client.route(loops[i].waypoints(max(spacing, loops[i].length_m / 22)), model, pass_through=True))
            for i in indexes
        ]
        _, pending = await asyncio.wait(tasks, timeout=max(limit - clock.time(), 0))
        for t in pending:
            t.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        stats["routes"] += len(tasks)
        stats["timed_out"] += len(pending)
        failed = []
        for i, t in zip(indexes, tasks):
            r = UpstreamUnavailable("compose deadline") if t.cancelled() else (t.exception() or t.result())
            if isinstance(r, (UpstreamUnavailable, RouteNotFound)):
                stats["route_errors"] += 1
                failed.append(i)
                continue
            if isinstance(r, BaseException):
                raise r
            loop = loops[i]
            ring = [list(p) for p in (*loop.points, loop.start)]
            try:
                analysis, overlap = await _cpu(lambda r=r, ring=ring: (a := analyze(r, signals, zones, roads), route_match(ring, a.path)))
            except Exception as e:
                raise AnalysisFailed("composed route analysis failed") from e
            if abs(analysis.distance_m - loop.length_m) > COMPOSE_LENGTH_TOLERANCE * loop.length_m or overlap < COMPOSE_MIN_MATCH:
                stats["mismatch"] += 1
                failed.append(i)
                continue
            # seed(코스 id): 순환 번호 × 간격 수 + 간격 번호. 확정 순서가 바뀌어도 같은 순환·간격이면 같은 seed다
            base = seed_base if seed_base is not None else COMPOSED_WIDE_SEED_BASE if wide else COMPOSED_SEED_BASE
            c = score(spec, base + len(COMPOSE_SPACINGS_M) * i + COMPOSE_SPACINGS_M.index(spacing), analysis)
            out.append(Candidate(c.seed, c.analysis, c.violations, loop.start, loop.start_offset_m, loop.chords, loop.via,
                                 raw=r if keep_raw else None))  # fmt: skip
            if c.violations:
                failed.append(i)  # 다른 간격으로는 조건에 맞게 확정될 수 있다(강남역: 200m 한적한 좌회전 4곳, 100m 위반 없음)
        return failed

    def strict() -> int:
        return sum(1 for c in out if not c.violations)

    async def confirm_group(group: list[int], need: int) -> None:
        for w in range(0, len(group), COMPOSE_WAVE):
            if strict() >= need or clock.time() >= limit:
                break
            failed = group[w : w + COMPOSE_WAVE]
            for spacing in COMPOSE_SPACINGS_M:
                failed = failed[: COMPOSE_MAX_ROUTES - stats["routes"]]
                if failed and clock.time() < limit:
                    failed = await confirm(failed, spacing)

    await confirm_group(list(range(designed)), enough)
    if strict() < enough and more is not None and not wide and clock.time() < limit:
        # 내비가 (대체로) 따라갈 순환(likely)을 먼저 확정한다. 따라가지 못할 순환(unlikely)은 내비 확인 뒤 고르기 어려우므로,
        # 조건에 맞는 후보가 하나도 없을 때만(대체 코스용) 하나 나올 때까지 확정한다. 예측이 없으면 모두 likely
        def searched() -> dict[int, int]:
            found = more()
            first = len(loops)
            loops.extend(found)
            return {first + n: _nav_bucket(loop_nav_match(net, loop)) if net is not None else 0 for n, loop in enumerate(found)}

        bucket = await _cpu(searched)
        rest = range(designed, len(loops))
        await confirm_group(sorted((i for i in rest if bucket[i] < 2), key=lambda i: (bucket[i], i)), enough)
        await confirm_group([i for i in rest if bucket[i] == 2], 1)
    stats["loops"] = len(loops)
    return out, stats


def nav_prediction(net: NavNet, origin: tuple[float, float], a: Analysis, via=None) -> list[float] | None:
    """순환 코스의 경유지 후보(nav_waypoints와 같은 목록)마다 자체 최단 경로(navnet)로 예측한 일치도. 낼 수 없는 쌍은 -1,
    하나도 못 내면 None."""
    pairs = _with_via(waypoint_candidates(a.path, a.maneuvers)[:NAV_MAX_PAIRS], via)
    if not pairs:
        return None  # 경유지 후보가 없는 경로(길이 0 등)
    # 앞 묶음부터 예측하고, 내비가 따라가는 쌍(≥ NAV_MIN_MATCH)이 나오면 나머지는 예측하지 않는다(-1: 시험하지 않음). 묶음: 설계한
    # 경유지(구성한 순환) → 회전 기준 + 잘 맞던 비율 쌍(NAV_PREDICT_FIRST개) → 나머지 격자. 긴 코스(3단계)는 16쌍을 다 예측하는 데
    # 코스당 수십 ms가 든다. 끝까지 가면 전부 예측한 것과 같다
    out: list[float] = []
    any_route = False
    for end in sorted({len(via or ()), len(via or ()) + NAV_PREDICT_FIRST, len(pairs)} - {0}):
        if end <= len(out):
            continue
        routes = net.routes(origin, pairs[len(out) : end])
        any_route = any_route or any(r is not None for r in routes)
        out += [-1.0 if r is None else round(route_match(a.path, r), 3) for r in routes]
        if max(out) >= NAV_MIN_MATCH:
            break
    if not any_route:
        return None
    return out + [-1.0] * (len(pairs) - len(out))


async def nav_waypoints(
    client: GraphHopperClient,
    lat: float,
    lon: float,
    a: Analysis,
    deadline: float | None = None,
    destination: tuple[float, float] | None = None,
    predicted: list[float] | None = None,
    via=None,
) -> tuple[list[list[float]], float | None]:
    """내비가 이 코스를 따라가게 하는 경유지 2개와 그 일치도(route_match).

    destination이 없으면 순환(끝점 = 출발지), 있으면 편도(4단계 목표 코스, goal_course).
    출발지 → 경유지1 → 경유지2 → 끝점을 GraphHopper 기본 차량 경로(내비 경로 탐색의 근사)로 이어 보고, 코스와
    가장 같은 후보를 고른다(analysis.waypoint_candidates 순서, NAV_MAX_PAIRS개까지). NAV_MIN_MATCH를 넘으면 멈춘다.
    predicted(후보마다 자체 최단 경로로 예측한 일치도, nav_prediction)가 있으면 예측 1위만 GraphHopper로 잰다. 미달이면 예측이
    NAV_PREDICT_RETRY_MIN 이상인 다음 NAV_VERIFY_EXTRA쌍까지 더 잰다. 예측 1위의 실측이 예측과 NAV_PREDICT_TOLERANCE 넘게
    다르거나 GraphHopper가 답하지 않으면 예측을 버리고 나머지를 원래 순서로 잰다(예측이 없을 때와 같다).
    GraphHopper가 하나도 답하지 않으면 회전 기준 후보를 그대로 쓰고 일치도는 None(확인 못 함).
    deadline(이벤트 루프 시각)을 넘기면 도는 요청을 끊고 지금까지 가장 잘 맞은 경유지와 그 일치도를 준다. 잰 값이
    하나도 없을 때만 None(확인 못 함). 잰 낮은 값을 None으로 바꾸면 부하로 마감에 걸린 코스만 경고 없이 통과한다.
    """
    candidates = _with_via(waypoint_candidates(a.path, a.maneuvers)[:NAV_MAX_PAIRS], via)  # via: 설계한 경유지(구성한 순환)를 먼저
    if not candidates:
        return [], None
    best: tuple[list[list[float]], float | None] = (candidates[0], None)
    origin = (lat, lon)
    end = destination if destination is not None else origin
    loop = asyncio.get_running_loop()

    async def measure(batch: list[list[list[float]]]) -> bool:
        """batch를 GraphHopper로 재서 best를 고친다. 반환: 더 재도 되는지(마감에 걸리지 않았는지)."""
        nonlocal best
        remaining = None if deadline is None else deadline - loop.time()
        if remaining is not None and remaining <= 0:
            return False
        tasks = [asyncio.ensure_future(client.route([origin, *(tuple(w) for w in pair), end])) for pair in batch]
        _, pending = await asyncio.wait(tasks, timeout=remaining)
        for t in pending:
            t.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        for pair, t in zip(batch, tasks):
            if t.cancelled():
                continue
            r = t.exception() or t.result()
            if isinstance(r, (UpstreamUnavailable, RouteNotFound)):
                continue
            if isinstance(r, BaseException):
                raise r
            try:
                nav_path = [[la, lo] for lo, la, *_ in r["points"]["coordinates"]]
            except (KeyError, TypeError, ValueError):
                continue
            match = round(route_match(a.path, nav_path), 3)
            if best[1] is None or match > best[1]:
                best = (pair, match)
        return not pending

    if predicted is not None and len(predicted) == len(candidates):
        order = sorted(range(len(candidates)), key=lambda i: (-predicted[i], i))
        top = order[0]
        if not await measure([candidates[top]]) or (best[1] is not None and best[1] >= NAV_MIN_MATCH):
            return best
        if best[1] is not None and abs(best[1] - predicted[top]) <= NAV_PREDICT_TOLERANCE:
            more = [candidates[i] for i in order[1 : 1 + NAV_VERIFY_EXTRA] if predicted[i] >= NAV_PREDICT_RETRY_MIN]
            if more:
                await measure(more)
            return best
        candidates = [c for i, c in enumerate(candidates) if i != top]
    for i in range(0, len(candidates), NAV_BATCH):
        if not await measure(candidates[i : i + NAV_BATCH]) or (best[1] is not None and best[1] >= NAV_MIN_MATCH):
            break
    return best


def nav_net(roads: RoadLayer | None, lat: float, lon: float, radius_m: float, build: bool = True) -> NavNet | None:
    """요청 좌표 반경의 자체 최단 경로망. 도로 레이어가 없거나 그 지역을 모르면 None. build가 False면 도로 레이어 묶음만 읽어 두고 None."""
    if roads is None:
        return None
    d = radius_m / 111_000
    dlon = d / max(math.cos(math.radians(lat)), 0.01)
    box = (lat - d, lon - dlon, lat + d, lon + dlon)
    if hasattr(roads, "layer_for"):
        layer = roads.layer_for(*box)
        ways = [] if layer is None else layer.ways
    else:
        ways = getattr(roads, "ways", [])
    if not build:
        return None
    net = NavNet(ways, *box)
    return net if len(net) else None


async def choose_navigable(
    client: GraphHopperClient,
    spec: LevelSpec,
    candidates: list[Candidate],
    count: int,
    lat: float,
    lon: float,
    focus: frozenset[str],
    check_factor: int = NAV_CHECK_FACTOR,
    deadline: float | None = None,
    net: NavNet | None = None,
    reject=None,
    known: dict[int, tuple[list[list[float]], float | None]] | None = None,
    spent: int = 0,
    usage: dict[str, int] | None = None,
) -> tuple[list[Candidate], dict[int, tuple[list[list[float]], float | None]]]:
    """순위대로 count개씩 내비 경유지를 확인해 내비가 코스대로 도는 코스(일치도 ≥ NAV_MIN_MATCH, 또는 확인 불가)만
    고른다. GraphHopper 확인은 NAV_CHECK_FACTOR×count개까지(부하 상한). deadline을 넘기면 하나도 재지 못한 코스는
    일치도 None(확인 불가 → 통과)이라 이미 만든 round_trip 코스를 버리지 않는다(잰 값이 있으면 그 값으로 판정).

    고르는 순서(_choice_tier): 조건에 딱 맞고 내비가 따라가는 코스 → 조건에 딱 맞고 일치 ≥ NAV_FOLLOW_MIN(경고와 함께)
    → 조건에 딱 맞지만 일치가 더 낮은 코스 중 가장 잘 맞는 1개(경고와 함께) → 위반이 있어도 내비가 따라가는 코스.
    같은 층에서는 select 순위대로. 조건에 딱 맞는 코스가 하나라도 있으면 위반 있는 코스는 내지 않는다(count보다 적게 나온다).
    하나도 해당하지 않으면 단계 조건 위반이 가장 적은 코스 중 가장 잘 맞는 1개를 경고와 함께 준다(빈 응답보다 낫다).
    일치도만 보면 조건을 크게 벗어난 코스가 근소한 차로 이긴다. 그 밖의 미달 코스는 뺀다.
    net(자체 최단 경로망, nav_net)이 있으면 경유지 후보의 일치도를 먼저 예측한다(nav_prediction): GraphHopper에는 예측 1위만 보내고
    (nav_waypoints), reject(후보) → True인 후보(금지 회전)는 보지 않는다. known(seed → 앞서 잰 결과)에 있는 후보는 다시 재지 않는다. spent: 앞선 고르기에서 이미 쓴 확인 수(상한에서 뺀다). usage를 주면 usage["verified"]에 지금까지 쓴 확인 수를 남긴다. 예측 최고값이 NAV_PREDICT_SKIP 미만인 코스는 재지 않고 예측값을 쓴다(확인 수에 세지 않아, 따라갈 수 없는
    코스가 확인 상한을 다 쓰지 않는다. 예측까지 보는 코스는 NAV_SCAN_FACTOR×count개까지)."""
    ranked = select(spec, candidates, len(candidates), focus)
    nav: dict[int, tuple[list[list[float]], float | None]] = {}
    scanned = 0
    verified = spent  # 앞선 고르기(늦은 구성 전)에서 이미 쓴 확인 수. 확인 상한은 생성 1건 전체에 건다
    scan_limit = len(ranked) if net is None else min(len(ranked), NAV_SCAN_FACTOR * count)
    budget = check_factor * count
    exhausted = False  # 확인 상한을 다 썼고 다음 후보는 새로 재야 한다: 거기서 멈춘다(앞서 잰 후보는 상한과 상관없이 본다)
    while scanned < scan_limit and not exhausted:
        batch: list[tuple[Candidate, dict]] = []
        while scanned < scan_limit and len(batch) < count:
            c = ranked[scanned]
            if reject is not None and reject(c):
                del ranked[scanned]  # 금지된 회전이 든 코스는 후보에서 뺀다(확인 수에도 세지 않는다)
                scan_limit = min(scan_limit, len(ranked))
                continue
            if known is not None and c.seed in known:
                scanned += 1
                nav[c.seed] = known[c.seed]  # 앞서 잰 코스(다시 고를 때): 다시 재지 않고 확인 수에도 세지 않는다
                continue
            if verified + len(batch) >= budget:
                exhausted = True
                break
            scanned += 1
            # 구성한 순환은 그 시작점에서 출발해 시작점으로 돌아오는 내비 경로로 확인한다(요청 좌표 → 시작점은 내비가 따로 안내한다)
            predicted = await _cpu(nav_prediction, net, c.start or (lat, lon), c.analysis, c.via) if net is not None else None
            if predicted is not None and max(predicted) < NAV_PREDICT_SKIP:
                pairs = _with_via(waypoint_candidates(c.analysis.path, c.analysis.maneuvers), c.via)
                nav[c.seed] = (pairs[predicted.index(max(predicted))], max(predicted))
                continue
            batch.append((c, {**({} if predicted is None else {"predicted": predicted}), **({"via": c.via} if c.via else {})}))
        checks = (nav_waypoints(client, *(c.start or (lat, lon)), c.analysis, deadline, **kw) for c, kw in batch)
        for (c, _), result in zip(batch, await asyncio.gather(*checks)):
            nav[c.seed] = result
        verified += len(batch)
        tiers_so_far = [_choice_tier(c, nav[c.seed][1]) for c in ranked[:scanned]]
        # 조건에 딱 맞고 내비가 (대체로) 따라가는 코스가 count개면 끝. 조건에 맞는 후보가 더 남지 않았으면(순위는 위반 적은 순)
        # 위반 있는 코스까지 count개로 끝낸다
        strict_left = scanned < len(ranked) and not rank_violations(ranked[scanned])
        good = _distinct_courses([c for c, t in zip(ranked[:scanned], tiers_so_far) if t in (0, 1)])
        usable = _distinct_courses([c for c, t in zip(ranked[:scanned], tiers_so_far) if t is not None])
        if len(good) >= count or (not strict_left and len(usable) >= count):
            break
    if usage is not None:
        usage["verified"] = verified
    seen = ranked[:scanned]
    tiers = {c.seed: _choice_tier(c, nav[c.seed][1]) for c in seen}
    # 조건에 딱 맞는 코스가 있으면 위반 있는 코스로 채우지 않는다. 목록이 count보다 짧아도 "가장 가까운 코스로 채웠어요"보다 낫다
    chosen = [c for c in seen if tiers[c.seed] in (0, 1)]
    if not chosen:
        chosen = [c for c in seen if tiers[c.seed] == 3]
        # 조건에 맞지만 내비가 따라가지 못하는 코스(2)가 있으면 그중 가장 잘 맞는 1개를 경고와 함께, 위반 있는 코스보다 먼저 준다
        low = [c for c in seen if tiers[c.seed] == 2]
        if low:
            chosen = [max(low, key=lambda c: nav[c.seed][1])]
    chosen = _distinct_courses(sorted(chosen, key=lambda c: tiers[c.seed]))[:count]
    if not chosen and seen:
        # 대체 순서와 같은 가중 위반(fallback_cost)이 먼저다. 위반 수만 보면 유턴 코스가 넓은 길 1구간 코스와 같아진다(광주 상무 1단계)
        chosen = [min(seen, key=lambda c: (fallback_cost(c), c.penalty, -(nav[c.seed][1] or 0.0)))]
    return chosen, nav


def choose_plain(
    spec: LevelSpec, candidates: list[Candidate], count: int, focus: frozenset[str] = frozenset(), reject=None
) -> tuple[list[Candidate], dict[int, tuple[list[list[float]], float | None]]]:
    """내비 일치를 보지 않고 고른다(nav_follow 끔: 타랑의 지도와 음성이 코스 선을 따라 안내한다). 순위(select)대로 서로 다른 코스
    count개. 조건에 딱 맞는 코스가 있으면 그것만 낸다. 경유지는 회전 기준 2개(계약의 waypoints 필드를 채운다), 일치도는 None."""
    ranked = select(spec, candidates, len(candidates), focus)  # 조건에 딱 맞는 코스가 앞이다
    chosen: list[Candidate] = []
    for c in ranked:
        if len(chosen) >= count or (chosen and not rank_violations(chosen[0]) and rank_violations(c)):
            break
        if (reject is None or not reject(c)) and len(_distinct_courses([*chosen, c])) > len(chosen):
            chosen.append(c)
    return chosen, {c.seed: (pick_waypoints(c.analysis.path, c.analysis.maneuvers), None) for c in chosen}


def _distinct_courses(courses: list[Candidate]) -> list[Candidate]:
    """순서대로 보며, 앞서 남긴 코스와 같은 경로(경로 해시가 같다)이거나 경로가 SAME_COURSE_MATCH 이상 겹치는 코스(사용자 눈에는
    같은 코스)를 뺀다. 같은 경로인데 회전 판정만 다른 후보(select는 서로 다른 후보로 남긴다)도 한 응답에 한 번만 낸다(세종 3단계 s7·s23)."""
    out: list[Candidate] = []
    hashes: set[str] = set()
    for c in courses:
        a = c.analysis
        h = path_hash(a.path)
        if h not in hashes and not any(route_match(a.path, o.analysis.path) >= SAME_COURSE_MATCH for o in out):
            out.append(c)
            hashes.add(h)
    return out


def _choice_tier(c: Candidate, match: float | None) -> int | None:
    """0 조건 충족 + 내비가 따라감, 1 조건 충족 + 일치 ≥ NAV_FOLLOW_MIN, 2 조건 충족 + 일치가 그보다 낮음(셋 다 미달이면 경고
    WARN_NAV_DIFFERS와 함께), 3 위반 있음 + 내비가 따라감, None 고르지 않음(위반이 있고 내비도 따라가지 않는다).

    조건에 맞는 코스는 내비 일치가 낮아도 위반 있는 코스보다 먼저다: "내비 안내가 다를 수 있어요"가 "조건에 딱 맞는 코스가 없어요"보다 낫다."""
    if not rank_violations(c):
        return 0 if _navigable(match) else 1 if match >= NAV_FOLLOW_MIN else 2
    return 3 if _navigable(match) else None


def _navigable(match: float | None) -> bool:
    return match is None or match >= NAV_MIN_MATCH


@dataclass(frozen=True)
class Plan:
    """한 출발지·단계의 고른 후보(최대 MAX_COUNT). count가 달라도 같은 Plan을 잘라 쓴다(캐시·동시 요청 공유)."""

    spec: LevelSpec
    lat: float
    lon: float
    chosen: list[Candidate]
    nav: dict[int, tuple[list[list[float]], float | None]]  # seed → (경유지, 내비 경로 coverage). coverage None = 확인 못 함
    attribution: list[str]
    zones: ZoneLayer | None
    generated_at: datetime
    region_notes: tuple[str, ...] = ()  # 이 지역 자료 부족 안내(region_notes)
    nav_follow: bool = True  # 내비 일치를 재서 골랐는지(plan의 nav_follow)
    facilities: dict | None = None  # seed → course_facilities(시설 레이어를 줬을 때만)
    speed_limits: dict | None = None  # seed → speed_limits(구간별 제한속도. 끄면 None)
    start_warnings: dict | None = None  # seed → 시작점까지 가는 길 경고 한 줄(연습 구역 코스만)


async def plan(
    client: GraphHopperClient,
    layers: Layers,
    lat: float,
    lon: float,
    level: int,
    count: int = MAX_COUNT,
    seeds: int = DEFAULT_SEEDS,
    now: datetime | None = None,
    focus: frozenset[str] = frozenset(),
    nav_check_factor: int = NAV_CHECK_FACTOR,
    nav_deadline: float | None = None,
    compose_always: bool = False,
    features: Features = Features(),
) -> Plan:
    """후보 생성·채점·선택. 후보가 하나도 없으면 NoCourse, GraphHopper가 응답하지 않으면 UpstreamUnavailable.

    layers(Layers): 읽어 둔 레이어. features(Features): 동작 스위치.
    features.facility_ranking: 시설 레이어(layers.facilities)가 있으면 같은 위반 안에서 시설로 순서를 바꾼다(facility_ranker,
    1·2단계만). 끄면 후보마다 facility_rank가 (0, 0)이라 고르는 순서·응답이 켜기 전과 같다.

    nav_deadline(이벤트 루프 시각): 내비 경유지 확인 마감. 넘기면 확인을 멈추고 남은 코스는 일치도 None(choose_navigable).

    zones가 있으면 단계별 구역 감점·차단(levels.zone_factors)을 custom_model에 더한다. 짝수 seed는 감점·차단 모두,
    홀수 seed는 차단만 쓴다. 감점만 쓰면 후보가 한쪽으로 몰려 단계 조건에 딱 맞는 코스가 절반으로 준다(실측
    23→12개). 고를 때 단계 조건이 먼저고, 같으면 보호구역을 덜 지나는 코스가 앞선다(select).
    구역 때문에 고를 경로가 하나도 없으면(구역이 출발지를 둘러싼 경우 등) 구역 없이 한 번 더 만든다. seed가 모두
    GraphHopper 오류일 때만(경로 엔진 고장) 다시 만들지 않는다.
    보호구역 진입 지점은 어느 쪽이든 표시한다.
    """
    if level == 1:
        layers = level1_layers(layers, features)  # 1단계 큰길 판정(켰을 때만 바뀐다)
    signals, zones, roads, turn_rules, facilities = layers.signals, layers.zones, layers.roads, layers.turn_rules, layers.facilities
    nav_follow, compose_levels = features.nav_follow, features.compose_levels
    spec = LEVELS[level]
    route_model = level_route_model(spec, layers, features)  # 1단계 좌회전 벌점과 금지 회전 거르기(연습 장소 접근과 같다)
    if route_model.custom_model is not spec.custom_model:
        spec = replace(spec, custom_model=route_model.custom_model)
    # 연습 길 유형(F 편도 2차로·K 소형 회전교차로, 3단계): 켜면 순위 키를 더한 단계와 구성기 설정. 끄면 spec 그대로
    practice = PracticeSetup(spec)
    if features.multi_lane_practice or features.roundabout_practice:
        practice = await _cpu(practice_setup, spec, layers, features, lat, lon)
        spec = practice.spec
    models = [spec.custom_model] * seeds
    if zones is not None and spec.zone_factors:
        hard = {k: v for k, v in spec.zone_factors.items() if float(v) == 0}
        avoid = zones.custom_model(spec.custom_model, spec.zone_factors, lat, lon, spec.zone_radius_m)
        block = zones.custom_model(spec.custom_model, hard, lat, lon, spec.zone_radius_m)
        models = [avoid if seed % 2 == 0 else block for seed in range(seeds)]
    # 자체 최단 경로망: 구성한 순환의 확정 순서와 내비 경유지 확인(예측 1위만 GraphHopper로)에 쓴다. 맨 먼저 만들어 이 범위의
    # 도로 레이어 묶음을 뒤의 경로·교차로 조회가 함께 쓰게 한다(TiledRoadLayer.layer_for)
    # nav_follow가 꺼져 있으면(타랑이 길 안내를 직접 한다) 내비 일치를 보지 않는다: 예측망을 만들지 않고 도로 레이어 묶음만 깔아 둔다
    clock = asyncio.get_running_loop().time
    marks = [("start", clock())]  # 구간별 걸린 시간(로그 courses_generated의 ms): 운영에서 어디가 느린지 본다
    net = await _cpu(nav_net, roads, lat, lon, spec.zone_radius_m + NAV_NET_MARGIN_M, nav_follow)
    marks.append(("net", clock()))
    candidates, upstream_errors, route_errors = await _candidates(client, signals, zones, roads, spec, lat, lon, models)
    marks.append(("round_trip", clock()))
    zones_relaxed = False
    if any(m is not spec.custom_model for m in models) and not select(spec, candidates, count) and upstream_errors < seeds:
        zones_relaxed = True
        candidates, upstream_errors, route_errors = await _candidates(
            client, signals, zones, roads, spec, lat, lon, [spec.custom_model] * seeds
        )
    # 조건 기반 구성(composer): 기본 round_trip에 조건에 딱 맞는 코스가 없을 때(round_trip이 구조적으로 못 찾는 곳)만.
    # 경로 엔진이 답하지 않으면(seed 모두 오류) 하지 않는다. 확정 요청은 COMPOSE_TIMEOUT_S와 내비 확인 마감 안에서 끊는다
    composed: list[Candidate] = []
    compose_stats: dict[str, int] = {}
    # compose_always(번들 만들기): round_trip에 딱 맞는 코스가 있어도 구성하고, 고를 개수만큼 모일 때까지 확정한다.
    # 소형 회전교차로가 가까우면(practice.small_near) 그 회전교차로를 지나는 순환을 만들러 round_trip 결과와 상관없이 구성한다
    if level in compose_levels and upstream_errors < seeds and (compose_always or not _has_strict(spec, candidates) or practice.small_near):
        enough = count if compose_always else min(count, COMPOSE_ENOUGH)
        composed, compose_stats = await _composed(
            client, signals, zones, roads, spec, lat, lon, nav_deadline, net, enough, turn_rules,
            lane=practice.lane, rings=practice.small_near,
        )  # fmt: skip
    marks.append(("compose", clock()))
    # 2단계 탐색: round_trip에 조건에 딱 맞는 후보가 없을 때만 짧은 순환을 더 본다(기본 요청 부하는 그대로, 최악 1+len배).
    # 구성한 순환이 조건에 맞아도 한다: 구성한 순환은 차량 내비가 경유지 2개로 따라가지 않을 수 있어(내비 확인에서 빠질 수 있다)
    # 대체 후보를 남겨야 한다(광주 상무: 건너뛰면 유턴 코스로 내려갔다)
    extra_searched = 0
    if spec.extra_targets_m and upstream_errors < seeds and not _has_strict(spec, candidates):
        base = models if not zones_relaxed else [spec.custom_model] * seeds
        found = await asyncio.gather(
            *(
                _candidates(client, signals, zones, roads, spec, lat, lon, base, target, seeds * (k + 1))
                for k, target in enumerate(spec.extra_targets_m)
            )
        )
        for more, up, no_route in found:
            candidates += more
            upstream_errors += up
            route_errors += no_route
        extra_searched = len(spec.extra_targets_m) * seeds
    # 2단계 연습 구역(Features.practice_zones): 조건 충족 후보가 하나도 없을 때만, 미리 잰 표(Layers.practice_zones)에서 요청 좌표
    # PRACTICE_ZONE_MAX_M 안 순환 PRACTICE_ZONE_MIN_LOOPS개 이상인 가장 가까운 칸 중심으로 구성기를 한 번 더 돌린다(늦은 구성과 같은
    # 자리). 코스는 그 순환이고(거리 범위는 순환 길이로 잰다: 시작점까지 가는 길은 코스가 아니다), 시작점까지 거리는 지금의
    # destination + "약 Nm 떨어진 곳에서 시작해요" 경고로 알린다(start_offset_m을 요청 좌표 기준으로 다시 잰다)
    zone_hit = None
    if (
        features.practice_zones and level == PRACTICE_ZONE_LEVEL and layers.practice_zones is not None and level in compose_levels
        and upstream_errors < seeds and not _has_strict(spec, composed + candidates)
    ):  # fmt: skip
        zone_hit = layers.practice_zones.nearest(lat, lon, PRACTICE_ZONE_MAX_M, PRACTICE_ZONE_MIN_LOOPS)
    if zone_hit is not None:
        found, zone_stats = await _composed(
            client, signals, zones, roads, spec, zone_hit[0], zone_hit[1], nav_deadline, None, min(count, COMPOSE_ENOUGH), turn_rules,
            seed_base=COMPOSED_ZONE_SEED_BASE,
        )  # fmt: skip
        composed += [replace(c, start_offset_m=haversine(lat, lon, *c.start)) for c in found]
        compose_stats = {**compose_stats, "zone_m": round(zone_hit[2]), "zone_routes": zone_stats.get("routes", 0), "zone_found": len(found)}
        marks.append(("zone", clock()))
    if practice.active:
        composed, candidates = await _cpu(lambda: ([practice.tag(c, roads) for c in composed], [practice.tag(c, roads) for c in candidates]))
        marks.append(("practice", clock()))
    # 시설 순위 보탬: 구성한 순환을 앞 2 × count개로 자르기 전에 매긴다(자르는 순서에도 들어가게). 위반·조건 충족 여부는 바꾸지 않는다
    rank = await _cpu(facility_ranker, spec, facilities, lat, lon) if features.facility_ranking else None

    def ranked(cands: list[Candidate]) -> list[Candidate]:
        return [replace(c, features={**c.features, "facility": rank(c.analysis)}) for c in cands]

    if rank is not None:
        composed, candidates = await _cpu(lambda: (ranked(composed), ranked(candidates)))
        marks.append(("facility", clock()))
    # 구성한 순환은 위반 0이라 순위 맨 앞을 차지한다. 내비 확인(최대 NAV_CHECK_FACTOR × count)을 다 쓰면 내비가 따라가는
    # round_trip은 재 보지도 못하고 따라가기 어려운 순환이 대체로 나간다(양재·정자 1단계). 앞 2 × count개만 넣는다
    composed = select(spec, composed, 2 * count)
    candidates = composed + candidates
    if not candidates and upstream_errors:
        raise UpstreamUnavailable(f"{upstream_errors}/{seeds} seeds failed")
    # 금지 회전(facilities.TurnRules): 확인된 출처의 금지 회전을 실제로 하는 코스는 내지 않는다(prohibited_turn)
    turn_dropped: list[int] = []

    def illegal(c: Candidate) -> bool:
        bad = route_model.illegal(c.analysis.path)
        if bad:
            turn_dropped.append(c.seed)
        return bad

    marks.append(("extra", clock()))
    reject = illegal if turn_rules is not None else None
    if nav_follow:
        usage: dict[str, int] = {}
        chosen, nav = await choose_navigable(
            client, spec, candidates, count, lat, lon, focus, nav_check_factor, nav_deadline, net, reject, usage=usage
        )
        measured = dict(nav)  # 이번 생성에서 잰 내비 일치(연습 장소 후보를 더해 다시 고를 때 다시 재지 않는다)
        # 늦은 구성: round_trip에 조건에 딱 맞는 코스가 있어 구성을 건너뛰었는데, 내비 확인을 해 보니 1위가 "조건 충족 + 내비가
        # 따라감"이 아니면(조건은 맞지만 내비가 다르게 안내하는 코스뿐) 그때 구성해서 내비가 따라가는 순환을 찾는다
        top_ok = bool(chosen) and not chosen[0].violations and _navigable(nav[chosen[0].seed][1])
        again = level in compose_levels and upstream_errors < seeds and not top_ok
        in_time = nav_deadline is None or clock() < nav_deadline  # 마감이 지났으면 다시 구성하지 않는다
        # 1단계는 앞서 구성했더라도 더 넓게 한 번 더 찾는다(wide). 2·3단계는 구성을 건너뛴 경우에만
        if again and in_time and (level == 1 or not compose_stats):
            late, late_stats = await _composed(
                client, signals, zones, roads, spec, lat, lon, nav_deadline, net, min(count, COMPOSE_ENOUGH), turn_rules,
                wide=level == 1, lane=practice.lane, rings=practice.small_near,
            )  # fmt: skip
            compose_stats = {**{k: compose_stats.get(k, 0) + v for k, v in late_stats.items()}, "late": 1}
            if late:
                if practice.active:
                    late = await _cpu(lambda: [practice.tag(c, roads) for c in late])
                if rank is not None:
                    late = await _cpu(ranked, late)
                candidates = select(spec, late, 2 * count) + candidates
                # 확인 상한은 생성 1건 전체에 건다: 앞에서 GraphHopper로 잰 코스 수만큼 뺀다. 다만 새로 구성한 순환은 적어도
                # count개는 잴 수 있게 한다(앞에서 상한을 다 썼으면 늦은 구성이 헛일이 된다). 전체는 (NAV_CHECK_FACTOR + 1) × count 이하
                spent = min(usage.get("verified", 0), (nav_check_factor - 1) * count)
                chosen, nav = await choose_navigable(
                    client, spec, candidates, count, lat, lon, focus, nav_check_factor, nav_deadline, net, reject, known=nav, spent=spent
                )
                measured |= nav
    else:
        chosen, nav = choose_plain(spec, candidates, count, focus, reject)
        measured = {}
    # 연습 장소에서 시작하는 후보: 원래 탐색(round_trip·구성·추가 탐색·늦은 구성)과 고르기가 다 끝난 뒤에 만들어(계산 스레드·경로
    # 엔진을 원래 탐색과 나눠 쓰지 않는다) 후보 풀에 더하고 같은 규칙으로 다시 고른다. 원래 탐색의 판단은 이 후보와 상관없다.
    # 다시 고를 때는 새로 재지 않는다(확인 상한을 다 쓴 것으로 두고 이미 잰 값만 쓴다). 원래 1위는 빠지지 않는다(keep_top)
    place_stats: dict[str, int] | None = None
    place_starts: dict[int, str] = {}
    if features.practice_place_courses and level == 1 and layers.practice_places is not None and upstream_errors < seeds:
        found_places, place_nav, place_starts, place_stats = await place_start_candidates(
            client, layers, features, spec, lat, lon, nav_deadline, count, nav_follow, now
        )
        marks.append(("place", clock()))
        if found_places and rank is not None:
            found_places = await _cpu(ranked, found_places)  # 시설 순위 보탬을 켰으면 다른 후보와 같은 값을 매긴다
        if found_places:
            top = chosen[0] if chosen else None
            candidates = candidates + found_places
            if nav_follow:
                chosen, nav = await choose_navigable(
                    client, spec, candidates, count, lat, lon, focus, nav_check_factor, nav_deadline, net, reject,
                    known={**measured, **nav, **place_nav}, spent=nav_check_factor * count,
                )  # fmt: skip
            else:
                chosen, nav = choose_plain(spec, candidates, count, focus, reject)
            chosen, nav, kept = keep_top(chosen, nav, top, {**measured, **nav} if nav_follow else {}, count)
            place_stats["chosen"] = sum(1 for c in chosen if "practicePlace" in c.features)
            place_stats["keptTop"] = int(kept)
    start_warnings = None
    if zone_hit is not None and any(c.seed >= COMPOSED_ZONE_SEED_BASE for c in chosen):
        chosen, nav = with_nearby_course(spec, chosen, nav, candidates, count, focus, reject)
        start_warnings = await zone_start_warnings(client, layers, features, (lat, lon), chosen, nav_deadline)
        marks.append(("zone_approach", clock()))
    if place_starts:
        start_warnings = {**(start_warnings or {}), **{c.seed: place_starts[c.seed] for c in chosen if c.seed in place_starts}} or None
    plan_ = _finish_plan(
        spec, lat, lon, chosen, nav, signals, zones, roads, now, level, len(candidates), compose_stats,
        {
            "upstream_errors": upstream_errors,
            "route_errors": route_errors,
            "zone_areas": len(models[0].get("areas", {}).get("features", [])),
            "zones_relaxed": zones_relaxed,
            "extra_searched": extra_searched,
            "turn_dropped": len(turn_dropped),
            "nav_cut": nav_deadline is not None and asyncio.get_running_loop().time() >= nav_deadline,
            "nav_follow": nav_follow,
            **({"practice_places": place_stats} if place_stats is not None else {}),
            **({"practice": {"laneFill": practice.lane_fill and round(practice.lane_fill, 3), "lane": practice.lane, "smallNear": len(practice.small_near)}} if practice.active or practice.lane_fill is not None else {}),
            "ms": {name: round((t - prev) * 1000) for (_, prev), (name, t) in zip(marks, [*marks[1:], ("choose", clock())])},
        },
    )
    seen = None if facilities is None else {c.seed: course_facilities(c.analysis.path, facilities) for c in plan_.chosen}
    limits = None
    # speed_roads: 제한속도에만 쓰는 도로 레이어(관측값이 더 많은 타일). 없으면 코스 선택에 쓴 레이어로 만든다
    speed_layer = layers.speed_roads if layers.speed_roads is not None else roads
    if features.speed_limits and (speed_layer is not None or zones is not None):
        limits = await _cpu(lambda: {c.seed: speed_limits(c.analysis.path, speed_layer, zones) for c in plan_.chosen})
    return replace(plan_, nav_follow=nav_follow, facilities=seen, speed_limits=limits, start_warnings=start_warnings)


def with_nearby_course(spec, chosen, nav, candidates, count, focus, reject):
    """연습 구역 코스(seed ≥ COMPOSED_ZONE_SEED_BASE)만 고른 응답에 요청 좌표 근처 후보 중 순위 1위(위반이 있어도) 1개를 더한다:
    시작점까지 가기 어려우면 사용자가 가까운 코스를 고를 수 있게. 내비 일치는 앞서 잰 값, 없으면 회전 기준 경유지와 None."""
    if len(chosen) >= count or any(c.seed < COMPOSED_ZONE_SEED_BASE for c in chosen):
        return chosen, nav
    for c in select(spec, [c for c in candidates if c.seed < COMPOSED_ZONE_SEED_BASE], len(candidates), focus):
        if (reject is None or not reject(c)) and len(_distinct_courses([*chosen, c])) > len(chosen):
            known = nav.get(c.seed) or (pick_waypoints(c.analysis.path, c.analysis.maneuvers), None)
            return [*chosen, c], {**nav, c.seed: known}
    return chosen, nav


def keep_top(chosen: list[Candidate], nav: dict, top: Candidate | None, known: dict, count: int):
    """연습 장소 후보를 더해 다시 고른 뒤에도 원래 1위(top)가 남게 한다. 빠졌으면(조건 충족 장소 코스가 생겨 위반 있는 원래 1위가
    "조건 충족 코스가 있으면 위반 코스를 내지 않는다" 규칙으로 빠진 경우 등) 끝에 다시 넣는다(count를 넘으면 마지막 것과 바꾼다).
    반환: (고른 코스, 내비, 다시 넣었는지)."""
    if top is None or any(c.seed == top.seed for c in chosen):
        return chosen, nav, False
    kept = [*chosen[: count - 1], top]
    entry = known.get(top.seed) or nav.get(top.seed) or (pick_waypoints(top.analysis.path, top.analysis.maneuvers), None)
    return kept, {**nav, top.seed: entry}, True


async def place_start_candidates(
    client, layers: Layers, features: Features, spec: LevelSpec, lat: float, lon: float, deadline: float | None, count: int,
    nav_follow: bool, now: datetime | None = None,
) -> tuple[list[Candidate], dict, dict[int, str], dict[str, int]]:
    """1단계 연습 장소에서 시작하는 후보(README 3장, 위 PLACE_START_* 상수 설명).

    장소마다: 들어가는 자리 중심 1단계 구성(_composed, 장소당 1회) → 코스 위반 0이고 시작 교차로가 들어가는 자리 PLACE_START_MAX_M 안인
    순환을 순위대로 PLACE_LOOP_TRIES개까지 들어가는 자리와 이어 본다(entry_course: 들어가는 자리에서 시작해 돌아오는 코스, 이은 코스 전체가
    1단계 조건을 지켜야 한다) → 요청 좌표 → 들어가는 자리 1단계 접근 검사(level1_approach). 코스 시작점(start·destination)은 들어가는 자리다. 접근을 검사하지 못하면(마감·경로 엔진 무응답·분석
    실패) 또는 1단계 모델로 갈 길이 없으면(경로 없음·금지 회전) 그 후보는 내지 않는다(모름을 통과로 보지 않는다). 접근이 1단계 조건을
    넘으면 그 위반을 features["approachViolations"]에 담아 순위·고르기에만 센다(rank_violations). 내비 경유지는 nav_follow일 때 시작점
    기준으로 잰다(nav_waypoints). 마감을 넘기면 그때까지 만든 것만 낸다.

    반환: (후보, seed → (경유지, 내비 일치), seed → 시작점까지 경고 한 줄, 기록)."""
    clock = asyncio.get_running_loop().time
    origin = (lat, lon)
    stats = {"places": 0, "loops": 0, "approachFailed": 0, "approachViolating": 0, "ok": 0}
    found: list[Candidate] = []
    nav: dict = {}
    warnings: dict[int, str] = {}
    store = layers.practice_places
    picked = store.course_places(lat, lon, PLACE_START_TRIES, now, radius_m=PLACE_START_RADIUS_M, nearest=True)
    for i, place in enumerate(picked):
        if deadline is not None and clock() >= deadline:
            stats["cut"] = 1
            break
        stats["places"] += 1
        entry = place.course_entry
        loops, _ = await _composed(
            client, layers.signals, layers.zones, layers.roads, spec, entry[0], entry[1], deadline, None, min(count, COMPOSE_ENOUGH),
            layers.turn_rules, seed_base=PLACE_SEED_BASE + i * PLACE_SEED_STEP, keep_raw=True,
        )  # fmt: skip
        near = [c for c in loops if not c.violations and haversine(entry[0], entry[1], *c.start) <= PLACE_START_MAX_M]
        if not near:
            continue
        stats["loops"] += 1
        c = None
        for loop_c in select(spec, near, PLACE_LOOP_TRIES):
            c = await entry_course(client, layers, spec, loop_c, entry, deadline, clock)
            if c is not None:
                break
            stats["entryViolating"] = stats.get("entryViolating", 0) + 1
        if c is None:
            continue
        remaining = None if deadline is None else max(0.0, deadline - clock())
        try:
            a = await asyncio.wait_for(level1_approach(client, layers, features, origin, entry), remaining)
        except (TimeoutError, UpstreamUnavailable):
            a = None
        if a is None or a.distance_m is None:
            stats["approachFailed"] += 1
            continue
        extra = list(a.violations)
        stats["approachViolating"] += bool(extra)
        c = replace(c, start=tuple(entry), start_offset_m=haversine(lat, lon, *entry), features={
            **c.features, "practicePlace": {"id": place.id, "name": place.name, "entrance": place.entrance is not None},
            **({"approachViolations": extra} if extra else {}),
            **({"aisle": {"path": [list(pt) for pt in place.aisle_path], "lengthM": place.aisle_m}} if place.aisle_path else {}),
        })  # fmt: skip
        stats["aisle"] = stats.get("aisle", 0) + bool(place.aisle_path)
        if a.hard:
            warnings[c.seed] = START_APPROACH_WARNING
        if nav_follow:
            nav[c.seed] = await nav_waypoints(client, *entry, c.analysis, deadline, via=c.via)
        found.append(c)
        stats["ok"] += 1
    return found, nav, warnings, stats


async def entry_course(client, layers: Layers, spec: LevelSpec, c: Candidate, entry, deadline: float | None, clock) -> Candidate | None:
    """구성한 순환 c를 들어가는 자리에서 시작해 들어가는 자리로 돌아오는 코스로 만든다. 시작 교차로가 PLACE_ENTRY_SNAP_M 안이면 그대로,
    아니면 들어가는 자리 → 시작 교차로, 시작 교차로 → 들어가는 자리를 1단계 모델로 받아 앞뒤에 잇고(join_routes) 이은 경로 전체를 다시
    분석한다(이음매 회전도 센다). 1단계 위반이 생기거나 연결을 받지 못하면 None."""
    if haversine(entry[0], entry[1], *c.start) <= PLACE_ENTRY_SNAP_M:
        return c
    if c.raw is None:
        return None
    remaining = None if deadline is None else max(0.0, deadline - clock())
    try:
        out_leg, back_leg = await asyncio.wait_for(asyncio.gather(
            client.route([tuple(entry), c.start], custom_model=spec.custom_model), client.route([c.start, tuple(entry)], custom_model=spec.custom_model),
        ), remaining)  # fmt: skip
    except (TimeoutError, UpstreamUnavailable, RouteNotFound):
        return None
    joined = join_routes([out_leg, c.raw, back_leg])
    try:
        a = await _cpu(analyze, joined, layers.signals, layers.zones, layers.roads)
    except Exception:  # noqa: BLE001 (분석 실패는 우리 버그: 기록하고 이 후보만 뺀다)
        log.exception("entry_course_analysis_failed")
        return None
    joined_c = score(spec, c.seed, a)
    if joined_c.violations or prohibited_turn(a.path, layers.turn_rules):
        return None
    link = {"loopStart": [round(c.start[0], 6), round(c.start[1], 6)], "outM": round(float(out_leg["distance"])),
            "backM": round(float(back_leg["distance"]))}  # fmt: skip
    return replace(c, analysis=a, violations=[], raw=None, features={**c.features, "entryLink": link})


def join_routes(parts: list[dict]) -> dict:
    """GraphHopper 경로 응답 여러 개를 하나로 잇는다. 이음매마다 경유지 표시(sign 5)를 넣어 다음 첫 안내의 꺾임을 경로 기하로 다시
    보게 한다(analysis.via_turn_sign: 이음매의 좌·우회전·유턴을 센다). 앞 경로의 도착 안내(sign 4)는 빼고 마지막 것만 둔다."""
    coords: list = []
    instructions: list = []
    for k, part in enumerate(parts):
        pts = part["points"]["coordinates"]
        offset = 0 if not coords else len(coords) - 1
        body = pts if not coords else pts[1:]
        if coords and pts[0][:2] != coords[-1][:2]:
            body, offset = pts, len(coords)
        last = k == len(parts) - 1
        if coords:
            instructions.append({"sign": 5, "street_name": "", "interval": [offset, offset], "distance": 0.0})
        for ins in part["instructions"]:
            if ins["sign"] == 4 and not last:
                continue
            instructions.append({**ins, "interval": [ins["interval"][0] + offset, ins["interval"][1] + offset]})
        coords += body
    return {"distance": sum(float(p["distance"]) for p in parts), "points": {"type": "LineString", "coordinates": coords},
            "instructions": instructions}  # fmt: skip


async def zone_start_warnings(client, layers: Layers, features: Features, origin, chosen, deadline: float | None) -> dict[int, str]:
    """연습 구역 코스마다 요청 좌표 → 시작점 길을 1단계로 검사해(level1_approach) 위반이면 경고 한 줄. 경로 엔진 무응답·마감이면 말하지 않는다."""
    zone = [c for c in chosen if c.seed >= COMPOSED_ZONE_SEED_BASE and c.start is not None]
    timeout = None if deadline is None else max(0.0, deadline - asyncio.get_running_loop().time())
    tasks = [asyncio.create_task(level1_approach(client, layers, features, origin, c.start)) for c in zone]
    if not tasks:
        return {}
    done, pending = await asyncio.wait(tasks, timeout=timeout)
    for t in pending:
        t.cancel()
    out = {}
    for c, t in zip(zone, tasks):
        a = t.result() if t in done and t.exception() is None else None
        if a is not None and not a.level_ok and (a.hard or a.distance_m is None):
            out[c.seed] = START_APPROACH_UNKNOWN if a.distance_m is None else START_APPROACH_WARNING
    return out


def _finish_plan(
    spec: LevelSpec,
    lat: float,
    lon: float,
    chosen: list[Candidate],
    nav: dict,
    signals: SignalIndex,
    zones: ZoneLayer | None,
    roads: RoadLayer | None,
    now: datetime | None,
    level: int,
    n_candidates: int,
    compose_stats: dict[str, int],
    search_fields: dict[str, Any],
) -> "Plan":
    """기록 한 줄(courses_generated)을 남기고 Plan을 만든다. 고른 코스가 없으면 NoCourse."""
    log.info(
        "courses_generated",
        extra={
            "fields": {
                "level": level,
                "candidates": n_candidates,
                "chosen": len(chosen),
                "strict": sum(1 for c in chosen if not c.violations),
                # 조건 기반 구성(composer): 순환 수, 확정 요청 수, 확정 경로가 순환을 따라가지 않아 버린 수, 고른 코스 중 구성한 것
                "composed": {**compose_stats, "chosen": sum(1 for c in chosen if c.start is not None)} if compose_stats else None,
                **search_fields,
                "nav_checked": len(nav),
                "nav_below_min": sum(1 for c in chosen if not _navigable(nav[c.seed][1])),
                # 마감 뒤에는 확인 못 한 코스(None)는 통과, 일부만 재서 낮게 나온 코스는 탈락이라 순위가 뒤집힐 수 있다.
                # 어느 코스가 확인 없이 나갔고 몇 개가 잰 값으로 빠졌는지 남긴다
                "nav_unverified_seeds": [c.seed for c in chosen if nav[c.seed][1] is None],
                "nav_dropped_low": sum(1 for _, m in nav.values() if m is not None and m < NAV_MIN_MATCH)
                - sum(1 for c in chosen if not _navigable(nav[c.seed][1])),
            }
        },
    )
    if not chosen:
        raise NoCourse("no usable candidate")
    attribution = signals.attribution_at(lat, lon) + zone_attribution(zones, [c.analysis for c in chosen])
    if roads is not None and any(c.analysis.road and c.analysis.road.matched_share for c in chosen):
        attribution += roads.attribution_at(lat, lon)
    notes = region_notes(signals, roads, lat, lon, [c.analysis for c in chosen])
    return Plan(spec, lat, lon, chosen, nav, attribution, zones, now or datetime.now(UTC), notes)


def region_notes(
    signals: SignalIndex, roads: RoadLayer | None, lat: float, lon: float, analyses: list[Analysis]
) -> tuple[str, ...]:
    """레이어는 있는데 이 지역 자료가 없거나 모자라면 알린다. 레이어 자체가 없으면(배포 문제) 말하지 않는다."""
    out = []
    if len(signals) and not signals.near(lat, lon, SIGNAL_CHECK_M):
        out.append(NOTE_NO_SIGNALS)
    if roads is not None and any(a.road is None or a.road.speed_verified_share < ROAD_SPEED_MIN_SHARE for a in analyses):
        out.append(NOTE_ROAD_SPEED_SPARSE)
    return tuple(out)


def render(p: Plan, count: int) -> dict[str, Any]:
    """Plan의 앞 count개를 4.1 형식으로. 대체 안내·출처는 잘라낸 코스 기준으로 다시 만든다."""
    chosen = p.chosen[:count]
    starts = p.start_warnings or {}
    courses = [course_json(c, p.spec.level, p.lat, p.lon, *p.nav[c.seed], starts.get(c.seed)) for c in chosen]
    # 엔진 사정 설명(비보호 간주, 대체 선택, 보호구역 어림, 지역 자료 부족)은 사용자에게 보이는 dataNotes가 아니라 코스 debug.notes에
    # 둔다(ARCHITECTURE.md 4.1: dataNotes는 운전자에게 필요한 안내만, 보통 []). 조건 미충족 내용은 코스 warnings가 알린다
    notes = data_notes(p.spec, chosen, school_note(courses, p.zones) + list(p.region_notes))
    for c, course in zip(chosen, courses):
        course["debug"]["notes"] = notes
        _, offset = aisle_prefix(c)  # 통로 순환을 붙인 장소 코스: 진행 거리를 통로 길이만큼 민다
        shift = round(offset)
        if p.facilities and p.facilities.get(c.seed):
            course["facilities"] = {k: [{**x, "alongM": x["alongM"] + shift} for x in v] for k, v in p.facilities[c.seed].items()} if shift \
                else p.facilities[c.seed]
        if p.speed_limits and p.speed_limits.get(c.seed):
            course["speedLimits"] = [{**x, "fromM": x["fromM"] + shift, "toM": x["toM"] + shift} for x in p.speed_limits[c.seed]] if shift \
                else p.speed_limits[c.seed]
    return {
        "schemaVersion": SCHEMA_VERSION,
        "origin": {"lat": p.lat, "lon": p.lon},
        "generatedAt": p.generated_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dataNotes": [],
        "attributions": attributions(p.attribution),
        "courses": courses,
    }


async def generate(
    client: GraphHopperClient,
    layers: Layers,
    lat: float,
    lon: float,
    level: int,
    count: int,
    seeds: int = DEFAULT_SEEDS,
    now: datetime | None = None,
    focus: frozenset[str] = frozenset(),
    nav_check_factor: int = NAV_CHECK_FACTOR,
    compose_always: bool = False,
    features: Features = Features(),
) -> dict[str, Any]:
    """4.1 형식 응답(plan + render). 스크립트·테스트용. 서버는 plan을 캐시하고 count마다 render한다."""
    p = await plan(
        client, layers, lat, lon, level, count, seeds, now, focus, nav_check_factor,
        compose_always=compose_always, features=features,
    )  # fmt: skip
    return render(p, count)


async def route_skills(
    client: GraphHopperClient,
    layers: Layers,
    origin: tuple[float, float],
    destination: tuple[float, float],
) -> dict[str, Any]:
    """목표 경로(출발 → 도착)를 운전 기술로 분해한다(IDEA 3.1, ARCHITECTURE.md 4.2 `/v1/route-skills`).

    경로는 GraphHopper 기본 차량 경로(단계 조건·구역 감점 없음)다. 사용자가 실제로 갈 길에 가깝게 본다.
    경로가 없으면 NoCourse, GraphHopper가 답하지 않으면 UpstreamUnavailable.
    """
    signals, zones, roads = layers.signals, layers.zones, layers.roads
    a = await _route_analysis(client, signals, origin, destination, zones, roads)
    return {
        "schemaVersion": SCHEMA_VERSION,
        "distanceM": a.distance_m,
        "skillCounts": dict(sorted(a.skill_counts.items())),
        "maneuvers": maneuvers_json(a),
        "warnings": route_warnings(a),
        "dataNotes": [],  # 엔진 사정 설명은 내지 않는다(render와 같은 규칙)
        "attributions": attributions(route_attribution(a, signals, zones, roads)),
    }


async def _route_analysis(
    client: GraphHopperClient,
    signals: SignalIndex,
    origin: tuple[float, float],
    destination: tuple[float, float],
    zones: ZoneLayer | None,
    roads: RoadLayer | None,
) -> Analysis:
    """출발 → 도착 기본 차량 경로 1회 + 분석. 경로가 없으면 NoCourse, 분석 예외는 AnalysisFailed."""
    try:
        gh_path = await client.route([origin, destination])
    except RouteNotFound as e:
        raise NoCourse(str(e)) from e
    try:
        # 계산 스레드에서: 분석은 동기 CPU이고 도로 타일 캐시 잠금(TiledRoadLayer._lock)을 잡는다
        return await _cpu(analyze, gh_path, signals, zones, roads)
    except Exception as e:
        raise AnalysisFailed("route analysis failed") from e


def route_notes(
    a: Analysis, signals: SignalIndex, zones: ZoneLayer | None, roads: RoadLayer | None, first: str | None = NOTE_UNKNOWN_LEFT
) -> list[str]:
    """목표 경로 응답의 dataNotes(사용자 안내만): first(route-skills는 비보호 간주 안내), 보호구역 어림(원 어림 진입이 있을 때), 지역 자료 부족."""
    lat, lon = a.path[0]
    notes = [first] if first else []
    if zones is not None and any(m.skill == SCHOOL_ZONE and m.confidence == ESTIMATED for m in a.maneuvers):
        notes.append(NOTE_SCHOOL_ESTIMATE.format(m=round(zones.buffer_m)))
    notes += region_notes(signals, roads, lat, lon, [a])
    return notes


def route_attribution(a: Analysis, signals: SignalIndex, zones: ZoneLayer | None, roads: RoadLayer | None) -> list[str]:
    """목표 경로의 레이어 출처(출발지 지역 기준). 도로 출처는 경로가 도로 레이어에 붙었을 때만."""
    lat, lon = a.path[0]
    attribution = signals.attribution_at(lat, lon) + zone_attribution(zones, [a])
    if roads is not None and a.road is not None and a.road.matched_share:
        attribution += roads.attribution_at(lat, lon)
    return attribution


GOAL_LEVEL = 4
# 응답 경로 점 수 상한. 앱 CourseJson은 5,000점을 넘는 코스를 조용히 버린다(MAX_PATH_POINTS). 여유를 두고 4,000
MAX_PATH_POINTS = 4000


def cap_path(path: list[list[float]], max_points: int = MAX_PATH_POINTS) -> list[list[float]]:
    """점이 max_points를 넘으면 Douglas-Peucker로 줄인다(허용 오차 1m에서 시작해 두 배씩). 처음·끝 점은 남는다.

    회전 지점의 distanceFromStartM은 원래 경로로 잰 값을 그대로 둔다(줄인 선은 모서리를 깎아 조금 짧다)."""
    if len(path) <= max_points:
        return path
    lat0 = path[0][0]
    kx = 111_320.0 * math.cos(math.radians(lat0))
    line = shapely.LineString([((lon - path[0][1]) * kx, (lat - lat0) * 111_320.0) for lat, lon in path])
    tolerance = 1.0
    while True:
        xs = shapely.get_coordinates(line.simplify(tolerance, preserve_topology=False))
        if len(xs) <= max_points:
            return [[round(lat0 + y / 111_320.0, 6), round(path[0][1] + x / kx, 6)] for x, y in xs]
        tolerance *= 2


async def goal_course(
    client: GraphHopperClient,
    layers: Layers,
    origin: tuple[float, float],
    destination: tuple[float, float],
    nav_deadline: float | None = None,
    now: datetime | None = None,
    features: Features = Features(),
) -> dict[str, Any]:
    """목표 경로(출발 → 도착)를 4단계 편도 코스 1개로(4.1 코스 형식, `/v1/goal-course`).

    경로는 route_skills와 같은 기본 차량 경로(단계 조건·구역 감점 없음)라 단계 위반을 세지 않는다. 경유지는 편도로
    출발 → 경유지1 → 경유지2 → 도착을 확인해 고른다(nav_waypoints). 분석 경로 자체가 GraphHopper 기본 경로라 경유지 없이
    확인하면 늘 일치해 아무것도 검증하지 못하고, 다른 내비를 이 경로에 묶는 수단은 연습 회전 뒤 경유지뿐이라 항상 2개를
    시도한다. 잰 일치도가 모두 NAV_MIN_MATCH 미만이면 경유지 없이 WARN_NAV_DIFFERS를 붙인다. 하나도 재지 못하면
    (GraphHopper 무응답·마감) 회전 기준 경유지를 일치도 None(확인 못 함)으로 준다(순환 코스와 같은 규칙).

    레이어·스위치는 순환 코스와 같은 묶음(layers, features)이다. 시설 레이어가 있으면 선택 필드 facilities를 싣는다.
    금지 회전 레이어는 쓰지 않는다: 목표 경로는 사용자의 실제 길 하나라 다른 경로를 고를 수 없고, 거절(NoCourse → 404)하면 앱이
    "연습 코스를 찾지 못했어요"라는 맞지 않는 문장을 보인다. 목표 전용 안내는 앱 계약과 함께 따로 정한다. 시설 순위 보탬은 4단계에 규칙이 없다.
    """
    signals, zones, roads = layers.signals, layers.zones, layers.roads
    a = await _route_analysis(client, signals, origin, destination, zones, roads)
    waypoints, nav_match = await nav_waypoints(client, origin[0], origin[1], a, nav_deadline, destination)
    warnings = route_warnings(a)
    if nav_match is not None and nav_match < NAV_MIN_MATCH:
        waypoints = []
        warnings.append(WARN_NAV_DIFFERS)
    speed_layer = layers.speed_roads if layers.speed_roads is not None else roads
    limits = await _cpu(speed_limits, a.path, speed_layer, zones) if features.speed_limits else None
    seen = await _cpu(course_facilities, a.path, layers.facilities) if layers.facilities is not None else None
    path = await _cpu(cap_path, a.path)
    streets = [s for s, _ in sorted(a.street_lengths.items(), key=lambda kv: -kv[1])][:2]
    (o_lat, o_lon), (d_lat, d_lon) = origin, destination
    course = {
        "id": f"L4-G-{o_lat:.3f}-{o_lon:.3f}-{d_lat:.3f}-{d_lon:.3f}-{path_hash(path)}",
        "level": GOAL_LEVEL,
        "title": f"{'·'.join(streets)} 경유 목표 경로" if streets else "목표 경로",
        "distanceM": a.distance_m,
        "destination": {"lat": path[-1][0], "lon": path[-1][1]},
        "path": path,
        "waypoints": waypoints,
        "maneuvers": maneuvers_json(a),
        "skillCounts": dict(sorted(a.skill_counts.items())),
        "warnings": warnings,
        # 구간별 제한속도·시설(선택). 진행 거리는 줄이기 전 경로(a.path) 기준이다(회전 지점 distanceFromStartM과 같다)
        **({"speedLimits": limits} if limits else {}),
        **({"facilities": seen} if seen else {}),
        "debug": {
            "navMatch": nav_match,
            **({"road": a.road.as_debug()} if a.road is not None else {}),
            # 목표 경로는 서버가 고른 코스가 아니라 "골랐어요" 문장 대신, 신호 정보 없는 좌회전이 있을 때만 남긴다
            "notes": route_notes(a, signals, zones, roads, NOTE_GOAL_UNKNOWN_LEFT if a.skill_counts.get(LEFT_TURN_UNKNOWN) else None),
        },
    }
    return {
        "schemaVersion": SCHEMA_VERSION,
        "origin": {"lat": o_lat, "lon": o_lon},
        "generatedAt": (now or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dataNotes": [],
        "attributions": attributions(route_attribution(a, signals, zones, roads)),
        "courses": [course],
    }
