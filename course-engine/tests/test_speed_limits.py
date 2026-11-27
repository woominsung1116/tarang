"""코스의 구간별 제한속도(4.1 선택 필드 speedLimits, engine.speed_limits): 도로 타일의 제한속도와 어린이보호구역을 진행 거리 구간으로."""

import asyncio
import math

from conftest import make_gh_path
from test_engine import FakeClient

from tarang_course import engine
from tarang_course.engine import _merge_runs, speed_limits
from tarang_course.geo import SignalIndex
from tarang_course.roads import RoadLayer
from tarang_course.zones import Facility, ZoneLayer

LAT, LON = 35.0, 129.0
M = 111_195.0


def north(m: float) -> list[float]:
    return [round(LAT + m / M, 6), LON]


def way(wid: int, a: float, b: float, kmh, source: str, highway="residential") -> dict:
    return {"id": wid, "coords": [north(a), north(b)], "oneway": 0, "lanes": None, "maxSpeedKmh": kmh,
            "speedSource": source, "lanesSource": None, "highway": highway}  # fmt: skip


PATH = [north(0), north(1000)]  # 정북 1km 직선
ROADS = RoadLayer([
    way(1, 0, 400, 30, "default_5030"),  # 어림값
    way(2, 400, 700, 50, "osm"),  # 관측값
    way(3, 700, 800, None, "none"),  # 모름
    way(4, 800, 1000, 60, "nodelink", "primary"),  # 관측값
])  # fmt: skip


def test_segments_follow_the_road_layer_and_skip_unknown_stretches():
    out = speed_limits(PATH, ROADS, None)
    assert out == [
        {"fromM": 0, "toM": 400, "kmh": 30, "source": "estimated"},
        {"fromM": 400, "toM": 700, "kmh": 50, "source": "observed"},
        {"fromM": 800, "toM": 1000, "kmh": 60, "source": "observed"},
    ]
    # 오름차순, 겹침 없음, 코스 길이 안
    assert all(a["toM"] <= b["fromM"] for a, b in zip(out, out[1:])) and out[-1]["toM"] <= 1000


def test_school_zone_circle_overrides_unless_an_observed_limit_is_lower():
    zones = ZoneLayer([Facility(north(350)[0], LON, 30)], [], [], buffer_m=150)  # 200–500m가 구역 원 안
    out = speed_limits(PATH, ROADS, zones)
    assert out[:3] == [
        {"fromM": 0, "toM": 200, "kmh": 30, "source": "estimated"},
        {"fromM": 200, "toM": 500, "kmh": 30, "source": "zone_estimated"},  # 관측 50보다 낮은 구역 값
        {"fromM": 500, "toM": 700, "kmh": 50, "source": "observed"},
    ]
    slow = RoadLayer([way(1, 0, 1000, 20, "osm")])  # 관측값이 구역 값보다 낮으면 관측값
    assert speed_limits(PATH, slow, zones) == [{"fromM": 0, "toM": 1000, "kmh": 20, "source": "observed"}]
    # 도로 레이어가 없어도 구역 구간은 낸다
    assert speed_limits(PATH, None, zones) == [{"fromM": 200, "toM": 500, "kmh": 30, "source": "zone_estimated"}]


def test_short_pieces_join_their_neighbour_and_nothing_known_gives_no_field():
    a, b = (30, "estimated"), (50, "observed")
    # 20m 조각(표본 2개)은 앞 구간에, 같은 값 사이의 짧은 모름 틈은 메우고, 다른 값 사이의 틈과 긴 모름 구간은 둔다
    assert _merge_runs([a] * 10 + [b] * 2 + [a] * 10, 3) == [(0, 22, a)]
    assert _merge_runs([a] * 10 + [None] * 2 + [a] * 10, 3) == [(0, 22, a)]
    assert _merge_runs([a] * 10 + [None] * 2 + [b] * 10, 3) == [(0, 10, a), (10, 12, None), (12, 22, b)]
    assert _merge_runs([a] * 10 + [None] * 10 + [a] * 10, 3) == [(0, 10, a), (10, 20, None), (20, 30, a)]
    assert speed_limits(PATH, RoadLayer([way(1, 0, 1000, None, "none")]), None) is None
    assert speed_limits(PATH, None, None) is None


def test_segment_count_is_capped():
    ways = [way(i, 40 * i, 40 * (i + 1), 30 if i % 2 else 50, "osm") for i in range(250)]  # 40m마다 값이 바뀌는 10km
    out = speed_limits([north(0), north(10_000)], RoadLayer(ways), None)
    assert 0 < len(out) <= engine.SPEED_LIMITS_MAX


def test_courses_carry_speed_limits_when_layers_know_them_and_it_can_be_switched_off():
    gh = make_gh_path([2, 2], distance=1500)
    pts = [[la, lo] for lo, la in gh["points"]["coordinates"]]
    roads = RoadLayer([{"id": 1, "coords": pts[:2], "oneway": 0, "lanes": None, "maxSpeedKmh": 30, "speedSource": "osm",
                        "lanesSource": None, "highway": "residential"}])  # fmt: skip
    client = FakeClient({0: gh})
    body = asyncio.run(engine.generate(client, SignalIndex([]), 35.2310, 129.0840, 1, 1, seeds=1, roads=roads))
    limits = body["courses"][0]["speedLimits"]
    assert limits and all(set(x) == {"fromM", "toM", "kmh", "source"} for x in limits)
    assert all(x["source"] == "observed" and x["kmh"] == 30 and isinstance(x["fromM"], int) for x in limits)
    assert math.isclose(sum(x["toM"] - x["fromM"] for x in limits), 2 * engine.path_length(pts[:2]), abs_tol=60)  # 갔다 온 길
    off = asyncio.run(engine.generate(client, SignalIndex([]), 35.2310, 129.0840, 1, 1, seeds=1, roads=roads, with_speed_limits=False))
    assert "speedLimits" not in off["courses"][0]
    # 레이어가 없으면 필드도 없다
    assert "speedLimits" not in asyncio.run(engine.generate(client, SignalIndex([]), 35.2310, 129.0840, 1, 1, seeds=1))["courses"][0]


