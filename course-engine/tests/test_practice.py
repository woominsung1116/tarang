"""연습 길 유형(README 3장 "연습 길 유형", 연구 문서 5.1 F · 5.2 K · 5.4 D): 판별 함수(practice.py)와 순위 키.

모두 선택 스위치(engine.Features)이고 기본 끔이다. 끄면 응답이 바이트까지 같다(test_golden_responses.py).
"""

import dataclasses
import json

import pytest
from conftest import STEP_DEG, make_gh_path

from tarang_course import engine, levels, practice
from tarang_course.analysis import analyze
from tarang_course.facilities import PointLayer
from tarang_course.geo import SignalIndex
from tarang_course.practice_graph import build_chains
from tarang_course.roads import RoadLayer

ORIGIN = (35.0, 129.0)


def way(i, coords, highway="secondary", lanes=4, oneway=0, kmh=50, source="default_5030"):
    return {"id": i, "coords": coords, "highway": highway, "lanes": lanes, "oneway": oneway, "maxSpeedKmh": kmh,
            "speedSource": source, "lanesSource": None}  # fmt: skip


def north_line(start_k: float, end_k: float, step: float = 0.5) -> list[list[float]]:
    """출발점에서 북쪽 start_k × 100m부터 end_k × 100m까지 50m 간격 점."""
    n = round((end_k - start_k) / step)
    return [[round(ORIGIN[0] + STEP_DEG * (start_k + step * i), 6), ORIGIN[1]] for i in range(n + 1)]


# --- F 편도 2차로 차선 변경 구간 ---


@pytest.mark.parametrize(
    ("w", "ok"),
    [
        (way(1, [], "secondary", 4, 0, 50, "default_5030"), True),  # 왕복 4차로 = 편도 2차로, 5030 어림 50
        (way(1, [], "tertiary", 2, 1, 60, "osm"), True),  # 일방통행 2차로, 관측 60
        (way(1, [], "tertiary", None, 0, 50, "default_5030"), False),  # 차로 모름은 세지 않는다
        (way(1, [], "secondary", 6, 0, 50, "default_5030"), False),  # 편도 3차로
        (way(1, [], "secondary", 2, 0, 50, "default_5030"), False),  # 편도 1차로
        (way(1, [], "secondary", 4, 0, 70, "osm"), False),  # 관측 70
        (way(1, [], "secondary", 4, 0, 60, "default_5030"), False),  # 어림 60(어림은 50까지만)
        (way(1, [], "primary", 4, 0, 50, "default_5030"), False),  # primary는 관측 제한속도가 있을 때만
        (way(1, [], "primary", 4, 0, 60, "nodelink"), True),
        (way(1, [], "residential", 4, 0, 30, "default_5030"), False),
    ],
)
def test_lane_change_way(w, ok):
    assert practice.lane_change_way(w) is ok


def test_lane_change_runs_need_300m_in_a_row():
    path = north_line(0, 10)  # 1km 직선
    long_ = RoadLayer([way(1, north_line(2, 6))])  # 400m
    # 표본(10m)이 way 끝에서 15m 안이면 붙는다(roads.MATCH_M): 앞뒤 10m씩 길게 잡힌다
    assert [(round(a, -2), round(b, -2)) for a, b in practice.lane_change_runs(path, long_)] == [(200, 600)]
    short = RoadLayer([way(1, north_line(2, 4.5))])  # 250m
    assert practice.lane_change_runs(path, short) == []
    unknown = RoadLayer([way(1, north_line(2, 6), lanes=None)])
    assert practice.lane_change_runs(path, unknown) == []


