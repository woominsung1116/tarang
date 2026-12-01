"""시설 순위 보탬(TARAANG_FACILITY_RANKING, README 3장 "시설 순위 보탬").

단계 조건(위반)은 그대로 두고, 같은 위반 안에서만 시설로 순서를 바꾼다. 레이어에 없는 시설은 "없음"이 아니라 "모름"이라
없음을 근거로 순위를 올리거나 내리지 않는다: 위험 쪽 규칙은 알려진 시설이 기준을 넘을 때만, 감속 시설 선호는 출발지 주변 레이어가
채워진 지역에서만 켠다.
"""

import asyncio
import dataclasses
import json

import pytest
from conftest import STEP_DEG, make_gh_path

from tarang_course import engine, levels
from tarang_course.analysis import analyze
from tarang_course.facilities import PointLayer, calming_hits, calming_near, course_hits
from tarang_course.geo import SignalIndex
from tarang_course.server import Settings, features_of

ORIGIN = (35.0, 129.0)


class Store:
    """facilities.FacilityStore처럼 layer(이름)만 답하는 가짜."""

    def __init__(self, **layers):
        self.layers = {name: PointLayer(rows) for name, rows in layers.items()}

    def layer(self, name):
        return self.layers.get(name, PointLayer([]))


def north(k: float, **extra) -> dict:
    """make_gh_path 경로 위(출발점에서 북쪽 k × 100m)의 점."""
    return {"lat": ORIGIN[0] + STEP_DEG * k, "lon": ORIGIN[1], **extra}


