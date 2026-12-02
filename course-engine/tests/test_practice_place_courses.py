"""1단계 연습 장소에서 시작하는 후보(스위치 practice_place_courses, engine.place_start_candidates, README 3장).

요청 좌표 3km 안 연습 장소(가까운 순 2곳)의 들어가는 자리를 중심으로 1단계 구성기를 한 번 돌려 시작점이 장소 옆인 조건 충족 순환을
후보로 둔다. 요청 좌표 → 시작점 길은 코스 밖이고 연습 장소 접근 검사로 보며, 그 길의 1단계 위반은 순위·고르기에만 센다. 원래 탐색이
끝난 뒤 풀에 더하고 원래 1위는 빠지지 않는다. 구성기와 접근 검사는 가짜로 둔다.
"""

import asyncio
from dataclasses import replace
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from conftest import make_gh_path
from test_places import DAY, DEG_M

from tarang_course import engine, places
from tarang_course.analysis import LEFT_TURN_UNKNOWN
from tarang_course.engine import Approach, Features, Layers
from tarang_course.geo import SignalIndex
from tarang_course.graphhopper import UpstreamUnavailable
from tarang_course.levels import LEVELS, Violation
from tarang_course.roads import WIDE_ROAD
from tarang_course.server import Settings

KST = ZoneInfo("Asia/Seoul")
TUESDAY_2PM = datetime(2026, 12, 1, 14, 0, tzinfo=KST)
ORIGIN = (35.0, 129.0)
SPEC = LEVELS[1]
PLAIN = Features(compose_levels=frozenset(), nav_follow=False, practice_place_courses=True)
FIELDS = ["id", "name", "kind", "lat", "lon", "entranceLat", "entranceLon", "capacity", "free", "schedule", "hours", "areaM2", "sources",
          "driveInLat", "driveInLon"]  # fmt: skip
WIDE_2_LEFT_1 = (Violation("max", WIDE_ROAD, 2, 0), Violation("max", LEFT_TURN_UNKNOWN, 1, 0))  # 큰길 2구간 + 신호 정보 없는 좌회전


def north(m: float) -> float:
    return round(35.0 + m * DEG_M, 6)


def row(pid, north_m=2000, name=None, kind="surface_lot", drive_in=True, schedule=DAY):
    """장소 점은 north_m, 들어가는 자리는 그보다 20m 남쪽(drive_in=False면 없음)."""
    d = (north(north_m - 20), 129.0) if drive_in else (None, None)
    return [pid, name or f"{pid} 공영주차장", kind, north(north_m), 129.0, None, None, 150, True, schedule, "24시간", None, ["std"], d[0], d[1]]


def store(*rows) -> places.PracticePlaces:
    return places.from_document({"taraangLayer": {"name": "practice_places", "version": 1}, "fields": FIELDS, "rows": list(rows)})


def loop(seed: int, signs, start: tuple[float, float], distance: float = 1400.0) -> engine.Candidate:
    """start 근처를 도는 순환(make_gh_path를 start로 옮긴 것). 구성기 후보처럼 start가 있다."""
    path = make_gh_path(list(signs), distance=distance)
    dlat, dlon = start[0] - 35.0, start[1] - 129.0
    path["points"]["coordinates"] = [[lo + dlon, la + dlat] for lo, la in path["points"]["coordinates"]]
    c = engine.score(SPEC, seed, engine.analyze(path, SignalIndex([])))
    return replace(c, start=start, start_offset_m=0.0, raw=path)


def straight(a, b) -> dict:
    """두 점을 잇는 곧은 GraphHopper 경로(연결 구간)."""
    from tarang_course.geo import haversine

    d = haversine(*a, *b)
    return {"distance": d, "points": {"type": "LineString", "coordinates": [[a[1], a[0]], [b[1], b[0]]]},
            "instructions": [{"sign": 0, "street_name": "연결로", "interval": [0, 1], "distance": d},
                             {"sign": 4, "street_name": "", "interval": [1, 1], "distance": 0.0}]}  # fmt: skip


