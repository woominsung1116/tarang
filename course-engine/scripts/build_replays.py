"""시연용 리플레이 주행 로그(ARCHITECTURE.md 4.3)를 번들 코스에서 만든다.

번들 코스(demo_pnu.json)의 path를 도시 주행 속도로 따라가며 0.5초마다 프레임을 찍는다. 속도는 프레임에
넣지 않는다(앱이 위치 변화로 추정). 그래서 속도 시나리오는 위치 간격으로만 표현된다.

- 순항 40–45km/h, 회전 지점 ±12m에서 15km/h, 일반 감속 1.6m/s²(5.8km/h/s, 급제동 기준 1초 14–15km/h 미만)
- 정지 2회(신호 대기처럼 4초), 끝에서 정지
- 방향지시등: 회전 60m 전부터 회전 후 8m까지 회전 방향(유턴은 LEFT, 회전교차로는 RIGHT)
- nextTurn: 코스 maneuver까지 남은 거리, 마지막 회전 뒤에는 ARRIVE

길 안내(앱 기본 켬): 회전마다 먼 예고("N미터 앞에서 우회전이에요") + 임박("곧 우회전이에요. 깜빡이를 켜 주세요"),
그래도 안 켠 채 50m 안에 들면 깜빡이 재안내. 방향지시등은 회전 60m 전에 켜므로(임박 안내 뒤) 보통 회전은 "안내 듣고 켬"이고
missed_signal 회전만 끝까지 안 켜서 재안내가 나온다(대비 장면).

시나리오
- demo_l1_signal_miss.json (1단계 s1002, 실제 보호구역이 있는 코스): 첫 직선에서 66km/h 과속 → 첫 회전은 안내 듣고 켬
  → 보호구역(코스의 SCHOOL_ZONE 지점부터) 38km/h → 마지막 회전에서 깜빡이를 끝까지 안 켬(임박 + 재안내) → 도착
- demo_l2_warning_brake.json (2단계 코스): 급제동 3회(45→20km/h, 6m/s² = 1초 21.6km/h, brake=true),
  주행 중간에 엔진(동력 저하) 경고(DEMO_WARNING)
- demo_l4_goal_run1.json (4단계 목표 코스, demo_goal.json): 회전 T에서 깜빡이 누락, 그 밖은 정상
- demo_l4_goal_run2.json (같은 코스): T에서 깜빡이를 켜고 조금 더 차분하게. 1회차 기록이 2회차 "지난번 놓친 곳" 예고를 만든다
  (2회차 기대 결과는 1회차 시뮬레이션의 past_mistakes를 넣어 만든다. 기대 파일 "historyFrom")
- demo_pt_highlight.json (1단계 s1002, demo_l1과 같은 코스): 발표 5분용. pt_highlight_scenario 참고

4단계는 앱처럼 목표의 어려운 지점(demoGoal.hardSpots)을 넣어 판정한다(DriveControllerImpl: 4단계 코스만).

기대 결과: 리플레이마다 `<이름>.expected.json`(말하는 문장 타입 순서 + 기록 이벤트 수)을 함께 쓴다.
앱 Kotlin 리플레이 테스트가 이 파일로 판정한다(단일 판정 기준). 값은 시나리오가 약속한 것(Scenario.expect_*)을
tests/feedback_sim.py(앱 엔진의 파이썬 이식, 튜닝 보조)로 확인한 뒤 그 결과를 적는다. 약속이 깨지면 쓰지 않고 멈춘다.

사용: uv run python scripts/build_replays.py
"""

import json
import math
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from tarang_course.geo import bearing, cumulative, point_at

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT.parent / "tarang-android" / "app" / "src" / "main" / "assets"
COURSES = ASSETS / "courses" / "demo_pnu.json"
GOAL_COURSES = ASSETS / "courses" / "demo_goal.json"  # 4단계 시연 목표(build_goal_demo_course.py)
GOAL_LEVEL = 4
REPLAY_DIR = ASSETS / "replay"
# 시험 전용 재생(앱 시연 목록 밖): 앱 단위 시험(src/test/resources)과 test_replays.py가 같이 읽는다
TEST_REPLAY_DIR = ROOT.parent / "tarang-android" / "app" / "src" / "test" / "resources" / "replay"
COURSE_ONLY_FILE = "demo_pt_highlight_course_only.json"

