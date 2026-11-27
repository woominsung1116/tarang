"""내비 확인 뒤 고르기(engine.choose_navigable): 차량 내비는 경유지 2개뿐이라 블록 순환을 다 따라가지 못할 때가 있다.

순서: 조건에 딱 맞고 내비 일치 ≥ NAV_MIN_MATCH → 조건에 딱 맞고 일치 ≥ NAV_FOLLOW_MIN(경고와 함께, 앱 지도에 코스 선이 보인다)
→ 위반이 있어도 내비가 따라가는 코스. 일치가 NAV_FOLLOW_MIN 미만인 코스는 따라가기 어려워(실측: 덮지 못한 길이 500–860m) 고르지 않는다.
"""

import asyncio

from conftest import make_gh_path

from tarang_course import engine
from tarang_course.analysis import analyze
from tarang_course.engine import Candidate, choose_navigable, score
from tarang_course.geo import SignalIndex
from tarang_course.levels import LEVELS

SPEC = LEVELS[1]


def cand(seed: int, signs: list[int], distance: float) -> Candidate:
    return score(SPEC, seed, analyze(make_gh_path(signs, distance=distance), SignalIndex([])))


def choose(cands, matches, monkeypatch, count=2):
    async def fake_nav(client, lat, lon, a, deadline=None, destination=None):
        seed = next(c.seed for c in cands if c.analysis is a)
        return [[lat, lon], [lat, lon]], matches[seed]

    monkeypatch.setattr(engine, "nav_waypoints", fake_nav)
    return asyncio.run(choose_navigable(None, SPEC, cands, count, 35.0, 129.0, frozenset()))


def test_strict_course_the_navi_mostly_follows_beats_a_u_turn_course_it_follows(monkeypatch):
    # 잠실 1단계: 조건에 맞는 한적한 길 순환(일치 0.82) 대 유턴이 든 round_trip(일치 1.0)
    strict = cand(1000, [2, 2, 2], 1600)
    u_turn = cand(0, [-98, 2], 1700)
    chosen, _ = choose([strict, u_turn], {1000: 0.82, 0: 1.0}, monkeypatch)
    assert [c.seed for c in chosen] == [1000]  # 조건에 맞는 코스가 있으면 위반 있는 코스로 채우지 않는다


def test_strict_course_the_navi_follows_comes_first(monkeypatch):
    a = cand(1000, [2, 2, 2], 1600)
    b = cand(1001, [2, 2, 2, 2], 1700)
    chosen, _ = choose([a, b], {1000: 0.85, 1001: 0.97}, monkeypatch)
    assert [c.seed for c in chosen] == [1001, 1000]


def test_strict_course_the_navi_cannot_follow_still_beats_a_violating_one(monkeypatch):
    """조건에 맞지만 내비가 따라가지 못하는 코스(경고와 함께)가 조건 미충족 코스보다 먼저다. 그런 코스는 가장 잘 맞는 1개만,
    내비가 (대체로) 따라가는 조건 충족 코스가 있으면 내지 않는다."""
    strict = cand(1000, [2, 2, 2], 1600)
    worse = cand(1001, [2, 2, 2, 2], 1650)
    u_turn = cand(0, [-98, 2], 1700)
    chosen, _ = choose([strict, worse, u_turn], {1000: 0.7, 1001: 0.5, 0: 1.0}, monkeypatch, count=3)
    assert [c.seed for c in chosen] == [1000]
    assert engine.NAV_FOLLOW_MIN == 0.8
    followed = cand(1002, [2, 2], 1500)
    chosen, _ = choose([strict, followed, u_turn], {1000: 0.7, 1002: 0.85, 0: 1.0}, monkeypatch, count=3)
    assert [c.seed for c in chosen] == [1002]


def test_composed_loops_do_not_use_up_all_navi_checks(monkeypatch):
    """구성 순환(위반 0, 일치 0.6) 20개가 내비 확인 9번을 다 쓰면 내비가 따라가는 round_trip을 못 잰다 → 앞 2×count개만."""
    import asyncio as aio

    from tarang_course.engine import plan
    from test_composer import FakeGH, grid, pt
    from tarang_course.roads import RoadLayer

    calls = []

    async def fake_nav(client, lat, lon, a, deadline=None, destination=None, predicted=None, via=None):
        calls.append(a.distance_m)
        return [[lat, lon], [lat, lon]], (1.0 if a.distance_m == 1800 else 0.6)

    monkeypatch.setattr(engine, "nav_waypoints", fake_nav)
    lat, lon = pt(10, 10)
    p = aio.run(plan(FakeGH(), engine.SignalIndex([]), lat, lon, 1, 3, seeds=4, roads=RoadLayer(grid())))
    # round_trip(유턴, 1800m)도 내비 확인을 받는다. 고르는 것은 조건에 맞는 순환(일치 0.6, 경고와 함께) 1개다
    assert 1800 in calls
    assert [c.violations for c in p.chosen] == [[]] and p.nav[p.chosen[0].seed][1] < engine.NAV_FOLLOW_MIN


