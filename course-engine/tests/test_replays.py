"""번들 리플레이 로그가 4.3 형식이고, 앱 피드백 엔진에서 의도한 문장·기록만 나오는지 확인한다.

판정은 앱 FeedbackEngine을 옮긴 feedback_sim으로 한다(속도 추정·발화 제한 포함). 앱 규칙이 바뀌면 그쪽도 같이 바꾼다.
"""

import json
import math
from collections import Counter
from pathlib import Path

import feedback_sim
import pytest

from tarang_course.geo import haversine

ASSETS = Path(__file__).resolve().parents[2] / "tarang-android" / "app" / "src" / "main" / "assets"
COURSE_FILES = ("demo_pnu.json", "demo_goal.json")  # 1~3단계 번들, 4단계 시연 목표 번들
COURSES = {c["id"]: c for f in COURSE_FILES for c in json.loads((ASSETS / "courses" / f).read_text())["courses"]}
GOAL_FILE = json.loads((ASSETS / "courses" / "demo_goal.json").read_text())
DEMO_GOAL = GOAL_FILE["demoGoal"]
FRAME_KEYS = {"t", "lat", "lon", "heading", "speedLimitKmh", "turnSignal", "brake", "warnings", "nextTurn", "caution"}  # route(선택)는 시연 로그에 넣지 않는다
GOAL_REPLAYS = ["demo_l4_goal_run1.json", "demo_l4_goal_run2.json"]
PT_REPLAY = "demo_pt_highlight.json"  # 발표 5분용 하이라이트(docs/PT_DEMO_5MIN.md)
REPLAYS = ["demo_l1_signal_miss.json", "demo_l2_warning_brake.json", *GOAL_REPLAYS, PT_REPLAY]


def load(name: str) -> dict:
    return json.loads((ASSETS / "replay" / name).read_text())


def load_expected(name: str) -> dict:
    return json.loads((ASSETS / "replay" / name.replace(".json", ".expected.json")).read_text())


def simulate(name: str, with_history: bool = True, guidance: bool = feedback_sim.GUIDANCE_DEFAULT) -> feedback_sim.Result:
    """앱처럼 판정한다: 4단계 코스면 목표 지점을 넣고, 기대 파일에 historyFrom이 있으면 그 로그의 기록을 지난 주행으로 넣는다
    (DriveControllerImpl.loadMemory, build_replays.memory)."""
    data = load(name)
    course = COURSES[data["courseId"]]
    if course["level"] != 4:
        return feedback_sim.run(course, data["frames"], guidance=guidance)
    history = load_expected(name).get("historyFrom") if with_history else None
    mistakes = feedback_sim.past_mistakes(simulate(history, guidance=guidance)) if history else []
    return feedback_sim.run(course, data["frames"], hard_spots=DEMO_GOAL["hardSpots"], last_mistakes=mistakes, guidance=guidance)


def coaching(r: feedback_sim.Result) -> list[str]:
    """길 안내를 뺀 코칭 문장 순서."""
    return [c for c in r.spoken_types() if c not in feedback_sim.GUIDANCE]


def tick_speeds(frames: list[dict]) -> list[float]:
    """직전 프레임과의 거리로 구한 km/h."""
    out = [0.0]
    for a, b in zip(frames, frames[1:]):
        out.append(haversine(a["lat"], a["lon"], b["lat"], b["lon"]) / ((b["t"] - a["t"]) / 1000) * 3.6)
    return out


def segment_distance(lat: float, lon: float, a: list[float], b: list[float]) -> float:
    """점에서 선분 ab까지 거리(m). 수 km 범위라 평면 근사로 충분하다."""
    ky, kx = 111_320, 111_320 * math.cos(math.radians(lat))
    ax, ay, bx, by = (a[1] - lon) * kx, (a[0] - lat) * ky, (b[1] - lon) * kx, (b[0] - lat) * ky
    dx, dy = bx - ax, by - ay
    f = 0.0 if dx == dy == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / (dx * dx + dy * dy)))
    return math.hypot(ax + f * dx, ay + f * dy)


@pytest.mark.parametrize("name", REPLAYS)
def test_replay_format(name):
    data = load(name)
    assert data["schemaVersion"] == 1 and data["tickMs"] == 500 and data["title"]
    assert data["courseId"] in COURSES
    frames = data["frames"]
    assert 100 < len(frames) < 600
    for k, f in enumerate(frames):
        assert set(f) == FRAME_KEYS
        assert f["t"] == k * 500
        assert f["turnSignal"] in ("OFF", "LEFT", "RIGHT")
        assert f["nextTurn"]["type"] in ("LEFT", "RIGHT", "UTURN", "STRAIGHT", "ROUNDABOUT", "ARRIVE")
        assert all(c["type"] in ("SCHOOL_ZONE", "ACCIDENT_PRONE_AREA", "SPEED_BUMP", "OTHER") for c in f["caution"])
        assert 0 <= f["heading"] < 360


