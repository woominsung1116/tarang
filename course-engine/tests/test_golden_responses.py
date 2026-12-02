"""선택 레이어·스위치를 모두 끄면 응답이 그것들을 더하기 전 코드(main HEAD)와 바이트까지 같다(README 2장 설정 표).

골든 파일은 tests/golden_responses.py 머리말대로 운영 커밋(936889e)의 코드로, 녹화한 로컬 경로 엔진 응답을 재생해 만들었다. 같은
데이터 파일(저장소의 부산 레이어)에서만 성립한다. 같은 경로 중복 제거(engine._distinct_courses, 2026-12-01)는 골든 27칸 중 바꾼
칸이 없다(그 커밋의 코드와 지금 코드의 응답이 바이트까지 같다).
3단계 조건을 바꾼 날(2026-12-02, levels.L2_REQUIRED·BEYOND_L2)에 그 코드로 다시 만들었다: 27칸 중 3단계 7칸만 바뀌고 나머지 20칸
(1·2단계 전부, 3단계 1칸, 목표 경로)은 그 전 골든과 바이트까지 같다.
"""

import dataclasses
import json

import golden_responses
import pytest

from tarang_course import levels
from tarang_course.server import LAYERS, SWITCHES, Settings

# 기본값이 "끔"이어야 하는 선택 레이어·스위치(켜면 응답이 바뀔 수 있다). 표(server.LAYERS·SWITCHES)에서 나온다: 새 선택 레이어·
# 스위치를 표에 더하면 이 시험에도 저절로 든다
OPTIONAL_LAYERS = tuple(spec.setting for spec in LAYERS if spec.optional)
OFF_SWITCHES = {switch.setting: switch.default for switch in SWITCHES if switch.optional}


def test_every_optional_switch_is_off_by_default():
    s = Settings()
    assert all(getattr(s, name) == "" for name in OPTIONAL_LAYERS)
    assert {name: getattr(s, name) for name in OFF_SWITCHES} == OFF_SWITCHES
    assert OFF_SWITCHES and not any(OFF_SWITCHES.values())  # 끔 = False·0.0
    # 연습 길 유형·연습 구역·연습 장소도 든다(표에서 빠지면 골든이 그것들을 끈 응답인지 보지 못한다)
    assert {"multi_lane_practice", "roundabout_practice", "practice_zones", "facility_ranking", "practice_place_courses"} <= set(OFF_SWITCHES)
    assert {"practice_places_file", "practice_zones_file"} <= set(OPTIONAL_LAYERS)


def replay(**overrides) -> tuple[str, list]:
    transport = golden_responses.Replay(golden_responses.read_recording())
    return golden_responses.dumps(golden_responses.responses(transport, **overrides)), transport.misses


def test_responses_with_every_switch_off_match_the_code_before_the_switches():
    kwargs = golden_responses.settings_kwargs(golden_responses.DATA)
    assert not set(kwargs) & (set(OPTIONAL_LAYERS) | set(OFF_SWITCHES))  # 골든 입력은 스위치를 건드리지 않는다
    text, misses = replay()
    assert misses == []  # 녹화한 경로 엔진 요청만 보낸다(요청이 달라지면 응답도 달라진다)
    assert text == golden_responses.GOLDEN.read_text()


def test_the_golden_covers_rich_cells():
    """꺼짐 불변이 순서·구성·3단계까지 보려면 골든에 코스 3개 이상인 칸, 구성 순환(destination)이 뽑힌 칸, 3단계 200 칸이 있어야 한다."""
    golden = json.loads(golden_responses.GOLDEN.read_text())
    courses = {url: v["body"].get("courses", []) for url, v in golden.items() if v["status"] == 200 and url.startswith("/v1/courses")}
    assert sum(len(cs) >= 3 for cs in courses.values()) >= 5
    assert any("destination" in c for cs in courses.values() for c in cs)
    assert sum(bool("level=3" in url and cs) for url, cs in courses.items()) >= 4


def without(level: int, key: str):
    spec = levels.LEVELS[level]
    return dataclasses.replace(spec, rank_keys=tuple(k for k in spec.rank_keys if k != key))


def swapped(level: int, a: str, b: str):
    spec = levels.LEVELS[level]
    keys = list(spec.rank_keys)
    i, j = keys.index(a), keys.index(b)
    keys[i], keys[j] = keys[j], keys[i]
    return dataclasses.replace(spec, rank_keys=tuple(keys))


# 골든이 잡아야 하는 변이: 단계별 순위 키 하나 빼기·순서 바꾸기, 스위치 하나 켜기. 순위 키 표 전체의 순서는 test_rank_keys.py(무작위
# 후보 동치)가 본다: 골든 칸에서는 시설·보호구역처럼 값이 같은 키가 있어 모든 키를 골든으로 잡지는 못한다
KEY_MUTATIONS = {
    "L1-lefts": (1, lambda: without(1, "lefts")),
    "L1-turns": (1, lambda: without(1, "turns")),
    "L2-chords": (2, lambda: without(2, "chords")),
    "L2-distance": (2, lambda: without(2, "distance")),
    "L3-min_shortage": (3, lambda: without(3, "min_shortage")),
    "L3-chords-distance": (3, lambda: swapped(3, "chords", "distance")),  # 3단계 조건을 바꾼 뒤 골든 칸에서는 지름길·시작 거리 순서가 갈리지 않는다
}
# practice_place_courses는 여기 넣지 않는다: 골든 칸(부산 금정구)에서는 장소(3km 안 1–2곳)를 보지만 골든 도로 레이어(금정구 파일)로는
# 장소 둘레 순환이 하나도 나오지 않아 켜도 응답·경로 요청이 같다(정당한 까닭). "켜면 결과가 바뀐다"는 장소 하나와 가짜 경로 엔진으로
# 따로 증명한다(tests/test_practice_place_courses.py::test_switching_on_changes_the_response, 꺼짐 불변은 위 골든 시험)
SWITCH_MUTATIONS = [
    {"multi_lane_practice": True}, {"left_penalty_s": 30.0}, {"compose_levels": ""}, {"nav_follow": "off"},
    {"speed_limits": False}, {"narrow_road_rules": True},
]  # fmt: skip


@pytest.mark.parametrize("name", KEY_MUTATIONS)
def test_the_golden_breaks_when_a_rank_key_moves(monkeypatch, name):
    level, mutate = KEY_MUTATIONS[name]
    monkeypatch.setitem(levels.LEVELS, level, mutate())
    assert replay()[0] != golden_responses.GOLDEN.read_text()


@pytest.mark.parametrize("overrides", SWITCH_MUTATIONS, ids=lambda o: next(iter(o)))
def test_the_golden_breaks_when_a_switch_is_on(overrides):
    """켜면 응답이 골든과 다르거나, 골든이 보내지 않은 경로 엔진 요청을 보낸다(꺼짐 시험의 misses == []가 깨진다)."""
    text, misses = replay(**overrides)
    assert text != golden_responses.GOLDEN.read_text() or misses
