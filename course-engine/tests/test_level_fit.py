"""단계에 맞는 코스: 조건에 딱 맞는 코스가 없을 때의 대체 선택 순서와 단계별 제목 문법.

1단계 엄격 조건은 그대로다(levels.LEVELS). 대체 코스는 단계 조건 위반 중에서도 유턴·신호 정보 없는 좌회전·회전교차로가
적은 코스가 먼저다(초보에게 위험한 쪽). 제목은 포함된 기술이 아니라 단계에 맞는 말로 짓는다(1·2단계에 "기술 조합" 없음).
"""

import asyncio
from datetime import UTC, datetime

from conftest import make_gh_path, turn_point
from test_engine import FakeClient

from tarang_course import engine
from tarang_course.geo import SignalIndex

NOW = datetime(2026, 11, 24, tzinfo=UTC)


def run(by_seed: dict, level: int, signals: SignalIndex | None = None, count: int = 1) -> dict:
    client = FakeClient(by_seed)
    return asyncio.run(engine.generate(client, engine.Layers(signals or SignalIndex([])), 35.2310, 129.0840, level, count, seeds=4, now=NOW))


def test_level1_fallback_prefers_fewer_u_turns_over_extra_signalized_lefts():
    # 판교 1단계: 조건에 맞는 코스가 없을 때 유턴이 든 코스(위반 1)가 신호 좌회전이 하나 많은 코스(위반 1)보다 짧다는 이유로 뽑혔다
    signals = SignalIndex([list(turn_point(i)) for i in range(3)])
    u_turn = make_gh_path([-98, 2], distance=1500)
    more_lefts = make_gh_path([-2, -2, -2], distance=1800)
    body = run({0: u_turn, 1: more_lefts}, level=1, signals=signals)
    (c,) = body["courses"]
    assert c["skillCounts"] == {"LEFT_TURN_SIGNALIZED": 3}
    assert "1단계 조건에 딱 맞는 코스가 없어 가장 가까운 코스를 골랐어요" in body["courses"][0]["debug"]["notes"]  # 미충족은 debug에 남는다(측정용)


def test_level1_fallback_prefers_fewer_unknown_lefts():
    # 신호 점은 회전 0·2·3 자리에만 있다: 짧은 코스의 좌회전(회전 1)은 신호 정보 없음, 긴 코스의 좌회전 3곳은 신호 있음
    signals = SignalIndex([list(turn_point(i)) for i in (0, 2, 3)])
    unknown_left = make_gh_path([2, -2], distance=1500)
    signalized = make_gh_path([-2, 2, -2, -2], distance=1800)
    body = run({0: unknown_left, 1: signalized}, level=1, signals=signals)
    (c,) = body["courses"]
    assert c["skillCounts"] == {"LEFT_TURN_SIGNALIZED": 3, "RIGHT_TURN": 1}


def test_strict_courses_still_come_first():
    body = run({0: make_gh_path([2, 2], distance=2600), 1: make_gh_path([-98, 2], distance=1500)}, level=1)
    assert body["courses"][0]["skillCounts"] == {"RIGHT_TURN": 2}
    assert body["courses"][0]["debug"]["violations"] == []


def test_level1_and_2_titles_use_their_level_words():
    # 판교 1단계 대체 코스(유턴·신호 정보 없는 좌회전)가 3단계 말인 "회전 기술 조합"으로 나갔다
    for level, distance in ((1, 2000), (2, 3000)):
        body = run({0: make_gh_path([-98, 2, -2], distance=distance, streets=["창업로40번길", "창업로", "판교로"])}, level=level)
        title = body["courses"][0]["title"]
        assert "기술 조합" not in title and "목표 경로" not in title, title
    body = run({0: make_gh_path([-98, 2, -2], distance=2000)}, level=1)
    assert body["courses"][0]["title"].endswith("출발·정지 연습")
    body = run({0: make_gh_path([2, 2], distance=2000)}, level=1)
    assert body["courses"][0]["title"].endswith("우회전 순환")  # 조건에 맞는 1단계 코스는 지금 이름 그대로


def test_level3_title_keeps_the_combination_word():
    body = run({0: make_gh_path([-98, 2, -2], distance=4500)}, level=3)
    assert body["courses"][0]["title"].endswith("회전 기술 조합")