@pytest.mark.parametrize("name", REPLAYS)
def test_replay_stays_on_course_path(name):
    data = load(name)
    path = COURSES[data["courseId"]]["path"]
    for f in data["frames"]:
        assert min(segment_distance(f["lat"], f["lon"], a, b) for a, b in zip(path, path[1:])) < 1
    first, last = data["frames"][0], data["frames"][-1]
    assert haversine(first["lat"], first["lon"], *path[0]) < 1
    assert haversine(last["lat"], last["lon"], *path[-1]) < 5
    assert last["nextTurn"]["type"] == "ARRIVE"


@pytest.mark.parametrize("name", REPLAYS)
def test_city_speeds_and_stops(name):
    v = tick_speeds(load(name)["frames"])
    assert max(v) < 70  # 앱은 180km/h 넘는 이동을 GPS 튐으로 버린다
    assert any(0 < x < 18 for x in v)  # 회전 전 감속
    stops = sum(1 for a, b in zip(v, v[1:]) if a > 0.5 and b < 0.5)
    # 2단계: 중간 정지 2회 + 도착. 4단계: 깜빡이 놓칠 회전 앞 신호 대기 + 도착(발표 시연 3분 안팎에 맞췄다).
    # 1단계 시연·발표용 하이라이트(s1002, 1.3km): 시간을 줄이려고 중간 정지 없이 도착만
    assert stops >= (1 if name in (PT_REPLAY, "demo_l1_signal_miss.json") else 2 if name in GOAL_REPLAYS else 3)


@pytest.mark.parametrize("name", REPLAYS)
def test_nothing_spoken_back_to_back(name):
    """한 문장씩 들리도록 코칭은 20초 간격 제한에 걸려 밀리지 않고 떨어져 있다(깜빡이 안내는 회전 단위 예외).
    길 안내는 별개 계열이라 간격 제한 밖이지만, 어떤 두 문장도 5초 안에 붙지 않는다(실측 문장 길이 약 2~4초: 앞 문장이 끝나기 전에 끊지 않게)."""
    r = simulate(name)
    spoken = r.spoken
    assert all(b[0] - a[0] >= 5_000 for a, b in zip(spoken, spoken[1:])), spoken
    co = [x for x in spoken if x[1] not in feedback_sim.GUIDANCE]
    assert all(b[0] - a[0] >= 20_000 or b[1] == "TURN_SIGNAL_MISSING" for a, b in zip(co, co[1:]))


def judged_turns(course: dict) -> int:
    """앱이 깜빡이 기록 판정을 하는 회전 수: 좌·우회전·유턴 중 앞 회전(첫 회전은 출발점)과 40m 이상 떨어진 것.
    회전교차로는 판정하지 않는다(ARCHITECTURE.md 5장)."""
    n, prev = 0, 0.0
    for m in course["maneuvers"]:
        if m["skill"] == "SCHOOL_ZONE":
            continue
        if m["skill"] != "ROUNDABOUT" and m["distanceFromStartM"] - prev >= feedback_sim.MIN_SPACING_M:
            n += 1
        prev = m["distanceFromStartM"]
    return n


def test_signal_miss_replay_in_app():
    # s1002: 첫 직선 과속 → 첫 회전 안내 듣고 켬 → 보호구역 → 마지막 회전 끝까지 안 켬(임박 안내 뒤 재안내)
    r = simulate("demo_l1_signal_miss.json")
    assert coaching(r) == ["SPEED_LIMIT_SUSTAINED", "SCHOOL_ZONE_SPEED", "TURN_SIGNAL_MISSING"]
    kinds = [k for _, k in r.guidance]
    assert kinds.count("near") == 3 and kinds[-1] == "arrive"
    nag_t = next(t for t, c in r.spoken if c == "TURN_SIGNAL_MISSING")
    last_near = max(t for t, k in r.guidance if k == "near" and t < nag_t)
    assert 4_000 <= nag_t - last_near <= 10_000  # "곧 우회전이에요. 깜빡이를 켜 주세요." → (안 켬) → "깜빡이를 켜 주세요."
    events = Counter(r.event_types())
    assert events["TURN_SIGNAL_MISSED"] == 1
    course = COURSES[load("demo_l1_signal_miss.json")["courseId"]]
    assert events["TURN_SIGNAL_OK"] == judged_turns(course) - 1 >= 1
    assert events["SCHOOL_ZONE_SPEEDING"] == 1
    assert events["SPEEDING"] == 1
    for absent in ("HARD_BRAKE", "NEW_WARNING", "OFF_COURSE"):
        assert events[absent] == 0, absent


def test_school_zone_ahead_is_spoken_when_the_user_turns_it_on():
    data = load("demo_l1_signal_miss.json")
    r = feedback_sim.run(COURSES[data["courseId"]], data["frames"], enabled=feedback_sim.DEFAULT_ENABLED | {"SCHOOL_ZONE_AHEAD"})
    assert "SCHOOL_ZONE_AHEAD" in r.spoken_types()
    # 끄든 켜든 기록(이벤트)은 같다: 설정은 말할지 말지만 바꾼다.
    assert Counter(r.event_types()) == Counter(simulate("demo_l1_signal_miss.json").event_types())


