"""장소 연습 세션(앱 FeedbackEngine의 course.area 분기)이 시뮬레이터와 같은지: 시험 전용 자산
(tarang-android/app/src/test/resources/place, scripts/build_place_fixture.py가 만든다)의 기대 파일을 두 쪽이 같이 본다."""

import json
from pathlib import Path

import feedback_sim

FIXTURE = Path(__file__).resolve().parents[2] / "tarang-android" / "app" / "src" / "test" / "resources" / "place"
COURSE = {"id": "P-fixture", "level": 1, "distanceM": 0, "path": [], "maneuvers": []}


def _load():
    expected = json.loads((FIXTURE / "place_replay.expected.json").read_text())
    frames = json.loads((FIXTURE / expected["replay"]).read_text())["frames"]
    return expected, frames


def test_simulator_matches_the_shared_place_expectation():
    expected, frames = _load()
    r = feedback_sim.run(COURSE, frames, guidance_input="COURSE_LINE", area=expected["area"])
    assert [[e.t, e.type] for e in r.events] == expected["events"]
    assert [[t, c] for t, c in r.spoken] == expected["spoken"]
    assert [[t, o] for t, o in r.outside] == expected["outside"]
    # 경로가 없어 회전·코스 이탈 기록이 없다. 급제동은 그대로 센다.
    assert {e.type for e in r.events} <= {"PLACE_SPEEDING", "HARD_BRAKE"}  # 권장 상한 초과는 제한속도 초과(SPEEDING)가 아니다
    assert r.guidance == [(t, "place_left") for t, c in r.spoken if c == "ROUTE_GUIDANCE"]


def test_road_speed_limit_is_not_used_inside_a_place():
    """같은 로그를 장소 없이 돌리면 내비 제한속도 50(+10)으로는 과속이 없다: 과속 기록은 장소 상한에서만 나온다."""
    _, frames = _load()
    plain = feedback_sim.run(COURSE, frames, guidance_input="COURSE_LINE")
    assert "SPEEDING" not in plain.event_types()
    assert plain.outside == []


def test_home_complex_uses_the_higher_cap():
    expected, frames = _load()
    lot = feedback_sim.run(COURSE, frames, guidance_input="COURSE_LINE", area=expected["area"])
    home = feedback_sim.run(COURSE, frames, guidance_input="COURSE_LINE", area={**expected["area"], "kind": "HOME_COMPLEX"})
    # 단지 기준은 20+3=23: 시속 18·20 구간은 아래이고, 25 구간은 6초라 평활 속도가 23을 5초 넘지 못해 과속이 없다.
    assert lot.event_types().count("PLACE_SPEEDING") > home.event_types().count("PLACE_SPEEDING") == 0
    assert home.outside == lot.outside


def _in_out_frames(xs, area_r=50.0):
    m = 1 / (111_320.0 * 0.8168)  # 북위 35.23도 경도 1m

    def frame(t, east_m):
        return {"t": t, "lat": 35.23, "lon": 129.08 + east_m * m, "heading": 90.0, "speedLimitKmh": None, "turnSignal": "OFF",
                "brake": False, "warnings": [], "nextTurn": None, "caution": []}

    area = {"lat": 35.23, "lon": 129.08, "radiusM": area_r, "kind": "PARKING_LOT"}
    return area, [frame(i * 500, x) for i, x in enumerate(xs)]


def test_leaving_is_said_at_most_twice_a_minute_apart():
    """장소 밖 음성은 세션당 2번까지, 60초 간격. 화면 상태(outside)는 나갈 때마다 바뀐다. 종료는 하지 않는다(finished_at 없음)."""
    # 0.5초 간격: 안 2초 → (밖 15초 → 안 5초) 여섯 번 = 약 2분 반
    xs = [0] * 4 + ([80] * 30 + [0] * 10) * 6
    area, frames = _in_out_frames(xs)
    r = feedback_sim.run(COURSE, frames, guidance_input="COURSE_LINE", area=area)
    said = [t for t, c in r.spoken if c == "ROUTE_GUIDANCE"]
    assert len(said) == feedback_sim.PLACE_LEAVE_VOICE_MAX == 2
    assert said[1] - said[0] >= feedback_sim.PLACE_LEAVE_VOICE_COOLDOWN_MS == 60_000
    assert [o for _, o in r.outside] == [True, False] * 6
    assert r.finished_at is None