class Client:
    """round_trip: 지금 위치 코스(signs). route: 내비 확인용(아무 경로)."""

    def __init__(self, signs=(2, 2, 2, 2)):
        self.signs = list(signs)

    async def round_trip(self, lat, lon, distance_m, seed, custom_model):
        return make_gh_path(self.signs, distance=1400)

    async def route(self, points, custom_model=None, pass_through=False):
        if len(points) == 2:  # 들어가는 자리 ↔ 순환 시작 연결
            return straight(tuple(points[0]), tuple(points[1]))
        return make_gh_path(self.signs, distance=1400)


@pytest.fixture
def world(monkeypatch):
    """가짜 구성기(장소 중심이면 place_loops, 아니면 원래 구성 local_loops)와 가짜 접근 검사(approach)."""
    state = {"place_loops": {}, "local_loops": [], "approach": Approach(800, True, False), "calls": []}

    async def fake_composed(client, signals, zones, roads, spec, clat, clon, *args, seed_base=None, **kw):
        state["calls"].append((round(clat, 6), round(clon, 6), seed_base))
        if seed_base is not None and seed_base >= engine.PLACE_SEED_BASE:
            return [replace(c, seed=seed_base + k) for k, c in enumerate(state["place_loops"].get(round(clat, 6), []))], {"routes": 1}
        return list(state["local_loops"]), {"routes": 1}

    async def fake_approach(client, layers, features, origin, target):
        a = state["approach"]
        if isinstance(a, Exception):
            raise a
        return a

    monkeypatch.setattr(engine, "_composed", fake_composed)
    monkeypatch.setattr(engine, "level1_approach", fake_approach)
    monkeypatch.setattr("tarang_course.places.now_kst", lambda: TUESDAY_2PM)
    return state


def plan(st, features=PLAIN, signs=(2, 2, 2, 2), level=1, **kw) -> engine.Plan:
    layers = Layers(SignalIndex([]), practice_places=st)
    return asyncio.run(engine.plan(Client(signs), layers, *ORIGIN, level, count=5, seeds=2, now=TUESDAY_2PM, features=features, **kw))


def place_ids(p: engine.Plan) -> list:
    return [c.features.get("practicePlace", {}).get("id") for c in p.chosen]


def test_a_place_start_course_starts_at_the_place_and_says_so(world):
    entry = (north(1980), 129.0)
    world["place_loops"][entry[0]] = [loop(0, [2, 2], (north(2000), 129.0))]  # 시작 교차로는 들어가는 자리에서 20m(30m 안: 연결 없음)
    p = plan(store(row("pp-a", name="온천2동공영주차장")), signs=(2, 2, -98))  # 지금 위치 코스는 유턴(위반)
    body = engine.render(p, 5)
    course = next(c for c in body["courses"] if "practicePlace" in c["debug"])
    assert course["destination"] == {"lat": entry[0], "lon": entry[1]}  # 코스 시작점 = 들어가는 자리
    assert engine.haversine(*course["path"][0], *entry) <= 30  # 경로 첫 점은 들어가는 자리 30m 안
    assert "코스는 지금 위치에서 약 2.0km 떨어진 곳에서 시작해요" in course["warnings"]
    assert "온천2동공영주차장에서 먼저 천천히 연습한 뒤 출발해요" in course["warnings"]
    assert course["debug"]["practicePlace"] == {"id": "pp-a", "entrance": False, "approachViolations": []}
    assert course["debug"]["violations"] == [] and course["id"].startswith("L1-35.0000-129.0000-s3000-")


