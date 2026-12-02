"""feedback_sim 단위 테스트: 발화 중재(Arbiter), 내 길 지점 예고(4단계, 길 안내 끄고 본다), 길 안내. 앱 FeedbackArbiterTest·KnownSpotsTest와 같은 규칙."""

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
    r = fs.run(COURSE, straight_frames(800.0), hard_spots=[spot(500.0, "시장 앞")], guidance=False)
    assert r.spoken_types() == ["KNOWN_SPOT_PREVIEW"]
    (t, s), = r.spot_previews
    traveled = t / 1000 * 10.0
    assert 50.0 <= 500.0 - traveled <= 150.0 and s.label == "시장 앞"


def test_two_spots_30_seconds_apart_both_spoken_and_the_seventh_is_capped():
    r = fs.run(COURSE, straight_frames(800.0), hard_spots=[spot(400.0), spot(700.0)], guidance=False)
    assert r.spoken_types() == ["KNOWN_SPOT_PREVIEW", "KNOWN_SPOT_PREVIEW"]
    r = fs.run(COURSE, straight_frames(2_300.0), hard_spots=[spot(k * 300.0) for k in range(1, 8)], guidance=False)
    assert r.spoken_types().count("KNOWN_SPOT_PREVIEW") == fs.MAX_KNOWN_SPOTS


def test_a_claimed_practice_turn_is_not_previewed_twice():
    course = {"maneuvers": [maneuver(0, "LEFT_TURN_SIGNALIZED", 600.0)], "path": COURSE["path"]}
    r = fs.run(course, straight_frames(800.0), last_mistakes=[{"kind": "SIGNAL_MISSED", "position": None, "maneuverIndex": 0}], guidance=False)
    assert r.spoken_types() == ["KNOWN_SPOT_PREVIEW"]
    assert fs.run(course, straight_frames(800.0), guidance=False).spoken_types() == ["SKILL_PREVIEW"]


def test_turned_off_spot_previews_stay_silent():
    r = fs.run(COURSE, straight_frames(800.0), enabled=fs.DEFAULT_ENABLED - {"KNOWN_SPOT_PREVIEW"}, hard_spots=[spot(500.0)], guidance=False)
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


# --- 길 안내(앱 GuidanceTest와 같은 규칙) ---


def guide_frames(until_m: float, kmh: float, next_turn=None) -> list[dict]:
    """북쪽 직진, 0.25초 틱(앱 엔진 틱). next_turn(traveled) -> nextTurn 또는 None(내비 값 없음: 코스 회전 지점을 쓴다)."""
    frames, t, traveled = [], 0, 0.0
    while traveled < until_m:
        traveled += kmh / 3.6 * 0.25
        t += 250
        frames.append(
            {"t": t, "lat": north(traveled), "lon": 129.0, "speedLimitKmh": 60, "turnSignal": "OFF", "brake": False,
             "warnings": [], "nextTurn": next_turn(traveled) if next_turn else None, "caution": []}
        )
    return frames


def traveled_at(t_ms: int, kmh: float) -> float:
    return kmh / 3.6 * t_ms / 1000


FAR_MERGE = maneuver(9, "MERGE", 4_900.0)  # 다른 기술이 있어 우회전은 연습 기술이 아니다


def test_guidance_far_then_near_and_the_nag_stays_separate():
    course = {"maneuvers": [maneuver(0, "RIGHT_TURN", 600.0), FAR_MERGE], "path": COURSE["path"]}
    r = fs.run(course, guide_frames(620.0, 50.0), guidance=True)
    before = [(t, k) for t, k in r.guidance if traveled_at(t, 50.0) < 600.0]
    assert [k for _, k in before] == ["far", "near"]
    assert 250 <= 600 - traveled_at(before[0][0], 50.0) <= 310
    assert 130 <= 600 - traveled_at(before[1][0], 50.0) <= 145  # 깜빡이 안내 거리 50m + 50km/h × 6.5초
    # 깜빡이를 안 켠 채 다가가면 기존 깜빡이 안내가 따로(50m 안) 나온다
    nag = [t for t, c in r.spoken if c == "TURN_SIGNAL_MISSING"]
    assert len(nag) == 1 and 40 <= 600 - traveled_at(nag[0], 50.0) <= 50
    assert r.event_types().count("TURN_SIGNAL_MISSED") == 1  # 기록 판정은 그대로


