"""시설 앞 감속(복기 코칭)이 앱 FacilityPassJudge와 시뮬레이터 FacilityPassJudge에서 같은지: 시험 전용 자산
(tarang-android/app/src/test/resources/facility, scripts/build_facility_fixture.py가 만든다)의 기대 파일을 두 쪽이 같이 본다."""

import json
from pathlib import Path

import feedback_sim

FIXTURE = Path(__file__).resolve().parents[2] / "tarang-android" / "app" / "src" / "test" / "resources" / "facility"


def test_simulator_matches_the_shared_facility_expectation():
    expected = json.loads((FIXTURE / "facility_replay.expected.json").read_text())
    course = json.loads((FIXTURE / expected["course"]).read_text())["courses"][0]
    frames = json.loads((FIXTURE / expected["replay"]).read_text())["frames"]
    r = feedback_sim.run(course, frames)
    assert [[t, p.seq, p.kind, p.source, p.slowed, round(p.speed_kmh, 1), p.limit_kmh] for t, p in r.facility_passes] == expected["facilityPasses"]
    # 시설 판정은 기록만 하고 말하지 않으며 다른 기록을 바꾸지 않는다(원본 하이라이트와 같은 발화·기록).
    base = json.loads((FIXTURE.parents[2] / "main" / "assets" / "replay" / "demo_pt_highlight.json").read_text())
    plain = feedback_sim.run({**course, "facilities": None}, base["frames"])
    assert r.spoken == plain.spoken
    assert [(e.t, e.type) for e in r.events] == [(e.t, e.type) for e in plain.events]


def test_facilities_validation_matches_the_app():
    course = {"distanceM": 1000, "facilities": {
        "speedBumps": [{"lat": 35.23, "lon": 129.08, "alongM": 30}, {"lat": 35.23, "lon": 129.08, "alongM": 10}],  # 역순: 이 종류만 버림
        "speedCameras": [{"lat": 35.23, "lon": 129.08, "alongM": 5, "speedLimitKmh": 30}],
        "unsignalizedCrossings": [{"lat": 35.23, "lon": 129.08, "alongM": 20, "raised": True}, {"lat": 35.23, "lon": 129.08, "alongM": 40, "raised": "true"}],
    }}
    assert [(k, a) for k, _, a in feedback_sim.facilities(course)] == [("RAISED_CROSSING", 20.0), ("UNSIGNALIZED_CROSSING", 40.0)]
    assert feedback_sim.facilities({"distanceM": 1000, "facilities": {"speedBumps": [{"lat": 35.23, "lon": 129.08, "alongM": "10"}]}}) == []
    assert feedback_sim.facilities({"distanceM": 1000, "facilities": {"speedBumps": [{"lat": 35.23, "lon": 129.08, "alongM": 1101}]}}) == []
    assert feedback_sim.facilities({"distanceM": 1000}) == []


def test_bundled_demo_replays_judge_no_facility():
    """번들 시연 5개는 시설 판정이 0건이라 시연 복기가 바뀌지 않는다(s1006은 단속 카메라뿐, 로그에 내비 과속방지턱 없음)."""
    from test_replays import REPLAYS, simulate

    for name in REPLAYS:
        assert simulate(name).facility_passes == [], name
