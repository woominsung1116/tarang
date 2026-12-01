"""장소 연습 세션(연습 장소·내 단지) 두 구현 맞춤용 시험 자산을 만든다(ARCHITECTURE.md 5장 "장소 연습 세션").

경로 없는 주차장 연습 한 번을 4.3 형식 로그로 쓴다. 장소는 반경 150m 주차장(PARKING_LOT, 권장 상한 10km/h)이고
프레임의 내비 도로 제한속도는 50이다(장소 안에서는 쓰지 않아야 한다: 50+10이면 과속이 나오지 않는다).
- 0–3초 정지 → 3–15초 시속 18 → 15–20초 시속 6 → 20–26초 시속 25 → 브레이크를 밟고 1초 만에 시속 8(급제동 1회)
- 28초부터 시속 20으로 동쪽으로 장소 밖(150m)까지 나가 48초까지 → 48–55초 밖에서 정지 → 시속 20으로 돌아와 장소 안에서 정지

결과는 시험 전용 자산(tarang-android/app/src/test/resources/place/)에 쓴다.
- place_replay.json: 4.3 형식 로그(courseId는 장소 세션 id 꼴 "P-fixture")
- place_replay.expected.json: 장소(area)와 feedback_sim이 낸 기록 [시각 ms, 종류], 발화 [시각 ms, 종류], 장소 밖 상태 바뀜 [시각 ms, 밖인가]

앱 PlaceSessionFixtureTest와 course-engine tests/test_place_session.py가 같은 기대 파일을 본다.

주차 장면(ARCHITECTURE.md 5장 "주차 연습", 같은 주차장에서 후진 직각주차, 칸은 오른쪽):
- place_parking_replay.json: 위치는 그대로(속도 0)이고 기어·앞바퀴 각도·브레이크만 바뀐다. 접근 → 멈춤 → 멈춘 채 왼쪽으로 핸들 →
  왼쪽 끝까지 앞으로 → 후진에서 반대(왼쪽)로 돌린 채 움직임 → 오른쪽 끝까지 → 정렬 → 곧게 → P.
- place_parking_replay.expected.json: feedback_sim이 낸 주차 안내 [시각 ms, 열쇠…]와 복기 숫자.
- place_parking_scenes.expected.json: 점검에서 나온 경계 장면(나눠 밟기 차속 유무, 원페달, 오토홀드, 신호 끊김·잘못된 각도,
  뒤로 출차 "나갈 쪽", 범위 밖 조향 한계, 종류 6개의 멈추지 않는 연속 조작, 말하는 중 버려진 교정, R단 교정 끔, N단 굴러감).
  장면마다 프레임·설정·주차 안내·복기 숫자를 담는다. 두 쪽 시험은 기대 값 맞춤과 별개로 손으로 쓴 불변식도 본다.

사용: uv run python scripts/build_place_fixture.py
"""

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "course-engine" / "tests"))

import feedback_sim  # noqa: E402

OUT = ROOT / "tarang-android" / "app" / "src" / "test" / "resources" / "place"
CENTER = (35.2300, 129.0800)
AREA = {"lat": CENTER[0], "lon": CENTER[1], "radiusM": 150.0, "kind": "PARKING_LOT"}
TICK_MS = 500
M_PER_DEG_LON = 111_320.0 * math.cos(math.radians(CENTER[0]))
# (끝 시각 초, 시속 km, 방향 +1 동쪽 / -1 서쪽, 브레이크)
SEGMENTS = [
    (3, 0, 1, False), (15, 18, 1, False), (20, 6, 1, False), (26, 25, 1, False),
    (27, 8, 1, True), (28, 8, 1, False), (48, 20, 1, False), (55, 0, 1, False), (78, 20, -1, False), (85, 0, -1, False),
]