def test_warning_brake_replay_in_app():
    r = simulate("demo_l2_warning_brake.json")
    spoken = r.spoken_types()
    for want in ("NEW_WARNING", "HARD_BRAKE_REPEAT"):
        assert want in spoken
    for absent in ("SCHOOL_ZONE_AHEAD", "SCHOOL_ZONE_SPEED", "SPEED_LIMIT_SUSTAINED", "TURN_SIGNAL_MISSING"):
        assert absent not in spoken
    events = Counter(r.event_types())
    assert events["HARD_BRAKE"] == 3  # 정지할 때는 급제동으로 잡히지 않는다
    assert events["NEW_WARNING"] == 1
    course = COURSES[load("demo_l2_warning_brake.json")["courseId"]]
    assert events["TURN_SIGNAL_MISSED"] == 0 and events["TURN_SIGNAL_OK"] == judged_turns(course) >= 3
    assert events["SPEEDING"] == 0 and events["OFF_COURSE"] == 0


def test_engine_warning_appears_mid_drive_and_stays():
    """2단계 시연 경고는 실차가 실제로 주는 동력 저하 경고(앱 ENGINE)다. 타이어 공기압은 실차에서 받을 수 없다(PRIVATE 권한)."""
    frames = load("demo_l2_warning_brake.json")["frames"]
    assert {w for f in frames for w in f["warnings"]} == {"ENGINE"}
    on = [k for k, f in enumerate(frames) if f["warnings"] == ["ENGINE"]]
    assert frames[0]["warnings"] == []  # 첫 프레임 경고는 기준선이라 알리지 않는다
    assert 0.2 * len(frames) < on[0] < 0.8 * len(frames)
    assert on == list(range(on[0], len(frames)))


def test_school_zone_inside_is_remain_zero_with_30_limit():
    frames = load("demo_l1_signal_miss.json")["frames"]
    inside = [f for f in frames if {"type": "SCHOOL_ZONE", "remainM": 0} in f["caution"]]
    assert inside and all(f["speedLimitKmh"] == 30 for f in inside)
    approach = [c["remainM"] for f in frames for c in f["caution"] if c["remainM"] > 0]
    assert max(approach) > 300 and approach == sorted(approach, reverse=True)


def braking_frames(from_kmh: float, to_kmh: float, decel_s: float) -> tuple[dict, list[dict]]:
    """from_kmh로 달리다 decel_s초 동안 일정하게 to_kmh까지 줄이고(브레이크 밟음) 그 속도로 4초 더 간다."""
    course = {"maneuvers": [], "path": [[35.0, 129.0], [35.02, 129.0]]}
    frames, lat, t = [], 35.0, 0.0
    while t < 20 + decel_s + 4:
        if t < 20:
            v = from_kmh
        elif t < 20 + decel_s:
            v = from_kmh + (to_kmh - from_kmh) * (t - 20) / decel_s
        else:
            v = to_kmh
        frames.append(
            {"t": round(t * 1000), "lat": lat, "lon": 129.0, "speedLimitKmh": 80, "turnSignal": "OFF", "brake": t >= 19.5,
             "warnings": [], "nextTurn": {"type": "ARRIVE", "distanceM": 900.0}, "caution": []}
        )
        lat += v / 3.6 * 0.5 / 111_195
        t += 0.5
    return course, frames


@pytest.mark.parametrize(
    ("from_kmh", "to_kmh", "decel_s", "hard"),
    [
        (45, 20, 1.0, True),  # 30 초과: 1초 25km/h 감속
        (45, 31, 1.0, False),  # 1초 14km/h, 30 초과 기준(15) 미달
        (25, 10, 1.0, True),  # 30 이하: 1초 15km/h ≥ 14, 끝 속도 10 ≥ 6
        (25, 12, 1.0, False),  # 1초 13km/h, 30 이하 기준(14) 미달
        (18, 0, 1.0, False),  # 1초 18km/h지만 끝 속도 0: 정상 정지(5km/h 이하)로 보고 세지 않는다
        (20, 4, 1.0, False),  # 끝 속도 4: 정상 정지
        (40, 0, 1.0, True),  # 1초 만에 서면 중간(약 20km/h)에서 이미 15km/h 넘게 줄어 1건. 앱 HardBrakeRule과 같다
        (40, 0, 8.0, False),  # 리플레이의 정지처럼 천천히 서면 세지 않는다
        (45, 20, 3.0, False),  # 같은 감속을 3초에 나눠 하면 1초 8km/h대
    ],
)
def test_simulator_hard_brake_thresholds(from_kmh, to_kmh, decel_s, hard):
    """feedback_sim이 ARCHITECTURE.md 5장 급제동 정의(eTAS 택시 값)를 앱처럼 판정하는지."""
    course, frames = braking_frames(from_kmh, to_kmh, decel_s)
    assert feedback_sim.run(course, frames).event_types() == (["HARD_BRAKE"] if hard else [])


