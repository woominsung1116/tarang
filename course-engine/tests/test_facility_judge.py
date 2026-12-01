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
