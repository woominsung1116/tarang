"""feedback_sim 단위 테스트: 발화 중재(Arbiter)와 내 길 지점 예고(4단계). 앱 FeedbackArbiterTest·KnownSpotsTest와 같은 규칙."""

import feedback_sim as fs
import pytest

M_PER_DEG = 111_195  # test_replays.turn_frames와 같은 근사


def north(m: float) -> float:
    return 35.0 + m / M_PER_DEG


def straight_frames(until_m: float, kmh: float = 36.0) -> list[dict]:
    """북쪽 직진(회전 없음). 0.5초 틱."""
    frames, t, traveled = [], 0, 0.0
    while traveled < until_m:
        frames.append(
            {"t": t, "lat": north(traveled), "lon": 129.0, "speedLimitKmh": 50, "turnSignal": "OFF", "brake": False,
             "warnings": [], "nextTurn": {"type": "ARRIVE", "distanceM": 5_000.0}, "caution": []}
        )
        traveled += kmh / 3.6 * 0.5
        t += 500
    return frames


def maneuver(index: int, skill: str, at_m: float) -> dict:
    return {"index": index, "skill": skill, "lat": north(at_m), "lon": 129.0, "distanceFromStartM": at_m}


COURSE = {"maneuvers": [], "path": [[35.0, 129.0], [north(5_000), 129.0]]}


def spot(at_m: float, label: str = "지점", east_m: float = 0.0) -> dict:
    return {"lat": north(at_m), "lon": 129.0 + east_m / (M_PER_DEG * 0.819), "label": label}


# --- 중재 ---


def test_breath_after_a_nag_blocks_until_exactly_3_seconds():
    a = fs.Arbiter()
    assert a.select(["TURN_SIGNAL_MISSING"], 0, False) == "TURN_SIGNAL_MISSING"
    assert a.select(["SCHOOL_ZONE_SPEED"], 2_900, False) is None
    assert a.select(["SCHOOL_ZONE_SPEED"], 3_000, False) == "SCHOOL_ZONE_SPEED"


def test_nothing_but_a_new_warning_while_speaking_and_nothing_recorded():
    a = fs.Arbiter()
    assert a.select(["SCHOOL_ZONE_SPEED"], 0, False) == "SCHOOL_ZONE_SPEED"
    assert a.select(["TURN_SIGNAL_MISSING"], 250, False, speaking=True) is None
    assert a.spoken_count == 1
    assert a.select(["NEW_WARNING", "TURN_SIGNAL_MISSING"], 500, False, speaking=True) == "NEW_WARNING"
    assert a.select(["TURN_SIGNAL_MISSING"], 2_500, False) == "TURN_SIGNAL_MISSING"


def test_new_warnings_count_toward_the_per_drive_cap():
    a = fs.Arbiter()
    for k in range(fs.MAX_MESSAGES):
        assert a.select(["NEW_WARNING"], k, False) == "NEW_WARNING"
    assert a.select(["SKILL_PREVIEW"], 100_000, False) is None


def test_known_spot_previews_skip_cooldown_but_keep_gap_and_cap():
    a = fs.Arbiter()
    t = 0
    for _ in range(fs.MAX_KNOWN_SPOTS):
        assert a.select(["KNOWN_SPOT_PREVIEW"], t, False) == "KNOWN_SPOT_PREVIEW"
        assert a.select(["KNOWN_SPOT_PREVIEW"], t + fs.MIN_GAP_MS - 1, False) is None
        t += fs.MIN_GAP_MS
    assert a.select(["KNOWN_SPOT_PREVIEW"], t, False) is None
    assert a.select(["SKILL_PREVIEW"], t, False) == "SKILL_PREVIEW"


def test_same_priority_earlier_candidate_wins():
    assert fs.Arbiter().select(["KNOWN_SPOT_PREVIEW", "SKILL_PREVIEW"], 0, False) == "KNOWN_SPOT_PREVIEW"
    assert fs.Arbiter().select(["SKILL_PREVIEW", "KNOWN_SPOT_PREVIEW"], 0, False) == "SKILL_PREVIEW"


# --- 지점 만들기 ---


def test_spots_resolve_by_maneuver_index_first_drop_far_ones_and_merge():
    course = {"maneuvers": [maneuver(0, "RIGHT_TURN", 200.0), maneuver(1, "LEFT_TURN_SIGNALIZED", 600.0)], "path": COURSE["path"]}
    path = fs.CoursePath(course["path"])
    spots, claimed = fs.build_known_spots(
        course, path,
        [spot(620.0, "좁은 길"), spot(1_500.0, "먼 곳", east_m=45.0)],
        [
            {"kind": "SIGNAL_MISSED", "position": (north(600.0), 129.5), "maneuverIndex": 1},  # 번호가 위치보다 우선
            {"kind": "FELT_TENSE", "position": None, "maneuverIndex": 99},  # 없는 번호
            {"kind": "HARD_BRAKE", "position": (north(900.0), 129.0), "maneuverIndex": None},
        ],
    )
    assert [(s.kind, round(s.along)) for s in spots] == [("USER_MARKED", 620), ("PAST_HARD_BRAKE", 900)]
    assert spots[0].label == "좁은 길" and spots[0].maneuver["index"] == 1
    assert claimed == {1}