def test_simulator_ignores_jitter_when_standing_still():
    """정지 중 위치 떨림: 0.5초 창 속도는 튀어도 평활 속도가 10km/h 미만이면 급제동이 아니다."""
    course = {"maneuvers": [], "path": [[35.0, 129.0], [35.01, 129.0]]}
    frames = []
    for k in range(40):
        jitter = (6 / 111_195) if k == 30 else 0.0  # 한 번 6m 튐 → 짧은 창 약 43km/h
        frames.append(
            {"t": k * 500, "lat": 35.0 + jitter, "lon": 129.0, "speedLimitKmh": 50, "turnSignal": "OFF", "brake": True,
             "warnings": [], "nextTurn": {"type": "ARRIVE", "distanceM": 900.0}, "caution": []}
        )
    assert feedback_sim.run(course, frames).event_types() == []


def test_simulator_speaks_simultaneous_warnings_once():
    course = {"maneuvers": [], "path": [[35.0, 129.0], [35.01, 129.0]]}
    frames, lat = [], 35.0
    for k in range(80):
        warnings = ["ENGINE", "TIRE_PRESSURE"] if k >= 10 else []
        frames.append(
            {"t": k * 500, "lat": lat, "lon": 129.0, "speedLimitKmh": 50, "turnSignal": "OFF", "brake": False,
             "warnings": warnings, "nextTurn": {"type": "ARRIVE", "distanceM": 900.0}, "caution": []}
        )
        lat += 30 / 3.6 * 0.5 / 111_195
    r = feedback_sim.run(course, frames)
    assert r.event_types().count("NEW_WARNING") == 2 and r.spoken_types() == ["NEW_WARNING"]


def test_simulator_school_zone_uses_posted_limit():
    """보호구역 안 과속은 지점 제한속도 기준이고, 없을 때만 30km/h."""
    course = {"maneuvers": [], "path": [[35.0, 129.0], [35.02, 129.0]]}

    def drive(kmh: float, posted):
        frames, lat = [], 35.0
        for k in range(40):
            frames.append(
                {"t": k * 500, "lat": lat, "lon": 129.0, "speedLimitKmh": posted, "turnSignal": "OFF", "brake": False,
                 "warnings": [], "nextTurn": {"type": "ARRIVE", "distanceM": 900.0},
                 "caution": [{"type": "SCHOOL_ZONE", "remainM": 0}]}
            )
            lat += kmh / 3.6 * 0.5 / 111_195
        return Counter(feedback_sim.run(course, frames).event_types())["SCHOOL_ZONE_SPEEDING"]

    assert drive(25, 20) == 1  # 지점 제한 20
    assert drive(25, None) == 0  # 기본 30
    assert drive(35, None) == 1
    assert drive(35, 40) == 0


def turn_frames(turns_m: list[float], kmh: float = 40.0, zone_from_m: float | None = None, until_m: float | None = None,
                flicker=None) -> list[dict]:
    """북쪽으로 kmh로 달리며 turns_m 지점마다 우회전한다(방향지시등 꺼짐). 회전을 지나면 다음 회전이 TBT에 뜬다.
    zone_from_m부터는 보호구역 안(제한 30). flicker(remain)가 있으면 첫 회전 43m 안 첫 틱(첫 안내 뒤, 40m 판정 전)의 TBT를 그 값으로 바꾼다."""
    frames, lat, t, traveled, flickered = [], 35.0, 0, 0.0, False
    while traveled < (until_m if until_m is not None else turns_m[-1] + 40):
        nxt = next((m for m in turns_m if m - traveled > -5), None)
        turn = {"type": "RIGHT", "distanceM": max(nxt - traveled, 0.0)} if nxt is not None else {"type": "STRAIGHT", "distanceM": 500.0}
        if flicker and not flickered and nxt is not None and nxt - traveled < 43:
            turn, flickered = flicker(nxt - traveled), True
        zone = zone_from_m is not None and traveled >= zone_from_m
        frames.append(
            {"t": t, "lat": lat, "lon": 129.0, "speedLimitKmh": 30 if zone_from_m is not None else 50, "turnSignal": "OFF",
             "brake": False, "warnings": [], "nextTurn": turn, "caution": [{"type": "SCHOOL_ZONE", "remainM": 0}] if zone else []}
        )
        step = kmh / 3.6 * 0.5
        lat += step / 111_195
        traveled += step
        t += 500
    return frames


def test_simulator_nags_right_after_a_skill_preview():
    """150m 예고 뒤 50m에서 신호 OFF: 20초 최소 간격에 막히지 않고 그 회전 안내가 나온다(앱 FeedbackArbiter)."""
    course = {
        "maneuvers": [{"index": 0, "skill": "LEFT_TURN_SIGNALIZED", "lat": 35.0 + 400 / 111_195, "lon": 129.0, "distanceFromStartM": 400.0}],
        "path": [[35.0, 129.0], [35.01, 129.0]],
    }
    r = feedback_sim.run(course, guidance=False, frames=turn_frames([400.0]))
    assert r.spoken_types() == ["SKILL_PREVIEW", "TURN_SIGNAL_MISSING"]
    (preview_t, _), (nag_t, _) = r.spoken
    assert nag_t - preview_t < feedback_sim.MIN_GAP_MS


