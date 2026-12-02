"""단계별 순위 키 표(levels.LevelSpec.rank_keys → engine.RANK_KEYS). select는 이 표대로만 정렬한다.

응답이 바이트까지 같은지는 test_golden_responses.py와 21곳 비교(README 3장)가 본다. 여기서는 표의 모양, 표가 HEAD의 정렬 튜플과
같은 순서를 내는지(무작위 후보), 3단계 키의 뜻을 본다.
"""

import dataclasses
import random

import pytest
from conftest import make_gh_path

from tarang_course import engine, levels
from tarang_course.analysis import LEFT_TURN_SIGNALIZED, LEFT_TURN_UNKNOWN, RIGHT_TURN, SCHOOL_ZONE, U_TURN, analyze
from tarang_course.geo import SignalIndex
from tarang_course.roads import FAST_ROAD, MAJOR_ROAD, MULTI_LANE_ROAD, WIDE_ROAD, RoadSummary
from tarang_course.zones import SCHOOL_ZONES


def cand(level: int, seed: int, signs: list[int], **road) -> engine.Candidate:
    spec = levels.LEVELS[level]
    a = analyze(make_gh_path(signs, distance=spec.target_m), SignalIndex([]))
    if road:
        a = dataclasses.replace(a, road=RoadSummary(50, "ESTIMATED", 1.0, 0.0, 1.0, {WIDE_ROAD: 0, MULTI_LANE_ROAD: 0, **road}))
    return engine.score(spec, seed, a)


def test_every_level_names_only_known_rank_keys():
    for spec in levels.LEVELS.values():
        assert spec.rank_keys, spec.level
        assert set(spec.rank_keys) <= set(engine.RANK_KEYS), spec.level
        assert spec.rank_keys[:3] == ("fallback_cost", "penalty", "missing_focus")  # 단계 조건이 늘 먼저
        assert spec.rank_keys[-1] == "seed"  # 결정적


def head_sort_key(spec, focus):
    """정렬 키 표를 쓰기 전 engine.select의 정렬 튜플(옮겨 고정. 3단계 자리만 2026-12-02 규칙: 신호 좌회전 하한에서 모자란 수가
    신호 좌회전 유무를 대신한다). 표가 이것과 같은 순서를 내는지 본다.
    시설 순위 보탬은 HEAD의 c.facility_rank가 지금 c.features["facility"]로 옮겨 갔다(값은 같다)."""
    avoid_school = float(spec.zone_factors.get(SCHOOL_ZONES, "1")) < 1
    easy_first = spec.level == 1

    def turns(c):
        return sum(1 for m in c.analysis.maneuvers if m.skill != SCHOOL_ZONE)

    def lefts(c):
        return c.analysis.skill_counts.get(LEFT_TURN_UNKNOWN, 0) + c.analysis.skill_counts.get(LEFT_TURN_SIGNALIZED, 0)

    def level3_shape(c):
        """3단계: 신호 좌회전 하한(2단계 조건)에서 모자란 수 → 신호 좌회전도 큰길 구간도 없는 코스가 뒤."""
        if spec.level != 3:
            return 0
        signal_lefts = c.analysis.skill_counts.get(LEFT_TURN_SIGNALIZED, 0)
        road = c.analysis.road
        big = road is not None and any(road.stretches.get(k, 0) for k in (WIDE_ROAD, MAJOR_ROAD))
        return max(2 - signal_lefts, 0), 0 if signal_lefts or big else 1

    return lambda c: (
        engine.fallback_cost(c),
        c.penalty,
        engine.missing_focus(c, focus),
        level3_shape(c),
        (engine.school_entries(c) > 0) if easy_first else 0,
        lefts(c) if easy_first else 0,
        turns(c) > engine.EASY_TURNS if easy_first else 0,
        c.features.get("facility", (0, 0)),
        not engine.EASY_RANGE_M[0] <= c.analysis.distance_m <= engine.EASY_RANGE_M[1] if easy_first else not spec.distance_ok(c.analysis.distance_m),
        turns(c) if easy_first else 0,
        engine.school_entries(c) if avoid_school else 0,
        c.chords,
        round(c.start_offset_m / 100),
        c.analysis.distance_m,
        c.seed,
    )