def test_lane_fill_is_the_known_lane_share_of_candidate_class_roads():
    ways = [
        way(1, north_line(0, 4)),  # 400m 차로 앎
        way(2, north_line(4, 8), lanes=None),  # 400m 모름
        way(3, north_line(8, 9), highway="residential", lanes=None),  # 이면도로는 보지 않는다
    ]
    assert practice.lane_fill(ways, *ORIGIN, 1500) == pytest.approx(0.5)
    assert practice.lane_fill([ways[2]], *ORIGIN, 1500) is None  # 후보 등급 길이 없으면 모름


def test_chains_carry_one_way_lanes_and_lane_change():
    a, b = north_line(0, 4), north_line(4, 8)
    side = [[ORIGIN[0] + STEP_DEG * 4, ORIGIN[1]], [ORIGIN[0] + STEP_DEG * 4, ORIGIN[1] + 0.003]]
    chains = build_chains([way(1, a), way(2, b, lanes=None), way(3, side, highway="residential", lanes=2)], *ORIGIN, 1500)
    by_end = {(c.start, c.end): c for cs in chains.values() for c in cs}
    first = by_end[(tuple(a[0]), tuple(a[-1]))]
    assert (first.lanes, first.lane_change) == (2, True)
    second = by_end[(tuple(b[0]), tuple(b[-1]))]
    assert (second.lanes, second.lane_change) == (None, False)
    third = by_end[(tuple(side[0]), tuple(side[-1]))]
    assert (third.lanes, third.lane_change) == (1, False)


def test_lane_change_rank_key_sits_before_big_road_within_the_same_violations():
    spec = levels.LEVELS[3].with_rank_key(*levels.MULTI_LANE_RANK)
    i = spec.rank_keys.index("lane_change")
    assert spec.rank_keys[i - 1 : i + 2] == ("no_signal_left", "lane_change", "no_big_road")
    assert levels.LEVELS[3].rank_keys == levels.RANK_L3  # 끄면 그대로
    plain = engine.score(spec, 0, analyze(make_gh_path([2, 2, -2], distance=4500), SignalIndex([])))
    lane = dataclasses.replace(plain, seed=1, analysis=dataclasses.replace(plain.analysis, path=north_line(0, 3)), features={"laneChangeM": 400})
    short = dataclasses.replace(lane, seed=2, analysis=dataclasses.replace(plain.analysis, path=north_line(0, 4)), features={"laneChangeM": 250})
    assert [c.seed for c in engine.select(spec, [plain, short, lane], 3)] == [1, 0, 2]


# --- K 소형 회전교차로 ---


def ring(center, radius_m, n=8, lanes=None, highway="tertiary"):
    """중심 둘레의 일방통행 회전교차로 way 하나."""
    import math

    pts = []
    for k in range(n + 1):
        t = 2 * math.pi * k / n
        pts.append([round(center[0] + radius_m * math.cos(t) / 111_320, 6), round(center[1] + radius_m * math.sin(t) / 91_290, 6)])
    return way(99, pts, highway=highway, lanes=lanes, oneway=1, kmh=30)


@pytest.mark.parametrize(
    ("kind", "radius", "lanes", "small", "multi"),
    [
        ("mini_roundabout", 0.0, None, True, False),
        ("roundabout", 15.0, None, True, False),  # 차로 모름 + 반지름 20m 이하
        ("roundabout", 30.0, None, False, False),  # 차로 모름 + 큰 것: 모름(어느 쪽도 아니다)
        ("roundabout", 30.0, 1, True, False),  # 회전 차로 1개
        ("roundabout", 15.0, 2, False, True),  # 다차로
    ],
)
def test_roundabout_size(kind, radius, lanes, small, multi):
    center = (35.001, 129.001)
    store = {"roundabouts": PointLayer([{"lat": center[0], "lon": center[1], "kind": kind, "radiusM": radius}])}
    ways = [ring(center, radius, lanes=lanes)] if radius else []
    [r] = practice.roundabouts_near(store["roundabouts"], lambda la, lo, m: ways, *ORIGIN, 1500)
    assert (r.small, r.multi_lane) == (small, multi)