# --- 주행 ---


def test_marked_spot_is_previewed_once_inside_the_window():
    r = fs.run(COURSE, straight_frames(800.0), hard_spots=[spot(500.0, "시장 앞")])
    assert r.spoken_types() == ["KNOWN_SPOT_PREVIEW"]
    (t, s), = r.spot_previews
    traveled = t / 1000 * 10.0
    assert 50.0 <= 500.0 - traveled <= 150.0 and s.label == "시장 앞"


def test_two_spots_30_seconds_apart_both_spoken_and_the_seventh_is_capped():
    r = fs.run(COURSE, straight_frames(800.0), hard_spots=[spot(400.0), spot(700.0)])
    assert r.spoken_types() == ["KNOWN_SPOT_PREVIEW", "KNOWN_SPOT_PREVIEW"]
    r = fs.run(COURSE, straight_frames(2_300.0), hard_spots=[spot(k * 300.0) for k in range(1, 8)])
    assert r.spoken_types().count("KNOWN_SPOT_PREVIEW") == fs.MAX_KNOWN_SPOTS


def test_a_claimed_practice_turn_is_not_previewed_twice():
    course = {"maneuvers": [maneuver(0, "LEFT_TURN_SIGNALIZED", 600.0)], "path": COURSE["path"]}
    r = fs.run(course, straight_frames(800.0), last_mistakes=[{"kind": "SIGNAL_MISSED", "position": None, "maneuverIndex": 0}])
    assert r.spoken_types() == ["KNOWN_SPOT_PREVIEW"]
    assert fs.run(course, straight_frames(800.0)).spoken_types() == ["SKILL_PREVIEW"]


def test_turned_off_spot_previews_stay_silent():
    r = fs.run(COURSE, straight_frames(800.0), enabled=fs.DEFAULT_ENABLED - {"KNOWN_SPOT_PREVIEW"}, hard_spots=[spot(500.0)])
    assert r.spoken == []


@pytest.mark.parametrize("enabled", [fs.DEFAULT_ENABLED, fs.DEFAULT_ENABLED | {"SCHOOL_ZONE_AHEAD"}])
def test_empty_memory_is_the_same_drive(enabled):
    course = {"maneuvers": [maneuver(0, "LEFT_TURN_SIGNALIZED", 600.0)], "path": COURSE["path"]}
    frames = straight_frames(800.0)
    a, b = fs.run(course, frames, enabled), fs.run(course, frames, enabled, hard_spots=(), last_mistakes=())
    assert (a.spoken, a.events) == (b.spoken, b.events)


def test_past_mistakes_follow_pastmistake_from_and_chain_into_the_next_run():
    course = {"maneuvers": [maneuver(3, "RIGHT_TURN", 200.0)], "path": COURSE["path"]}
    res = fs.Result(events=[
        fs.Event(1, "TURN_SIGNAL_MISSED", (north(195.0), 129.0), 3),
        fs.Event(2, "HARD_BRAKE", (north(500.0), 129.0), None),
        fs.Event(3, "SPEEDING", (north(600.0), 129.0), None),  # 대상 아님
        fs.Event(4, "HARD_BRAKE", None, -1),  # 위치도 0 이상 번호도 없음
    ])
    mistakes = fs.past_mistakes(res, feelings=[(3, "TENSE"), (3, "OK"), (-1, "MISTAKE")])
    assert mistakes == [
        {"kind": "SIGNAL_MISSED", "position": (north(195.0), 129.0), "maneuverIndex": 3},
        {"kind": "HARD_BRAKE", "position": (north(500.0), 129.0), "maneuverIndex": None},
        {"kind": "FELT_TENSE", "position": None, "maneuverIndex": 3},
    ]
    r = fs.run(course, straight_frames(800.0, kmh=30.0), last_mistakes=mistakes)
    assert [s.kind for _, s in r.spot_previews] == ["PAST_SIGNAL_MISS", "PAST_HARD_BRAKE"]


def test_events_carry_position_and_nearby_maneuver_index():
    from test_replays import turn_frames

    course = {"maneuvers": [maneuver(7, "RIGHT_TURN", 200.0)], "path": COURSE["path"]}
    r = fs.run(course, turn_frames([200.0]))
    missed = next(e for e in r.events if e.type == "TURN_SIGNAL_MISSED")
    assert missed.maneuver_index == 7 and missed.position is not None