DT = 0.5
KMH = 1 / 3.6
ACCEL = 1.5  # m/s²
ACCEL_FAST = 2.2  # 과속 구간 진입
DECEL = 1.6  # m/s², 회전 전 감속
STOP_DECEL = 0.9  # m/s², 정지 직전. 신호 대기처럼 부드럽게 선다(앱 급제동 기준 1초 14km/h에 한참 못 미침)
HARD_DECEL = 6.0  # m/s², 급제동
HARD_BRAKE_TO = 20 * KMH
TURN_SPEED = 15 * KMH
TURN_ZONE_M = 12
SIGNAL_LEAD_M = 60
SIGNAL_TAIL_M = 8
MIN_SPACING_M = 40  # 앱 turnSignalMinSpacingM: 앞 회전과 이보다 붙은 회전은 깜빡이 판정을 하지 않는다
STOP_DWELL_S = 4.0
CAUTION_LEAD_M = 500
SPEED_LIMIT = 50
SCHOOL_LIMIT = 30
# 2단계 시연의 차량 경고. 실차가 실제로 주는 종류여야 한다: 앱 SafetyWarnings(CAR_SAFETY)의 동력 저하 경고가 ENGINE으로
# 들어온다. 타이어 공기압(TIRE_PRESSURE)은 PRIVATE 권한이라 실차에서 받을 수 없어 쓰지 않는다.
DEMO_WARNING = "ENGINE"

# 앱 DriveEventType 전체. 기대 파일에는 0인 것도 적는다(없어야 하는 기록을 판정하려고)
EVENT_TYPES = ("TURN_SIGNAL_OK", "TURN_SIGNAL_MISSED", "SPEEDING", "SCHOOL_ZONE_SPEEDING", "HARD_BRAKE", "NEW_WARNING", "OFF_COURSE")

TURN_TYPE = {
    "RIGHT_TURN": "RIGHT",
    "LEFT_TURN_SIGNALIZED": "LEFT",
    "LEFT_TURN_UNKNOWN": "LEFT",
    "U_TURN": "UTURN",
    "ROUNDABOUT": "ROUNDABOUT",
}
SIGNAL_FOR = {"RIGHT": "RIGHT", "LEFT": "LEFT", "UTURN": "LEFT", "ROUNDABOUT": "RIGHT"}


@dataclass
class Scenario:
    file: str
    title: str
    cruise_kmh: float
    stops: list[float] = field(default_factory=list)  # 정지 지점(코스 누적 거리 m)
    speed_ranges: list[tuple[float, float, float]] = field(default_factory=list)  # (시작, 끝, km/h) 순항 속도 덮어쓰기
    school_zone: tuple[float, float] | None = None
    hard_brakes: list[float] = field(default_factory=list)
    missed_signal: set[int] = field(default_factory=set)  # 깜빡이를 켜지 않는 maneuver index
    warning_at_fraction: float | None = None  # 전체 주행 시간 중 DEMO_WARNING이 켜지는 비율
    warning_span_m: tuple[float, float] | None = None  # DEMO_WARNING이 켜져 있는 코스 구간 [켜짐, 꺼짐) m. 위와 함께 쓰지 않는다
    # 약속: 말하는 문장 타입(정확한 순서, 또는 포함만), 기록 이벤트 수(적은 것만 확인)
    expect_spoken: list[str] | None = None
    expect_spoken_includes: list[str] = field(default_factory=list)
    expect_events: dict[str, int] = field(default_factory=dict)
    expect_spot_kinds: list[str] | None = None  # 내 길 지점 예고의 종류 순서(feedback_sim.KnownSpot.kind)
    history_from: str | None = None  # 이 로그를 먼저 돌린 기록을 "지난 주행"으로 넣는다(4단계 2회차)
    expect_min_near: int = 1  # 길 안내 임박 문장 최소 수(회전 수에 맞춰)


@dataclass
class Tick:
    t: float
    s: float
    v: float
    brake: bool


def turns(course: dict) -> list[dict]:
    """회전 maneuver만. SCHOOL_ZONE은 구간 진입 지점이라 회전·감속·방향지시등 대상이 아니다."""
    return [m for m in course["maneuvers"] if m["skill"] in TURN_TYPE]


def gaps(course: dict) -> list[tuple[float, float]]:
    """회전 지점 사이의 직선 구간 [시작, 끝]. 출발점과 도착점 포함."""
    marks = [0.0] + [m["distanceFromStartM"] for m in turns(course)] + [cumulative(course["path"])[-1]]
    return [(a, b) for a, b in zip(marks, marks[1:])]


def speed_profile(length: float, course: dict, sc: Scenario) -> list[float]:
    """1m 간격 허용 속도. 순항·회전·정지 상한을 두고 뒤에서부터 일반 감속으로 이어지게 깎는다."""
    n = int(length) + 1
    cap = [sc.cruise_kmh * KMH] * n
    for a, b, kmh in sc.speed_ranges:
        for i in range(max(0, int(a)), min(n, int(b) + 1)):
            cap[i] = kmh * KMH
    for m in turns(course):
        d = m["distanceFromStartM"]
        for i in range(max(0, int(d - TURN_ZONE_M)), min(n, int(d + TURN_ZONE_M) + 1)):
            cap[i] = min(cap[i], TURN_SPEED)
    # 0 상한 칸에 들어선 뒤에도 감속 한도 때문에 약 1m 더 굴러가므로 0을 3칸 둔다
    stop = [math.inf] * n
    for p in sc.stops:
        for i in range(int(p), min(n, int(p) + 3)):
            stop[i] = 0.0
    for i in range(max(0, n - 3), n):
        stop[i] = 0.0
    for i in range(n - 2, -1, -1):
        cap[i] = min(cap[i], math.sqrt(cap[i + 1] ** 2 + 2 * DECEL))
        stop[i] = min(stop[i], math.sqrt(stop[i + 1] ** 2 + 2 * STOP_DECEL))
    return [min(a, b) for a, b in zip(cap, stop)]