def test_guidance_chains_close_turns_into_one_sentence():
    course = {"maneuvers": [maneuver(0, "RIGHT_TURN", 400.0), maneuver(1, "RIGHT_TURN", 480.0), FAR_MERGE], "path": COURSE["path"]}
    r = fs.run(course, guide_frames(500.0, 50.0), guidance=True)
    assert [k for _, k in r.guidance] == ["far", "near"]


def test_guidance_merges_the_practice_preview_into_the_near_sentence():
    course = {"maneuvers": [maneuver(0, "LEFT_TURN_UNKNOWN", 400.0)], "path": COURSE["path"]}
    r = fs.run(course, guide_frames(410.0, 30.0), guidance=True)
    assert "SKILL_PREVIEW" not in r.spoken_types()
    assert [k for _, k in r.guidance].count("near") == 1


def test_guidance_is_a_separate_lane_beyond_the_per_drive_cap():
    course = {"maneuvers": [maneuver(i, "RIGHT_TURN", 300.0 + i * 400.0) for i in range(14)], "path": [[35.0, 129.0], [north(6_000), 129.0]]}
    r = fs.run(course, guide_frames(5_900.0, 30.0), guidance=True)
    assert [k for _, k in r.guidance].count("near") == 14


def test_guidance_follows_the_navi_turn_first_and_the_course_after_the_navi_goes_quiet():
    course = {"maneuvers": [maneuver(0, "RIGHT_TURN", 400.0), FAR_MERGE], "path": COURSE["path"]}
    navi = lambda d: {"type": "LEFT", "distanceM": max(500.0 - d, 0.0)}
    r = fs.run(course, guide_frames(440.0, 50.0, navi), guidance=True)
    assert [k for _, k in r.guidance] == ["far", "near"]
    t_near = r.guidance[1][0]
    assert 130 <= 500 - traveled_at(t_near, 50.0) <= 145  # 내비 회전(500m) 기준이지 코스 회전(400m) 기준이 아니다
    quiet = lambda d: {"type": "LEFT", "distanceM": 900.0} if d < 100 else None
    r2 = fs.run({"maneuvers": [maneuver(0, "RIGHT_TURN", 600.0), FAR_MERGE], "path": COURSE["path"]}, guide_frames(620.0, 50.0, quiet), guidance=True)
    assert "near" in [k for _, k in r2.guidance]


def test_guidance_off_speaks_no_guidance_but_judges_the_same_turns():
    """길 안내를 끄면 길 안내 문장은 없고 연습 기술 예고는 따로 나간다. 회전 판정 입력(내비 없으면 코스 회전 지점)은 설정과 무관해
    깜빡이 판정·재안내는 켰을 때와 같다(ARCHITECTURE.md 5장)."""
    course = {"maneuvers": [maneuver(0, "LEFT_TURN_UNKNOWN", 400.0)], "path": COURSE["path"]}
    off = fs.run(course, guide_frames(410.0, 30.0), guidance=False)
    on = fs.run(course, guide_frames(410.0, 30.0), guidance=True)
    assert off.guidance == []
    assert off.spoken_types() == ["SKILL_PREVIEW", "TURN_SIGNAL_MISSING"]
    assert off.event_types() == on.event_types() == ["TURN_SIGNAL_MISSED"]


def test_arbiter_guidance_lane():
    a = fs.Arbiter()
    assert a.select(["SCHOOL_ZONE_SPEED"], 0, False) == "SCHOOL_ZONE_SPEED"
    assert a.select(["TURN_GUIDANCE"], 100, False, speaking=True) == "TURN_GUIDANCE"
    assert a.select(["ROUTE_GUIDANCE"], 200, False, speaking=True) is None
    assert a.select(["ROUTE_GUIDANCE"], 300, False) == "ROUTE_GUIDANCE"
    assert a.select(["TURN_GUIDANCE"], 400, True) is None  # 회전 중 침묵은 지킨다
    assert a.select(["NEW_WARNING", "TURN_GUIDANCE"], 500, False) == "NEW_WARNING"
    assert a.spoken_count == 2 and a.guidance_count == 2