def test_simulator_nags_each_of_two_turns_in_a_row():
    """150m 간격 두 회전: 같은 타입 쿨다운에 막히지 않고 회전마다 한 번씩."""
    course = {"maneuvers": [], "path": [[35.0, 129.0], [35.01, 129.0]]}
    r = feedback_sim.run(course, guidance=False, frames=turn_frames([200.0, 350.0]))
    assert r.spoken_types() == ["TURN_SIGNAL_MISSING", "TURN_SIGNAL_MISSING"]
    assert r.event_types().count("TURN_SIGNAL_MISSED") == 2


def test_simulator_school_zone_speeding_is_not_starved_by_nags():
    """150m마다 회전 + 100m부터 보호구역: 이어지는 깜빡이 안내가 보호구역 과속(우선순위 2)의 간격을 계속 다시 열면 안 된다."""
    course = {"maneuvers": [], "path": [[35.0, 129.0], [35.02, 129.0]]}
    turns = [k * 150.0 for k in range(1, 7)]
    r = feedback_sim.run(course, guidance=False, frames=turn_frames(turns, zone_from_m=100.0, until_m=800.0))
    assert r.event_types().count("SCHOOL_ZONE_SPEEDING") == 1
    assert r.spoken_types().count("SCHOOL_ZONE_SPEED") == 1
    assert "TURN_SIGNAL_MISSING" in r.spoken_types()


def test_simulator_nags_cannot_use_up_the_per_drive_cap():
    """150m 간격 회전 12개 뒤 보호구역 과속: 깜빡이 안내는 따로 상한까지만, 과속 안내 몫이 남는다."""
    course = {"maneuvers": [], "path": [[35.0, 129.0], [35.03, 129.0]]}
    turns = [k * 150.0 for k in range(1, 13)]
    r = feedback_sim.run(course, guidance=False, frames=turn_frames(turns, zone_from_m=turns[-1] + 60, until_m=turns[-1] + 200))
    assert r.event_types().count("TURN_SIGNAL_MISSED") == 12
    assert r.spoken_types().count("TURN_SIGNAL_MISSING") == feedback_sim.MAX_NAGS
    assert r.spoken_types().count("SCHOOL_ZONE_SPEED") == 1


@pytest.mark.parametrize(
    "flicker",
    [lambda remain: {"type": "STRAIGHT", "distanceM": remain}, lambda remain: {"type": "RIGHT", "distanceM": remain + 40}],
    ids=["kind", "jump"],
)
def test_simulator_flickering_tbt_does_not_nag_twice(flicker):
    """50m 안에서 TBT 종류가 흔들리거나 거리가 25m 넘게 튀어 회전 id가 새로 생겨도 같은 회전을 두 번 안내하지 않는다."""
    course = {"maneuvers": [], "path": [[35.0, 129.0], [35.01, 129.0]]}
    r = feedback_sim.run(course, guidance=False, frames=turn_frames([200.0], flicker=flicker))
    assert r.spoken_types() == ["TURN_SIGNAL_MISSING"]


@pytest.mark.parametrize("kmh", [40, 50, 60, 80])
@pytest.mark.parametrize("spacing", [70, 90, 110, 130, 150])
def test_simulator_back_to_back_turns_each_get_a_timely_nag(kmh, spacing):
    """정상 연속 회전(방향지시등 꺼짐): 두 번째 회전 안내도 말할 수 있게 된 첫 틱 근처에서 나온다.
    간격 50m는 뺀다: 앞 회전을 지나 TBT가 +5m에서 바뀌고 20m 침묵이 끝나면 다음 회전까지 25m 이하라 안내할 자리가
    5m 이하(0.5초 틱으로 0~1번)뿐이고 40m 기록 판정도 이미 지난 뒤다."""
    course = {"maneuvers": [], "path": [[35.0, 129.0], [35.05, 129.0]]}
    turns = [200.0, 200.0 + spacing]
    frames = turn_frames(turns, kmh=kmh)
    r = feedback_sim.run(course, frames, guidance=False)
    nags = [t for t, c in r.spoken if c == "TURN_SIGNAL_MISSING"]
    assert len(nags) == 2
    second = next(f for f in frames if f["t"] == nags[1])["nextTurn"]["distanceM"]
    step = kmh / 3.6 * 0.5
    assert second >= min(50.0, spacing - 25) - 2 * step


