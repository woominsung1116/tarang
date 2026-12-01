"""선택 레이어·스위치를 모두 끄면 응답이 그것들을 더하기 전 코드(main HEAD)와 바이트까지 같다(README 2장 설정 표).

골든 파일은 tests/golden_responses.py 머리말대로 그 커밋의 코드로 만들었다. 같은 데이터 파일(저장소의 부산 레이어)에서만 성립한다.
"""

import golden_responses

from tarang_course.server import Settings

# 기본값이 "끔"이어야 하는 선택 레이어·스위치(켜면 응답이 바뀔 수 있다). 새 선택 스위치를 더하면 여기에도 더한다
OPTIONAL_LAYERS = ("turns_file", "extra_signals_file", "crossroad_signals_file", "zone_boundaries_file", "facilities_dir", "speed_roads_file")
OFF_SWITCHES = {"facility_ranking": False, "narrow_road_rules": False, "left_penalty_s": 0.0}


def test_every_optional_switch_is_off_by_default():
    s = Settings()
    assert all(getattr(s, name) == "" for name in OPTIONAL_LAYERS)
    assert {name: getattr(s, name) for name in OFF_SWITCHES} == OFF_SWITCHES


def test_responses_with_every_switch_off_match_the_code_before_the_switches():
    kwargs = golden_responses.settings_kwargs(golden_responses.DATA)
    assert not set(kwargs) & (set(OPTIONAL_LAYERS) | set(OFF_SWITCHES))  # 골든 입력은 스위치를 건드리지 않는다
    assert golden_responses.dumps(golden_responses.responses()) == golden_responses.GOLDEN.read_text()