def simulate(length: float, course: dict, sc: Scenario) -> list[Tick]:
    """0.05초 단위로 적분하고 0.5초마다 기록한다. 큰 시간 간격으로 적분하면 감속이 늦어 정지 지점을 지나친다."""
    allowed = speed_profile(length, course, sc)
    stops = sorted(sc.stops)
    brakes = sorted(sc.hard_brakes)
    sub = 10
    h = DT / sub
    ticks = [Tick(0.0, 0.0, 0.0, True)]
    s = v = 0.0
    dwell = STOP_DWELL_S  # 출발 전 정차
    braking_hard = False
    released_until = -1.0  # 정지 직후 그 지점의 0 상한에 다시 묶이지 않게
    while len(ticks) < 5000:
        t = len(ticks) * DT
        if dwell > 0:
            dwell -= DT
            ticks.append(Tick(t, s, 0.0, True))
            continue
        decelerating = False
        for _ in range(sub):
            if brakes and s >= brakes[0]:
                brakes.pop(0)
                braking_hard = True
            if braking_hard:
                nv = max(v - HARD_DECEL * h, HARD_BRAKE_TO)
                if nv == HARD_BRAKE_TO:
                    braking_hard = False
            else:
                limit = allowed[min(int(s), len(allowed) - 1)]
                if s < released_until:
                    limit = max(limit, 2.0)
                fast = any(a <= s <= b and kmh > 55 for a, b, kmh in sc.speed_ranges)
                nv = max(min(v + (ACCEL_FAST if fast else ACCEL) * h, limit), v - DECEL * h, 0.0)
            decelerating |= nv < v - 1e-6
            s += (v + nv) / 2 * h
            v = nv
            if v == 0:
                break
        if v == 0 and s >= length - 5:
            ticks += [Tick(t + DT * k, s, 0.0, True) for k in range(5)]
            return ticks
        if v == 0:
            if not stops or abs(s - stops[0]) > 3:
                raise RuntimeError(f"unexpected standstill at s={s:.1f}m")
            stops.pop(0)
            dwell = STOP_DWELL_S - DT
            released_until = s + 2
        ticks.append(Tick(t, s, v, decelerating or v == 0))
    raise RuntimeError(f"simulation did not reach the end (s={s:.1f} of {length:.1f}m)")


def frames(course: dict, sc: Scenario, ticks: list[Tick]) -> list[dict]:
    path = course["path"]
    cum = cumulative(path)
    marks = [(m["distanceFromStartM"], TURN_TYPE[m["skill"]], m["index"]) for m in turns(course)]
    zone = sc.school_zone
    warn_t = ticks[-1].t * sc.warning_at_fraction if sc.warning_at_fraction is not None else None
    out = []
    heading = bearing(*path[0], *path[1])
    for tk in ticks:
        s = tk.s
        lat, lon, seg = point_at(path, cum, s)
        if tk.v > 0.5:
            heading = bearing(*path[seg], *path[seg + 1])
        nxt = next((tr for tr in marks if tr[0] > s), None)
        prev = next((tr for tr in reversed(marks) if tr[0] <= s), None)
        signal = "OFF"
        if nxt and nxt[0] - s <= SIGNAL_LEAD_M:
            if nxt[2] not in sc.missed_signal:
                signal = SIGNAL_FOR[nxt[1]]
        elif prev and s - prev[0] <= SIGNAL_TAIL_M and prev[2] not in sc.missed_signal:
            signal = SIGNAL_FOR[prev[1]]
        caution = []
        limit = SPEED_LIMIT
        if zone:
            if zone[0] <= s <= zone[1]:
                caution = [{"type": "SCHOOL_ZONE", "remainM": 0}]
                limit = SCHOOL_LIMIT
            elif 0 < zone[0] - s <= CAUTION_LEAD_M:
                # 올림: 구역 앞에서 0으로 반올림되면 앱이 구역 안(remainM 0)으로 읽는다
                caution = [{"type": "SCHOOL_ZONE", "remainM": math.ceil(zone[0] - s)}]
        span = sc.warning_span_m
        on = (warn_t is not None and tk.t >= warn_t) or (span is not None and span[0] <= s < span[1])
        warn = [DEMO_WARNING] if on else []
        next_turn = (
            {"type": nxt[1], "distanceM": round(nxt[0] - s, 1)}
            if nxt
            else {"type": "ARRIVE", "distanceM": round(cum[-1] - s, 1)}
        )
        out.append(
            {
                "t": round(tk.t * 1000),
                "lat": round(lat, 7),
                "lon": round(lon, 7),
                "heading": round(heading, 1),
                "speedLimitKmh": limit,
                "turnSignal": signal,
                "brake": tk.brake,
                "warnings": warn,
                "nextTurn": next_turn,
                "caution": caution,
            }
        )
    return out


