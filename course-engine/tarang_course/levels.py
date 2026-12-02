"""단계별 코스 조건(IDEA 3.2). 거리와 횟수는 가설이며 시험 주행으로 조정한다.

- 1단계 출발·정지: 2km 안팎, 우회전 위주, 유턴·회전교차로 없음, 저속 일반도로. 신호 정보 없는 좌회전은 한적한 길의 좌회전만
  (교차로에 모인 길이 모두 이면도로 등급·편도 1차로 이하·50km/h 이하, roads.junction_quiet) QUIET_LEFT_MAX_L1곳까지.
  큰길과 만나는 비보호 좌회전은 없음. 2·3단계도 한적한 좌회전을 1단계보다 적게 허용하지 않는다(서열 역전 없음)
- 2단계 기술 하나: 3km, 신호 좌회전 2회 이상(L2_REQUIRED), 그보다 어려운 요소(유턴·회전교차로, BEYOND_L2) 없음
- 3단계 기술 조합: 4.5km, 2단계 조건(L2_REQUIRED)에 더해 2단계가 막는 기술(BEYOND_L2) 1회 이상, 간선(primary) 허용, 유턴 1회까지,
  신호 정보 없는 좌회전 없음. 조건에 딱 맞는 코스가 없으면 조건에 가까운 순으로 고른다(가중 위반, 같으면 2단계 조건을 채운 코스 먼저: RANK_L3)
- 4단계 목표 경로 연습: 6km, 기술 2종 이상, 신호 정보 없는 좌회전 허용, 유턴 2회까지

보호구역·사고다발지역(zones): 1–2단계는 어린이·노인보호구역을 강하게 감점하고 2020년 이후 사고다발지역을 막는다.
3단계는 셋 다 약하게 감점, 4단계는 그대로 둔다. 보호구역을 막지 않고 감점하는 이유는 zones 모듈 설명 참고.
"""

from dataclasses import dataclass, field, replace
from typing import Any

from .analysis import (
    LEFT_TURN_SIGNALIZED,
    LEFT_TURN_UNKNOWN,
    RIGHT_TURN,
    ROUNDABOUT,
    SCHOOL_ZONE,
    U_TURN,
)
from .roads import FAST_ROAD, MAJOR_ROAD, WIDE_ROAD
from .zones import ACCIDENT_HOTSPOTS, ELDERLY_ZONES, SCHOOL_ZONES

# 내부 판정 키(응답 skill 값이 아니다): 신호 정보 없는 좌회전 중 한적한 길의 좌회전(analysis.Maneuver.quiet).
# violations()는 LEFT_TURN_UNKNOWN 수에서 이만큼 빼고 따로 센다
QUIET_LEFT = "QUIET_LEFT"
QUIET_LEFT_MAX_L1 = 2  # 실측으로 정한 값(README 3장). 초보 2km 코스에 마주 오는 차를 보고 도는 좌회전 2번까지
# 2단계와 3단계의 경계(한 곳에서 정한다). 2단계는 L2_REQUIRED를 요구하고 BEYOND_L2를 막는다. 3단계는 L2_REQUIRED를 그대로 요구하고
# BEYOND_L2 중 하나 이상을 더 요구한다. 그래서 3단계 조건에 딱 맞는 코스는 2단계 코스가 될 수 없고, 2단계의 기술이 빠지지도 않는다
L2_REQUIRED = {LEFT_TURN_SIGNALIZED: 2}
BEYOND_L2 = (U_TURN, ROUNDABOUT)  # 엔진이 가려내는 회전 기술(analysis) 중 2단계에 없는 것

BLOCK_MOTORWAY_TRUNK = {"if": "road_class == MOTORWAY || road_class == TRUNK || road_class_link", "multiply_by": "0"}

# 구역 id → custom_model multiply_by. 가설값이며 시험 주행으로 조정한다
AVOID_ZONES = {SCHOOL_ZONES: "0.05", ELDERLY_ZONES: "0.05", ACCIDENT_HOTSPOTS: "0"}
MILD_ZONES = {SCHOOL_ZONES: "0.5", ELDERLY_ZONES: "0.5", ACCIDENT_HOTSPOTS: "0.5"}