def frames() -> list[dict]:
    out, x, t = [], 0.0, 0
    for end_s, kmh, direction, brake in SEGMENTS:
        while t < end_s * 1000:
            out.append({
                "t": t, "lat": CENTER[0], "lon": round(CENTER[1] + x / M_PER_DEG_LON, 7), "heading": 90.0 if direction > 0 else 270.0,
                "speedLimitKmh": 50, "turnSignal": "OFF", "brake": brake, "warnings": [], "nextTurn": None, "caution": [],
            })
            x += direction * kmh / 3.6 * TICK_MS / 1000
            t += TICK_MS
    return out


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    fs = frames()
    log = {"schemaVersion": 1, "courseId": "P-fixture", "title": "시험: 장소 연습(주차장)", "tickMs": TICK_MS, "frames": fs}
    course = {"id": "P-fixture", "level": 1, "distanceM": 0, "path": [], "maneuvers": []}
    r = feedback_sim.run(course, fs, guidance_input="COURSE_LINE", area=AREA)
    expected = {
        "replay": "place_replay.json",
        "area": AREA,
        "events": [[e.t, e.type] for e in r.events],
        "spoken": [[t, c] for t, c in r.spoken],
        "outside": [[t, o] for t, o in r.outside],
    }
    (OUT / "place_replay.json").write_text(json.dumps(log, ensure_ascii=False) + "\n")
    (OUT / "place_replay.expected.json").write_text(json.dumps(expected, ensure_ascii=False, indent=1) + "\n")
    print(json.dumps({k: v for k, v in expected.items() if k != "area"}, ensure_ascii=False))


# (끝 시각 초, 기어, 앞바퀴 각도, 브레이크)
PARKING_SEGMENTS = [
    (2, "P", 0.0, True), (3.5, "D", 0.0, True), (7, "D", 0.0, False), (9, "D", 0.0, True),
    (10, "D", -30.0, True), (13, "D", -30.0, False), (15, "D", -30.0, True),
    (16.5, "R", -30.0, True), (19, "R", -10.0, False), (23, "R", 30.0, False), (25, "R", 30.0, True),
    (27, "R", 30.0, False), (30, "R", 0.0, False), (32, "R", 0.0, True), (33, "R", 0.0, False), (34, "R", 0.0, True), (36, "P", 0.0, True),
]
PARKING = {"maneuver": "REVERSE_BAY", "side": "RIGHT", "previous": 0, "reverseCorrections": True}
STEERING_MAX = 34.0


def parking_frames() -> list[dict]:
    out, t = [], 0
    for end_s, gear, steer, brake in PARKING_SEGMENTS:
        while t < end_s * 1000:
            out.append({
                "t": t, "lat": CENTER[0], "lon": CENTER[1], "heading": 90.0, "speedLimitKmh": None, "turnSignal": "OFF",
                "brake": brake, "warnings": [], "nextTurn": None, "caution": [], "gear": gear, "steeringDeg": steer,
            })
            t += TICK_MS
    return out


def build_parking() -> dict:
    fs = parking_frames()
    log = {"schemaVersion": 1, "courseId": "P-fixture~park-REVERSE_BAY-RIGHT", "title": "시험: 주차 연습(후진 직각)", "tickMs": TICK_MS,
           "steeringMaxDeg": STEERING_MAX, "frames": fs}
    course = {"id": log["courseId"], "level": 1, "distanceM": 0, "path": [], "maneuvers": []}
    r = feedback_sim.run(course, fs, guidance_input="COURSE_LINE", area=AREA, parking=PARKING, steering_max=STEERING_MAX)
    expected = {
        "replay": "place_parking_replay.json",
        "area": AREA,
        "parking": PARKING,
        "steeringMaxDeg": STEERING_MAX,
        "said": [[t, *key] for t, key in r.parking],
        "spoken": [[t, c] for t, c in r.spoken],
        "events": [[e.t, e.type] for e in r.events],
        "result": r.parking_result,
    }
    (OUT / "place_parking_replay.json").write_text(json.dumps(log, ensure_ascii=False) + "\n")
    (OUT / "place_parking_replay.expected.json").write_text(json.dumps(expected, ensure_ascii=False, indent=1) + "\n")
    return expected