def separated_turns(course: dict, min_gap: float = 80) -> list[int]:
    """앞 회전과 min_gap 이상 떨어진 좌·우회전 index. 깜빡이 판정이 앞 회전과 섞이지 않는 지점."""
    out = []
    prev = 0.0
    for m in turns(course):
        if m["skill"] in ("RIGHT_TURN", "LEFT_TURN_SIGNALIZED", "LEFT_TURN_UNKNOWN") and m["distanceFromStartM"] - prev >= min_gap:
            out.append(m["index"])
        prev = m["distanceFromStartM"]
    return out


def cluster_start(course: dict, i: int) -> float:
    """turns[i]와 MIN_SPACING_M 미만으로 붙은 앞 회전들 중 첫 회전 위치. 신호 대기 정지는 그 앞에 둔다."""
    ts = turns(course)
    while i > 0 and ts[i]["distanceFromStartM"] - ts[i - 1]["distanceFromStartM"] < MIN_SPACING_M:
        i -= 1
    return ts[i]["distanceFromStartM"]


L1_DEMO_SEED = "-s1002-"  # 실제 보호구역(SCHOOL_ZONE)이 있는 1단계 코스. 보호구역 속도 장면이 코스 안내와 맞는다


def school_zone_span(course: dict, length_m: float = 200) -> tuple[float, float]:
    """코스의 보호구역 진입 지점부터 length_m. 다음 회전 90m 전까지만(회전 감속과 겹치지 않게)."""
    z = next(m for m in course["maneuvers"] if m["skill"] == "SCHOOL_ZONE")
    start = z["distanceFromStartM"]
    after = [m["distanceFromStartM"] for m in turns(course) if m["distanceFromStartM"] > start + 40]
    end = min(start + length_m, (after[0] - 90) if after else start + length_m)
    return start, end


def signal_miss_scenario(course: dict) -> Scenario:
    """1단계 s1002(회전 424·588·995m, 보호구역 570m~): 첫 직선 66km/h 과속 → 첫 회전은 임박 안내 뒤 켬(재안내 없음)
    → 둘째 회전 뒤 보호구역 38km/h → 마지막 회전은 끝까지 안 켬(임박 + 재안내) → 도착.
    과속은 첫 회전 감속(66→15km/h, 1.6m/s²로 약 100m) 전에 끝낸다. 보호구역 안 과속은 3초 넘게."""
    if L1_DEMO_SEED not in course["id"]:
        raise SystemExit(f"{course['id']}: 1단계 시연은 {L1_DEMO_SEED} 코스")
    ts = turns(course)
    if len(ts) != 3 or not any(m["skill"] == "SCHOOL_ZONE" for m in course["maneuvers"]):
        raise SystemExit(f"{course['id']}: 회전 3곳·보호구역이 있어야 합니다")
    z0, z1 = school_zone_span(course)
    first = ts[0]["distanceFromStartM"]
    return Scenario(
        file="demo_l1_signal_miss.json",
        title="시연: 과속 지속 + 어린이보호구역 + 깜빡이 안내 듣고 켬 / 끝까지 안 켬",
        cruise_kmh=40,
        speed_ranges=[
            (20, first - 200, 66),  # 제한속도 50에서 66km/h. 과속 안내가 첫 회전 임박 안내(약 10초 뒤)와 붙지 않게 일찍 끝낸다
            (z0 - 10, z1, 38),  # 보호구역에 줄이지 않고 들어가 30km/h 초과
        ],
        school_zone=(z0, z1),
        missed_signal={ts[-1]["index"]},
        expect_spoken=["SPEED_LIMIT_SUSTAINED", "SCHOOL_ZONE_SPEED", "TURN_SIGNAL_MISSING"],
        expect_events={"TURN_SIGNAL_MISSED": 1, "SCHOOL_ZONE_SPEEDING": 1, "SPEEDING": 1, "HARD_BRAKE": 0,
                       "NEW_WARNING": 0, "OFF_COURSE": 0},
        expect_min_near=3,
    )