def test_a_loop_starting_away_from_the_entry_is_joined_from_and_back_to_the_entry(world):
    """시작 교차로가 들어가는 자리에서 30m보다 멀면 들어가는 자리 → 시작, 시작 → 들어가는 자리 연결을 붙이고 이은 코스 전체를 다시 센다."""
    entry = (north(1980), 129.0)
    world["place_loops"][entry[0]] = [loop(0, [2, 2], (north(2100), 129.0))]  # 120m 북쪽: 같은 방향이라 이음매 회전 없음
    p = plan(store(row("pp-a")), signs=(2, 2, -98))
    c = next(c for c in p.chosen if "practicePlace" in c.features)
    course = engine.render(p, 5)["courses"][[x.seed for x in p.chosen].index(c.seed)]
    assert course["path"][0] == [entry[0], entry[1]] and course["path"][-1] == [entry[0], entry[1]]  # 들어가는 자리에서 시작해 돌아온다
    assert course["distanceM"] > 1400  # 순환 + 연결 두 구간
    assert course["destination"] == {"lat": entry[0], "lon": entry[1]}


def test_a_turn_at_the_joint_counts_and_drops_the_course_when_it_breaks_level_1(world):
    # 들어가는 자리가 순환 시작의 서쪽: 동쪽으로 와서 북쪽 순환에 들어간다 = 이음매 좌회전(신호 정보 없음) → 1단계 위반 → 내지 않는다
    west = (north(2000), 129.0 - 0.0015)
    r = row("pp-a")
    r[13], r[14] = west  # 들어가는 자리를 서쪽으로
    world["place_loops"][west[0]] = [loop(0, [2, 2], (north(2000), 129.0))]
    assert place_ids(plan(store(r), signs=(2, -98))) == [None]


def test_an_alley_course_with_one_violation_beats_a_place_reached_over_big_roads(world):
    """집 앞 골목 코스(신호 정보 없는 좌회전 1, 가중 4) vs 코스 안 위반 0이지만 시작점까지 큰길 2구간 + 비보호 좌회전 1(가중 8) → 골목."""
    world["place_loops"][north(1980)] = [loop(0, [2, 2], (north(2000), 129.0))]
    world["approach"] = Approach(2600, False, True, WIDE_2_LEFT_1)
    p = plan(store(row("pp-a")), signs=(2, -2, 2))  # 골목 코스: 신호 정보 없는 좌회전 1
    assert place_ids(p) == [None, "pp-a"]
    body = engine.render(p, 5)
    course = body["courses"][1]
    # 응답 위반·문장은 코스 기준 그대로, 시작점까지 경고 한 줄, 접근 위반은 debug에만
    assert course["debug"]["violations"] == [] and "시작점까지 가는 길에 큰길이나 어려운 회전이 있어요" in course["warnings"]
    assert [v["skill"] for v in course["debug"]["practicePlace"]["approachViolations"]] == [WIDE_ROAD, LEFT_TURN_UNKNOWN]


def test_with_a_clean_approach_the_place_wins_only_when_the_course_is_better(world):
    world["place_loops"][north(1980)] = [loop(0, [2, 2], (north(2000), 129.0))]
    assert place_ids(plan(store(row("pp-a")), signs=(2, -2, 2))) == ["pp-a", None]  # 골목 위반 1 > 장소 0(접근 깨끗)
    assert place_ids(plan(store(row("pp-a")), signs=(2, 2))) == [None, "pp-a"]  # 같은 조건(우회전 2): 지금 위치가 먼저


def test_a_clean_local_course_always_comes_first(world):
    # 장소 코스가 회전이 더 적고(0 < 4) 1.0–1.7km여도 지금 위치 코스가 조건 충족이면 앞(place_start 키가 좌회전·회전 키보다 앞)
    world["place_loops"][north(1980)] = [loop(0, [0], (north(2000), 129.0))]
    assert place_ids(plan(store(row("pp-a")), signs=(2, 2, 2, 2, 2))) == [None, "pp-a"]
    assert levels_key_order()[:4] == ["fallback_cost", "penalty", "missing_focus", "place_start"]


def levels_key_order() -> list[str]:
    return list(LEVELS[1].rank_keys)