# --- 자체 최단 경로로 먼저 가리기(navnet): GraphHopper에는 예측 1위만 보낸다 ---


class NetGH:
    """내비 경로를 격자 위 최단 경로로 답하는 가짜 GraphHopper(예측과 같은 답). broken이면 엉뚱한 짧은 경로를 준다."""

    def __init__(self, ways, broken=False):
        from tarang_course.navnet import NavNet

        self.net, self.broken, self.calls = NavNet(ways, 34.99, 128.99, 35.02, 129.02), broken, []

    async def route(self, points, custom_model=None, pass_through=False):
        self.calls.append(points)
        o, a, b, e = points
        (r,) = self.net.routes(o, [[a, b]], end=e)
        if self.broken:
            r = [r[0], r[1], r[0]]
        return {"points": {"coordinates": [[lon, lat] for lat, lon in r]}}


def block_loop(corners):
    """격자 위 순환(모서리 목록, 동·북 m)을 50m 간격 점으로 이은 코스 분석."""
    from test_composer import FakeGH, pt

    pts = []
    for (ax, ay), (bx, by) in zip(corners, corners[1:]):
        n = round(max(abs(bx - ax), abs(by - ay)) / 50)
        pts += [tuple(pt(ax + (bx - ax) * k / n, ay + (by - ay) * k / n)) for k in range(n)]
    pts.append(tuple(pt(*corners[-1])))
    return analyze(asyncio.run(FakeGH().route(pts, pass_through=True)), SignalIndex([])), pts[0]


ONE_BLOCK = [(0, 100), (0, 200), (200, 200), (200, 0), (0, 0), (0, 100)]


def test_predicted_best_pair_is_verified_with_one_request():
    from test_composer import grid

    a, start = block_loop(ONE_BLOCK)
    client = NetGH(grid())
    waypoints, match = asyncio.run(engine.nav_waypoints(client, *start, a, predicted=engine.nav_prediction(client.net, start, a)))
    assert match >= engine.NAV_MIN_MATCH and len(client.calls) == 1
    assert [list(p) for p in client.calls[0][1:3]] == waypoints
    # 예측 없이는 후보를 차례로 묶음(NAV_BATCH)째 잰다
    legacy = NetGH(grid())
    _, legacy_match = asyncio.run(engine.nav_waypoints(legacy, *start, a))
    assert legacy_match == match and len(legacy.calls) >= engine.NAV_BATCH


def test_prediction_is_dropped_when_the_route_engine_disagrees():
    """예측 1위의 실측이 예측과 크게 다르면(그래프가 어긋난 곳) 나머지 후보를 원래 순서로 모두 잰다."""
    from test_composer import grid

    a, start = block_loop(ONE_BLOCK)
    client = NetGH(grid(), broken=True)
    _, match = asyncio.run(engine.nav_waypoints(client, *start, a, predicted=engine.nav_prediction(client.net, start, a)))
    assert match < engine.NAV_FOLLOW_MIN and len(client.calls) == engine.NAV_MAX_PAIRS


def test_course_the_navi_cannot_follow_costs_few_requests():
    """경유지 2개로는 따라갈 수 없는 순환(격자 바깥 둘레 2400m, 안쪽 길이 모두 지름길): 예측이 맞으면 1 + NAV_VERIFY_EXTRA개 안에서 끝낸다."""
    from test_composer import grid

    a, start = block_loop([(0, 100), (0, 600), (600, 600), (600, 0), (0, 0), (0, 100)])
    client = NetGH(grid())
    _, match = asyncio.run(engine.nav_waypoints(client, *start, a, predicted=engine.nav_prediction(client.net, start, a)))
    full = NetGH(grid())
    _, full_match = asyncio.run(engine.nav_waypoints(full, *start, a))
    assert len(client.calls) <= 1 + engine.NAV_VERIFY_EXTRA < len(full.calls)
    assert match == full_match < engine.NAV_MIN_MATCH


def test_choose_navigable_uses_the_net_built_from_the_road_layer():
    from test_composer import grid
    from tarang_course.roads import RoadLayer

    import dataclasses

    spec = dataclasses.replace(SPEC, target_m=1000)  # 블록 하나(800m)가 거리 범위에 들게
    a, start = block_loop(ONE_BLOCK)
    c = Candidate(1000, a, [], start, 0.0)
    client = NetGH(grid())
    net = engine.nav_net(RoadLayer(grid()), *start, 1000)
    chosen, nav = asyncio.run(choose_navigable(client, spec, [c], 1, *start, frozenset(), net=net))
    assert chosen == [c] and nav[1000][1] >= engine.NAV_MIN_MATCH and len(client.calls) == 1
    # 도로 레이어가 없으면(net None) 예측 없이 예전대로
    assert engine.nav_net(None, *start, 1000) is None
    client = NetGH(grid())
    asyncio.run(choose_navigable(client, spec, [c], 1, *start, frozenset()))
    assert len(client.calls) >= engine.NAV_BATCH