def test_roundabout_passes_skip_a_full_circle_back_out_the_same_arm():
    center = (ORIGIN[0] + STEP_DEG * 3, ORIGIN[1])
    r = practice.Roundabout(*center, 15.0, "roundabout", None)
    through = north_line(0, 6, 0.1)  # 남쪽 팔로 들어와 북쪽 팔로 나간다
    assert practice.roundabout_passes(through, [r]) == (1, 0)
    back = north_line(0, 3, 0.1) + north_line(0, 3, 0.1)[::-1]  # 들어온 팔로 되돌아 나간다(한 바퀴)
    assert practice.roundabout_passes(back, [r]) == (0, 0)
    multi = practice.Roundabout(*center, 15.0, "roundabout", 2)
    assert practice.roundabout_passes(through, [multi]) == (0, 1)
    far = practice.Roundabout(center[0], center[1] + 0.01, 15.0, "roundabout", None)
    assert practice.roundabout_passes(through, [far]) == (0, 0)


def test_multi_lane_roundabout_goes_back_only_within_the_same_violations():
    spec = levels.LEVELS[3].with_rank_key(*levels.MULTI_LANE_ROUNDABOUT_RANK).with_rank_key(*levels.SMALL_ROUNDABOUT_RANK)
    assert spec.rank_keys[3:6] == ("multi_lane_roundabout", "no_signal_left", "small_roundabout")
    base = engine.score(spec, 0, analyze(make_gh_path([2, 2, -2], distance=4500), SignalIndex([])))
    multi = dataclasses.replace(base, seed=1, analysis=dataclasses.replace(base.analysis, path=north_line(0, 5)), features={"multiLaneRoundabouts": 1})
    small = dataclasses.replace(base, seed=2, analysis=dataclasses.replace(base.analysis, path=north_line(0, 3)), features={"smallRoundabouts": 1})
    bad = engine.score(spec, 3, analyze(make_gh_path([-8, -8, -8, 2], distance=4500), SignalIndex([])))  # 유턴 3(위반이 더 크다)
    assert bad.violations
    assert [c.seed for c in engine.select(spec, [bad, multi, base, small], 4)] == [2, 0, 1, 3]


# --- D 2단계 연습 구역 표 ---


def zones_doc(rows, version=1, name="practice_zones"):
    return {"taraangLayer": {"name": name, "version": version}, "fields": ["lat", "lon", "loops", "signalShare", "junctions"], "rows": rows}


def test_practice_zones_pick_the_nearest_cell_with_enough_loops(tmp_path):
    path = tmp_path / "zones.json"
    rows = [[35.025, 129.025, 2, 0.4, 300], [35.075, 129.025, 5, 0.3, 400], [35.175, 129.025, 12, 0.5, 500]]
    path.write_text(json.dumps(zones_doc(rows)))
    zones = practice.PracticeZones.load(path)
    assert len(zones) == 3
    lat, lon, d = zones.nearest(*ORIGIN, 10_000, 3)
    assert (lat, lon) == (35.075, 129.025) and 8_000 < d < 9_000  # 2개짜리 칸은 건너뛴다
    assert zones.nearest(*ORIGIN, 5_000, 3) is None  # 10km 안이라도 상한 밖


@pytest.mark.parametrize("doc", [zones_doc([], version=2), zones_doc([], name="other"), {"rows": []}])
def test_practice_zones_refuse_unknown_formats(tmp_path, doc):
    path = tmp_path / "zones.json"
    path.write_text(json.dumps(doc))
    with pytest.raises(ValueError):
        practice.PracticeZones.load(path)


def test_new_switches_are_off_by_default():
    f = engine.Features()
    assert (f.multi_lane_practice, f.roundabout_practice, f.practice_zones) == (False, False, False)
    assert engine.Layers().practice_zones is None


# --- 구성기(composer.compose_nav_loops): 편도 2차로 W1, 회전교차로 진출 후 경유지 ---