@pytest.mark.parametrize("kmh", [20.0, 30.0, 50.0])
def test_guidance_near_ends_with_a_breath_before_the_signal_reminder(kmh):
    """임박 문장(0.4초 + 재생 실측 약 3.8초)이 끝나고 2초 이상 지난 뒤 깜빡이 재안내 시점(50m)이 온다. 회전당 먼 예고 1 + 임박 1 + 재안내 1."""
    course = {"maneuvers": [maneuver(0, "RIGHT_TURN", 400.0), FAR_MERGE], "path": COURSE["path"]}
    r = fs.run(course, guide_frames(410.0, kmh), guidance=True)
    near = [t for t, k in r.guidance if k == "near"]
    nag = [t for t, c in r.spoken if c == "TURN_SIGNAL_MISSING"]
    assert len(near) == 1 and len(nag) == 1
    assert (nag[0] - near[0]) / 1000 - (0.4 + 3.8) >= 2.0
    assert len([1 for t, c in r.spoken if traveled_at(t, kmh) < 400.0]) <= 3


TURN600 = {"maneuvers": [maneuver(0, "RIGHT_TURN", 600.0), FAR_MERGE], "path": COURSE["path"]}


def nears(r) -> list:
    return [t for t, k in r.guidance if k == "near"]


def test_guidance_says_the_near_sentence_once_when_the_input_switches_between_course_and_navi():
    """같은 회전에 코스 선 → 내비, 내비 → 코스 선으로 입력이 바뀌어도 임박 안내는 한 번(GuidanceTest와 같은 장면)."""
    course_then_navi = guide_frames(620.0, 50.0, lambda tr: {"type": "RIGHT", "distanceM": max(600.0 - tr, 0.0)} if tr >= 520 else None)
    assert len(nears(fs.run(TURN600, course_then_navi, guidance=True))) == 1
    navi_then_course = guide_frames(620.0, 30.0, lambda tr: {"type": "RIGHT", "distanceM": 600.0 - tr} if tr < 510 else None)
    assert len(nears(fs.run(TURN600, navi_then_course, guidance=True))) == 1


def test_guidance_a_one_frame_gap_in_the_navi_turn_is_the_same_turn():
    course = {"maneuvers": [], "path": COURSE["path"]}
    frames = guide_frames(620.0, 50.0, lambda tr: {"type": "RIGHT", "distanceM": max(600.0 - tr, 0.0)})
    gap = next(i for i, f in enumerate(frames) if traveled_at(f["t"], 50.0) >= 530)
    frames[gap]["nextTurn"] = None
    r = fs.run(course, frames, guidance=True)
    assert len(nears(r)) == 1
    assert r.spoken_types().count("TURN_SIGNAL_MISSING") <= 1


def test_guidance_while_the_navi_route_is_active_an_empty_turn_keeps_the_navi_input():
    frames = guide_frames(620.0, 50.0)
    for f in frames:
        f["route"] = "ACTIVE"
    assert fs.run(TURN600, frames, guidance=True).guidance == []
    assert len(nears(fs.run(TURN600, guide_frames(620.0, 50.0), guidance=True))) == 1  # 경로 상태를 모르면 코스 선


def test_turn_signal_record_goes_to_the_judged_turn_not_a_nearer_school_zone_point():
    """GuidanceTest와 같은 장면: 보호구역 지점(570m)이 판정 위치에 더 가까워도 기록은 우회전(590m) 지점에 붙는다."""
    course = {"maneuvers": [maneuver(0, "SCHOOL_ZONE", 570.0), maneuver(1, "RIGHT_TURN", 590.0), FAR_MERGE], "path": COURSE["path"]}
    r = fs.run(course, guide_frames(610.0, 30.0))
    judged = [e for e in r.events if e.type in ("TURN_SIGNAL_OK", "TURN_SIGNAL_MISSED")]
    assert [e.maneuver_index for e in judged] == [1]


def test_course_speed_limits_follow_the_app_rule():
    """GuidanceTest와 같은 규칙: 내비 제한속도가 먼저, 없으면 observed만 과속 판정·기록, zone_estimated는 보호구역 안내 문장만, estimated는 판정 없음."""
    def run(source, kmh, navi=None):
        course = {"maneuvers": [FAR_MERGE], "path": COURSE["path"], "distanceM": 5_000,
                  "speedLimits": [{"fromM": 100, "toM": 600, "kmh": 30, "source": source}]}
        frames = [dict(f, speedLimitKmh=navi) for f in guide_frames(650.0, kmh)]
        return fs.run(course, frames)

    observed = run("observed", 50.0)
    assert "SPEEDING" in observed.event_types() and observed.spoken_types().count("SPEED_LIMIT_SUSTAINED") == 1
    zone = run("zone_estimated", 40.0)
    assert zone.spoken_types().count("SCHOOL_ZONE_SPEED") == 1
    assert "SCHOOL_ZONE_SPEEDING" not in zone.event_types() and "SPEEDING" not in zone.event_types()
    estimated = run("estimated", 50.0)
    assert [c for c in estimated.spoken_types() if c not in fs.GUIDANCE] == [] and estimated.event_types() == []
    assert "SPEEDING" not in run("observed", 50.0, navi=60).event_types()
    assert run("something_new", 50.0).event_types() == []  # 모르는 source는 estimated