# 같은 조건 안의 순위 키(engine.select가 이 순서로 정렬한다. 이름 → 함수는 engine.RANK_KEYS). 앞 셋은 모든 단계가 같다:
# 가중 위반 → 위반 합계 → 빠진 focus 기술 수(단계 조건이 늘 먼저다). 끝은 지름길 → 시작 거리 → 길이 → seed(결정적)
_RULES_FIRST = ("fallback_cost", "penalty", "missing_focus")
_TIE_BREAK = ("chords", "start_offset", "distance", "seed")
# 1단계: (위반이 같으면) 지금 위치에서 시작하는 코스 → 어린이보호구역을 지나지 않는 코스 → 좌회전 적은 순 → 회전 4곳 이하 → 시설 순위
# 보탬 → 1.0–1.7km → 회전 적은 순 → 보호구역 진입 수. place_start: 연습 장소에서 시작하는 후보(스위치 practice_place_courses)는 위반
# (시작점까지 길의 위반 포함, engine.rank_violations)이 같으면 지금 위치 코스 뒤다. 끄면 모든 후보가 같은 값이라 순서가 그대로다
RANK_L1 = (*_RULES_FIRST, "place_start", "school_any", "lefts", "many_turns", "facility", "outside_easy_range", "turns", "school_entries",
           *_TIE_BREAK)  # fmt: skip
RANK_L2 = (*_RULES_FIRST, "facility", "outside_target", "school_entries", *_TIE_BREAK)
# 3단계(대체 코스가 2단계보다 쉬워 보이지 않게): 벗어난 정도가 같으면 2단계 조건(하한 min_counts)을 채운 코스 → 덜 모자란 코스 →
# 큰길 구간(편도 3차로 이상·제한속도 모르는 간선)이 든 코스 → 우회전 + 한적한 좌회전뿐
RANK_L3 = (*_RULES_FIRST, "min_shortage", "no_big_road", "facility", "outside_target", "school_entries", *_TIE_BREAK)
RANK_L4 = (*_RULES_FIRST, "facility", "outside_target", *_TIE_BREAK)  # 구역을 반영하지 않는다(보호구역 진입 수를 보지 않는다)


@dataclass(frozen=True)
class LevelSpec:
    level: int
    target_m: int
    custom_model: dict[str, Any]
    max_counts: dict[str, int] = field(default_factory=dict)
    min_counts: dict[str, int] = field(default_factory=dict)
    # (기술 묶음, 그 묶음에서 합쳐 채워야 하는 횟수)들: 묶음 안 어느 기술이든 센다. 3단계: 2단계에 없는 기술 중 하나 이상
    min_any: tuple[tuple[tuple[str, ...], int], ...] = ()
    min_distinct_skills: int = 0
    zone_factors: dict[str, str] = field(default_factory=dict)
    # 도로 속성(roads) 구간 수 상한. GraphHopper 태그가 아니라 표준노드링크로 채운 값이라 선택 단계에서 본다
    max_road_stretches: dict[str, int] = field(default_factory=dict)
    # 조건에 딱 맞는 후보가 하나도 없을 때만 더 만들어 보는 순환 목표 거리(2단계 탐색, engine.plan). 기본 탐색 부하는 그대로다
    extra_targets_m: tuple[int, ...] = ()
    rank_keys: tuple[str, ...] = RANK_L4  # 같은 조건 안의 순위 키(위 RANK_L*)

    def with_rank_key(self, key: str, where: str, anchor: str) -> "LevelSpec":
        """순위 키 anchor의 앞(where "before")이나 뒤("after")에 key를 넣은 단계(선택 스위치용). key가 이미 있으면 그대로.
        anchor가 이 단계에 없으면 ValueError: 스위치가 조용히 아무 일도 하지 않는 채로 돌지 않게."""
        if key in self.rank_keys:
            return self
        if anchor not in self.rank_keys:
            raise ValueError(f"{self.level}단계 순위 키에 {anchor}가 없어 {key}를 넣을 자리가 없습니다")
        i = self.rank_keys.index(anchor) + (where == "after")
        return replace(self, rank_keys=(*self.rank_keys[:i], key, *self.rank_keys[i:]))

    @property
    def zone_radius_m(self) -> float:
        """구역을 모을 출발지 반경. 순환 경로는 출발지에서 거리의 절반 넘게 가지 않고, 허용 거리 상한이 목표의 1.5배다."""
        return 0.75 * self.target_m

    def distance_ok(self, distance_m: float) -> bool:
        # round_trip은 가끔 목표의 수 배(실측 9배)이거나 아주 짧은 경로를 돌려준다
        return 0.5 * self.target_m <= distance_m <= 1.5 * self.target_m