def warning_brake_scenario(course: dict) -> Scenario:
    long_gaps = sorted((ab for ab in gaps(course) if ab[1] - ab[0] >= 150), key=lambda ab: ab[1] - ab[0], reverse=True)
    points = [a + (b - a) / 2 for a, b in long_gaps[:3]]
    if len(points) < 3 and long_gaps:
        a, b = long_gaps[0]
        points = [a + (b - a) * f for f in (0.3, 0.6, 0.85)]
    if len(points) < 3:
        raise SystemExit(f"{course['id']}: 급제동 3회를 넣을 직선 구간이 부족합니다")
    sep = separated_turns(course)
    by_index = {m["index"]: m for m in course["maneuvers"]}
    stops = [by_index[i]["distanceFromStartM"] - TURN_ZONE_M - 3 for i in sep[-2:]]
    return Scenario(
        file="demo_l2_warning_brake.json",
        title="시연: 급제동 3회 + 주행 중 엔진(동력 저하) 경고",
        cruise_kmh=45,
        stops=stops,
        hard_brakes=sorted(points),
        warning_at_fraction=0.55,
        expect_spoken_includes=["NEW_WARNING", "HARD_BRAKE_REPEAT"],
        expect_events={"HARD_BRAKE": 3, "NEW_WARNING": 1, "TURN_SIGNAL_MISSED": 0, "SPEEDING": 0, "OFF_COURSE": 0},
    )


def pt_highlight_scenario(course: dict) -> Scenario:
    """발표용 하이라이트(3분 안, docs/PT_DEMO_5MIN.md): demo_l1_signal_miss와 같은 1단계 s1002 코스 한 바퀴.

    같은 코스라 발표 전에 demo_l1_signal_miss를 한 번 재생해 두면 그 기록이 "지난 주행"이 된다(복기 비교, 출발 전 한 가지).
    회전 424·588·995m, 보호구역 570m~. 마지막 회전 뒤 직선(278m)은 급제동 3회를 넣기에 짧아, 엔진 경고와 급제동은 첫 직선에 둔다.
    순서: 엔진 경고(약 20초) → 급제동 3회(48→20km/h, brake=true) → 첫 회전 먼 예고·임박(안내 듣고 켬, 재안내 없음)
    → 보호구역 38km/h(30 초과) → 마지막 회전 먼 예고·임박 → 끝까지 안 켜서 "깜빡이를 켜 주세요" 재안내 → 도착.
    """
    if L1_DEMO_SEED not in course["id"]:
        raise SystemExit(f"{course['id']}: 하이라이트는 {L1_DEMO_SEED} 코스")
    ts = turns(course)
    z0, z1 = school_zone_span(course)
    first = ts[0]["distanceFromStartM"]
    return Scenario(
        file="demo_pt_highlight.json",
        title="발표용 하이라이트: 엔진 경고·급제동·길 안내·보호구역·깜빡이 재안내",
        cruise_kmh=48,
        speed_ranges=[(z0 - 10, z1, 38)],
        school_zone=(z0, z1),
        missed_signal={ts[-1]["index"]},
        # 급제동 반복 문장이 먼 예고와 첫 회전 임박 안내(회전 약 140m 전) 사이에 5초 넘게 떨어져 들리게 첫 직선 앞쪽에 둔다
        # (시뮬레이터로 맞춤: 먼 예고 25초, 반복 30초, 임박 36초)
        hard_brakes=[first - 380, first - 320, first - 260],
        warning_span_m=(15, 120),
        expect_spoken=["NEW_WARNING", "HARD_BRAKE_REPEAT", "SCHOOL_ZONE_SPEED", "TURN_SIGNAL_MISSING"],
        expect_events={"TURN_SIGNAL_MISSED": 1, "SCHOOL_ZONE_SPEEDING": 1, "NEW_WARNING": 1, "HARD_BRAKE": 3,
                       "SPEEDING": 0, "OFF_COURSE": 0},
        expect_min_near=3,
    )