def test_underground_lot_does_not_say_leaving():
    """지하 주차장은 위치가 튀어 장소 밖 음성을 끈다(화면 상태는 그대로)."""
    xs = [0] * 4 + [80] * 30 + [0] * 10
    area, frames = _in_out_frames(xs)
    r = feedback_sim.run(COURSE, frames, guidance_input="COURSE_LINE", area={**area, "underground": True})
    assert "ROUTE_GUIDANCE" not in r.spoken_types()
    assert [o for _, o in r.outside] == [True, False]


def test_place_constants_match_the_app_config():
    import re

    from test_replays import KOTLIN_CONFIG

    values = {m[1]: float(m[2].replace("_", "")) for m in re.finditer(r"val (\w+): (?:Double|Long|Int) = ([\d_.]+)", KOTLIN_CONFIG.read_text())}
    assert values["placeLotSpeedCapKmh"] == feedback_sim.PLACE_LOT_CAP_KMH
    assert values["placeComplexSpeedCapKmh"] == feedback_sim.PLACE_COMPLEX_CAP_KMH
    assert values["placeLeaveSustainMs"] == feedback_sim.PLACE_LEAVE_SUSTAIN_MS
    assert values["placeSpeedSlackKmh"] == feedback_sim.PLACE_SPEED_SLACK_KMH
    assert values["placeLeaveVoiceMax"] == feedback_sim.PLACE_LEAVE_VOICE_MAX
    assert values["placeLeaveVoiceCooldownMs"] == feedback_sim.PLACE_LEAVE_VOICE_COOLDOWN_MS


# --- 주차 연습(앱 ParkingCoach, ARCHITECTURE.md 5장 "주차 연습") ---

def _parking():
    expected = json.loads((FIXTURE / "place_parking_replay.expected.json").read_text())
    log = json.loads((FIXTURE / expected["replay"]).read_text())
    course = {"id": log["courseId"], "level": 1, "distanceM": 0, "path": [], "maneuvers": []}
    return expected, log, course


def test_simulator_matches_the_shared_parking_expectation():
    expected, log, course = _parking()
    r = feedback_sim.run(course, log["frames"], guidance_input="COURSE_LINE", area=expected["area"], parking=expected["parking"],
                         steering_max=log["steeringMaxDeg"])
    assert [[t, *k] for t, k in r.parking] == expected["said"]
    assert [[t, c] for t, c in r.spoken] == expected["spoken"]
    assert [[e.t, e.type] for e in r.events] == expected["events"]
    assert r.parking_result == expected["result"]


def test_parking_step_lines_come_only_while_stopped():
    """단계 문장(열쇠 step·intro·retry·done)은 브레이크를 밟고 있거나 P일 때만, 교정(wrong·stop·center·wheels)만 움직이며 나온다."""
    expected, log, _ = _parking()
    by_t = {f["t"]: f for f in log["frames"]}
    for t, kind, *_ in expected["said"]:
        f = by_t[t]
        if kind in ("step", "intro", "retry", "done", "done_center"):
            assert f["brake"] is True or f["gear"] == "P", (t, kind)
    assert any(k == "wrong" for _, k, *_ in expected["said"])


def test_old_logs_without_gear_do_not_run_the_parking_coach():
    """기어·조향이 없는 로그(옛 시연 로그)는 주차 안내가 없다."""
    expected, log, course = _parking()
    frames = [{k: v for k, v in f.items() if k not in ("gear", "steeringDeg")} for f in log["frames"]]
    r = feedback_sim.run(course, frames, guidance_input="COURSE_LINE", area=expected["area"], parking=expected["parking"])
    assert r.parking == []
    assert "PARKING_GUIDANCE" not in r.spoken_types()