def test_lane_change_chains_fill_the_first_w1_slots_and_lead_the_loops():
    from test_composer import grid, pt

    from tarang_course.composer import Constraints, compose_nav_loops
    from tarang_course.roads import RoadLayer

    lane = {"highway": "secondary", "lanes": 4}
    ways = grid({(2, 0, "북"): lane, (2, 1, "북"): lane})  # 동쪽 400m 지점의 남북 길 400m가 편도 2차로
    for w in ways:
        w["maxSpeedKmh"] = 50
    lat, lon = pt(10, 10)
    chains = build_chains(ways, lat, lon, 1500)
    k = Constraints(min_m=800, max_m=2400, max_lefts=0, start_max_m=600, limit=12)

    def loops(prefer):
        return compose_nav_loops(chains, lambda c: True, RoadLayer(ways).junction_quiet, lat, lon, k, 4, 24,
                                 signal=lambda la, lo: True, prefer_lane=prefer)  # fmt: skip

    off = loops(None)
    assert all(x.lane_m == 0 and not x.roundabout for x in off)  # 끄면 재지 않는다
    on = loops((levels.MULTI_LANE_MIN_M, levels.MULTI_LANE_FIRSTS))
    assert on and on[0].lane_m >= levels.MULTI_LANE_MIN_M


def roundabout_town():
    """가운데 반지름 20m 회전교차로(반시계 일방통행 4호) + 네 팔(380m, tertiary) + 바깥 둘레(800m 정사각형, residential).
    모서리마다 막다른 가지(50m)가 있어 교차로가 된다. 반환: (ways, 중심, 회전교차로 위 교차로들)."""
    from test_composer import pt, street

    c, r = (400, 400), 20
    arc = {"N": (0, r), "W": (-r, 0), "S": (0, -r), "E": (r, 0)}
    node = {k: pt(c[0] + dx, c[1] + dy) for k, (dx, dy) in arc.items()}
    ways = []
    for a, b in (("N", "W"), ("W", "S"), ("S", "E"), ("E", "N")):  # 반시계(우측통행)
        (ax, ay), (bx, by) = arc[a], arc[b]
        mid = pt(c[0] + (ax + bx) / 2 * 1.4142, c[1] + (ay + by) / 2 * 1.4142)
        ways.append({"id": len(ways) + 1, "coords": [node[a], mid, node[b]], "oneway": 1, "lanes": None, "maxSpeedKmh": 30,
                     "speedSource": "default_5030", "lanesSource": None, "highway": "tertiary"})  # fmt: skip
    outer = {"N": (400, 800), "W": (0, 400), "S": (400, 0), "E": (800, 400)}
    for k, end in outer.items():
        w = street(len(ways) + 1, end, (c[0] + arc[k][0], c[1] + arc[k][1]), highway="tertiary")
        w["coords"][-1] = node[k]
        ways.append(w)
    corners = [(0, 0), (400, 0), (800, 0), (800, 400), (800, 800), (400, 800), (0, 800), (0, 400)]
    for a, b in zip(corners, corners[1:] + corners[:1]):
        ways.append(street(len(ways) + 1, a, b))
    for x, y in ((0, 0), (800, 0), (800, 800), (0, 800)):
        ways.append(street(len(ways) + 1, (x, y), (x + (50 if x else -50), y)))
    return ways, tuple(pt(*c)), frozenset(tuple(n) for n in node.values())