def goal_scenarios(course: dict) -> list[Scenario]:
    """4단계 두 회차. T(깜빡이 놓칠 회전)는 지점을 고른 규칙(build_goal_demo_course.pick_spots) 그대로 다시 구한다.

    - T 15m 앞에서 신호 대기 정지. 코스의 보호구역(SCHOOL_ZONE 지점) 30m 앞부터 80m 뒤까지 30km/h.
    - 발표 시연 길이(3분 안팎)에 맞춰 순항을 높였다. 제한속도 50이라 과속 판정(+10이 5초)에는 걸리지 않는다.
    - 1회차: 48km/h, T에서 깜빡이를 켜지 않는다. 찍은 지점·연습 기술 예고는 회전마다 임박 문장으로, T에서는 끝까지 안 켜서 재안내.
    - 2회차: 45km/h(조금 더 차분하게), T에서도 켠다. 지난 실수 지점 예고가 T의 임박 문장이 된다(같은 교차로에서 한 문장).
    """
    from build_goal_demo_course import pick_spots

    first, t, _ = pick_spots(course)
    stops = [t["distanceFromStartM"] - 15]
    slow = [(m["distanceFromStartM"] - 30, m["distanceFromStartM"] + 80, SCHOOL_LIMIT) for m in course["maneuvers"] if m["skill"] == "SCHOOL_ZONE"]
    judged = sum(1 for _ in separated_turns(course, MIN_SPACING_M))
    run1 = Scenario(
        file="demo_l4_goal_run1.json",
        title="시연: 내 길 1회차 — 좌회전에서 깜빡이 놓침",
        cruise_kmh=48,
        stops=stops,
        speed_ranges=slow,
        missed_signal={t["index"]},
        # 찍은 지점·연습 기술 예고는 모두 회전 위라 길 안내 임박 문장에 합쳐진다(앱 DemoReplayAssetsTest가 문장을 본다)
        expect_spoken=["TURN_SIGNAL_MISSING"],
        expect_events={"TURN_SIGNAL_MISSED": 1, "TURN_SIGNAL_OK": judged - 1, "SPEEDING": 0, "SCHOOL_ZONE_SPEEDING": 0,
                       "HARD_BRAKE": 0, "NEW_WARNING": 0, "OFF_COURSE": 0},
        expect_min_near=4,
    )
    run2 = Scenario(
        file="demo_l4_goal_run2.json",
        title="시연: 내 길 2회차 — 지난번 놓친 곳 미리 알림",
        cruise_kmh=45,
        stops=stops,
        speed_ranges=slow,
        # 지난번 놓친 곳 예고("곧 지난번 깜빡이를 놓친 … 미리 켜 주세요")는 T의 임박 문장이 된다. 깜빡이 재안내 없음
        expect_spoken=[],
        expect_events={"TURN_SIGNAL_MISSED": 0, "TURN_SIGNAL_OK": judged, "SPEEDING": 0, "SCHOOL_ZONE_SPEEDING": 0,
                       "HARD_BRAKE": 0, "NEW_WARNING": 0, "OFF_COURSE": 0},
        expect_min_near=4,
        history_from=run1.file,
    )
    if first["index"] == t["index"]:
        raise SystemExit("찍은 좌회전과 T가 같은 회전입니다")
    return [run1, run2]


def build(course: dict, sc: Scenario) -> dict:
    # maneuver 거리는 path 누적 거리 기준이므로 길이도 path로 잰다(GraphHopper distanceM과 수 m 차이)
    ticks = simulate(cumulative(course["path"])[-1], course, sc)
    return {
        "schemaVersion": 1,
        "courseId": course["id"],
        "title": sc.title,
        "tickMs": round(DT * 1000),
        "frames": frames(course, sc, ticks),
    }


def pick(courses: list[dict], level: int, fits) -> dict:
    """시나리오가 들어가는 가장 짧은 코스. 실제 보호구역(SCHOOL_ZONE)이 없는 코스를 먼저 본다.
    리플레이의 보호구역은 합성 구간이라, 실제 보호구역이 있는 코스에 쓰면 코스 안내와 주행 안내가 어긋난다."""
    level_courses = (c for c in courses if c["level"] == level)
    for c in sorted(level_courses, key=lambda c: (bool(c["skillCounts"].get("SCHOOL_ZONE")), c["distanceM"])):
        try:
            fits(c)
            return c
        except SystemExit:
            continue
    raise SystemExit(f"level {level}: 시나리오에 맞는 번들 코스가 없습니다")


def memory(course: dict, goal: dict | None, history) -> tuple[list[dict], list[dict]]:
    """앱 DriveControllerImpl.loadMemory와 같다: 4단계 코스만 목표 지점과 직전 주행 실수를 넣는다."""
    import feedback_sim

    if course["level"] != GOAL_LEVEL:
        return [], []
    spots = goal["hardSpots"] if goal else []
    return spots, feedback_sim.past_mistakes(history) if history is not None else []


def expected(course: dict, sc: Scenario, data: dict, goal: dict | None = None, history=None):
    """feedback_sim으로 돌려 약속(sc.expect_*)을 확인하고, 앱 테스트가 쓸 기대 결과와 시뮬레이션 결과를 돌려준다.
    history: sc.history_from 로그의 시뮬레이션 결과(지난 주행)."""
    sys.path.insert(0, str(ROOT / "tests"))
    import feedback_sim

    hard_spots, last_mistakes = memory(course, goal, history)
    result = feedback_sim.run(course, data["frames"], hard_spots=hard_spots, last_mistakes=last_mistakes)
    spoken = result.spoken_types()
    coaching = [t for t in spoken if t not in feedback_sim.GUIDANCE]
    events = Counter(result.event_types())
    problems = []
    if sc.expect_spoken is not None and coaching != sc.expect_spoken:
        problems.append(f"코칭 {coaching} != {sc.expect_spoken}")
    problems += [f"말함에 {t} 없음" for t in sc.expect_spoken_includes if t not in spoken]
    # 길 안내: 회전마다 임박 안내가 있고, 깜빡이 재안내는 끝까지 안 켠 회전(missed_signal)에서만
    nears = [k for _, k in result.guidance if k == "near"]
    nags = coaching.count("TURN_SIGNAL_MISSING")
    if len(nears) < sc.expect_min_near:
        problems.append(f"임박 안내 {len(nears)} < {sc.expect_min_near}")
    if nags > len(sc.missed_signal):
        problems.append(f"깜빡이 재안내 {nags} > 안 켠 회전 {len(sc.missed_signal)}")
    problems += [f"{k} {events[k]} != {n}" for k, n in sc.expect_events.items() if events[k] != n]
    kinds = [s.kind for _, s in result.spot_previews]
    if sc.expect_spot_kinds is not None and kinds != sc.expect_spot_kinds:
        problems.append(f"지점 예고 {kinds} != {sc.expect_spot_kinds}")
    if problems:
        raise SystemExit(f"{sc.file}: 시나리오 약속이 깨졌습니다: {'; '.join(problems)}")
    out = expected_record(sc.file, course, result)
    if sc.history_from is not None:
        out["historyFrom"] = sc.history_from  # 선택 필드: 앱 테스트도 이 로그를 먼저 돌려 지난 주행으로 넣는다
    return out, result