@pytest.mark.parametrize("name", REPLAYS)
def test_expected_file_matches_replay_and_bundle(name):
    """앱 리플레이 테스트가 읽는 기대 결과가 지금 리플레이·번들 코스와 맞는다(코스를 다시 만들고 리플레이를 안 만든 경우를 잡는다)."""
    expected = json.loads((ASSETS / "replay" / name.replace(".json", ".expected.json")).read_text())
    data = load(name)
    assert expected["replay"] == name and expected["courseId"] == data["courseId"] in COURSES
    r = simulate(name)
    assert expected["spoken"] == r.spoken_types()
    assert expected["spokenAt"] == [t for t, _ in r.spoken]  # 앱 DemoReplayAssetsTest는 같은 시각을 한 프레임 안으로 본다
    assert expected["guidance"] == [k for _, k in r.guidance]
    assert expected.get("finishedAt") == r.finished_at
    events = Counter(r.event_types())
    assert expected["events"] == {t: events[t] for t in expected["events"]}
    assert set(expected["events"]) == {
        "TURN_SIGNAL_OK", "TURN_SIGNAL_MISSED", "SPEEDING", "SCHOOL_ZONE_SPEEDING", "HARD_BRAKE", "NEW_WARNING", "OFF_COURSE"
    }


def test_drive_that_never_reaches_the_course_is_not_off_course():
    # 같은 주행을 동쪽으로 약 90km 옮기면 코스에 한 번도 오르지 않는다: "이탈"이 아니라 "아직 코스 밖"이다(앱 OffCourseDetector).
    data = load("demo_l1_signal_miss.json")
    far = [dict(f, lon=f["lon"] + 1.0) for f in data["frames"]]
    r = feedback_sim.run(COURSES[data["courseId"]], far)
    assert Counter(r.event_types())["OFF_COURSE"] == 0


# --- 4단계 시연(내 길) ---


def test_goal_bundle_matches_the_app_contract():
    """ARCHITECTURE.md 4.1 demo_goal.json: 4단계 코스 1개 + demoGoal. 저장소는 출발·도착이 200m 안이면 번들을 쓴다."""
    from tarang_course.engine import path_hash

    (course,) = GOAL_FILE["courses"]
    assert course["level"] == 4
    o = GOAL_FILE["origin"]
    d = course["destination"]
    # id는 반올림한 출발·요청 도착과 경로 해시뿐이라 레이어(신호·보호구역·도로)가 바뀌어도 같은 경로면 같다.
    # 요청 도착은 길 밖(캠퍼스 안)일 수 있어 코스 destination(경로 끝)과 다르다: 앱이 번들로 보는 거리(200m) 안이면 된다
    prefix, asked_lat, asked_lon, digest = course["id"].rsplit("-", 3)
    assert prefix == f"L4-G-{o['lat']:.3f}-{o['lon']:.3f}" and digest == path_hash(course["path"])
    assert haversine(float(asked_lat), float(asked_lon), d["lat"], d["lon"]) <= 200
    assert 1 <= len(DEMO_GOAL["name"]) <= 40 and len(DEMO_GOAL["hardSpots"]) <= 10
    assert haversine(DEMO_GOAL["destination"]["lat"], DEMO_GOAL["destination"]["lon"], d["lat"], d["lon"]) <= 200
    path = course["path"]
    for spot in DEMO_GOAL["hardSpots"]:
        assert 1 <= len(spot["label"]) <= 30
        assert min(segment_distance(spot["lat"], spot["lon"], a, b) for a, b in zip(path, path[1:])) <= 40


def test_goal_run1_misses_one_signal_and_run2_previews_that_spot():
    # 지점 예고 판정은 길 안내를 끄고 본다(켜면 회전 위 지점 예고는 길 안내 임박 문장에 합쳐진다: 앱 DemoReplayAssetsTest가 문장을 본다)
    run1, run2 = (simulate(n, guidance=False) for n in GOAL_REPLAYS)
    e1, e2 = Counter(run1.event_types()), Counter(run2.event_types())
    assert e1["TURN_SIGNAL_MISSED"] == 1 and e2["TURN_SIGNAL_MISSED"] == 0
    assert e2["TURN_SIGNAL_OK"] == e1["TURN_SIGNAL_OK"] + 1  # 복기 "지난번과 비교"에서 방향지시등이 나아진다
    assert [s.kind for _, s in run1.spot_previews] == ["USER_MARKED", "USER_MARKED"]
    assert [s.kind for _, s in run2.spot_previews] == ["USER_MARKED", "PAST_SIGNAL_MISS", "USER_MARKED"]
    assert [s.label for _, s in run1.spot_previews] == [s["label"] for s in DEMO_GOAL["hardSpots"]]
    # 지난번 놓친 회전은 1회차에서 깜빡이 안내를 한 그 좌회전이다
    (missed,) = feedback_sim.past_mistakes(run1)
    assert run2.spot_previews[1][1].maneuver["index"] == missed["maneuverIndex"]
    assert run2.spot_previews[1][1].maneuver["skill"].startswith("LEFT_TURN")


def test_goal_run2_without_the_first_drive_has_no_past_mistake_preview():
    """발표 순서 주의: 2회차를 먼저 재생하면(지난 주행 없음) 찍은 지점 예고만 나온다."""
    r = simulate("demo_l4_goal_run2.json", with_history=False, guidance=False)
    assert [s.kind for _, s in r.spot_previews] == ["USER_MARKED", "USER_MARKED"]