def test_roundabout_loops_come_first_with_the_waypoint_30m_after_the_exit():
    from test_composer import pt

    from tarang_course.composer import Constraints, compose_nav_loops
    from tarang_course.geo import haversine
    from tarang_course.roads import RoadLayer

    ways, center, nodes = roundabout_town()
    lat, lon = pt(400, 10)
    chains = build_chains(ways, lat, lon, 1500)
    k = Constraints(min_m=1000, max_m=2600, max_lefts=0, start_max_m=600, limit=12)

    def loops(rings):
        return compose_nav_loops(chains, lambda c: True, RoadLayer(ways).junction_quiet, lat, lon, k, 4, 24,
                                 signal=lambda la, lo: True, rings=rings)  # fmt: skip

    assert not any(x.roundabout for x in loops(None))
    on = loops([(center, nodes)])
    assert on and on[0].roundabout
    first = on[0]
    exit_node = min(nodes, key=lambda n: min(haversine(*n, *v) for v in (first.via[0][0],)))
    assert abs(haversine(*exit_node, *first.via[0][0]) - levels.ROUNDABOUT_EXIT_M) < 3
    flags = [x.roundabout for x in on]  # 회전교차로 순환이 앞에 모인다
    assert flags == sorted(flags, reverse=True)


# --- engine: 켜는 조건(practice_setup), 후보 값 매기기, 2단계 연습 구역 대체 구성 ---


def lane_layer(fill_known: bool):
    """출발지 북쪽 1km 편도 2차로 secondary(차로 앎 여부 fill_known) + 남쪽 1km 차로 모르는 secondary."""
    ways = [way(1, north_line(0, 10), lanes=4 if fill_known else None), way(2, north_line(-10, 0), lanes=None)]
    return RoadLayer(ways)


def test_lane_rule_turns_on_only_at_level3_where_lane_data_is_filled():
    on = engine.Features(multi_lane_practice=True)
    s = engine.practice_setup(levels.LEVELS[3], engine.Layers(roads=lane_layer(True)), on, *ORIGIN)
    assert s.lane and "lane_change" in s.spec.rank_keys and s.lane_fill == pytest.approx(0.5, abs=0.01)
    thin = engine.practice_setup(levels.LEVELS[3], engine.Layers(roads=lane_layer(False)), on, *ORIGIN)
    assert not thin.lane and thin.spec is levels.LEVELS[3]  # 차로 채움 30% 미만: 끈다
    assert engine.practice_setup(levels.LEVELS[2], engine.Layers(roads=lane_layer(True)), on, *ORIGIN).spec is levels.LEVELS[2]
    off = engine.practice_setup(levels.LEVELS[3], engine.Layers(roads=lane_layer(True)), engine.Features(), *ORIGIN)
    assert not off.active and off.spec is levels.LEVELS[3]


def test_tagged_candidates_carry_lane_change_metres_and_debug():
    layers = engine.Layers(roads=lane_layer(True))
    s = engine.practice_setup(levels.LEVELS[3], layers, engine.Features(multi_lane_practice=True), *ORIGIN)
    gh = make_gh_path([2, -2, 2, 2, 2, 2, 2, 2], distance=4500)  # 북쪽으로 900m 곧게 간 뒤 돌아온다
    c = s.tag(engine.score(s.spec, 0, analyze(gh, SignalIndex([]), roads=layers.roads)), layers.roads)
    assert c.features["laneChangeM"] >= levels.MULTI_LANE_MIN_M
    course = engine.course_json(c, 3, *ORIGIN, [], None)
    assert course["debug"]["practice"]["laneChange"][0]["toM"] - course["debug"]["practice"]["laneChange"][0]["fromM"] >= 300
    plain = engine.course_json(engine.score(s.spec, 0, c.analysis), 3, *ORIGIN, [], None)
    assert "practice" not in plain["debug"]  # 값을 매기지 않은 후보(스위치 끔)는 debug도 그대로


