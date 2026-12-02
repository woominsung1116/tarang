"""1단계 큰길 전국 판정(스위치 wide_road_national, roads.NationalWide, engine.level1_layers, README 3장).

코스 선택 도로 레이어(roads_korea)는 금정구 밖에서 차로를 거의 모른다. 켜면 1단계의 "편도 3차로 이상 0" 판정만 차로 레이어
(speed_roads = roads_korea_v3, 전국 표준노드링크 차로)와 합쳐 본다. 다른 판정(한적한 길 등)은 바꾸지 않는다.
"""

import asyncio

import pytest
from conftest import make_gh_path

from tarang_course import engine
from tarang_course.engine import Features, Layers
from tarang_course.geo import SignalIndex
from tarang_course.roads import WIDE_ROAD, NationalWide, RoadLayer
from tarang_course.server import Settings

STRAIGHT = [0] * 10  # 출발점에서 북쪽 1.1km(conftest.make_gh_path)


def way(lanes, highway="residential", oneway=0, speed=30, source="default_5030"):
    return {"id": 1, "coords": [[34.999, 129.0], [35.02, 129.0]], "oneway": oneway, "lanes": lanes, "maxSpeedKmh": speed,
            "speedSource": source, "lanesSource": None, "highway": highway}  # fmt: skip


BASE = RoadLayer([way(None)])  # 차로 모름(금정구 밖 roads_korea처럼)
V3 = RoadLayer([way(6)])  # 왕복 6차로(편도 3차로)


def path():
    return engine.analyze(make_gh_path(STRAIGHT, distance=2000), SignalIndex([])).path


def test_national_wide_counts_a_wide_stretch_the_base_layer_does_not_know():
    p = path()
    assert BASE.summarize(p).stretches[WIDE_ROAD] == 0
    both = NationalWide(BASE, V3).summarize(p)
    assert both.stretches[WIDE_ROAD] == 1
    # 다른 값은 base 그대로(한적한 길·빠른 길·편도 2차로·비율)
    assert {k: v for k, v in both.stretches.items() if k != WIDE_ROAD} == {k: v for k, v in BASE.summarize(p).stretches.items() if k != WIDE_ROAD}
    assert both.matched_share == BASE.summarize(p).matched_share
    assert NationalWide(BASE, V3).junction_quiet(35.005, 129.0) == BASE.junction_quiet(35.005, 129.0)


class Client:
    async def round_trip(self, lat, lon, distance_m, seed, custom_model):
        return make_gh_path(STRAIGHT, distance=distance_m)

    async def route(self, points, custom_model=None, pass_through=False):
        return make_gh_path(STRAIGHT, distance=2000)


def violations(level: int, on: bool) -> list:
    layers = Layers(SignalIndex([]), roads=BASE, speed_roads=V3)
    features = Features(compose_levels=frozenset(), wide_road_national=on)
    p = asyncio.run(engine.plan(Client(), layers, 35.0, 129.0, level, count=5, seeds=2, features=features))
    return [(v.skill, v.count) for v in p.chosen[0].violations]


def test_level_1_counts_wide_roads_from_the_lanes_layer_only_when_on():
    assert (WIDE_ROAD, 1) not in violations(1, on=False)
    assert (WIDE_ROAD, 1) in violations(1, on=True)


def test_other_levels_are_unchanged():
    layers = Layers(SignalIndex([]), roads=BASE, speed_roads=V3)
    assert engine.level1_layers(layers, Features(wide_road_national=True)).roads is not BASE
    assert engine.level1_layers(layers, Features()) is layers  # 끄면 같은 묶음
    on, off = (asyncio.run(engine.plan(Client(), layers, 35.0, 129.0, 3, count=5, seeds=2,
                                       features=Features(compose_levels=frozenset(), wide_road_national=w))) for w in (True, False))  # fmt: skip
    assert [c.analysis.road for c in on.chosen] == [c.analysis.road for c in off.chosen]


def test_the_level_1_approach_check_uses_it_too():
    layers = Layers(SignalIndex([]), roads=BASE, speed_roads=V3)
    off = asyncio.run(engine.level1_approach(Client(), layers, Features(), (35.0, 129.0), (35.01, 129.0)))
    on = asyncio.run(engine.level1_approach(Client(), layers, Features(wide_road_national=True), (35.0, 129.0), (35.01, 129.0)))
    assert off.level_ok and not on.level_ok and on.hard  # 큰길은 운전자가 알아야 할 위반


def test_the_switch_needs_the_lanes_layer():
    with pytest.raises(ValueError, match="TARAANG_SPEED_ROADS_FILE"):
        Settings(wide_road_national=True)
