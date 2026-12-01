"""시설 앞 감속 판정기(feedback_sim.FacilityPassJudge) 단위 시험. 앱 FacilityPassJudgeTest와 같은 장면이다.
북쪽으로 곧게 가는 길에서 진행 거리 = 북쪽 거리. 내비 목록은 1초(4틱)에 한 번 바뀌고 남은 거리는 정수 m다."""

import feedback_sim
from feedback_sim import FacilityPassJudge, dist

START = (35.2300, 129.0840)
M_PER_DEG_LAT = dist(START, (START[0] + 1.0, START[1]))


def north(m):
    return (START[0] + m / M_PER_DEG_LAT, START[1])


def bump(m, kind="SPEED_BUMP"):
    return (kind, north(m), m)


def navi_bump(at, cid="b", from_m=None, until_m=None):
    return {"at": at, "id": cid, "from": at - 300 if from_m is None else from_m, "until": at + 30 if until_m is None else until_m}


def drive(judge, to_m, speed_at, navi=(), on_course_at=lambda m: True):
    out, m, now, tick, cautions = [], 0.0, 0, 0, []
    while m <= to_m:
        if tick % 4 == 0:
            cautions = [{"type": "SPEED_BUMP", "remainM": int(b["at"] - m), **({"id": b["id"]} if b["id"] else {})}
                        for b in navi if b["from"] <= m <= b["until"]]
        kmh = speed_at(m)
        out += judge.update(now, north(m), m, on_course_at(m), kmh, cautions)
        m += (kmh if kmh is not None else 30.0) / 3.6 * 0.25
        now += 250
        tick += 1
    return out


def drive_one_hz(judge, to_m, kmh, navi=()):
    out, m, now, tick, cautions = [], 0.0, 0, 0, []
    while m <= to_m:
        if tick % 4 == 0:
            if tick > 0:
                m += kmh / 3.6
            cautions = [{"type": "SPEED_BUMP", "remainM": int(b["at"] - m), "id": b["id"]} for b in navi if b["from"] <= m <= b["until"]]
        out += judge.update(now, north(m), m, True, kmh, cautions)
        now += 250
        tick += 1
    return out


def test_course_and_navi_basics():
    slow = drive(FacilityPassJudge([bump(100.0)]), 200.0, lambda m: 25.0 if 80 <= m <= 115 else 45.0)
    assert [(p.kind, p.source, p.slowed) for p in slow] == [("SPEED_BUMP", "COURSE", True)]
    both = drive(FacilityPassJudge([bump(200.0)]), 400.0, lambda m: 20.0 if 180 <= m <= 220 else 40.0, navi=[navi_bump(203.0)])
    assert [p.source for p in both] == ["NAVI"]


def test_h1_distinct_course_facilities_close_together_are_all_judged():
    assert len(drive(FacilityPassJudge([bump(100.0), bump(125.0)]), 250.0, lambda m: 25.0)) == 2
    kinds = [p.kind for p in drive(FacilityPassJudge([bump(100.0), bump(120.0, "RAISED_CROSSING")]), 250.0, lambda m: 25.0)]
    assert kinds == ["SPEED_BUMP", "RAISED_CROSSING"]


def test_h2_course_bump_and_a_different_navi_bump_are_both_judged():
    judged = drive(FacilityPassJudge([bump(100.0)]), 300.0, lambda m: 25.0, navi=[navi_bump(120.0)])
    assert [(p.source, round(p.speed_kmh)) for p in judged] == [("COURSE", 25), ("NAVI", 25)]


def test_h2_paired_navi_without_speed_keeps_the_course_result():
    judged = drive(FacilityPassJudge([bump(100.0)]), 300.0, lambda m: None if 101.0 < m < 130.0 else 25.0, navi=[navi_bump(112.0)])
    assert [p.source for p in judged] == ["COURSE"]


def test_m3_one_hz_positions_at_60_kmh_judge_every_bump():
    judged = drive_one_hz(FacilityPassJudge([bump(m) for m in (100.0, 311.0, 511.0, 711.0, 911.0)]), 1000.0, 60.0)
    assert len(judged) == 5 and not any(p.slowed for p in judged)
    navi = drive_one_hz(FacilityPassJudge([]), 600.0, 60.0, navi=[navi_bump(311.0, until_m=600.0)])
    assert len(navi) == 1 and not navi[0].slowed


def test_m3_step_over_the_window_uses_both_ticks_and_a_long_gap_is_not_judged():
    j = FacilityPassJudge([bump(100.0)])
    out = j.update(0, north(80.0), 80.0, True, 50.0, []) + j.update(1000, north(120.0), 120.0, True, 40.0, [])
    assert [p.speed_kmh for p in out] == [50.0] and not out[0].slowed
    j = FacilityPassJudge([bump(100.0)])
    assert j.update(0, north(80.0), 80.0, True, 30.0, []) + j.update(250, north(140.0), 140.0, True, 30.0, []) == []


def test_l4_navi_paired_with_a_raised_crossing_uses_its_kind_and_threshold():
    judged = drive(FacilityPassJudge([bump(200.0, "RAISED_CROSSING")]), 400.0, lambda m: 25.0, navi=[navi_bump(203.0)])
    assert [(p.source, p.kind, p.slowed) for p in judged] == [("NAVI", "RAISED_CROSSING", False)]