def filler(n: int) -> list[dict]:
    """경로에서 300m 넘게 떨어진(동쪽) 감속 시설 n개: 출발지 주변 레이어가 채워진 지역으로 만든다."""
    return [{"lat": ORIGIN[0] + 0.001 * (i % 10), "lon": ORIGIN[1] + 0.004 + 0.0005 * (i // 10)} for i in range(n)]


def cand(spec, seed: int, signs: list[int], distance: float = 1500) -> engine.Candidate:
    return engine.score(spec, seed, analyze(make_gh_path(signs, distance=distance), SignalIndex([])))


def ranked(spec, cands, store):
    rank = engine.facility_ranker(spec, store, *ORIGIN)
    out = [c if rank is None else dataclasses.replace(c, features={"facility": rank(c.analysis)}) for c in cands]
    return [c.seed for c in engine.select(spec, out, len(out))]


# --- 조회(facilities.py) ---


def test_course_hits_keep_only_points_precise_enough_to_coach():
    path = [[la, lo] for lo, la in make_gh_path([2, 2, 2])["points"]["coordinates"]]
    store = Store(
        speed_bumps=[north(1), north(2, approx=True), north(3, carRoad=False)],
        crossings=[north(1.5, signals=False), north(2.5, signals=True), north(3.5, signals=None), north(2, raised=True, signals=True)],
        cameras=[north(1, speedLimitKmh=30), north(2, speedLimitKmh=None)],
    )
    hits = course_hits(path, store)
    # 갔다가 같은 길로 돌아오는 경로라 지날 때마다 한 번(갈 때·올 때)
    lat = lambda key: {round(h.row["lat"], 6) for h in hits[key]}  # noqa: E731
    assert set(hits) == {"speedBumps", "speedCameras", "unsignalizedCrossings"}  # 응답 facilities와 같은 종류만
    assert lat("speedBumps") == {round(north(1)["lat"], 6)}  # 주소 대표점(approx)·옆길(carRoad false)은 뺀다
    assert lat("unsignalizedCrossings") == {round(north(1.5)["lat"], 6)}  # 신호 모름(None)은 신호 없음이 아니다
    assert lat("speedCameras") == {round(north(1)["lat"], 6)}  # 제한속도 모르는 카메라는 속도 단속이 아니다


def test_calming_counts_a_speed_bump_and_a_raised_crossing_at_one_spot_once():
    path = [[la, lo] for lo, la in make_gh_path([2, 2, 2])["points"]["coordinates"]]
    store = Store(speed_bumps=[north(2, kind="table")], crossings=[north(2, raised=True, signals=False), north(3, raised=True, signals=False)])
    hits = course_hits(path, store)
    # 같은 자리(15m 안)의 고원식 과속방지턱과 고원식 횡단보도는 한 곳. 갈 때·올 때 지나므로 지점마다 2번
    assert len(calming_hits(hits)) == 4
    assert calming_near(store, *ORIGIN, 1000) == 3


def test_calming_counts_only_raised_crossings_the_response_shows():
    """감속 시설 선호의 근거는 응답 facilities에 실리는 시설뿐이다(course_hits 한 출처): 신호 없는 고원식 횡단보도는 세고
    (unsignalizedCrossings에 raised true로 실린다), 신호 있는·신호 모르는 고원식은 세지 않는다(응답에 없고 앱이 코칭하지 못한다)."""
    path = [[la, lo] for lo, la in make_gh_path([2, 2, 2])["points"]["coordinates"]]
    store = Store(crossings=[north(1, raised=True, signals=False), north(2, raised=True, signals=True), north(3, raised=True, signals=None)])
    hits = course_hits(path, store)
    assert {round(h.row["lat"], 6) for h in calming_hits(hits)} == {round(north(1)["lat"], 6)}
    assert calming_near(store, *ORIGIN, 1000) == 1
    shown = engine.course_facilities(path, store)
    assert {(x["lat"], x.get("raised")) for x in shown["unsignalizedCrossings"]} == {(north(1)["lat"], True)}
    assert len(calming_hits(hits)) == sum(1 for x in shown["unsignalizedCrossings"] if x.get("raised"))


def test_course_facilities_field_marks_raised_unsignalized_crossings():
    """코스 facilities 필드는 course_hits와 같은 거르기를 쓴다(한 곳). 신호 없는 고원식 횡단보도만 "raised": true를 싣고(앱 계약
    선택 필드, 불리언), 그 밖의 항목은 키 셋 그대로다. 신호 있는 고원식은 신호 없는 횡단보도가 아니라 싣지 않는다."""
    path = [[la, lo] for lo, la in make_gh_path([2, 2, 2])["points"]["coordinates"]]
    store = Store(speed_bumps=[north(1)], crossings=[north(2, raised=True, signals=True), north(1.5, signals=False),
                                                     north(2.5, raised=True, signals=False)],
                  cameras=[north(3, speedLimitKmh=50)])
    f = engine.course_facilities(path, store)
    assert set(f) == {"speedBumps", "speedCameras", "unsignalizedCrossings"}
    assert all(set(x) == {"lat", "lon", "alongM"} for x in f["speedBumps"])
    plain = [x for x in f["unsignalizedCrossings"] if x["lat"] == north(1.5)["lat"]]
    raised = [x for x in f["unsignalizedCrossings"] if x["lat"] == north(2.5)["lat"]]
    assert plain and all(set(x) == {"lat", "lon", "alongM"} for x in plain)
    assert raised and all(x["raised"] is True and set(x) == {"lat", "lon", "alongM", "raised"} for x in raised)


# --- 순위(engine.facility_ranker, select) ---


def test_level1_prefers_a_course_with_a_few_known_speed_bumps_where_the_layer_is_filled():
    spec = levels.LEVELS[1]
    a = cand(spec, 0, [2, 2])  # 회전이 적어 원래 1위
    b = cand(spec, 1, [2, 2, 2])  # 북쪽 끝(350m)에 과속방지턱: b만 지난다(갈 때·올 때 2번)
    store = Store(speed_bumps=[north(3.5), *filler(levels.CALMING_COVERAGE_MIN)])
    assert ranked(spec, [a, b], None) == [0, 1]
    assert ranked(spec, [a, b], store) == [1, 0]


def test_calming_min_counts_passes_so_one_bump_driven_over_twice_is_enough():
    """감속 시설 선호의 "2"는 지나는 횟수다(고유 시설 수가 아니다): 같은 과속방지턱을 갈 때·올 때 두 번 지나면 감속·정지 연습이
    두 번이다. 응답 facilities도 같은 시설을 두 번 지나면 두 항목이라(ARCHITECTURE 4.1) 세는 방법이 응답과 같다."""
    spec = levels.LEVELS[1]
    once_each_way = cand(spec, 0, [2, 2, 2])  # 북쪽 끝까지 갔다가 같은 길로 돌아온다
    store = Store(speed_bumps=[north(1), *filler(levels.CALMING_COVERAGE_MIN)])  # 경로 위 과속방지턱은 하나
    hits = course_hits(once_each_way.analysis.path, store)
    assert len({(h.row["lat"], h.row["lon"]) for h in calming_hits(hits)}) == 1 and len(calming_hits(hits)) == 2
    assert engine.facility_ranker(spec, store, *ORIGIN)(once_each_way.analysis) == (0, 0)  # 선호를 채웠다
    assert len(engine.course_facilities(once_each_way.analysis.path, store)["speedBumps"]) == 2


def test_sparse_layer_does_not_pick_the_course():
    """출발지 주변 감속 시설이 CALMING_COVERAGE_MIN개보다 적으면(채움이 낮은 지역) 알려진 몇 점이 코스를 고르지 않는다."""
    spec = levels.LEVELS[1]
    a, b = cand(spec, 0, [2, 2]), cand(spec, 1, [2, 2, 2])
    store = Store(speed_bumps=[north(3.5), *filler(levels.CALMING_COVERAGE_MIN - 2)])
    assert ranked(spec, [a, b], store) == [0, 1]


def test_level1_puts_known_hazards_behind_but_never_ranks_by_absence():
    spec = levels.LEVELS[1]
    prefs = levels.FACILITY_PREFS[1]
    a, b = cand(spec, 0, [2, 2]), cand(spec, 1, [2, 2, 2])  # 경로가 같은 선 위라 북쪽 끝(300m 넘어)만 b 전용
    camera = Store(cameras=[north(3.5, speedLimitKmh=30)])
    rank = engine.facility_ranker(spec, camera, *ORIGIN)
    assert rank(a.analysis) == (0, 0) and rank(b.analysis) == (1, 0)  # 카메라를 지나는 b만 뒤로. a는 "카메라 없음 확인"이 아니라 그대로
    # 위험(카메라)이 감속 시설 선호보다 먼저다: 과속방지턱이 있어도 카메라를 지나는 b는 a 뒤
    bump_and_camera = Store(speed_bumps=[north(3.5), *filler(levels.CALMING_COVERAGE_MIN)], cameras=[north(3.6, speedLimitKmh=30)])
    assert ranked(spec, [a, b], bump_and_camera) == [0, 1]
    # 신호 없는 횡단보도: km당 기준을 넘을 때만 뒤로. 기준 이하는 0개와 같다(없음이 가점이 아니다)
    over = int(prefs.crossings_per_km_max * 1.5) + 1  # 1.5km 코스에서 기준 초과
    many = Store(crossings=[north(2.6 + 0.02 * i, signals=False) for i in range(over)])
    rank = engine.facility_ranker(spec, many, *ORIGIN)
    assert rank(a.analysis) == (1, 0) and rank(b.analysis) == (1, 0)
    few = Store(crossings=[north(0.5, signals=False)])
    rank = engine.facility_ranker(spec, few, *ORIGIN)
    assert rank(a.analysis) == rank(b.analysis) == (0, 0)


def test_facility_rank_never_beats_level_rules():
    """조건에 딱 맞는 코스가 시설 때문에 위반 있는 코스 뒤로 가지 않는다(순위 보탬은 같은 위반 안에서만)."""
    spec = levels.LEVELS[1]
    strict = cand(spec, 0, [2, 2])
    violating = cand(spec, 1, [2, -98, 2])  # 유턴: 1단계 위반
    assert not strict.violations and violating.violations
    store = Store(speed_bumps=[north(3.5), *filler(levels.CALMING_COVERAGE_MIN)])  # 위반 코스만 과속방지턱을 지난다
    rank = engine.facility_ranker(spec, store, *ORIGIN)
    assert rank(strict.analysis) == (0, 1) and rank(violating.analysis) == (0, 0)
    assert ranked(spec, [violating, strict], store) == [0, 1]


@pytest.mark.parametrize("level", [3, 4])
def test_levels_3_and_4_do_not_use_facilities(level):
    """3단계는 제한하지 않고, 4단계(목표 경로)는 사용자의 실제 길이라 시설로 고르지 않는다."""
    assert level not in levels.FACILITY_PREFS
    assert engine.facility_ranker(levels.LEVELS[level], Store(cameras=[north(1, speedLimitKmh=30)]), *ORIGIN) is None


def test_level2_allows_some_unsignalized_crossings():
    p1, p2 = levels.FACILITY_PREFS[1], levels.FACILITY_PREFS[2]
    assert p2.crossings_per_km_max > p1.crossings_per_km_max
    assert not p2.avoid_speed_cameras and p2.calming_min == 0


# --- plan·설정 ---


class FakeClient:
    def __init__(self, by_seed):
        self.by_seed = by_seed

    async def round_trip(self, lat, lon, distance_m, seed, custom_model):
        r = self.by_seed.get(seed)
        if r is None:
            from tarang_course.graphhopper import RouteNotFound

            raise RouteNotFound("none")
        return r

    async def route(self, points, custom_model=None):
        from tarang_course.graphhopper import RouteNotFound

        raise RouteNotFound("no nav")


def generate(store, **kw):
    from datetime import UTC, datetime

    client = FakeClient({0: make_gh_path([2, 2], distance=1500), 1: make_gh_path([2, 2, 2], distance=1500)})
    return asyncio.run(
        engine.generate(client, engine.Layers(facilities=store), *ORIGIN, 1, 2, seeds=2, now=datetime(2026, 12, 1, tzinfo=UTC),
                        features=engine.Features(**kw))
    )


def test_plan_ranks_by_facilities_only_when_switched_on():
    store = Store(speed_bumps=[north(3.5), *filler(levels.CALMING_COVERAGE_MIN)])
    seeds = lambda body: [c["debug"]["seed"] for c in body["courses"]]  # noqa: E731
    off = generate(store)
    assert seeds(off) == [0, 1]
    # 같은 코드에서 끔을 명시해도 기본과 같다. 켜기 전 코드와의 바이트 비교는 test_golden_responses.py(골든)
    assert json.dumps(generate(store, facility_ranking=False), ensure_ascii=False) == json.dumps(off, ensure_ascii=False)
    on = generate(store, facility_ranking=True)
    assert seeds(on) == [1, 0]
    # 켬이어도 응답 형식은 같다(순서만 바뀐다)
    assert [sorted(c) for c in on["courses"]] == [sorted(c) for c in reversed(off["courses"])]
    # 시설 레이어가 없으면 켜도 그대로
    assert seeds(generate(None, facility_ranking=True)) == [0, 1]


def test_settings_facility_ranking_is_off_by_default_and_needs_the_facility_layer():
    assert Settings().facility_ranking is False
    s = Settings.from_env({"TARAANG_FACILITY_RANKING": "1", "TARAANG_FACILITIES_DIR": "data/facilities_korea"})
    assert s.facility_ranking is True
    with pytest.raises(ValueError, match="TARAANG_FACILITY_RANKING"):
        Settings.from_env({"TARAANG_FACILITY_RANKING": "1"})

    assert features_of(s).facility_ranking is True
    assert features_of(Settings()).facility_ranking is False