def test_roundabout_rule_finds_small_ones_near_the_start():
    center = (ORIGIN[0] + STEP_DEG * 3, ORIGIN[1])
    store = type("S", (), {"layer": lambda self, name: PointLayer([{"lat": center[0], "lon": center[1], "kind": "mini_roundabout", "radiusM": 0.0}])})()
    layers = engine.Layers(roads=lane_layer(True), facilities=store)
    s = engine.practice_setup(levels.LEVELS[3], layers, engine.Features(roundabout_practice=True), *ORIGIN)
    assert [r.kind for r in s.small_near] == ["mini_roundabout"]
    assert {"small_roundabout", "multi_lane_roundabout"} <= set(s.spec.rank_keys)
    base = analyze(make_gh_path([2, 2, 2, 2, 2, 2], distance=4500), SignalIndex([]))
    through = dataclasses.replace(base, path=north_line(0, 6) + [[ORIGIN[0] + STEP_DEG * 6, ORIGIN[1] + 0.01]])  # 북으로 지나 동쪽으로
    tagged = s.tag(engine.score(s.spec, 0, through), layers.roads)
    assert (tagged.features["smallRoundabouts"], tagged.features["multiLaneRoundabouts"]) == (1, 0)
    no_store = engine.practice_setup(levels.LEVELS[3], engine.Layers(roads=lane_layer(True)), engine.Features(roundabout_practice=True), *ORIGIN)
    assert not no_store.active  # 시설 레이어가 없으면 끈다


class ZoneGH:
    """round_trip은 늘 유턴이 든 경로(2단계 위반). 내비 확인은 흉내 내지 않는다(일치도 None = 통과)."""

    async def round_trip(self, lat, lon, distance_m, seed, custom_model):
        path = make_gh_path([-98, 2], distance=3000)  # 구성 순환(가짜)과 다른 길: 동쪽으로 약 180m
        return {**path, "points": {"type": "LineString", "coordinates": [[x + 0.002, y] for x, y in path["points"]["coordinates"]]}}

    async def route(self, points, custom_model=None, pass_through=False):
        from tarang_course.graphhopper import RouteNotFound

        raise RouteNotFound("not simulated")


def zone_plan(monkeypatch, tmp_path, features, rows):
    from conftest import turn_point

    path = tmp_path / "zones.json"
    path.write_text(json.dumps(zones_doc(rows)))
    calls = []
    signals = SignalIndex([turn_point(0), turn_point(1)])
    strict = analyze(make_gh_path([-2, -2], distance=3000), signals)

    async def fake_composed(client, sig, zones, roads, spec, lat, lon, *args, **kw):
        calls.append((round(lat, 3), round(lon, 3), kw.get("seed_base")))
        if (round(lat, 3), round(lon, 3)) == ORIGIN:
            return [], {"loops": 0}
        c = engine.score(spec, kw["seed_base"], strict)
        return [dataclasses.replace(c, start=(lat, lon + 0.0005), start_offset_m=40.0)], {"loops": 1}

    monkeypatch.setattr(engine, "_composed", fake_composed)
    far_way = way(9, [[36.0, 130.0], [36.0, 130.001]])  # 도로 레이어는 있되 이 근처는 모른다
    layers = engine.Layers(signals=signals, roads=RoadLayer([far_way]), practice_zones=practice.PracticeZones.load(path))
    body = __import__("asyncio").run(engine.generate(ZoneGH(), layers, *ORIGIN, 2, 3, seeds=4, features=features))
    return body, calls


def test_level2_without_strict_courses_composes_in_the_nearest_practice_zone(monkeypatch, tmp_path):
    rows = [[35.02, 129.0, 5, 0.4, 300], [35.01, 129.0, 1, 0.2, 100]]
    body, calls = zone_plan(monkeypatch, tmp_path, engine.Features(practice_zones=True), rows)
    assert calls[0][:2] == ORIGIN and calls[1] == (35.02, 129.0, engine.COMPOSED_ZONE_SEED_BASE)
    top = body["courses"][0]
    assert top["debug"]["violations"] == [] and top["destination"] == {"lat": 35.02, "lon": 129.0005}
    # 접근 거리는 코스 거리에 넣지 않고(코스는 순환만), 시작점까지 거리를 지금의 경고로 알린다
    from tarang_course.geo import haversine

    away = haversine(*ORIGIN, 35.02, 129.0005) / 1000  # 약 2.2km: 1km가 넘으면 km 한 자리
    assert top["distanceM"] == 3000 and f"코스는 지금 위치에서 약 {away:.1f}km 떨어진 곳에서 시작해요" in top["warnings"]