def test_bad_speed_limits_are_ignored_whole():
    base = {"distanceM": 1_000}
    ok = {"fromM": 0, "toM": 100, "kmh": 30, "source": "observed"}
    assert fs.speed_limit_spans(dict(base, speedLimits=[ok])) == [(0.0, 100.0, 30, "observed")]
    for bad in ([ok, {"fromM": 90, "toM": 200, "kmh": 30}], [{"fromM": 100, "toM": 100, "kmh": 30}], [{"fromM": 0, "toM": 1_200, "kmh": 30}],
                [{"fromM": 0, "toM": 100, "kmh": 9}], [{"fromM": 0, "toM": 100, "kmh": "30"}], [{"fromM": i * 10, "toM": i * 10 + 5, "kmh": 30} for i in range(61)]):
        assert fs.speed_limit_spans(dict(base, distanceM=5_000 if len(bad) > 60 else 1_000, speedLimits=bad)) == []


def test_school_zone_speeding_record_goes_to_the_school_zone_point():
    """GuidanceTest와 같은 장면: 보호구역 과속 기록은 보호구역 지점에, 그 지점이 없으면 가장 가까운 지점에."""
    def record(maneuvers, zone_from=460):
        frames = guide_frames(640.0, 45.0)
        for f in frames:
            f["speedLimitKmh"] = 30
            f["caution"] = [{"type": "SCHOOL_ZONE", "remainM": 0}] if zone_from <= traveled_at(f["t"], 45.0) <= 640 else []
        r = fs.run({"maneuvers": maneuvers, "path": COURSE["path"]}, frames)
        return [e.maneuver_index for e in r.events if e.type == "SCHOOL_ZONE_SPEEDING"]

    assert record([maneuver(0, "SCHOOL_ZONE", 450.0), maneuver(1, "RIGHT_TURN", 600.0), FAR_MERGE]) == [0]  # 입구에서 80m 넘게 떨어져도
    assert record([maneuver(1, "RIGHT_TURN", 600.0), FAR_MERGE], zone_from=560) == [1]  # 보호구역 지점이 없으면 가장 가까운 지점(80m 안)


# --- 코드 리뷰 지적(2026-11) ---


def east(m: float) -> float:
    return 129.0 + m / (M_PER_DEG * 0.819)


def leave_east_frames(along_m: float, kmh_on: float, kmh_off: float, off_m: float = 400.0, first_off_m: float = 0.0) -> list[dict]:
    """코스(북쪽) 위를 along_m까지 kmh_on으로 간 뒤 동쪽으로 off_m을 kmh_off로 벗어난다(first_off_m: 첫 이탈 프레임의 옆 거리, 위치 튐).
    0.25초 틱, 내비 제한속도·주의 지점 없음."""
    frames, t, d = [], 0, 0.0
    while d < along_m:
        d += kmh_on / 3.6 * 0.25
        t += 250
        frames.append({"t": t, "lat": north(min(d, along_m)), "lon": 129.0, "speedLimitKmh": None, "turnSignal": "OFF", "brake": False,
                       "warnings": [], "nextTurn": None, "caution": []})
    e = first_off_m
    while e < off_m:
        e += kmh_off / 3.6 * 0.25
        t += 250
        frames.append({"t": t, "lat": north(along_m), "lon": east(e), "speedLimitKmh": None, "turnSignal": "OFF", "brake": False,
                       "warnings": [], "nextTurn": None, "caution": []})
    return frames