# 점검 반영 장면(ARCHITECTURE.md 5장 "주차 연습"): 한 파일에 여러 장면.
# 장면 = (종류, 쪽, 조향 한계, 구간들, R단 교정 켬). 구간 = (길이 초, 기어, 앞바퀴 각도, 브레이크, 차속 m/s 또는 None[, 말하는 중]).
# None 기어·각도는 그 프레임에 값이 없음(신호 끊김), 각도 120은 잘못된 값(모름으로 본다). "말하는 중"은 스피커가 다른 문장을 말하는 중이다
# (앱 FeedbackEngine.tick(speaking=), 로그 형식이 아니라 시험 장면에만 있다). R단 교정은 실차 확인 전 기본 끔이라, 교정 규칙을 보는 장면은 켠다.
SCENES = {
    "split_brake_with_speed": ("REVERSE_BAY", "RIGHT", 34.0, [
        (2, "P", 0, True, 0.0), (2, "R", 30, True, 0.0), (2, "R", 30, False, -0.6), (1, "R", 30, True, -0.5), (2, "R", 30, False, -0.6),
        (2, "R", 30, True, 0.0)], True),
    "split_brake_without_speed": ("REVERSE_BAY", "RIGHT", 34.0, [
        (2, "P", 0, True, None), (2, "R", 30, True, None), (2, "R", 30, False, None), (1, "R", 30, True, None), (2, "R", 30, False, None),
        (2, "R", 30, True, None)], True),
    "one_pedal": ("REVERSE_BAY", "RIGHT", 34.0, [
        (2, "P", 0, True, 0.0), (2, "R", 30, True, 0.0), (2, "R", 30, False, -0.6), (2, "R", 30, False, 0.0), (1, "R", 30, False, -0.4),
        (2, "R", 0, False, -0.4), (2, "R", 0, False, 0.0)], True),
    "auto_hold": ("REVERSE_BAY", "RIGHT", 34.0, [
        (2, "P", 0, True, 0.0), (2, "R", 30, True, 0.0), (3, "R", -20, False, 0.0), (2, "R", -20, False, -0.5)], True),
    "signal_gaps": ("REVERSE_BAY", "RIGHT", 34.0, [
        (2, "P", 0, True, None), (2, "D", 0, True, None), (1, None, 0, False, None), (1, "D", 120, False, None), (2, "D", 0, True, None)], True),
    "exit_reverse_right": ("EXIT_REVERSE", "RIGHT", 34.0, [
        (2, "P", 0, True, None), (2, "R", 0, True, None), (2, "R", 0, False, None), (2, "R", 0, True, None), (2, "R", -30, False, None),
        (2, "R", -30, True, None), (2, "D", -30, True, None)], True),
    "steer_limit_out_of_range": ("FORWARD_BAY", "RIGHT", 70.0, [
        (2, "P", 0, True, None), (2, "D", 0, True, None), (2, "D", 0, False, None), (2, "D", 0, True, None), (2, "D", 31, False, None),
        (2, "D", 0, False, None), (2, "D", 0, True, None), (2, "P", 0, True, None)], True),
    # 멈추지 않고 이어서 하는 올바른 조작(종류 6개). 독립 리뷰 재현 1: 오른쪽 끝까지 돌려 들어가다 칸 안에서 왼쪽 5°로 세운다.
    "continuous_reverse_bay_right": ("REVERSE_BAY", "RIGHT", 34.0, [
        (2, "P", 0, True, 0.0), (2, "R", 0, True, 0.0), (3, "R", 30, False, -0.8), (0.5, "R", 15, False, -0.8), (0.5, "R", 0, False, -0.8),
        (1.5, "R", -5, False, -0.6), (2, "R", -5, True, 0.0), (1, "P", -5, True, 0.0)], True),
    "continuous_forward_bay_left": ("FORWARD_BAY", "LEFT", 34.0, [
        (2, "P", 0, True, 0.0), (2, "D", 0, True, 0.0), (3, "D", 0, False, 0.8), (3, "D", -30, False, 0.8), (0.5, "D", -10, False, 0.8),
        (1.5, "D", 0, False, 0.6), (2, "D", 0, True, 0.0), (1, "P", 0, True, 0.0)], True),
    # 재현 2: 오른쪽 → 풀기 → 왼쪽 끝까지(정상 반대 꺾기)를 멈추지 않고 한다.
    "continuous_parallel_right": ("PARALLEL", "RIGHT", 34.0, [
        (2, "P", 0, True, 0.0), (2, "R", 0, True, 0.0), (3, "R", 30, False, -0.8), (0.5, "R", 0, False, -0.8), (3, "R", -30, False, -0.8),
        (0.5, "R", 0, False, -0.6), (1, "R", 0, False, -0.5), (2, "R", 0, True, 0.0), (1, "P", 0, True, 0.0)], True),
    "continuous_exit_forward_left": ("EXIT_FORWARD", "LEFT", 34.0, [
        (2, "P", 0, True, 0.0), (2, "D", 0, True, 0.0), (2, "D", 0, False, 0.8), (2, "D", -30, False, 0.8), (2, "D", 0, False, 0.8),
        (2, "D", 0, True, 0.0), (1, "P", 0, True, 0.0)], True),
    # 뒤로 출차(오른쪽으로 나감 = 핸들 왼쪽): 돌린 뒤 풀다 오른쪽 5°를 지나도 반대 조향이 아니다.
    "continuous_exit_reverse_right": ("EXIT_REVERSE", "RIGHT", 34.0, [
        (2, "P", 0, True, 0.0), (2, "R", 0, True, 0.0), (2, "R", 0, False, -0.8), (2, "R", -30, False, -0.8), (0.5, "R", 0, False, -0.8),
        (1.5, "R", 5, False, -0.6), (2, "R", 5, True, 0.0), (1, "D", 5, True, 0.0)], True),
    "continuous_exit_parallel_left": ("EXIT_PARALLEL", "LEFT", 34.0, [
        (2, "P", 0, True, 0.0), (2, "R", 0, True, 0.0), (1.5, "R", 0, False, -0.6), (2, "R", 0, True, 0.0), (2, "D", -30, False, 0.8),
        (2, "D", 0, False, 0.8), (2, "D", 0, True, 0.0), (1, "P", 0, True, 0.0)], True),
    # 반대 조향 교정이 다른 문장을 말하는 중이라 버려졌다: 조건이 이어지면 한 번 다시 건다.
    "wrong_while_speaking": ("REVERSE_BAY", "RIGHT", 34.0, [
        (2, "P", 0, True, 0.0), (2, "R", 0, True, 0.0), (1, "R", -20, False, -0.6), (3, "R", -20, False, -0.6, True),
        (2, "R", -20, False, -0.6), (2, "R", -20, True, 0.0), (1, "P", 0, True, 0.0)], True),
    # 기본(실차 확인 전): R단 교정을 끈다. 반대 조향은 복기에 세기만 한다.
    "reverse_corrections_off": ("REVERSE_BAY", "RIGHT", 34.0, [
        (2, "P", 0, True, 0.0), (2, "R", 30, True, 0.0), (3, "R", -20, False, 0.0), (2, "R", -20, False, -0.5)], False),
    # N단에서 굴러가는 중(차속 있음)은 멈춤이 아니다.
    "neutral_rolling_with_speed": ("REVERSE_BAY", "RIGHT", 34.0, [
        (2, "P", 0, True, 0.0), (2, "D", 0, True, 0.0), (2, "D", 0, False, 0.8), (2, "N", 0, False, 0.6), (2, "N", 0, False, 0.0),
        (1, "P", 0, True, 0.0)], True),
}


