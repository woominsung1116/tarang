"""1단계의 "한적한 길의 좌회전"(신호 정보 없는 좌회전 중 모인 길이 모두 좁고 느린 곳) 허용(사용자 결정, 선택지 A).

- 분류는 내부에서만 나눈다. 응답의 skill 값은 그대로 LEFT_TURN_UNKNOWN이다(계약 enum 불변).
- 1단계는 한적한 좌회전을 상한까지 허용하고, 큰길과 만나는 비보호 좌회전·유턴·회전교차로·큰길 구간은 계속 0이다.
- 2·3단계는 1단계보다 엄하지 않다(서열 역전 없음).
"""

import asyncio
from datetime import UTC, datetime

from conftest import make_gh_path, turn_point
from test_engine import FakeClient
from test_roads import north, way

from tarang_course import engine
from tarang_course.analysis import LEFT_TURN_SIGNALIZED, LEFT_TURN_UNKNOWN, ROUNDABOUT, U_TURN, analyze
from tarang_course.geo import SignalIndex
from tarang_course.levels import LEVELS, QUIET_LEFT, violations
from tarang_course.roads import MAJOR_ROAD, WIDE_ROAD, RoadLayer

NOW = datetime(2026, 11, 24, tzinfo=UTC)


def cross(highway_a="residential", highway_b="residential", **kw_b):
    """north(500)에서 남북 길(a)과 동쪽으로 뻗은 길(b)이 만나는 교차로."""
    a = way(1, [north(0), north(500), north(1000)])
    a["highway"] = highway_a
    b = way(2, [north(500), north(500, 300)], **kw_b)
    b["highway"] = highway_b
    return RoadLayer([a, b])


# --- 도로 규칙 ---


def test_junction_of_narrow_slow_streets_is_quiet():
    assert cross().junction_quiet(*north(500)) is True
    assert cross("living_street", "unclassified").junction_quiet(*north(500)) is True


def test_a_big_or_fast_or_wide_arm_makes_it_not_quiet():
    assert cross(highway_b="primary").junction_quiet(*north(500)) is False  # 큰길(간선)과 만남
    assert cross(highway_b="secondary").junction_quiet(*north(500)) is False
    assert cross(lanes=4).junction_quiet(*north(500)) is False  # 편도 2차로
    assert cross(lanes=2, oneway=1).junction_quiet(*north(500)) is False  # 일방 2차로
    assert cross(speed=60, source="osm").junction_quiet(*north(500)) is False  # 관측 제한속도 60
    assert cross(lanes=2).junction_quiet(*north(500)) is True  # 왕복 2차로(편도 1차로)


def test_unknown_road_class_or_no_road_data_is_not_quiet():
    # 차로·제한속도를 모르면 도로 등급으로만 본다. 등급이 한적한 길 목록에 없으면(tertiary 등) 한적하지 않다
    assert cross(highway_b="tertiary").junction_quiet(*north(500)) is False
    assert cross().junction_quiet(*north(250, 100)) is None  # 근처에 길 없음
    assert RoadLayer([]).junction_quiet(*north(500)) is None


def test_quiet_left_keeps_the_contract_skill_value():
    layer = cross()
    gh = make_gh_path([-2], distance=1800)
    # make_gh_path의 회전 0 자리를 교차로에 맞춘다
    lat, lon = turn_point(0)
    shifted = RoadLayer([dict(w, coords=[[c[0] - north(500)[0] + lat, c[1] - north(500)[1] + lon] for c in w["coords"]]) for w in layer.ways])
    a = analyze(gh, SignalIndex([]), None, shifted)
    (m,) = a.maneuvers
    assert m.skill == LEFT_TURN_UNKNOWN and m.quiet
    assert a.quiet_lefts == 1
    assert "quiet" not in engine.maneuvers_json(a)[0]


# --- 단계 기준 ---


def test_level1_allows_quiet_lefts_up_to_its_cap_and_no_other_unknown_left():
    spec = LEVELS[1]
    cap = spec.max_counts[QUIET_LEFT]
    assert 1 <= cap <= 3
    assert violations(spec, {LEFT_TURN_UNKNOWN: cap, "RIGHT_TURN": 3}, None, quiet_lefts=cap) == []
    assert violations(spec, {LEFT_TURN_UNKNOWN: cap + 1}, None, quiet_lefts=cap + 1)
    assert violations(spec, {LEFT_TURN_UNKNOWN: 1}, None, quiet_lefts=0)  # 큰길과 만나는 비보호 좌회전은 0
    assert spec.max_counts[U_TURN] == 0 and spec.max_counts[ROUNDABOUT] == 0


def test_higher_levels_are_never_stricter_than_level1():
    one = LEVELS[1].max_counts
    for level in (2, 3):
        upper = LEVELS[level].max_counts
        for skill in (QUIET_LEFT, LEFT_TURN_UNKNOWN, U_TURN, ROUNDABOUT):
            if skill in one:
                assert upper.get(skill, 99) >= one[skill], (level, skill)
    # 4단계는 신호 정보 없는 좌회전 상한이 없다
    assert LEFT_TURN_UNKNOWN not in LEVELS[4].max_counts and QUIET_LEFT not in LEVELS[4].max_counts


# --- 엔진: 안내·대체 선택·추가 탐색 ---