def test_the_original_top_course_never_disappears(world):
    # 지금 위치 코스는 위반 있음(유턴). 조건 충족 장소 코스가 생겨도 "조건 충족이 있으면 위반 코스를 내지 않는다"로 빠지지 않는다
    world["place_loops"][north(1980)] = [loop(0, [2, 2], (north(2000), 129.0))]
    off = plan(store(row("pp-a")), features=replace(PLAIN, practice_place_courses=False), signs=(2, -98))
    on = plan(store(row("pp-a")), signs=(2, -98))
    assert engine.path_hash(off.chosen[0].analysis.path) in [engine.path_hash(c.analysis.path) for c in on.chosen]
    assert place_ids(on) == ["pp-a", None]


def test_switching_on_does_not_change_the_original_search(world):
    """원래 구성·늦은 구성 호출이 켬·끔에서 같다(장소 구성은 원래 고르기가 끝난 뒤, seed PLACE_SEED_BASE부터)."""
    world["place_loops"][north(1980)] = [loop(0, [2, 2], (north(2000), 129.0))]
    calls = {}
    for key, on in (("off", False), ("on", True)):
        world["calls"].clear()
        plan(store(row("pp-a")), features=Features(compose_levels=frozenset({1}), practice_place_courses=on), signs=(2, -98))
        calls[key] = [c for c in world["calls"] if (c[2] or 0) < engine.PLACE_SEED_BASE]
    assert calls["on"] == calls["off"] and calls["off"]


def test_nearest_two_places_within_3km_one_composition_each_centered_at_the_entry(world):
    st = store(row("pp-far", north_m=3200), row("pp-b", north_m=1500), row("pp-c", north_m=900), row("pp-d", north_m=2500),
               row("pp-none", north_m=300, drive_in=False), row("pp-under", north_m=400, kind="underground_lot"))  # fmt: skip
    plan(st)
    place_calls = [c for c in world["calls"] if (c[2] or 0) >= engine.PLACE_SEED_BASE]
    assert place_calls == [(north(880), 129.0, 3000), (north(1480), 129.0, 3500)]  # 가까운 순, 들어가는 자리 중심, 장소당 1회


@pytest.mark.parametrize("approach", [None, UpstreamUnavailable("down"), Approach(None, False, True)], ids=["failed", "down", "no-route"])
def test_a_place_course_whose_approach_cannot_be_checked_is_dropped(world, approach):
    world["place_loops"][north(1980)] = [loop(0, [2, 2], (north(2000), 129.0))]
    world["approach"] = approach
    assert place_ids(plan(store(row("pp-a")), signs=(2, -98))) == [None]


def test_only_clean_loops_that_start_next_to_the_place_are_used(world):
    world["place_loops"][north(1980)] = [
        loop(0, [2, -98], (north(2000), 129.0)),  # 코스 안 위반(유턴)
        loop(1, [2, 2], (north(2300), 129.0)),  # 시작점이 들어가는 자리에서 320m
    ]
    assert place_ids(plan(store(row("pp-a")), signs=(2, -98))) == [None]


@pytest.mark.parametrize("features,level", [(replace(PLAIN, practice_place_courses=False), 1), (PLAIN, 2)])
def test_switch_off_or_other_levels_do_not_compose_at_places(world, features, level):
    world["place_loops"][north(1980)] = [loop(0, [2, 2], (north(2000), 129.0))]
    try:
        plan(store(row("pp-a")), features=features, level=level)
    except engine.NoCourse:
        pass
    assert not [c for c in world["calls"] if (c[2] or 0) >= engine.PLACE_SEED_BASE]


def test_past_the_deadline_no_place_is_tried(world):
    world["place_loops"][north(1980)] = [loop(0, [2, 2], (north(2000), 129.0))]

    async def run():
        layers = Layers(SignalIndex([]), practice_places=store(row("pp-a")))
        deadline = asyncio.get_running_loop().time() - 1
        return await engine.plan(Client((2, 2)), layers, *ORIGIN, 1, count=5, seeds=2, nav_deadline=deadline, features=PLAIN)

    p = asyncio.run(run())
    assert place_ids(p) == [None] and not [c for c in world["calls"] if (c[2] or 0) >= engine.PLACE_SEED_BASE]