def test_implausibly_low_observed_values_are_left_out_and_a_speed_only_layer_can_be_given():
    crawl = RoadLayer([way(1, 0, 500, 10, "nodelink"), way(2, 500, 1000, 30, "osm")])  # 10km/h 이면도로 값은 믿지 않는다
    assert speed_limits(PATH, crawl, None) == [{"fromM": 500, "toM": 1000, "kmh": 30, "source": "observed"}]
    # speed_roads: 코스 선택에 쓴 레이어와 다른, 제한속도에만 쓰는 레이어
    gh = make_gh_path([2, 2], distance=1500)
    pts = [[la, lo] for lo, la in gh["points"]["coordinates"]]

    def layer(kmh, source):
        return RoadLayer([{"id": 1, "coords": pts[:2], "oneway": 0, "lanes": None, "maxSpeedKmh": kmh, "speedSource": source,
                           "lanesSource": None, "highway": "residential"}])  # fmt: skip

    body = asyncio.run(engine.generate(
        FakeClient({0: gh}), SignalIndex([]), 35.2310, 129.0840, 1, 1, seeds=1, roads=layer(30, "default_5030"), speed_roads=layer(40, "osm"),
    ))  # fmt: skip
    assert {(x["kmh"], x["source"]) for x in body["courses"][0]["speedLimits"]} == {(40, "observed")}


def test_doubtfully_high_limits_are_left_out():
    """60km/h를 넘는 값은 그럴 만한 길에서만 믿는다: 이면도로 등급은 출처와 상관없이, 표준노드링크 값은 간선이 아니면 모름으로 둔다."""
    roads = RoadLayer([
        way(1, 0, 200, 80, "nodelink", "secondary"),  # 표준노드링크 80, 간선 아님 → 모름
        way(2, 200, 400, 70, "osm", "secondary"),  # OSM이 직접 단 70 → 둔다
        way(3, 400, 600, 80, "osm", "residential"),  # 이면도로 80 → 모름
        way(4, 600, 800, 80, "nodelink", "trunk"),  # 간선의 표준노드링크 80 → 둔다
        way(5, 800, 1000, 60, "nodelink", "secondary"),  # 60 이하는 그대로
    ])  # fmt: skip
    assert speed_limits(PATH, roads, None) == [
        {"fromM": 200, "toM": 400, "kmh": 70, "source": "observed"},
        {"fromM": 600, "toM": 800, "kmh": 80, "source": "observed"},
        {"fromM": 800, "toM": 1000, "kmh": 60, "source": "observed"},
    ]


class _SampleRoads:
    """speed_samples만 주는 가짜 도로 레이어: 표본별 (kmh, source)를 그대로 돌려준다."""

    def __init__(self, kmh, source):
        self.kmh, self.source = kmh, source

    def speed_samples(self, path):
        return list(self.kmh), list(self.source)


def _check_invariants(out, total):
    assert out is None or 0 < len(out) <= engine.SPEED_LIMITS_MAX
    for x in out or []:
        assert x["fromM"] < x["toM"] <= round(total)
    assert all(a["toM"] <= b["fromM"] for a, b in zip(out or [], (out or [])[1:]))


def _run_with_deadline(fn, seconds=5.0):
    """무한 루프면 시험이 멈추지 않고 실패하도록 데몬 스레드에서 돌리고 기한까지만 기다린다."""
    import threading

    box = {}
    t = threading.Thread(target=lambda: box.setdefault("out", fn()), daemon=True)
    t.start()
    t.join(seconds)
    assert not t.is_alive(), f"speed_limits가 {seconds}초 안에 끝나지 않았다"
    return box["out"]


def test_alternating_values_split_by_unknown_samples_end_and_stay_capped():
    """[50, 모름, 30, 모름, …]처럼 값 구간이 모름으로 61개 넘게 갈리면 예전 코드는 영원히 돌았다."""
    n = 122
    roads = _SampleRoads([50 if i % 4 == 0 else 30 if i % 4 == 2 else 0 for i in range(n)], [2 if i % 2 == 0 else 0 for i in range(n)])
    path = [north(0), north(n * 10)]
    out = _run_with_deadline(lambda: speed_limits(path, roads, None))
    _check_invariants(out, n * 10)
    assert out  # 모르는 것보다 아는 것을 일부라도 낸다


def test_random_sample_patterns_always_end_within_the_cap():
    import random
    import time

    rng = random.Random(20261126)

    def run_all():
        worst = 0.0
        for _ in range(400):
            n = rng.randint(1, 600)
            choices = [0, 0, 30, 50, 60, 20, 10, 80]
            run = rng.choice([1, 1, 2, 3, 10])
            kmh, src = [], []
            while len(kmh) < n:
                k = rng.choice(choices)
                s = rng.choice([0, 1, 2]) if k else 0
                kmh += [k] * run
                src += [s] * run
            kmh, src = kmh[:n], src[:n]
            path = [north(0), north(n * 10)]
            t = time.monotonic()
            out = speed_limits(path, _SampleRoads(kmh, src), None)
            worst = max(worst, time.monotonic() - t)
            _check_invariants(out, path_len(path))
        return worst

    assert _run_with_deadline(run_all, 60.0) < 2.0


def path_len(path):
    from tarang_course.geo import path_length

    return path_length(path)