def test_courses_predicted_unfollowable_are_not_sent_and_do_not_use_up_checks():
    """예측 일치가 NAV_PREDICT_SKIP 미만인 코스는 GraphHopper로 재지 않고 예측값을 쓴다. 확인 상한(check_factor × count)은
    따라갈 가능성이 있는 코스에만 쓰여, 순위가 뒤인 따라가는 코스까지 닿는다."""
    import dataclasses

    from test_composer import grid
    from tarang_course.roads import RoadLayer

    spec = dataclasses.replace(SPEC, target_m=1600)  # 800–2400m
    outer, start = block_loop([(0, 100), (0, 600), (600, 600), (600, 0), (0, 0), (0, 100)])  # 따라갈 수 없다
    block, _ = block_loop(ONE_BLOCK)
    net = engine.nav_net(RoadLayer(grid()), *start, 1500)
    assert max(engine.nav_prediction(net, start, outer)) < engine.NAV_PREDICT_SKIP
    bad = [Candidate(1000 + i, dataclasses.replace(outer, distance_m=2300 - i), [], start, 0.0) for i in range(4)]
    good = Candidate(2000, dataclasses.replace(block, distance_m=2399), [], start, 0.0, chords=9)  # 순위 맨 뒤
    client = NetGH(grid())
    chosen, nav = asyncio.run(choose_navigable(client, spec, [*bad, good], 1, *start, frozenset(), check_factor=1, net=net))
    assert [c.seed for c in chosen] == [2000] and len(client.calls) == 1
    skipped = [m for seed, (_, m) in nav.items() if seed != 2000]  # 같은 경로는 하나로 합쳐진다(select)
    assert skipped and all(m < engine.NAV_PREDICT_SKIP for m in skipped)
    # 예측이 없으면 확인 1번을 순위 1위(따라갈 수 없는 코스)에 쓰고 끝난다
    chosen, _ = asyncio.run(choose_navigable(NetGH(grid()), spec, [*bad, good], 1, *start, frozenset(), check_factor=1))
    assert [c.seed for c in chosen] != [2000]


def test_courses_that_mostly_overlap_are_given_once(monkeypatch):
    """경유지·모서리만 조금 다른 같은 순환(경로 겹침 ≥ 0.8)은 사용자 눈에 같은 코스다. 하나만 내고, 다른 모양의 코스로 채운다."""
    two_blocks, start = block_loop([(0, 100), (0, 200), (400, 200), (400, 0), (0, 0), (0, 100)])  # 1200m
    twin, _ = block_loop([(0, 100), (0, 200), (400, 200), (400, 50), (350, 50), (350, 0), (0, 0), (0, 100)])  # 모서리만 다르다
    other, _ = block_loop([(0, 100), (0, 400), (200, 400), (200, 0), (0, 0), (0, 100)])  # 다른 블록 묶음
    cands = [Candidate(1000, two_blocks, [], start), Candidate(1001, twin, [], start), Candidate(1002, other, [], start)]
    chosen, _ = choose(cands, {1000: 1.0, 1001: 1.0, 1002: 1.0}, monkeypatch, count=3)
    assert [c.seed for c in chosen] == [1000, 1002]
    assert engine.SAME_COURSE_MATCH == 0.8


def test_courses_with_a_verified_prohibited_turn_are_not_given(monkeypatch):
    """금지 회전 레이어(facilities.TurnRules)를 주면 확인된(OSM) 금지 회전을 하는 코스는 내지 않는다. 추정(노드링크)만이면 둔다."""
    from tarang_course.engine import plan
    from tarang_course.facilities import PathHit

    by_seed = {0: make_gh_path([2, 2], distance=1500), 1: make_gh_path([2, 2, 2], distance=1600), 2: make_gh_path([2, 2, 2, 2], distance=1700)}

    class GH:
        async def round_trip(self, lat, lon, distance_m, seed, custom_model):
            return by_seed[seed]

        async def route(self, points, custom_model=None, pass_through=False):
            from tarang_course.graphhopper import RouteNotFound

            raise RouteNotFound("nav check not simulated")

    class Rules:
        def violations(self, path):
            kind = {5: "VERIFIED", 6: "ESTIMATED"}.get(len(path))  # 회전 2개 코스는 확인된 금지 회전, 3개 코스는 추정
            return [PathHit({"confidence": kind}, 100.0, 0.0)] if kind else []

    assert [len(p["points"]["coordinates"]) for p in by_seed.values()] == [5, 6, 7]
    p = asyncio.run(plan(GH(), SignalIndex([]), 35.0, 129.0, 1, 3, seeds=3, turn_rules=Rules()))
    assert sorted(c.seed for c in p.chosen) == [1, 2]
    p = asyncio.run(plan(GH(), SignalIndex([]), 35.0, 129.0, 1, 3, seeds=3))
    assert sorted(c.seed for c in p.chosen) == [0, 1, 2]