def scene_frames(segments) -> list[dict]:
    out, t = [], 0
    for sec, gear, steer, brake, speed, *rest in segments:
        end = t + int(sec * 1000)
        while t < end:
            f = {"t": t, "lat": CENTER[0], "lon": CENTER[1], "heading": 90.0, "speedLimitKmh": None, "turnSignal": "OFF",
                 "brake": brake, "warnings": [], "nextTurn": None, "caution": [], "steeringDeg": steer}
            if gear is not None:
                f["gear"] = gear
            if speed is not None:
                f["speedMps"] = speed
            if rest and rest[0]:
                f["speaking"] = True
            out.append(f)
            t += TICK_MS
    return out


def build_scenes() -> dict:
    scenes = []
    for name, (maneuver, side, steer_max, segments, reverse_corrections) in SCENES.items():
        fs = scene_frames(segments)
        parking = {"maneuver": maneuver, "side": side, "previous": 0, "reverseCorrections": reverse_corrections}
        course = {"id": f"P-fixture~park-{maneuver}-{side}", "level": 1, "distanceM": 0, "path": [], "maneuvers": []}
        valid_max = steer_max if 10.0 <= steer_max <= 60.0 else None  # 앱 ReplayLog와 같이 범위 밖 한계는 모름
        r = feedback_sim.run(course, fs, guidance_input="COURSE_LINE", area=AREA, parking=parking, steering_max=valid_max)
        scenes.append({"name": name, "parking": parking, "steeringMaxDeg": steer_max, "frames": fs,
                       "said": [[t, *key] for t, key in r.parking], "result": r.parking_result})
    out = {"area": AREA, "scenes": scenes}
    (OUT / "place_parking_scenes.expected.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n")
    return {s["name"]: [s["said"], s["result"]] for s in scenes}


if __name__ == "__main__":
    main()
    print(json.dumps({k: v for k, v in build_parking().items() if k in ("said", "result")}, ensure_ascii=False))
    for name, v in build_scenes().items():
        print(name, json.dumps(v, ensure_ascii=False))