def test_the_user_sentence_stays_within_60_characters():
    assert engine.place_start_warning("온천2동공영주차장") == "온천2동공영주차장에서 먼저 천천히 연습한 뒤 출발해요"
    assert engine.place_start_warning("가" * 60) == "주차장에서 먼저 천천히 연습한 뒤 출발해요"
    assert all(len(engine.place_start_warning("가" * n)) <= 60 for n in range(1, 61))


def test_the_switch_needs_the_practice_places_layer():
    with pytest.raises(ValueError, match="TARAANG_PRACTICE_PLACES_FILE"):
        Settings(practice_place_courses=True)


# --- 주차장 안 통로 순환(aisleLoop)을 코스 앞에 붙이기 ---


def aisle_store(aisle) -> places.PracticePlaces:
    r = row("pp-a", name="온천2동공영주차장")
    return places.from_document({"taraangLayer": {"name": "practice_places", "version": 1}, "fields": [*FIELDS, "aisleLoop"],
                                 "rows": [[*r, aisle]]})  # fmt: skip


ENTRY = [north(1980), 129.0]
AISLE = {"path": [ENTRY, [north(1990), 129.001], [north(2010), 129.001], [north(1990), 128.999], ENTRY], "lengthM": 180}


def test_the_aisle_loop_is_prepended_and_distances_move_with_it(world):
    world["place_loops"][north(1980)] = [loop(0, [2, 2], (north(2000), 129.0))]
    layers = Layers(SignalIndex([]), practice_places=aisle_store(AISLE))
    p = asyncio.run(engine.plan(Client((2, -98)), layers, *ORIGIN, 1, count=5, seeds=2, now=TUESDAY_2PM, features=PLAIN))
    c = next(c for c in p.chosen if "practicePlace" in c.features)
    course = next(x for x in engine.render(p, 5)["courses"] if "practicePlace" in x["debug"])
    assert course["path"][: len(AISLE["path"])] == AISLE["path"]  # 들어가는 자리 → 통로 한 바퀴 → 들어가는 자리
    assert course["path"][len(AISLE["path"])] == c.analysis.path[1]  # 그 뒤 들어가는 자리에서 시작하는 도로 코스
    assert course["distanceM"] == c.analysis.distance_m + 180
    assert [m["distanceFromStartM"] for m in course["maneuvers"]] == [round(m.distance_from_start_m + 180, 1) for m in c.analysis.maneuvers]
    assert course["debug"]["practicePlace"]["aisleM"] == 180 and course["debug"]["practicePlace"]["roadM"] == c.analysis.distance_m
    assert "온천2동공영주차장에서 표시된 길로 안을 한 바퀴 천천히 돈 뒤 출발해요" in course["warnings"]
    assert all(len(w) <= 60 for w in course["warnings"])


def test_a_broken_aisle_loop_fails_at_startup():
    with pytest.raises(ValueError, match="aisleLoop"):
        aisle_store({"path": [ENTRY, [north(1990), 129.001]], "lengthM": 180})  # 점 2개, 처음 ≠ 끝


def test_switching_on_changes_the_response(world):
    """골든 칸 대신 이 픽스처(장소 하나, 가짜 구성기·경로 엔진)로 "켜면 결과가 바뀐다"를 보인다: 끄면 장소 코스가 없고, 켜면 생긴다."""
    world["place_loops"][north(1980)] = [loop(0, [2, 2], (north(2000), 129.0))]
    off = engine.render(plan(store(row("pp-a")), features=replace(PLAIN, practice_place_courses=False), signs=(2, -98)), 5)
    on = engine.render(plan(store(row("pp-a")), signs=(2, -98)), 5)
    strip = lambda b: {k: v for k, v in b.items() if k != "generatedAt"}  # noqa: E731
    assert strip(off) != strip(on)
    assert not any("practicePlace" in c["debug"] for c in off["courses"]) and any("practicePlace" in c["debug"] for c in on["courses"])