def test_judgements_are_numbered_in_order():
    judged = drive(FacilityPassJudge([bump(100.0), bump(125.0)]), 250.0, lambda m: 25.0)
    assert [p.seq for p in judged] == [0, 1]
    assert all(p.limit_kmh == int(feedback_sim.FACILITY_BUMP_SLOW_KMH) for p in judged)


def test_a1_held_course_result_is_recorded_when_the_drive_ends():
    j = FacilityPassJudge([bump(100.0)])
    assert drive(j, 110.0, lambda m: 20.0, navi=[navi_bump(112.0)]) == []
    end = j.finish()
    assert [(p.source, p.slowed) for p in end] == [("COURSE", True)]
    assert j.finish() == []


def test_a1_held_course_result_is_recorded_once_the_paired_navi_is_pair_m_past():
    j = FacilityPassJudge([bump(100.0)])
    out, m, now, tick, cautions = [], 0.0, 0, 0, []
    while m <= 300.0:
        if tick % 4 == 0 and m >= 50.0:
            remain = int(112.0 - m) if m < 100.0 else 12
            cautions = [{"type": "SPEED_BUMP", "remainM": remain, "id": "stuck"}] + ([{"type": "OTHER", "remainM": 500}] if tick % 8 == 0 else [])
        out += [(m, p) for p in j.update(now, north(m), m, True, 20.0, cautions)]
        m += 20.0 / 3.6 * 0.25
        now += 250
        tick += 1
    assert [p.source for _, p in out] == ["COURSE"]
    assert 115.0 <= out[0][0] <= 130.0
    assert j.finish() == []


def test_a1_simulator_run_flushes_held_results_at_the_end():
    course = {"distanceM": 120, "path": [list(north(0.0)), list(north(120.0))], "maneuvers": [],
              "facilities": {"speedBumps": [{"lat": north(100.0)[0], "lon": north(100.0)[1], "alongM": 100}]}}
    frames, m, t = [], 0.0, 0
    while m <= 110.0:
        lat, lon = north(m)
        frames.append({"t": t, "lat": lat, "lon": lon, "heading": 0.0, "speedLimitKmh": None, "turnSignal": "OFF", "brake": False,
                       "warnings": [], "nextTurn": None, "caution": [{"type": "SPEED_BUMP", "remainM": int(112.0 - m), "id": "a"}]})
        m += 20.0 / 3.6 * 0.5
        t += 500
    r = feedback_sim.run(course, frames)
    assert [(p.source, p.kind) for _, p in r.facility_passes] == [("COURSE", "SPEED_BUMP")]


# --- 독립 리뷰 M2: 정차 중 위치 떨림은 시설을 "지나게" 하지 않는다(앱 FacilityPassJudgeTest와 같은 장면) ---

M_PER_DEG_LON = dist(START, (START[0], START[1] + 1.0))


def stop_and_go(judge, stop_at, stop_s, kmh_stopped, bump_at, on_course=True):
    """북쪽으로 시속 30으로 stop_at까지 → stop_s초 정차(위치가 동서로 ±1m 떨림, 평활 속도 kmh_stopped) → 시속 20으로 bump_at+60까지.
    내비 과속방지턱(id "b")은 bump_at에 있고 목록은 1초에 한 번 온다. 정차 중 남은 거리는 그대로다. 돌려주는 값: [(시각, 진행 m, 판정)]."""
    out, m, now, tick, cautions = [], 0.0, 0, 0, []

    def step(kmh, east):
        nonlocal now, tick, cautions
        if tick % 4 == 0:
            cautions = [{"type": "SPEED_BUMP", "remainM": int(bump_at - m), "id": "b"}] if m <= bump_at + 30 else []
        pos = (START[0] + m / M_PER_DEG_LAT, START[1] + east / M_PER_DEG_LON)
        out.extend((now, m, p) for p in judge.update(now, pos, m, on_course, kmh, cautions))
        now += 250
        tick += 1

    while m < stop_at:
        step(30.0, 0.0)
        m += 30.0 / 3.6 * 0.25
    stopped_at = now
    for i in range(stop_s * 4):
        step(kmh_stopped, 1.0 if (i // 4) % 2 else -1.0)  # 1초마다 반대편으로 1m
    resumed_at = now
    while m <= bump_at + 60:
        step(20.0, 0.0)
        m += 20.0 / 3.6 * 0.25
    return out, stopped_at, resumed_at


def test_m2_jitter_while_stopped_does_not_pass_a_navi_bump():
    """턱 30m 앞 정차, 위치 ±1m 떨림(평활 속도 0): 정차 중에는 판정이 없고, 다시 출발해 지날 때 한 번 판정한다."""
    out, stopped_at, resumed_at = stop_and_go(FacilityPassJudge([]), 100.0, 60, 0.0, 130.0)
    assert all(t >= resumed_at for t, _, _ in out), [(t, p) for t, _, p in out]
    assert [(p.source, p.speed_kmh, p.slowed) for _, _, p in out] == [("NAVI", 20.0, True)]
    assert 125.0 <= out[0][1] <= 140.0


def test_m2_paired_navi_bump_follows_course_progress_even_without_speed():
    """코스 과속방지턱과 짝지은 내비 지점은 코스 진행 거리로 다시 맞춘다: 속도를 모르는 정차 떨림에도 일찍 지나지 않고 내비로 판정한다."""
    out, _, resumed_at = stop_and_go(FacilityPassJudge([bump(130.0)]), 100.0, 60, None, 130.0)
    assert all(t >= resumed_at for t, _, _ in out)
    assert [p.source for _, _, p in out] == ["NAVI"]