@pytest.mark.parametrize("source", ["observed", "zone_estimated"])
def test_off_course_ignores_the_course_speed_limit_span(source):
    """H1: 코스를 벗어나면 진행 거리가 마지막 값에 멈춰도 그 구간 제한속도를 쓰지 않는다(판정·안내·표지)."""
    course = {"maneuvers": [FAR_MERGE], "path": COURSE["path"], "distanceM": 5_000,
              "speedLimits": [{"fromM": 300, "toM": 900, "kmh": 30, "source": source}]}
    # 선에서 바로 offCourseM 밖으로(위치 튐) 벗어나 그 뒤 시속 50: 코스 위에서는 제한속도 이하였다
    r = fs.run(course, leave_east_frames(310.0, 20.0, 50.0, first_off_m=fs.OFF_COURSE_M + 5))
    assert "SPEEDING" not in r.event_types()
    assert "SPEED_LIMIT_SUSTAINED" not in r.spoken_types() and "SCHOOL_ZONE_SPEED" not in r.spoken_types()


def test_course_line_input_ignores_a_different_navi_route():
    """H2: 내비에 다른 경로가 살아 있어도(ACTIVE, 다른 회전) 코스 선 입력이면 코스 회전으로 안내·판정한다."""
    course = {"maneuvers": [maneuver(0, "RIGHT_TURN", 400.0), FAR_MERGE], "path": COURSE["path"]}
    frames = guide_frames(440.0, 50.0, lambda d: {"type": "LEFT", "distanceM": max(500.0 - d, 0.0)})
    for f in frames:
        f["route"] = "ACTIVE"
    navi = fs.run(course, frames)
    line = fs.run(course, frames, guidance_input="COURSE_LINE")
    assert [e.maneuver_index for e in line.events if e.type == "TURN_SIGNAL_MISSED"] == [0]
    t_near = nears(line)[0]
    assert 130 <= 400 - traveled_at(t_near, 50.0) <= 145  # 코스 회전(400m) 기준
    assert 130 <= 500 - traveled_at(nears(navi)[0], 50.0) <= 145  # 내비 입력이면 예전대로 내비 회전 기준


def test_course_line_input_keeps_only_inside_zone_cautions():
    """H2: 코스 선 입력에서 내비 주의 지점은 지금 구역 안(remainM ≤ 0)만 쓴다. 앞쪽 거리는 내비 경로를 따라 잰 값이라 코스와 다를 수 있다."""
    frames = guide_frames(300.0, 30.0)
    for f in frames:
        f["caution"] = [{"type": "SCHOOL_ZONE", "remainM": 200}]
    on = fs.DEFAULT_ENABLED | {"SCHOOL_ZONE_AHEAD"}
    assert "SCHOOL_ZONE_AHEAD" in fs.run(TURN600, frames, on).spoken_types()
    assert "SCHOOL_ZONE_AHEAD" not in fs.run(TURN600, frames, on, guidance_input="COURSE_LINE").spoken_types()


def test_turn_signal_record_goes_to_the_judged_turn_not_the_one_just_passed():
    """같은 종류 회전 둘이 60m 간격이면 두 번째 판정(40m 전) 위치가 첫 회전에 더 가깝다. 기록은 판정한 회전에 붙는다(코스 선·내비 입력 모두)."""
    course = {"maneuvers": [maneuver(0, "RIGHT_TURN", 400.0), maneuver(1, "RIGHT_TURN", 460.0), FAR_MERGE], "path": COURSE["path"]}

    def navi(d):
        return {"type": "RIGHT", "distanceM": (400.0 if d < 400.0 else 460.0) - d}

    for frames in (guide_frames(480.0, 30.0), guide_frames(480.0, 30.0, navi)):
        for guidance in (True, False):
            r = fs.run(course, frames, guidance=guidance)
            assert [e.maneuver_index for e in r.events if e.type.startswith("TURN_SIGNAL")] == [0, 1]


def test_school_zone_speeding_far_after_the_zone_entry_falls_back_to_the_nearest_point():
    """M3: 보호구역 지점 뒤 SCHOOL_ZONE_ATTACH_M 안에서만 그 지점에 붙인다. 멀면 기존 규칙(가장 가까운 지점, 80m)."""
    frames = guide_frames(960.0, 45.0)
    for f in frames:
        f["speedLimitKmh"] = 30
        f["caution"] = [{"type": "SCHOOL_ZONE", "remainM": 0}] if 860 <= traveled_at(f["t"], 45.0) <= 960 else []
    r = fs.run({"maneuvers": [maneuver(0, "SCHOOL_ZONE", 100.0), maneuver(1, "RIGHT_TURN", 900.0), FAR_MERGE], "path": COURSE["path"]}, frames)
    assert [e.maneuver_index for e in r.events if e.type == "SCHOOL_ZONE_SPEEDING"] == [1]