def random_candidates(rng: random.Random, level: int, n: int) -> list[engine.Candidate]:
    """서로 다른 경로의 무작위 후보: 회전·신호 좌회전·보호구역·큰길 구간·시설 값·지름길·시작 거리·길이를 섞는다. 모두 select의 거리 범위 안."""
    spec = levels.LEVELS[level]
    out = []
    for seed in range(n):
        signs = [rng.choice([2, 2, -2, -98, 6]) for _ in range(rng.randint(1, 7))]
        a = analyze(make_gh_path(signs, distance=spec.target_m), SignalIndex([]))
        counts = dict(a.skill_counts)
        for skill in (LEFT_TURN_SIGNALIZED, SCHOOL_ZONE):
            if rng.random() < 0.5:
                counts[skill] = rng.randint(1, 4)
        stretches = {k: rng.choice([0, 0, 1, 2]) for k in (WIDE_ROAD, MAJOR_ROAD, FAST_ROAD)}
        road = RoadSummary(50, "ESTIMATED", 1.0, 0.0, 1.0, stretches) if rng.random() < 0.7 else None
        # 구성한 순환(start 있음)은 목표의 COMPOSE_MIN_SHARE배부터 받는다: 단계 목표 범위 밖 길이도 순위에 든다(outside_target)
        composed = rng.random() < 0.4
        low = engine.COMPOSE_MIN_SHARE if composed else 0.5
        a = dataclasses.replace(
            a, skill_counts=counts, road=road, distance_m=rng.randint(int(low * spec.target_m) + 1, int(1.5 * spec.target_m)),
            path=[[35.0 + seed * 1e-4, 129.0], [35.0 + seed * 1e-4, 129.001]],  # 서로 다른 경로(select가 같은 경로를 하나로 줄이지 않게)
        )  # fmt: skip
        c = engine.score(spec, seed, a)
        out.append(dataclasses.replace(
            c, start=(35.0, 129.0) if composed else None, chords=rng.randint(0, 2), start_offset_m=rng.choice([0.0, 0.0, rng.uniform(0, 900)]),
            features={"facility": (rng.randint(0, 2), rng.randint(0, 1))} if rng.random() < 0.5 else {},
        ))  # fmt: skip
    return out


@pytest.mark.parametrize("level", [1, 2, 3, 4])
def test_the_rank_key_table_orders_random_candidates_like_head_select(level):
    spec = levels.LEVELS[level]
    rng = random.Random(level)
    for trial in range(40):
        cands = random_candidates(rng, level, 12)
        focus = frozenset(rng.sample([LEFT_TURN_SIGNALIZED, U_TURN, RIGHT_TURN], rng.randint(0, 2)))
        want = sorted(cands, key=head_sort_key(spec, focus))
        assert [c.seed for c in engine.select(spec, cands, len(cands), focus)] == [c.seed for c in want], (level, trial)


def test_with_rank_key_needs_its_anchor():
    spec = levels.LEVELS[3]
    keyed = spec.with_rank_key(*levels.MULTI_LANE_RANK)
    assert keyed.rank_keys.index("lane_change") + 1 == keyed.rank_keys.index("no_big_road")
    assert keyed.with_rank_key(*levels.MULTI_LANE_RANK) is keyed  # 이미 있으면 그대로
    with pytest.raises(ValueError, match="no_big_road"):
        levels.LEVELS[1].with_rank_key(*levels.MULTI_LANE_RANK)  # 1단계에는 큰길 구간 키가 없다: 조용히 무시하지 않는다


def test_level3_keeps_the_signal_left_floor_then_big_road_then_plain():
    spec = levels.LEVELS[3]
    plain = cand(3, 0, [2, 2])
    big = cand(3, 1, [2, 2], **{WIDE_ROAD: 1})

    def with_signal_lefts(c, seed, n):
        return dataclasses.replace(c, seed=seed, analysis=dataclasses.replace(c.analysis, skill_counts={**c.analysis.skill_counts, LEFT_TURN_SIGNALIZED: n}))

    signal, signal_big, floor = with_signal_lefts(plain, 2, 1), with_signal_lefts(big, 3, 1), with_signal_lefts(plain, 4, 2)
    key = lambda c: tuple(engine.RANK_KEYS[k](c, spec, frozenset()) for k in ("min_shortage", "no_big_road"))  # noqa: E731
    # 신호 좌회전 하한(2단계 조건 2회)을 채운 코스 → 1회 모자란 코스 → 신호 좌회전이 없는 코스. 신호 좌회전이 있으면 큰길 구간 여부를
    # 보지 않고, 없으면 큰길 구간이 든 코스가 먼저다
    assert [c.seed for c in sorted([plain, big, signal, signal_big, floor], key=key)] == [4, 2, 3, 1, 0]
    assert [engine.min_shortage(c, spec) for c in (floor, signal, plain)] == [0, 1, 2]
    assert engine.min_shortage(floor, levels.LEVELS[1]) == 0  # 하한이 없는 단계는 늘 0


def test_precomputed_values_live_in_candidate_features():
    c = cand(1, 0, [2, 2])
    assert c.features == {}
    assert engine.RANK_KEYS["facility"](c, levels.LEVELS[1], frozenset()) == (0, 0)
    ranked = dataclasses.replace(c, features={"facility": (1, 0)})
    assert engine.RANK_KEYS["facility"](ranked, levels.LEVELS[1], frozenset()) == (1, 0)