LEVELS: dict[int, LevelSpec] = {
    1: LevelSpec(
        level=1,
        target_m=2000,
        custom_model={
            "priority": [
                BLOCK_MOTORWAY_TRUNK,
                {"if": "road_class == PRIMARY", "multiply_by": "0.2"},
                {"if": "max_speed > 60", "multiply_by": "0.1"},
            ]
        },
        max_counts={LEFT_TURN_UNKNOWN: 0, QUIET_LEFT: QUIET_LEFT_MAX_L1, LEFT_TURN_SIGNALIZED: 2, U_TURN: 0, ROUNDABOUT: 0},
        zone_factors=AVOID_ZONES,
        # 2km 순환은 대개 좌회전을 여럿 지난다. 짧은 순환이 블록 한두 개만 돌아 우회전·한적한 좌회전만으로 닫힐 때가 많다(실측)
        extra_targets_m=(1000, 1500),
        # MAJOR_ROAD: 제한속도를 모르는 간선. 금정구 레이어에는 없는 값이라 부산 결과는 그대로다
        max_road_stretches={FAST_ROAD: 0, WIDE_ROAD: 0, MAJOR_ROAD: 0},
        rank_keys=RANK_L1,
    ),
    2: LevelSpec(
        level=2,
        target_m=3000,
        custom_model={
            "priority": [
                BLOCK_MOTORWAY_TRUNK,
                {"if": "max_speed > 60", "multiply_by": "0.3"},
            ]
        },
        min_counts=L2_REQUIRED,
        max_counts={LEFT_TURN_UNKNOWN: 0, QUIET_LEFT: QUIET_LEFT_MAX_L1 + 1, **dict.fromkeys(BEYOND_L2, 0)},
        zone_factors=AVOID_ZONES,
        rank_keys=RANK_L2,
    ),
    3: LevelSpec(
        level=3,
        target_m=4500,
        custom_model={
            "priority": [
                {"if": "road_class == MOTORWAY", "multiply_by": "0"},
                {"if": "road_class == TRUNK", "multiply_by": "0.2"},
                {"if": "max_speed > 70", "multiply_by": "0.3"},
            ]
        },
        max_counts={LEFT_TURN_UNKNOWN: 0, QUIET_LEFT: QUIET_LEFT_MAX_L1 + 2, U_TURN: 1},
        min_counts=L2_REQUIRED,
        min_any=((BEYOND_L2, 1),),
        zone_factors=MILD_ZONES,
        rank_keys=RANK_L3,
    ),
    4: LevelSpec(
        level=4,
        target_m=6000,
        custom_model={
            "priority": [
                {"if": "road_class == MOTORWAY", "multiply_by": "0"},
                {"if": "road_class == TRUNK", "multiply_by": "0.5"},
            ]
        },
        max_counts={U_TURN: 2},
        min_distinct_skills=2,
        rank_keys=RANK_L4,
    ),
}


@dataclass(frozen=True)
class FacilityPrefs:
    """시설 순위 보탬(TARAANG_FACILITY_RANKING, engine.facility_ranker). 단계 조건이 아니라 같은 위반 안의 순서만 바꾼다.

    시설 레이어는 "있는 것만 안다"(지역마다 채움이 다르다). 그래서 위험 쪽은 알려진 시설이 기준을 넘을 때만 뒤로 보내고(기준 이하와
    0개는 같다), 감속 시설 선호는 출발지 주변 레이어가 채워진 지역(CALMING_COVERAGE_MIN)에서만 켠다."""

    # 감속 시설(과속방지턱·신호 없는 고원식 횡단보도)을 이만큼 번 이상 지나는 코스를 먼저(0이면 보지 않는다). 고유 시설 수가 아니라
    # 지나는 횟수다: 같은 턱을 갈 때·올 때 지나면 2번(facilities.calming_hits, 응답 facilities 항목 수와 같은 셈)
    calming_min: int = 0
    crossings_per_km_max: float | None = None  # 신호 없는 횡단보도가 km당 이보다 많으면 뒤로(None이면 보지 않는다)
    avoid_speed_cameras: bool = False  # 속도 단속 카메라를 지나는 코스를 뒤로