def test_parking_constants_match_the_app_config():
    import re

    from test_replays import KOTLIN_CONFIG

    values = {m[1]: float(m[2].replace("_", "")) for m in re.finditer(r"val (\w+): (?:Double|Long|Int) = ([\d_.]+)", KOTLIN_CONFIG.read_text())}
    pairs = {
        "parkingSteerMaxDefaultDeg": "PARKING_STEER_MAX_DEFAULT_DEG", "parkingCenterDeg": "PARKING_CENTER_DEG",
        "parkingFullRatio": "PARKING_FULL_RATIO", "parkingTurnedRatio": "PARKING_TURNED_RATIO", "parkingSideDeg": "PARKING_SIDE_DEG",
        "parkingMovingMs": "PARKING_MOVING_MS", "parkingStoppedMs": "PARKING_STOPPED_MS", "parkingStopSteerDeg": "PARKING_STOP_STEER_DEG",
        "parkingStopSteerWindowMs": "PARKING_STOP_STEER_WINDOW_MS", "parkingWrongWayMs": "PARKING_WRONG_WAY_MS",
        "parkingStillMps": "PARKING_STILL_MPS", "parkingSettledFallbackMs": "PARKING_SETTLED_FALLBACK_MS", "parkingOffCenterDeg": "PARKING_OFF_CENTER_DEG",
        "parkingOffCenterMs": "PARKING_OFF_CENTER_MS", "parkingAlignFromDeg": "PARKING_ALIGN_FROM_DEG",
        "parkingIntroSessions": "PARKING_INTRO_SESSIONS", "parkingMaxRepeats": "PARKING_MAX_REPEATS",
        "parkingCorrectionStaleMs": "PARKING_CORRECTION_STALE_MS",
    }
    for kt, py in pairs.items():
        assert values[kt] == float(getattr(feedback_sim, py)), (kt, py)


def test_simulator_matches_the_shared_parking_scenes():
    """점검에서 나온 경계 장면(나눠 밟기·원페달·오토홀드·신호 끊김·뒤로 출차·범위 밖 한계)을 앱 ParkingFixtureTest와 함께 본다."""
    data = json.loads((FIXTURE / "place_parking_scenes.expected.json").read_text())
    for sc in data["scenes"]:
        p = sc["parking"]
        course = {"id": f"P-fixture~park-{p['maneuver']}-{p['side']}", "level": 1, "distanceM": 0, "path": [], "maneuvers": []}
        m = sc["steeringMaxDeg"]
        r = feedback_sim.run(course, sc["frames"], guidance_input="COURSE_LINE", area=data["area"], parking=p,
                             steering_max=m if 10.0 <= m <= 60.0 else None)
        assert [[t, *k] for t, k in r.parking] == sc["said"], sc["name"]
        assert r.parking_result == sc["result"], sc["name"]
    by = {sc["name"]: sc for sc in data["scenes"]}
    # 차속이 있으면 나눠 밟기(1초)는 멈춤이 아니고, 없으면 1.5초 이상 밟아야 단계를 넘긴다.
    assert [k for _, *k in by["split_brake_with_speed"]["said"]][-1] == ["step", "ALIGN"]
    # 오토홀드(브레이크 뗐지만 속도 0)에서는 반대로 돌려도 교정하지 않고, 실제로 구르면 교정한다.
    assert [t for t, *k in by["auto_hold"]["said"] if k[0] == "wrong"] == [8500]
    assert by["signal_gaps"]["result"]["signalLost"] is True
    assert ["step", "TURN_OUT"] in [k for _, *k in by["exit_reverse_right"]["said"]]
    assert all(k[0] != "stop" for sc in data["scenes"] for _, *k in sc["said"])


def test_place_speed_advice_is_said_once_per_session():
    expected, frames = _load()
    r = feedback_sim.run(COURSE, frames, guidance_input="COURSE_LINE", area=expected["area"])
    assert r.spoken_types().count("SPEED_LIMIT_SUSTAINED") == 1
    assert r.event_types().count("PLACE_SPEEDING") >= 2


# --- 손으로 쓴 불변식(기대 파일 값과 별개): 두 구현에 같은 설계 결함이 있으면 기대 파일 맞춤만으로는 못 잡는다 ---

STEP_KEYS = ("step", "intro", "retry", "done", "done_center")
CONTINUOUS = ("continuous_reverse_bay_right", "continuous_forward_bay_left", "continuous_parallel_right",
              "continuous_exit_forward_left", "continuous_exit_reverse_right", "continuous_exit_parallel_left")


def _scenes():
    data = json.loads((FIXTURE / "place_parking_scenes.expected.json").read_text())
    return data, {sc["name"]: sc for sc in data["scenes"]}