@pytest.mark.parametrize("name", GOAL_REPLAYS)
def test_goal_replays_fit_a_short_presentation(name):
    frames = load(name)["frames"]
    assert frames[-1]["t"] <= 190_000  # 발표 시연 3분 안팎


def test_pt_highlight_shows_every_scene_once_in_order_within_three_minutes():
    """발표 5분 시연의 주행 부분(s1002). 엔진 경고 → 급제동 반복 → 첫 회전 길 안내(안내 듣고 켬) → 보호구역 속도
    → 마지막 회전 임박 안내 → 끝까지 안 켜서 깜빡이 재안내 → 도착. 장면이 4초 안에 붙지 않아 묻히지 않는다."""
    frames = load(PT_REPLAY)["frames"]
    res = simulate(PT_REPLAY)
    assert coaching(res) == ["NEW_WARNING", "HARD_BRAKE_REPEAT", "SCHOOL_ZONE_SPEED", "TURN_SIGNAL_MISSING"]
    kinds = [k for _, k in res.guidance]
    assert kinds.count("near") == 3 and kinds[-1] == "arrive"
    events = Counter(res.event_types())
    assert events["TURN_SIGNAL_MISSED"] == 1 and events["HARD_BRAKE"] == 3 and events["NEW_WARNING"] == 1
    assert events["TURN_SIGNAL_OK"] == 2  # 안내 듣고 켠 회전(재안내 없음)
    assert events["SCHOOL_ZONE_SPEEDING"] == 1 and events["SPEEDING"] == 0 and events["OFF_COURSE"] == 0
    assert frames[-1]["t"] <= 180_000
    nag_t = next(t for t, c in res.spoken if c == "TURN_SIGNAL_MISSING")
    last_near = max(t for t, k in res.guidance if k == "near" and t < nag_t)
    assert 4_000 <= nag_t - last_near <= 10_000


def test_pt_highlight_third_turn_drops_the_signal_advice_then_reminds():
    """1·2번째 회전은 안내 듣고 켬(OK 2번) → 3번째 회전 임박 문장은 "곧 우회전이에요."만 → 안 켜서 바로 다음 문장이 재안내."""
    res = simulate(PT_REPLAY)
    assert [s for _, s in res.near_signal] == [True, True, False]
    third_t = res.near_signal[2][0]
    k = next(i for i, (t, c) in enumerate(res.spoken) if t == third_t)
    assert res.spoken[k][1] == "TURN_GUIDANCE" and res.spoken[k + 1][1] == "TURN_SIGNAL_MISSING"
    assert [e for e in res.event_types() if e.startswith("TURN_SIGNAL")] == ["TURN_SIGNAL_OK", "TURN_SIGNAL_OK", "TURN_SIGNAL_MISSED"]


def test_pt_highlight_is_on_the_level1_demo_course_and_drives_it_to_the_end():
    """같은 코스의 1단계 시연 기록이 복기의 '지난 주행'이 된다. 끝까지 달려야 부분 주행이 아니라 비교된다."""
    log = load(PT_REPLAY)
    assert log["courseId"] == load("demo_l1_signal_miss.json")["courseId"]
    assert log["frames"][-1]["nextTurn"]["type"] == "ARRIVE"
    assert log["frames"][-1]["nextTurn"]["distanceM"] <= 5


def test_pt_highlight_engine_warning_turns_on_then_off():
    """실차 동력 저하 경고(ENGINE)만 쓰고, 약 20초 뒤 꺼져 남은 장면(급제동 안내)이 화면 띠에 보인다."""
    frames = load(PT_REPLAY)["frames"]
    assert {w for f in frames for w in f["warnings"]} == {"ENGINE"}
    on = [k for k, f in enumerate(frames) if f["warnings"] == ["ENGINE"]]
    assert on == list(range(on[0], on[-1] + 1)) and frames[-1]["warnings"] == []
    assert 10_000 <= frames[on[-1]]["t"] - frames[on[0]]["t"] <= 30_000


TEST_REPLAYS = Path(__file__).resolve().parents[2] / "tarang-android" / "app" / "src" / "test" / "resources" / "replay"
COURSE_ONLY = "demo_pt_highlight_course_only.json"


