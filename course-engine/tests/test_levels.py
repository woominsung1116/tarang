import re

import pytest

from tarang_course.levels import LEVELS, user_message, violations


def amounts(level: int, counts: dict[str, int]) -> int:
    return sum(v.amount for v in violations(LEVELS[level], counts))


def test_level1_right_turns_only_is_strict():
    assert violations(LEVELS[1], {"RIGHT_TURN": 5}) == []


@pytest.mark.parametrize(
    "counts, penalty",
    [
        ({"RIGHT_TURN": 3, "LEFT_TURN_UNKNOWN": 1}, 1),
        ({"LEFT_TURN_UNKNOWN": 2, "U_TURN": 1}, 3),
        ({"LEFT_TURN_SIGNALIZED": 3}, 1),  # 좌회전 최대 2
        ({"ROUNDABOUT": 1}, 1),
    ],
)
def test_level1_violations(counts, penalty):
    assert amounts(1, counts) == penalty


def test_unknown_left_violation_is_data_not_text():
    (v,) = violations(LEVELS[1], {"RIGHT_TURN": 3, "LEFT_TURN_UNKNOWN": 2})
    assert (v.kind, v.skill, v.count, v.limit, v.amount) == ("max", "LEFT_TURN_UNKNOWN", 2, 0, 2)
    assert v.as_debug() == {"kind": "max", "skill": "LEFT_TURN_UNKNOWN", "count": 2, "limit": 0}
    assert user_message(v) is None  # 신호등 정보 없는 좌회전은 코스 경고가 따로 알린다


def test_level2_needs_two_signalized_lefts():
    assert amounts(2, {"LEFT_TURN_SIGNALIZED": 2, "RIGHT_TURN": 1}) == 0
    (v,) = violations(LEVELS[2], {"LEFT_TURN_SIGNALIZED": 1})
    assert v.amount == 1 and v.kind == "min"
    assert user_message(v) is None  # 단계 조건을 못 채웠다는 엔진 사정은 문장으로 내지 않는다(debug.violations)
    (v,) = violations(LEVELS[2], {"RIGHT_TURN": 4})
    assert v.amount == 2 and user_message(v) is None
    assert amounts(2, {"LEFT_TURN_SIGNALIZED": 2, "LEFT_TURN_UNKNOWN": 1}) == 1


def test_level3_is_level2_plus_a_skill_level2_forbids():
    """3단계(기술 조합) = 2단계 조건(신호 좌회전 2회 이상) + 2단계가 막는 기술(유턴·회전교차로) 1회 이상."""
    assert amounts(3, {"RIGHT_TURN": 3, "LEFT_TURN_SIGNALIZED": 2, "U_TURN": 1}) == 0
    assert amounts(3, {"LEFT_TURN_SIGNALIZED": 3, "ROUNDABOUT": 1}) == 0
    # 2단계 조건만 채운 코스: 2단계에 없는 기술이 빠졌다
    (v,) = violations(LEVELS[3], {"RIGHT_TURN": 3, "LEFT_TURN_SIGNALIZED": 2})
    assert (v.kind, v.skill, v.count, v.limit, v.amount) == ("any", "U_TURN|ROUNDABOUT", 0, 1, 1)
    assert v.as_debug() == {"kind": "any", "skill": "U_TURN|ROUNDABOUT", "count": 0, "limit": 1}
    assert user_message(v) is None  # 단계 조건을 못 채웠다는 엔진 사정은 문장으로 내지 않는다
    # 2단계보다 쉬워 보이던 코스(신호 좌회전 1 + 우회전, 2026-12-02 운영 UX 스튜디오 3단계)는 조건 밖이다
    assert [(x.kind, x.skill) for x in violations(LEVELS[3], {"RIGHT_TURN": 3, "LEFT_TURN_SIGNALIZED": 1})] == [
        ("min", "LEFT_TURN_SIGNALIZED"), ("any", "U_TURN|ROUNDABOUT")]  # fmt: skip
    (v,) = violations(LEVELS[3], {"RIGHT_TURN": 3, "LEFT_TURN_SIGNALIZED": 1, "U_TURN": 1})
    assert (v.kind, v.skill, v.amount) == ("min", "LEFT_TURN_SIGNALIZED", 1)
    assert amounts(3, {"RIGHT_TURN": 3, "ROUNDABOUT": 1, "U_TURN": 1}) == 2  # 신호 좌회전 0
    assert amounts(3, {"LEFT_TURN_SIGNALIZED": 2, "U_TURN": 1, "LEFT_TURN_UNKNOWN": 1}) == 1
    assert amounts(3, {"LEFT_TURN_SIGNALIZED": 2, "U_TURN": 2}) == 1  # 유턴은 1회까지


def test_level3_condition_contains_level2_and_adds_what_level2_forbids():
    """구조: 3단계는 2단계가 요구하는 것을 모두 요구하고, 더 요구하는 기술은 2단계가 막는(상한 0) 기술이다.
    그래서 3단계 조건에 딱 맞는 코스는 2단계 조건(하한)을 채우면서 2단계에는 나올 수 없는 기술이 든다."""
    l2, l3 = LEVELS[2], LEVELS[3]
    assert l2.min_counts and all(l3.min_counts.get(skill, 0) >= need for skill, need in l2.min_counts.items())
    assert l3.min_any
    for skills, need in l3.min_any:
        assert need >= 1 and all(l2.max_counts.get(skill) == 0 for skill in skills)
        assert any(l3.max_counts.get(skill, need) >= need for skill in skills)  # 3단계 상한이 스스로 막지 않는다
    strict3 = {"LEFT_TURN_SIGNALIZED": 2, "U_TURN": 1}
    assert not violations(l3, strict3) and violations(l2, strict3)


def test_level4_allows_unknown_left():
    assert amounts(4, {"RIGHT_TURN": 4, "LEFT_TURN_UNKNOWN": 5}) == 0
    assert amounts(4, {"RIGHT_TURN": 4, "U_TURN": 3}) == 1


@pytest.mark.parametrize(
    "level, counts, text",
    [
        (1, {"U_TURN": 1}, "유턴이 1곳 있어요"),
        (1, {"ROUNDABOUT": 2}, "회전교차로가 2곳 있어요"),
        (1, {"LEFT_TURN_SIGNALIZED": 3}, None),  # 엔진 사정(많은 편)은 말하지 않는다
    ],
)
def test_user_messages_are_plain_korean(level, counts, text):
    (v,) = violations(LEVELS[level], counts)
    assert user_message(v) == text
    assert text is None or not re.search(r"단계|기준|최대|최소|[A-Z_]{3,}", text)


def test_levels_get_longer_and_looser():
    assert [LEVELS[k].target_m for k in (1, 2, 3, 4)] == sorted(LEVELS[k].target_m for k in (1, 2, 3, 4))
    # 1·2단계는 고속도로·자동차전용도로 차단, 3·4단계도 고속도로는 차단
    for k in (1, 2, 3, 4):
        assert any("MOTORWAY" in r["if"] and r["multiply_by"] == "0" for r in LEVELS[k].custom_model["priority"])
    assert any("TRUNK" in r["if"] and r["multiply_by"] == "0" for r in LEVELS[2].custom_model["priority"])
    assert not any("PRIMARY" in r["if"] for r in LEVELS[3].custom_model["priority"])


@pytest.mark.parametrize("distance, ok", [(999, False), (1000, True), (2000, True), (3000, True), (3001, False), (18000, False)])
def test_distance_outlier_bounds_level1(distance, ok):
    assert LEVELS[1].distance_ok(distance) is ok