class RoadsAt:
    """회전 지점마다 정해 둔 한적함을 돌려주는 도로 레이어 대역. 구간 요약은 회전 수(make_gh_path 경로 점 수 - 3)별 stretches."""

    def __init__(self, quiet_points: set[tuple[float, float]], stretches_by_turns: dict[int, dict] | None = None):
        self.quiet_points = quiet_points
        self.stretches_by_turns = stretches_by_turns or {}
        self.attribution = []

    def junction_quiet(self, lat, lon):
        return (round(lat, 6), round(lon, 6)) in self.quiet_points

    def junction_arms(self, lat, lon):
        return None

    def summarize(self, path):
        from tarang_course.roads import RoadSummary

        stretches = self.stretches_by_turns.get(len(path) - 3, {})
        return RoadSummary(30, "ESTIMATED", 1.0, 0.0, 1.0, {MAJOR_ROAD: 0, WIDE_ROAD: 0, **stretches})

    def attribution_at(self, lat, lon):
        return []


def quiet(*indices):
    return {(round(turn_point(i)[0], 6), round(turn_point(i)[1], 6)) for i in indices}


def run(by_seed, level=1, signals=None, roads=None, count=1, seeds=4):
    client = FakeClient(by_seed)
    body = asyncio.run(
        engine.generate(client, engine.Layers(signals or SignalIndex([]), roads=roads), 35.2310, 129.0840, level, count, seeds=seeds, now=NOW)
    )
    return body, client


def test_level1_course_with_quiet_lefts_is_a_strict_match_and_says_so():
    body, _ = run({0: make_gh_path([2, -2, 2], distance=1800)}, roads=RoadsAt(quiet(1)))
    (c,) = body["courses"]
    assert c["debug"]["violations"] == []
    assert not any("딱 맞는 코스가 없어" in n or "가장 가까운 코스" in n for n in body["courses"][0]["debug"]["notes"])
    assert c["skillCounts"] == {"LEFT_TURN_UNKNOWN": 1, "RIGHT_TURN": 2}  # 응답 skill 값은 그대로
    assert c["warnings"] == ["한적한 길의 신호 없는 좌회전 1곳 — 마주 오는 차를 보고 천천히 도세요"]


def test_other_unknown_lefts_keep_the_old_warning():
    body, _ = run({0: make_gh_path([-2, -2], distance=1800)}, roads=RoadsAt(quiet(0)))
    (c,) = body["courses"]
    assert c["warnings"][:2] == [
        "신호등 정보가 없는 좌회전 1곳 — 출발 전에 지도에서 확인해 주세요",
        "한적한 길의 신호 없는 좌회전 1곳 — 마주 오는 차를 보고 천천히 도세요",
    ]


def test_level1_fallback_weighs_u_turn_above_extra_signalized_lefts_and_one_more_wide_stretch():
    """광주 상무 1단계: 유턴 1 + 넓은 길 1구간(가) 대 신호 좌회전 5곳(상한 2) + 넓은 길 2구간(나).
    가중치(유턴·큰길 비보호 좌회전·회전교차로 4, 큰길 구간 2, 신호 좌회전 초과·한적한 좌회전 초과 1)로 가 5·나 7 → 가."""
    signals = SignalIndex([list(turn_point(i)) for i in range(5)])
    a = make_gh_path([-98, 2, -2, -2], distance=1600)
    b = make_gh_path([-2, -2, -2, -2, -2], distance=1700)
    roads = RoadsAt(set(), {4: {WIDE_ROAD: 1}, 5: {WIDE_ROAD: 2}})
    body, _ = run({0: a, 1: b}, signals=signals, roads=roads)
    (c,) = body["courses"]
    assert c["skillCounts"].get(U_TURN) == 1 and c["skillCounts"].get(LEFT_TURN_SIGNALIZED) == 2


def test_level1_fallback_still_puts_a_big_road_unprotected_left_last():
    # 큰길과 만나는 비보호 좌회전 1(가중 4) 대 넓은 길 1구간(가중 2) → 넓은 길 쪽
    a = make_gh_path([2, -2], distance=1500)
    b = make_gh_path([2, 2, 2], distance=1800)
    body, _ = run({0: a, 1: b}, roads=RoadsAt(set(), {3: {WIDE_ROAD: 1}}))
    (c,) = body["courses"]
    assert c["skillCounts"] == {"RIGHT_TURN": 3}


def test_level1_searches_shorter_loops_only_when_nothing_fits():
    # 첫 탐색(목표 2000m)에 조건 맞는 코스가 없으면 1000·1500m 순환을 더 본다
    body, client = run({0: make_gh_path([-98, 2], distance=1800)}, seeds=4)
    targets = sorted({d for d, _ in client.calls})
    assert targets == [1000, 1500, 2000]
    assert len(client.calls) == 4 * 3
    # 조건 맞는 코스가 있으면 더 보지 않는다(부하 그대로)
    body, client = run({0: make_gh_path([2, 2], distance=1800)}, seeds=4)
    assert sorted({d for d, _ in client.calls}) == [2000] and len(client.calls) == 4


def test_extra_loops_can_supply_the_strict_course_and_keep_unique_ids():
    by_seed = {0: make_gh_path([-98, 2], distance=1800), 5: make_gh_path([2, 2, 2], distance=1200)}
    body, client = run(by_seed, seeds=4, count=2)
    first = body["courses"][0]
    assert first["debug"]["violations"] == [] and first["skillCounts"] == {"RIGHT_TURN": 3}
    ids = [c["id"] for c in body["courses"]]
    assert len(set(ids)) == len(ids)
    assert not any("딱 맞는 코스가 없어" in n for n in body["courses"][0]["debug"]["notes"])