# 단계별 시설 순위 보탬. 숫자는 모두 코칭 가설값이다(시험 주행 전, 근거는 README 3장 "시설 순위 보탬").
# 1단계(출발·정지): 감속 시설을 2번 이상 지남(감속·정지를 되풀이해 연습), 신호 없는 횡단보도 km당 4곳 초과·속도 단속 카메라는 뒤로.
# 2단계: 신호 없는 횡단보도를 1단계의 두 배까지 허용. 3단계는 제한하지 않는다. 4단계(목표 경로)는 사용자의 실제 길이라 보지 않는다
FACILITY_PREFS: dict[int, FacilityPrefs] = {
    1: FacilityPrefs(calming_min=2, crossings_per_km_max=4.0, avoid_speed_cameras=True),
    2: FacilityPrefs(crossings_per_km_max=8.0),
}
# 출발지에서 단계의 구역 반경(LevelSpec.zone_radius_m) 안 감속 시설 점이 이보다 적으면 그 지역 레이어가 비었다고 보고 감속 시설
# 선호를 끈다(알려진 몇 점이 코스를 고르지 않게). 21곳 실측 분포는 README 3장
CALMING_COVERAGE_MIN = 20

# --- 연습 장소·길 유형(docs/research/PRACTICE_PLACES_20261201.md 5장, README 3장 "연습 길 유형"). 숫자는 모두 코칭 가설값(시험 주행 전) ---
PRACTICE_LEVEL = 3  # 편도 2차로(F)·소형 회전교차로(K)를 쓰는 단계(기술 조합)
# F 편도 2차로 차선 변경 구간(engine.Features.multi_lane_practice, practice.lane_change_way): 편도 2차로, 제한속도 관측값
# MULTI_LANE_MAX_KMH 이하 또는 5030 어림값 MULTI_LANE_ESTIMATED_KMH 이하, secondary·tertiary(primary는 관측 제한속도가 있을 때만)
MULTI_LANE_ONE_WAY = 2
MULTI_LANE_MAX_KMH = 60
MULTI_LANE_ESTIMATED_KMH = 50
MULTI_LANE_CLASSES = frozenset({"secondary", "tertiary"})
MULTI_LANE_OBSERVED_CLASSES = frozenset({"primary"})
MULTI_LANE_MIN_M = 300  # 이어진 길이 하한: 차로를 한 번 바꾸고 돌아올 거리
MULTI_LANE_FILL_MIN = 0.3  # 출발지 반경 안 후보 등급 도로 길이 중 차로 수를 아는 비율이 이보다 낮으면 끈다("모름"을 근거로 쓰지 않는다)
PRACTICE_RADIUS_M = 1500  # 차로 채움·소형 회전교차로를 보는 출발지 반경(2·3단계 구성 그래프 반경과 같다)
MULTI_LANE_FIRSTS = 8  # 구성기 W1 후보 24개 중 편도 2차로 사슬 끝 교차로로 채우는 수
# 순위 키 자리: 3단계 "큰길 구간" 키 앞(levels.RANK_L3의 no_big_road)
MULTI_LANE_RANK = ("lane_change", "before", "no_big_road")
# K 소형 회전교차로(engine.Features.roundabout_practice, practice.Roundabout): 회전교차로 way 차로 1개, 또는 차로를 모르면
# 반지름 SMALL_ROUNDABOUT_RADIUS_M 이하. mini_roundabout은 소형. 차로를 알고 MULTI_LANE_ONE_WAY 이상이면 다차로
SMALL_ROUNDABOUT_RADIUS_M = 20
ROUNDABOUT_EXIT_M = 30  # 구성 순환의 내비 경유지 W1을 회전교차로 진출 후 이만큼 지난 점에 둔다
# 같은 회전교차로로 들어온 팔과 나간 팔의 방위(중심에서 본) 차가 이보다 작으면 한 바퀴 돌아 나온 것(사실상 유턴)으로 보고 세지 않는다
ROUNDABOUT_SAME_ARM_DEG = 45
# 순위 키 자리: 소형 회전교차로를 지나는 코스는 신호 좌회전 하한 키 다음(연구 5.2), 다차로 회전교차로를 지나는 코스는 같은 위반 안 맨 앞 키로 뒤로
SMALL_ROUNDABOUT_RANK = ("small_roundabout", "after", "min_shortage")
MULTI_LANE_ROUNDABOUT_RANK = ("multi_lane_roundabout", "before", "min_shortage")
# D 2단계 연습 구역(engine.Features.practice_zones, data/practice_zones_korea.json): 2단계 조건 충족 후보가 0개일 때만 요청 좌표
# PRACTICE_ZONE_MAX_M 안에서 구성 순환이 PRACTICE_ZONE_MIN_LOOPS개 이상인 가장 가까운 격자 칸 중심으로 구성기를 한 번 더 돌린다.
# 3km: 시작점까지는 사용자가 1단계 수준으로 운전해 가야 한다(연습 장소 접근 반경 places.RADIUS_M과 같다, README 3장 D)
PRACTICE_ZONE_LEVEL = 2
PRACTICE_ZONE_MAX_M = 3_000
PRACTICE_ZONE_MIN_LOOPS = 3