def test_navi_match_is_remembered_per_turn_for_the_chain():
    """M1: 임박 안내 틱에 내비 거리가 잠깐 어긋나도(맞춤 실패) 그 회전에서 한 번 맞은 결과를 쓴다: 이어지는 회전을 한 문장으로 묶는다."""
    course = {"maneuvers": [maneuver(0, "RIGHT_TURN", 400.0), maneuver(1, "RIGHT_TURN", 480.0), FAR_MERGE], "path": COURSE["path"]}

    def drift(d):  # 150~250m에서 0→45m로 늘었다가 340m 뒤로 사라진다(틱당 25m 안이라 같은 회전 id)
        return 0.0 if d < 150 or d > 345 else min(45.0, (d - 150) * 0.45)

    def navi(d):
        target = 400.0 if d < 400.0 else 480.0
        return {"type": "RIGHT", "distanceM": target - d + (drift(d) if target == 400.0 else 0.0)}

    r = fs.run(course, guide_frames(500.0, 50.0, navi), guidance=True)
    assert len(nears(r)) == 1


def test_course_line_key_survives_a_switch_to_an_unmatched_navi_turn():
    """M2: 코스 선 입력으로 임박 안내를 한 회전이 같은 회전 id로 내비 입력이 되고 맞춤에 실패해도 다시 안내하지 않는다."""
    frames = guide_frames(620.0, 50.0, lambda tr: {"type": "RIGHT", "distanceM": 600.0 - tr - 45.0} if tr >= 515 else None)
    assert len(nears(fs.run(TURN600, frames, guidance=True))) == 1


# --- 깜빡이 연속 OK 뒤 임박 문장의 깜빡이 말 생략(앱 GuidanceTest와 같은 장면) ---

FOUR_RIGHTS = [400.0, 800.0, 1_200.0, 1_600.0]
FOUR_RIGHTS_COURSE = {"maneuvers": [maneuver(i, "RIGHT_TURN", at) for i, at in enumerate(FOUR_RIGHTS)] + [FAR_MERGE], "path": COURSE["path"]}


def four_rights(missed: set[int]) -> fs.Result:
    """우회전마다 60m 전에 켜고 지난 뒤 10m에서 끈다. missed 번째 회전은 끝까지 안 켠다. 40km/h."""
    frames = guide_frames(1_620.0, 40.0)
    for f in frames:
        tr = traveled_at(f["t"], 40.0)
        k = next((i for i, at in enumerate(FOUR_RIGHTS) if tr < at + 10), None)
        f["turnSignal"] = "RIGHT" if k is not None and k not in missed and FOUR_RIGHTS[k] - tr <= 60 else "OFF"
    return fs.run(FOUR_RIGHTS_COURSE, frames, guidance=True)


def signal_records(r) -> list[str]:
    return [t for t in r.event_types() if t.startswith("TURN_SIGNAL")]


def test_after_two_turns_signalled_in_time_the_next_near_sentence_drops_the_advice():
    r = four_rights(missed=set())
    assert signal_records(r) == ["TURN_SIGNAL_OK"] * 4
    # 임박 문장마다 "깜빡이를 켜 주세요"를 붙였나: OK 2번 뒤(3·4번째)는 없다
    assert [s for _, s in r.near_signal] == [True, True, False, False]
    assert "TURN_SIGNAL_MISSING" not in r.spoken_types()


def test_a_quiet_turn_left_unsignalled_still_gets_the_reminder_and_the_next_turn_gets_the_advice_back():
    r = four_rights(missed={2})
    assert signal_records(r) == ["TURN_SIGNAL_OK", "TURN_SIGNAL_OK", "TURN_SIGNAL_MISSED", "TURN_SIGNAL_OK"]
    assert [s for _, s in r.near_signal] == [True, True, False, True]  # 놓친 뒤 다음 회전은 다시 붙인다
    quiet_t = r.near_signal[2][0]
    # 깜빡이 말을 뺀 회전에서도 안 켠 채 다가가면 바로 다음 문장이 재안내(회전 전)
    after = [(t, c) for t, c in r.spoken if t > quiet_t]
    assert after[0][1] == "TURN_SIGNAL_MISSING"
    assert traveled_at(after[0][0], 40.0) < FOUR_RIGHTS[2]


def test_the_ok_streak_counts_only_turns_in_a_row():
    r = four_rights(missed={1})
    assert [s for _, s in r.near_signal] == [True, True, True, True]