def expected_record(file: str, course: dict, result, event_maneuvers: bool = False) -> dict:
    """기대 파일 내용. 두 구현(앱 FeedbackEngine, feedback_sim)이 같은지 보는 기준: 발화 타입·시각(ms), 길 안내 종류, 기록 수, 코스 끝 시각.
    event_maneuvers: 기록마다 붙인 코스 지점 번호(없으면 null)도 적는다(내비 없음 시험 판. 시연 자산 5개는 파일을 그대로 두려고 넣지 않는다)."""
    events = Counter(result.event_types())
    out = {
        "schemaVersion": 1,
        "replay": file,
        "courseId": course["id"],
        "spoken": result.spoken_types(),
        "spokenAt": [t for t, _ in result.spoken],
        "guidance": [k for _, k in result.guidance],
        "events": {t: events[t] for t in EVENT_TYPES},
    }
    if event_maneuvers:
        out["eventManeuvers"] = [[e.type, e.maneuver_index] for e in result.events]
    if result.finished_at is not None:
        out["finishedAt"] = result.finished_at
    return out


def course_only_variant(course: dict, data: dict) -> dict:
    """내비 없음 판(시험 자산, 설정 "차량 내비에도 코스 보내기" 끔과 같은 입력): 하이라이트 로그에서 내비 값(nextTurn·제한속도·주의 지점)을 빼
    길 안내 입력이 코스 선, 제한속도가 코스 speedLimits가 되게 하고, 출발점에서 150m 떨어진 곳(코스 선에서 가장 먼 방향)에서 다가오는 12초(출발점 안내)와
    첫 직선의 코스 이탈(다른 코스 구간에서 먼 쪽으로 90m, 약 14초)·복귀, observed 구간(810~940m) 안에서 벗어나 구간 끝 전에 돌아오는 두 번째 이탈을 넣는다
    (이탈 중에는 멈춘 진행 거리의 구간 제한속도로 과속을 판정하지 않는다).
    두 구현이 코스 선 입력·출발점·이탈/복귀·코스 끝·구간 제한속도를 같은 결과로 내는지 고정한다(ARCHITECTURE.md 5장)."""
    src = data["frames"]
    lat0 = src[0]["lat"]
    m_lat = 1 / 111_320.0
    m_lon = 1 / (111_320.0 * math.cos(math.radians(lat0)))

    def side(f: dict, meters: float) -> dict:
        """진행 방향 오른쪽으로 meters 옮긴 프레임."""
        h = math.radians(f["heading"] or 0.0)
        return dict(f, lat=round(f["lat"] - math.sin(h) * meters * m_lat, 7), lon=round(f["lon"] + math.cos(h) * meters * m_lon, 7))

    import feedback_sim

    path = feedback_sim.CoursePath(course["path"])

    def toward(bearing_deg: float, meters: float) -> tuple[float, float]:
        b = math.radians(bearing_deg)
        return src[0]["lat"] + math.cos(b) * meters * m_lat, src[0]["lon"] + math.sin(b) * meters * m_lon

    # 순환 코스는 출발점 옆에 코스 끝 구간이 지나므로, 150m 지점이 코스 선에서 가장 먼 방향에서 다가온다
    away = max(range(0, 360, 15), key=lambda b: path.project(toward(b, 150.0))[0])
    lead_n = 24  # 12초
    frames = []
    for i in range(lead_n):
        lat, lon = toward(away, 150.0 * (1 - i / lead_n))
        frames.append(dict(src[0], t=i * 500, lat=round(lat, 7), lon=round(lon, 7), heading=float((away + 180) % 360), warnings=[], brake=False, nextTurn=None,
                           speedLimitKmh=None, caution=[]))
    k0 = next(i for i, f in enumerate(src) if f["t"] >= 9_000)  # 첫 직선: 엔진 경고(8초) 뒤, 급제동(26초) 전
    ramp, hold = 10, 8  # 5초에 걸쳐 벗어나고 4초 머문 뒤 5초에 걸쳐 돌아온다(옆 이동 시속 약 65km 이하)
    window = src[k0:k0 + 2 * ramp + hold]
    # 다른 코스 구간과 가까워지지 않는 쪽으로 벗어난다
    sign = max((1, -1), key=lambda g: min(path.project((side(f, g * 90.0)["lat"], side(f, g * 90.0)["lon"]))[0] for f in window))
    # 두 번째 이탈: observed 구간(810~940m) 안 812m에서 2.5초에 걸쳐 벗어나 900m까지 머문 뒤 2.5초에 걸쳐 돌아온다(돌아온 뒤 구간 끝까지 과속 지속 5초가 안 된다. 마지막 회전 판정 40m 전에는 코스 위)
    progress = feedback_sim.PathProgress(path)
    along = [progress.update((f["lat"], f["lon"])) or 0.0 for f in src]
    k1 = next(i for i, a in enumerate(along) if a >= 812.0)
    k2 = next(i for i, a in enumerate(along) if a >= 900.0)
    ramp1 = 5
    window1 = src[k1:k2 + ramp1]
    sign1 = max((1, -1), key=lambda g: min(path.project((side(f, g * 90.0)["lat"], side(f, g * 90.0)["lon"]))[0] for f in window1))
    for i, f in enumerate(src):
        f = dict(f, t=f["t"] + lead_n * 500, nextTurn=None, speedLimitKmh=None, caution=[])
        j = i - k0
        if 0 <= j < 2 * ramp + hold:
            off = 90.0 * min(1.0, (j + 1) / ramp, (2 * ramp + hold - j) / ramp)
            f = side(f, sign * off)
        if k1 <= i < k2 + ramp1:
            off = 90.0 * min(1.0, (i - k1 + 1) / ramp1, (k2 + ramp1 - i) / ramp1)
            f = side(f, sign1 * off)
        frames.append(f)
    return dict(data, title=data.get("title", "") + " (내비 없음·시험용)", frames=frames)