@dataclass(frozen=True)
class Violation:
    """단계 조건에서 벗어난 내용. 사용자 문장은 user_message가 따로 만든다(기계용 값과 섞지 않는다)."""

    kind: str  # "max" | "min" | "any" | "distinct"
    skill: str | None  # any면 묶음의 기술을 "|"로 이은 값, distinct면 None
    count: int  # 실제 횟수(any면 묶음 합계, distinct면 기술 종류 수)
    limit: int  # 조건 값

    @property
    def amount(self) -> int:
        """조건에서 벗어난 정도. 후보 순위에 쓴다."""
        return abs(self.count - self.limit)

    def as_debug(self) -> dict:
        return {"kind": self.kind, "skill": self.skill, "count": self.count, "limit": self.limit}


def violations(
    spec: LevelSpec, skill_counts: dict[str, int], road_stretches: dict[str, int] | None = None, quiet_lefts: int = 0
) -> list[Violation]:
    """road_stretches가 None이면(도로 레이어 없음) 도로 조건은 보지 않는다. 모르는 것을 위반으로 세지 않는다.

    quiet_lefts: LEFT_TURN_UNKNOWN 중 한적한 길의 좌회전 수. 그만큼 LEFT_TURN_UNKNOWN에서 빼 QUIET_LEFT로 센다."""
    original = skill_counts
    if quiet_lefts:
        skill_counts = {**skill_counts, LEFT_TURN_UNKNOWN: skill_counts.get(LEFT_TURN_UNKNOWN, 0) - quiet_lefts, QUIET_LEFT: quiet_lefts}
    out = []
    for skill, limit in spec.max_counts.items():
        n = skill_counts.get(skill, 0)
        if n > limit:
            out.append(Violation("max", skill, n, limit))
    for skill, need in spec.min_counts.items():
        n = skill_counts.get(skill, 0)
        if n < need:
            out.append(Violation("min", skill, n, need))
    for skills, need in spec.min_any:
        n = sum(skill_counts.get(skill, 0) for skill in skills)
        if n < need:
            out.append(Violation("any", "|".join(skills), n, need))
    for kind, limit in spec.max_road_stretches.items() if road_stretches is not None else ():
        n = road_stretches.get(kind, 0)
        if n > limit:
            out.append(Violation("max", kind, n, limit))
    # 기술 종류는 응답 skill 값으로 센다(한적한 좌회전을 따로 한 종류로 세지 않는다)
    distinct = sum(1 for skill, v in original.items() if v > 0 and skill != SCHOOL_ZONE)
    if distinct < spec.min_distinct_skills:
        out.append(Violation("distinct", None, distinct, spec.min_distinct_skills))
    return out


def user_message(v: Violation) -> str | None:
    """초보 운전자에게 보여줄 짧은 문장. 운전에 필요한 것(유턴·회전교차로·큰길 구간)만 말한다.

    단계 조건을 못 채웠다는 엔진 사정(신호 좌회전 부족, 2단계에 없는 기술 없음, 기술 종류 부족, 우회전·신호 좌회전이 많음)은 문장으로 내지 않는다
    (코스 debug.violations에 남는다). 신호등 정보 없는 좌회전(한적한 길의 좌회전 포함)은 단계와 상관없이 따로 알린다
    (engine.route_warnings).
    """
    if v.kind != "max" or v.skill not in MORE_THAN_LEVEL:
        return None
    return MORE_THAN_LEVEL[v.skill].format(n=v.count)


# 단계 상한을 넘은 기술. 조사까지 맞춘 문장
MORE_THAN_LEVEL = {
    U_TURN: "유턴이 {n}곳 있어요",
    ROUNDABOUT: "회전교차로가 {n}곳 있어요",
    FAST_ROAD: "제한속도 50km/h보다 빠른 길이 {n}구간 있어요",
    WIDE_ROAD: "편도 3차로 이상 큰길이 {n}구간 있어요",
    MAJOR_ROAD: "큰길이 {n}구간 있어요",
}