def _rerun(data, sc):
    """기대 파일이 아니라 지금 시뮬레이터로 장면을 돌린다(불변식은 구현을 본다)."""
    p = sc["parking"]
    course = {"id": f"P-fixture~park-{p['maneuver']}-{p['side']}", "level": 1, "distanceM": 0, "path": [], "maneuvers": []}
    m = sc["steeringMaxDeg"]
    return feedback_sim.run(course, sc["frames"], guidance_input="COURSE_LINE", area=data["area"], parking=p,
                            steering_max=m if 10.0 <= m <= 60.0 else None)


def test_continuous_correct_parking_has_no_correction_and_completes():
    """멈추지 않고 이어서 한 올바른 조작(종류 6개): 반대 조향 교정·세기가 없고, 끝까지 가고, 같은 단계 문장을 되풀이하지 않는다."""
    data, by = _scenes()
    assert {by[n]["parking"]["maneuver"] for n in CONTINUOUS} == {
        "REVERSE_BAY", "FORWARD_BAY", "PARALLEL", "EXIT_FORWARD", "EXIT_REVERSE", "EXIT_PARALLEL"}
    for name in CONTINUOUS:
        r = _rerun(data, by[name])
        keys = [k for _, k in r.parking]
        assert all(k[0] != "wrong" for k in keys), (name, keys)
        assert r.parking_result["wrongWay"] == 0, name
        assert r.parking_result["completed"] is True, (name, keys)
        assert r.parking_result["signalLost"] is False, name
        steps = [k for k in keys if k[0] == "step"]
        assert len(steps) == len(set(steps)), (name, keys)


def test_step_lines_only_while_the_car_stands():
    """모든 장면: 단계 문장은 차속이 있으면 |v| < 0.3m/s, 없으면 브레이크나 P·N일 때만 나온다(N단에서 굴러가는 중은 멈춤이 아니다)."""
    data, by = _scenes()
    for sc in data["scenes"]:
        r = _rerun(data, sc)
        frames = {f["t"]: f for f in sc["frames"]}
        for t, k in r.parking:
            if k[0] not in STEP_KEYS:
                continue
            f = frames[t]
            if "speedMps" in f:
                assert abs(f["speedMps"]) < feedback_sim.PARKING_STILL_MPS or f.get("gear") == "P", (sc["name"], t, k)
            else:
                assert f["brake"] is True or f.get("gear") in ("P", "N"), (sc["name"], t, k)
    assert any(f.get("gear") == "N" and f.get("speedMps", 0) > 0.3 for f in by["neutral_rolling_with_speed"]["frames"])


def test_dropped_correction_is_retried_once_while_it_still_holds():
    """말하는 중이라 1.5초 뒤 버려진 반대 조향 교정은 조건이 이어지면 한 번 다시 건다: 말이 끝난 뒤 정확히 한 번."""
    data, by = _scenes()
    sc = by["wrong_while_speaking"]
    r = _rerun(data, sc)
    speaking_end = max(f["t"] for f in sc["frames"] if f.get("speaking")) + 500
    wrong = [t for t, k in r.parking if k[0] == "wrong"]
    assert len(wrong) == 1 and wrong[0] >= speaking_end, wrong
    assert r.parking_result["wrongWay"] == 1


def test_reverse_corrections_are_off_by_default():
    """실차 확인 전 기본: R단에서는 교정(반대예요·핸들 가운데로·바퀴 정렬)을 말하지 않는다. 반대 조향은 복기에 센다."""
    data, by = _scenes()
    sc = by["reverse_corrections_off"]
    assert sc["parking"]["reverseCorrections"] is False
    r = _rerun(data, sc)
    frames = {f["t"]: f for f in sc["frames"]}
    assert all(not (k[0] in ("wrong", "center", "wheels") and frames[t].get("gear") == "R") for t, k in r.parking)
    assert r.parking_result["wrongWay"] == 1
    # 같은 프레임에 교정을 켜면 말한다(끈 것이 교정 규칙 자체를 바꾸지 않는다).
    on = _rerun(data, {**sc, "parking": {**sc["parking"], "reverseCorrections": True}})
    assert [k for _, k in on.parking if k[0] == "wrong"] == [("wrong", "RIGHT")]
    assert feedback_sim.PARKING_REVERSE_CORRECTIONS_DEFAULT is False
    from test_replays import KOTLIN_CONFIG

    assert "val parkingReverseCorrections: Boolean = false," in KOTLIN_CONFIG.read_text()