def write_atomic(path: Path, obj: dict, compact: bool) -> None:
    tmp = path.with_suffix(".tmp")  # 반쯤 쓴 파일을 남기지 않는다
    text = json.dumps(obj, ensure_ascii=False, separators=(",", ":")) if compact else json.dumps(obj, ensure_ascii=False, indent=1)
    tmp.write_text(text + "\n")
    tmp.replace(path)


def main() -> None:
    courses = json.loads(COURSES.read_text())["courses"]
    REPLAY_DIR.mkdir(parents=True, exist_ok=True)
    l1 = next(c for c in courses if c["level"] == 1 and L1_DEMO_SEED in c["id"])
    jobs = [(l1, signal_miss_scenario), (pick(courses, 2, warning_brake_scenario), warning_brake_scenario)]
    goal_file = json.loads(GOAL_COURSES.read_text())
    goal_course = goal_file["courses"][0]
    goal = goal_file["demoGoal"]
    scenarios = [(course, make(course)) for course, make in jobs] + [(goal_course, sc) for sc in goal_scenarios(goal_course)]
    # 발표용 하이라이트는 1단계 시연 코스 위에 둔다(그 코스의 1단계 시연 기록이 지난 주행 비교가 된다)
    scenarios.append((jobs[0][0], pt_highlight_scenario(jobs[0][0])))
    results = {}
    for course, sc in scenarios:
        data = build(course, sc)
        expect, results[sc.file] = expected(course, sc, data, goal, results.get(sc.history_from) if sc.history_from else None)
        out = REPLAY_DIR / sc.file
        write_atomic(out, data, compact=True)
        write_atomic(out.with_name(out.stem + ".expected.json"), expect, compact=False)
        n = len(data["frames"])
        print(f"{sc.file}: {course['id']} {course['distanceM']}m, {n} frames ({n * DT:.0f}s), {out.stat().st_size // 1024}KB")
        print(f"  expected: {expect['spoken']} {expect['events']}")
    # 내비 없음 판: 앱 시연 목록에는 넣지 않는다
    import feedback_sim

    pt_course = jobs[0][0]
    variant = course_only_variant(pt_course, json.loads((REPLAY_DIR / "demo_pt_highlight.json").read_text()))
    res = feedback_sim.run(pt_course, variant["frames"], guidance_input="COURSE_LINE")
    kinds = [k for _, k in res.guidance]
    for need in ("start", "off", "back", "near", "arrive"):
        if need not in kinds:
            raise SystemExit(f"{COURSE_ONLY_FILE}: 길 안내에 {need} 없음 {kinds}")
    if res.finished_at is None:
        raise SystemExit(f"{COURSE_ONLY_FILE}: 코스 끝 판정 없음")
    TEST_REPLAY_DIR.mkdir(parents=True, exist_ok=True)
    out = TEST_REPLAY_DIR / COURSE_ONLY_FILE
    write_atomic(out, variant, compact=True)
    write_atomic(out.with_name(out.stem + ".expected.json"), expected_record(COURSE_ONLY_FILE, pt_course, res, event_maneuvers=True), compact=False)
    print(f"{COURSE_ONLY_FILE}: {kinds} finishedAt={res.finished_at}")


if __name__ == "__main__":
    main()
