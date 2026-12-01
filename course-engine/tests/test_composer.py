"""조건 기반 코스 구성(practice_graph + composer + engine._composed)을 합성 도로망으로 시험한다.

합성 도로망: (35.0, 129.0)에서 동·북으로 200m 간격 격자(교차로 4×4, 블록 3×3), 길마다 50m 간격 점. 기본은 모두
한적한 길(residential). 블록 하나 둘레가 800m다.
"""

import asyncio
import math
from datetime import UTC, datetime

from tarang_course import engine
from tarang_course.composer import Constraints, compose_loops, turn
from tarang_course.geo import SignalIndex, bearing, haversine
from tarang_course.practice_graph import areas, build_chains
from tarang_course.roads import RoadLayer

LAT0, LON0 = 35.0, 129.0
M_LAT = 111_195.0
M_LON = M_LAT * math.cos(math.radians(LAT0))
NOW = datetime(2026, 11, 26, tzinfo=UTC)


def pt(east_m: float, north_m: float) -> list[float]:
    return [round(LAT0 + north_m / M_LAT, 6), round(LON0 + east_m / M_LON, 6)]


def street(wid: int, a: tuple[float, float], b: tuple[float, float], highway="residential", oneway=0, lanes=None) -> dict:
    """a → b(동·북 m) 직선 길, 50m 간격 점."""
    n = round(max(abs(b[0] - a[0]), abs(b[1] - a[1])) / 50)
    coords = [pt(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(n + 1)]
    return {"id": wid, "coords": coords, "oneway": oneway, "lanes": lanes, "maxSpeedKmh": 30,
            "speedSource": "default_5030", "lanesSource": None, "highway": highway}


def grid(overrides: dict | None = None) -> list[dict]:
    """격자 길(각 블록 변 하나가 way 하나). overrides: {(동, 북, '동'|'북'): {way 속성}}."""
    overrides = overrides or {}
    ways, wid = [], 0
    for i in range(4):
        for j in range(4):
            for d, (de, dn) in (("동", (200, 0)), ("북", (0, 200))):
                if (d == "동" and i == 3) or (d == "북" and j == 3):
                    continue
                wid += 1
                ways.append(street(wid, (i * 200, j * 200), (i * 200 + de, j * 200 + dn), **overrides.get((i, j, d), {})))
    return ways


K = Constraints(min_m=700, max_m=1700, max_lefts=0, start_max_m=600, limit=12)


def loops_for(ways, k=K, origin=(10, 10)):
    layer = RoadLayer(ways)
    lat, lon = pt(*origin)
    chains = build_chains(ways, lat, lon)
    return compose_loops(chains, lambda c: c.quiet, layer.junction_quiet, lat, lon, k), chains


# --- 그래프·구역 ---


def test_chains_join_junction_to_junction_and_keep_road_attributes():
    ways = grid({(1, 0, "동"): {"highway": "primary"}})
    lat, lon = pt(0, 0)
    chains = build_chains(ways, lat, lon)
    # 격자 모서리는 길이 둘뿐인 굽은 곳이라 교차로가 아니다. 사슬은 모서리를 지나 다음 교차로까지 간다
    assert tuple(pt(0, 0)) not in chains
    edge = tuple(pt(200, 0))
    assert sorted(round(c.length_m) for c in chains[edge]) == [200, 200, 400]
    big = [c for cs in chains.values() for c in cs if not c.quiet]
    assert big and all(round(c.length_m) == 200 for c in big)  # 큰길 사슬은 한적하지 않다(양방향 2개)
    assert len(big) == 2


def test_practice_areas_are_connected_quiet_components_nearest_first():
    # 가운데 가로줄(북 200m)과 세로줄(동 200m) 일부를 큰길로 바꿔도 격자는 이어져 있다 → 구역 1개
    ways = grid({(1, 1, "동"): {"highway": "primary"}})
    lat, lon = pt(10, 10)
    (area,) = areas(build_chains(ways, lat, lon), lambda c: c.quiet, lat, lon)
    assert len(area.junctions) == 12 and round(area.distance_m) == 190  # 모서리 4곳은 교차로가 아니다


# --- 순환 구성 ---


def test_smallest_block_is_closed_clockwise_with_only_right_turns():
    loops, _ = loops_for(grid())
    first = loops[0]
    # 가장 가까운 교차로(모서리 블록의 변 위, 약 190m)에서 시작해 모서리 블록 하나(800m)를 좌회전 없이 돈다
    assert round(first.length_m) == 800 and first.lefts == 0
    assert first.start in {tuple(pt(200, 0)), tuple(pt(0, 200))} and round(first.start_offset_m) == 190
    # 시계 방향: 점들을 따라가며 꺾이는 곳은 모두 오른쪽
    seq = list(first.points) + [first.start, first.points[1]]
    turns = [turn(bearing(*a, *b), bearing(*b, *c)) for a, b, c in zip(seq, seq[1:], seq[2:])]
    assert all(t > -30 for t in turns) and sum(1 for t in turns if t > 30) == 4


def test_merged_blocks_give_longer_loops_with_straights():
    loops, _ = loops_for(grid())
    lengths = sorted({round(loop.length_m) for loop in loops})
    assert 800 in lengths and 1200 in lengths  # 이웃 블록 2개를 합친 테두리(직진 1번)
    assert all(loop.lefts == 0 for loop in loops)


def test_one_way_against_the_clockwise_loop_is_respected():
    # 출발 블록 서쪽 변(동 0, 북 0→200)을 남행 일방통행으로: 북쪽으로 갈 수 없다
    ways = grid({(0, 0, "북"): {"oneway": -1}})
    loops, chains = loops_for(ways)
    north_edge = (tuple(pt(0, 0)), tuple(pt(0, 200)))
    for loop in loops:
        seq = list(loop.points) + [loop.start]
        assert not any((a, b) == north_edge for a, b in zip(seq, seq[1:]) if (a, b) == north_edge)
        for a, b in zip(seq, seq[1:]):
            assert not (a == north_edge[0] and b == tuple(pt(0, 50)))


def test_big_roads_are_not_used_and_left_turns_follow_the_cap():
    ways = grid({(0, 1, "동"): {"highway": "primary"}})  # 첫 블록 위쪽 변이 큰길
    loops, _ = loops_for(ways)
    big = {tuple(pt(e, 200)) for e in range(50, 200, 50)}
    assert all(not (set(loop.points) & big) for loop in loops)
    with_lefts, _ = loops_for(ways, Constraints(700, 1700, max_lefts=2, start_max_m=600, limit=30))
    assert all(loop.lefts <= 2 for loop in with_lefts) and len(with_lefts) >= len(loops)


def test_no_u_turns_and_no_chain_twice():
    loops, _ = loops_for(grid())
    for loop in loops:
        seq = list(loop.points) + [loop.start, loop.points[1]]
        segs = list(zip(seq, seq[1:]))
        assert len(set(segs[:-1])) == len(segs) - 1
        for (a, b), (_, c) in zip(segs, segs[1:]):
            if a != b and b != c:
                assert abs(turn(bearing(*a, *b), bearing(*b, *c))) <= 150


def test_composition_is_deterministic():
    a, _ = loops_for(grid())
    b, _ = loops_for(grid())
    assert [(x.start, round(x.length_m, 3), x.points) for x in a] == [(x.start, round(x.length_m, 3), x.points) for x in b]


def test_start_is_limited_to_the_distance_cap():
    far = (2000, 2000)  # 격자 밖 2km
    loops, _ = loops_for(grid(), origin=far)
    assert loops == []


# --- 엔진 연결: 구성한 순환을 GraphHopper로 확정·채점 ---


def sign(a, b, c) -> int:
    t = turn(bearing(*a, *b), bearing(*b, *c))
    return 2 if t > 30 else -2 if t < -30 else 0


class FakeGH:
    """round_trip은 늘 유턴이 든 경로(1단계 위반), route는 받은 경유지를 그대로 잇는 경로(기하로 회전 sign)."""

    def __init__(self):
        self.routes = 0

    async def round_trip(self, lat, lon, distance_m, seed, custom_model):
        from conftest import make_gh_path

        return make_gh_path([-98, 2], distance=1800)

    async def route(self, points, custom_model=None, pass_through=False):
        if not pass_through:
            from tarang_course.graphhopper import RouteNotFound

            raise RouteNotFound("nav check not simulated")
        self.routes += 1
        coords = [[lon, lat] for lat, lon in points]
        ins = [{"sign": 0, "street_name": "골목", "interval": [0, 1], "distance": 0.0}]
        for k in range(1, len(points) - 1):
            ins.append({"sign": sign(points[k - 1], points[k], points[k + 1]), "street_name": "골목", "interval": [k, k + 1], "distance": 0.0})
        ins.append({"sign": 4, "street_name": "", "interval": [len(points) - 1, len(points) - 1], "distance": 0.0})
        dist = sum(haversine(*a, *b) for a, b in zip(points, points[1:]))
        return {"distance": dist, "points": {"type": "LineString", "coordinates": coords}, "instructions": ins}


def generate(ways, origin=(10, 10), level=1, count=1, monkeypatch=None, features=engine.Features()):
    """가짜 GraphHopper는 내비 확인을 흉내 내지 않는다(일치도 None = 확인 못 함 → 통과). monkeypatch를 주면 자체 최단 경로
    예측(engine.nav_net)도 끈다: 격자는 어느 길로 가도 거리가 같아 예측이 "내비가 따라가지 못함"으로 나온다(tests/test_nav_choice.py)."""
    lat, lon = pt(*origin)
    client = FakeGH()
    if monkeypatch is not None:
        monkeypatch.setattr(engine, "nav_net", lambda *a, **k: None)
    body = asyncio.run(engine.generate(client, engine.Layers(roads=RoadLayer(ways)), lat, lon, level, count, seeds=4, now=NOW, features=features))
    return body, client


def test_engine_uses_a_composed_block_loop_when_round_trips_do_not_fit(monkeypatch):
    body, client = generate(grid(), monkeypatch=monkeypatch)
    (c,) = body["courses"]
    assert client.routes > 0
    assert c["debug"]["violations"] == [] and c["debug"]["seed"] >= engine.COMPOSED_SEED_BASE
    # 우회전 위주(가짜 GraphHopper는 경유지 사이를 곧게 이어 꺾임을 세므로 한적한 좌회전이 섞일 수 있다. 위반은 없다)
    assert set(c["skillCounts"]) <= {"RIGHT_TURN", "LEFT_TURN_UNKNOWN"} and c["skillCounts"]["RIGHT_TURN"] >= 3
    start = (c["destination"]["lat"], c["destination"]["lon"])  # 순환 시작점(4.1 선택 필드)
    assert start in {tuple(pt(200, 0)), tuple(pt(0, 200))}
    assert not any("딱 맞는 코스가 없어" in n for n in c["debug"]["notes"])
    assert c["title"].endswith("우회전 순환")


def test_engine_says_when_the_loop_starts_away_from_the_request_point(monkeypatch):
    body, _ = generate(grid(), origin=(-150, -150), monkeypatch=monkeypatch)  # 가장 가까운 교차로에서 약 400m
    (c,) = body["courses"]
    assert any("떨어진 곳에서 시작해요" in w for w in c["warnings"])


def test_engine_falls_back_to_round_trips_without_road_data():
    lat, lon = pt(10, 10)
    client = FakeGH()
    body = asyncio.run(engine.generate(client, engine.Layers(), lat, lon, 1, 1, seeds=4, now=NOW))
    assert client.routes == 0 and "destination" not in body["courses"][0]


def test_composer_can_be_switched_off(monkeypatch):
    body, client = generate(grid(), features=engine.Features(compose_levels=frozenset()))
    assert client.routes == 0
    assert body["courses"][0]["debug"]["seed"] < engine.COMPOSED_SEED_BASE


def test_loops_count_shortcut_chords():
    # 블록 하나 둘레(800m)에는 지름길이 없고, 두 블록을 합친 테두리(1200m)에는 가운데 길 하나가 지름길이다
    loops, _ = loops_for(grid())
    one = next(x for x in loops if round(x.length_m) == 800)
    two = next(x for x in loops if round(x.length_m) == 1200)
    assert one.chords == 0 and two.chords == 2  # 가운데 길 양방향 사슬 2개


# --- 확정 요청 줄이기: 막힌 구역 미리 빼기, 묶음 확정 ---


def composed(ways, zones=None, net=None, enough=5, client=None, origin=(10, 10)):
    lat, lon = pt(*origin)
    client = client or FakeGH()
    out, stats = asyncio.run(
        engine._composed(client, SignalIndex([]), zones, RoadLayer(ways), engine.LEVELS[1], lat, lon, net=net, enough=enough)
    )
    return out, stats, client


def test_loops_through_a_blocked_zone_are_not_composed():
    """막는 구역(사고다발지역)에 걸친 길은 GraphHopper가 쓰지 않는다. 그 길을 지나는 순환은 확정에서 버려지므로 만들지 않는다."""
    from shapely.geometry import Point

    from tarang_course.zones import ZoneLayer

    lat, lon = pt(500, 300)  # 격자 동쪽(동 400–600) 가운데. 출발지(10, 10)에서 100m 넘게 떨어져 막힌다
    zones = ZoneLayer([], [], [Point(lon, lat).buffer(0.0012)])
    free, _, _ = composed(grid())
    kept, _, _ = composed(grid(), zones)
    east = lambda cands: [c for c in cands if any(p[1] > pt(450, 0)[1] for p in c.analysis.path)]  # noqa: E731
    assert east(free) and kept and not east(kept)


def test_confirmation_stops_when_enough_strict_loops_are_found():
    all_, stats_all, _ = composed(grid(), enough=99)
    few, stats_few, _ = composed(grid(), enough=1)
    # 모자랄 때만 깊이 우선 탐색 순환까지 찾아 확정한다. 충분하면 한 묶음(+ 다른 간격 재시도)에서 멈춘다
    assert stats_all["loops"] > stats_few["loops"] and stats_few["routes"] <= 2 * engine.COMPOSE_WAVE < stats_all["routes"]
    assert any(not c.violations for c in few)
    # seed는 순환 번호와 간격으로 정해져 확정 순서·개수와 무관하다
    assert {c.seed for c in few} <= {c.seed for c in all_}


def test_loops_the_navi_cannot_follow_are_confirmed_only_until_one_fits():
    """예측 내비 일치가 낮은 순환은 고를 수 없다. 조건에 맞는 대체 후보 하나가 나올 때까지만 확정한다."""
    lat, lon = pt(10, 10)
    net = engine.nav_net(RoadLayer(grid()), lat, lon, 1500)
    loops, _ = loops_for(grid(), Constraints(1000, 2400, max_lefts=2))
    assert all(engine.loop_nav_match(net, loop) < engine.NAV_FOLLOW_MIN for loop in loops)  # 격자: 어느 길로 가도 거리가 같다
    out, stats, _ = composed(grid(), net=net)
    assert stats["loops"] > engine.COMPOSE_WAVE and stats["routes"] <= 2 * engine.COMPOSE_WAVE
    assert any(not c.violations for c in out)


# --- 내비가 따라가는 순환을 직접 만들기(compose_nav_loops): 세 구간이 모두 최단 경로 ---


def ring(extra=()) -> list[dict]:
    """큰 블록 하나(400m × 400m)의 둘레 길. 모서리와 변 가운데 8곳에 바깥으로 막다른 가지(100m)가 있어 교차로가 된다."""
    stops = [(0, 0), (0, 200), (0, 400), (200, 400), (400, 400), (400, 200), (400, 0), (200, 0)]  # 시계 방향
    out = [(-100, 0), (-100, 200), (-100, 400), (200, 500), (500, 400), (500, 200), (500, 0), (200, -100)]
    ways = [street(i + 1, a, b) for i, (a, b) in enumerate(zip(stops, stops[1:] + stops[:1]))]
    ways += [street(20 + i, a, b) for i, (a, b) in enumerate(zip(stops, out))]
    return ways + list(extra)


def nav_loops(ways, k=Constraints(min_m=1000, max_m=2400, max_lefts=0, start_max_m=600, limit=12), origin=(10, 10)):
    from tarang_course.composer import compose_nav_loops

    lat, lon = pt(*origin)
    return compose_nav_loops(build_chains(ways, lat, lon), lambda c: c.quiet, RoadLayer(ways).junction_quiet, lat, lon, k)


def test_nav_loop_is_three_shortest_legs_the_navi_follows_with_its_two_waypoints():
    from tarang_course.geo import route_match
    from tarang_course.navnet import NavNet

    loops = nav_loops(ring())
    assert loops and all(round(x.length_m) == 1600 and x.lefts == 0 and x.rights == 4 for x in loops)  # 시계 방향 한 바퀴
    first = loops[0]
    assert first.start == tuple(pt(0, 0)) and first.chords == 0 and len(first.via) == 3
    # 설계한 경유지 2개로 자체 최단 경로(차량 내비 근사)를 내면 순환 그대로다
    routes = NavNet(ring(), 34.99, 128.99, 35.02, 129.02).routes(first.start, [list(pair) for pair in first.via])
    ring_path = [list(p) for p in (*first.points, first.start)]
    assert max(route_match(ring_path, r) for r in routes) >= engine.NAV_MIN_MATCH
    net = engine.nav_net(RoadLayer(ring()), *pt(10, 10), 1500)
    assert engine.loop_nav_match(net, first) >= engine.NAV_MIN_MATCH


def test_nav_loop_keeps_to_allowed_roads_and_is_deterministic():
    big = ring()
    big[2] = street(3, (0, 400), (200, 400), highway="primary")  # 둘레 한 변이 큰길
    assert nav_loops(big) == []
    assert nav_loops(ring()) == nav_loops(ring())


def test_loops_that_mostly_share_their_path_count_as_one():
    from tarang_course.composer import distinct_loops

    loops, _ = loops_for(grid(), Constraints(700, 2400, max_lefts=0, start_max_m=600, limit=30))
    kept = distinct_loops(loops)
    assert 1 < len(kept) < len(loops)
    for i, a in enumerate(kept):
        for b in kept[:i]:
            shared = len(set(a.points) & set(b.points))
            assert shared < 0.8 * min(len(a.points), len(b.points))


def test_signal_mode_needs_signalized_lefts_and_counts_them():
    """2단계 방식: 좌회전은 신호 교차로(신호 좌회전)나 한적한 교차로에서만, 신호 좌회전 수가 min_signal_lefts 이상이어야 한다."""
    from tarang_course.composer import compose_nav_loops

    lat, lon = pt(10, 10)
    chains = build_chains(ring(), lat, lon)
    quiet = RoadLayer(ring()).junction_quiet
    corners = {tuple(pt(*c)) for c in ((0, 0), (0, 400), (400, 400), (400, 0))}
    k = Constraints(min_m=1000, max_m=2400, max_lefts=0, start_max_m=600, limit=12, min_signal_lefts=2)

    def loops(signal):
        return compose_nav_loops(chains, lambda c: True, quiet, lat, lon, k, signal=signal)

    with_signals = loops(lambda la, lo: (la, lo) in corners)
    # 신호 있는 모서리 4곳에서 좌회전하는 반시계 한 바퀴만 남는다(시계 방향은 신호 좌회전이 0번이라 빠진다)
    assert with_signals and all(x.lefts == 4 and x.rights == 0 and round(x.length_m) == 1600 for x in with_signals)
    assert loops(lambda la, lo: False) == []  # 신호가 없으면 좌회전은 한적한 좌회전(상한 0)이라 순환이 없다