def test_practice_zone_courses_check_the_way_to_the_start_and_keep_one_nearby_course(monkeypatch, tmp_path):
    """시작점까지 가는 길은 연습 장소와 같은 1단계 경로 모델(engine.level_route_model)로 검사해 한 줄로 알린다(ZoneGH는 경로가 없다:
    1단계로 갈 길이 없으니 위반). 가까운 대체 코스(위반 있어도) 1개를 함께 낸다."""
    body, _ = zone_plan(monkeypatch, tmp_path, engine.Features(practice_zones=True), [[35.02, 129.0, 5, 0.4, 300]])
    zone, near = body["courses"]
    assert engine.START_APPROACH_UNKNOWN in zone["warnings"]
    assert zone["debug"]["seed"] >= engine.COMPOSED_ZONE_SEED_BASE
    assert near["debug"]["seed"] < engine.COMPOSED_SEED_BASE and near["debug"]["violations"] and "destination" not in near


def test_practice_zones_off_or_out_of_reach_change_nothing(monkeypatch, tmp_path):
    rows = [[35.05, 129.0, 5, 0.4, 300]]
    off, calls = zone_plan(monkeypatch, tmp_path, engine.Features(), rows)
    assert len(calls) == 1 and off["courses"][0]["debug"]["violations"]
    far, calls = zone_plan(monkeypatch, tmp_path, engine.Features(practice_zones=True), [[35.03, 129.0, 5, 0.4, 300]])
    assert len(calls) == 1 and far["courses"][0]["debug"]["violations"]  # 3.3km: 3km 밖
    assert levels.PRACTICE_ZONE_MAX_M == 3000


def zone_app(monkeypatch, tmp_path, inputs: dict | None, on: bool = True):
    """연습 구역 표(builtFrom.inputs)와 신호 파일 하나로 서버를 띄운다. 신호 파일 내용은 "[]"(빈 신호 레이어)."""
    from fastapi.testclient import TestClient

    from tarang_course import server

    monkeypatch.setattr(server, "DATA_DIR", tmp_path)
    (tmp_path / "signals.json").write_text("[]")
    doc = zones_doc([[35.0, 129.0, 3, 0.5, 10]])
    if inputs is not None:
        doc["taraangLayer"]["builtFrom"] = {"inputs": inputs}
    (tmp_path / "zones.json").write_text(json.dumps(doc))
    settings = server.Settings(
        signals_file=tmp_path / "signals.json", roads_file=tmp_path / "none", practice_zones=on, practice_zones_file=str(tmp_path / "zones.json"),
    )  # fmt: skip
    return TestClient(server.create_app(settings))


def test_practice_zones_refuse_a_table_built_from_other_layers(monkeypatch, tmp_path):
    import hashlib

    same = {"signals_file": hashlib.sha256(b"[]").hexdigest(), "extra_signals_file": None, "crossroad_signals_file": None,
            "turns_file": None, "roads_file": None}  # fmt: skip
    with zone_app(monkeypatch, tmp_path, same):
        pass  # 지금 레이어로 만든 표: 뜬다
    for stale, why in [({**same, "signals_file": "0" * 64}, "signals_file"), ({**same, "turns_file": "1" * 64}, "turns_file"), (None, "builtFrom")]:
        with pytest.raises(ValueError, match=why):
            with zone_app(monkeypatch, tmp_path, stale):
                pass
    with zone_app(monkeypatch, tmp_path, None, on=False):
        pass  # 스위치를 끄면 표를 쓰지 않으니 보지 않는다