def test_course_only_replay_fixes_the_course_line_input_for_both_implementations():
    """내비 없음 판(시험 전용 자산, 앱 시연 목록 밖): 코스 선 입력의 출발점·이탈/복귀·회전·코스 끝. 앱 DemoReplayAssetsTest가 같은 기대 파일을 본다."""
    data = json.loads((TEST_REPLAYS / COURSE_ONLY).read_text())
    expected = json.loads((TEST_REPLAYS / COURSE_ONLY.replace(".json", ".expected.json")).read_text())
    assert not (ASSETS / "replay" / COURSE_ONLY).exists()
    # 끔 흐름과 같은 입력: 내비 값(다음 회전·제한속도·주의 지점)이 없다. 제한속도는 코스 speedLimits 구간
    assert all(f["nextTurn"] is None and f["speedLimitKmh"] is None and f["caution"] == [] for f in data["frames"])
    r = feedback_sim.run(COURSES[data["courseId"]], data["frames"], guidance_input="COURSE_LINE")
    assert expected["spoken"] == r.spoken_types() and expected["spokenAt"] == [t for t, _ in r.spoken]
    kinds = [k for _, k in r.guidance]
    assert expected["guidance"] == kinds and {"start", "off", "back", "near", "arrive"} <= set(kinds)
    assert r.finished_at is not None and expected["finishedAt"] == r.finished_at
    assert expected["eventManeuvers"] == [[e.type, e.maneuver_index] for e in r.events]
    assert expected["events"]["OFF_COURSE"] == 2
    # 두 번째 이탈은 observed 구간(810~940m, 30km/h) 안에서 시속 약 48로 벗어난다. 이탈 중 멈춘 진행 거리의 구간 값으로 과속을 판정하지 않는다
    assert expected["events"]["SPEEDING"] == 0
    assert feedback_sim.run(COURSES[data["courseId"]], data["frames"], guidance_input="NAVI").spoken == r.spoken  # 내비 값이 없으면 시작 방식과 무관


KOTLIN_CONFIG = Path(__file__).resolve().parents[2] / "tarang-android" / "app" / "src" / "main" / "java" / "com" / "taraang" / "app" / "feedback" / "FeedbackConfig.kt"

# FeedbackConfig(앱) 길 안내·회전 추적 값 ↔ feedback_sim 상수. 한쪽만 바꾸면 기대 파일이 두 구현을 함께 고정하지 못한다.
CONFIG_PAIRS = {
    "guidanceNearLeadS": "GUIDE_NEAR_LEAD_S",
    "guidanceNearMinM": "GUIDE_NEAR_MIN_M",
    "guidanceNearMaxM": "GUIDE_NEAR_MAX_M",
    "guidanceNearEndM": "GUIDE_NEAR_END_M",
    "guidanceFarLeadS": "GUIDE_FAR_LEAD_S",
    "guidanceFarMinM": "GUIDE_FAR_MIN_M",
    "guidanceFarMaxM": "GUIDE_FAR_MAX_M",
    "guidanceFarNearGapM": "GUIDE_FAR_NEAR_GAP_M",
    "guidanceChainM": "GUIDE_CHAIN_M",
    "guidanceStraightM": "GUIDE_STRAIGHT_M",
    "guidanceFallbackKmh": "GUIDE_FALLBACK_KMH",
    "offCourseRepeatMs": "OFF_COURSE_REPEAT_MS",
    "guidanceToStartM": "GUIDE_TO_START_M",
    "naviTurnFreshMs": "NAVI_TURN_FRESH_MS",
    "guidanceMatchM": "GUIDE_MATCH_M",
    "turnGapHoldMs": "TURN_GAP_HOLD_MS",
    "turnSignalOkStreakToQuiet": "SIGNAL_OK_STREAK_QUIET",
    "newTurnDistanceJumpM": "NEW_TURN_JUMP_M",
    "turnSignalNagDistanceM": "NAG_M",
    "turnSignalJudgeDistanceM": "JUDGE_M",
    "maneuverMatchM": "MANEUVER_MATCH_M",
    "maneuverReachedM": "MANEUVER_REACHED_M",
    "offCourseM": "OFF_COURSE_M",
    "progressJumpSlackM": "PROGRESS_JUMP_SLACK_M",
    "offCourseSustainMs": "OFF_COURSE_SUSTAIN_MS",
    "schoolZoneAttachM": "SCHOOL_ZONE_ATTACH_M",
}


def test_guidance_constants_match_the_app_config():
    import re

    values = {m[1]: float(m[2].replace("_", "")) for m in re.finditer(r"val (\w+): (?:Double|Long|Int) = ([\d_.]+)", KOTLIN_CONFIG.read_text())}
    for kt, py in CONFIG_PAIRS.items():
        assert kt in values, kt
        assert values[kt] == float(getattr(feedback_sim, py)), (kt, values[kt], py, getattr(feedback_sim, py))


@pytest.mark.parametrize("name", [*REPLAYS, COURSE_ONLY])
def test_guidance_setting_changes_only_what_is_said_not_what_is_recorded(name):
    """길 안내 음성을 꺼도 회전 판정 입력(내비 TBT, 없으면 코스 회전 지점)은 같다: 기록(이벤트)이 켬·끔에서 같다."""
    if name == COURSE_ONLY:
        data = json.loads((TEST_REPLAYS / COURSE_ONLY).read_text())
        on, off = (feedback_sim.run(COURSES[data["courseId"]], data["frames"], guidance=g) for g in (True, False))
    else:
        on, off = simulate(name, guidance=True), simulate(name, guidance=False)
    assert [(e.t, e.type) for e in on.events] == [(e.t, e.type) for e in off.events]
