"""장소 연습 세션(연습 장소·내 단지) 두 구현 맞춤용 시험 자산을 만든다(ARCHITECTURE.md 5장 "장소 연습 세션").

경로 없는 주차장 연습 한 번을 4.3 형식 로그로 쓴다. 장소는 반경 150m 주차장(PARKING_LOT, 권장 상한 10km/h)이고
프레임의 내비 도로 제한속도는 50이다(장소 안에서는 쓰지 않아야 한다: 50+10이면 과속이 나오지 않는다).
- 0–3초 정지 → 3–15초 시속 18 → 15–20초 시속 6 → 20–26초 시속 25 → 브레이크를 밟고 1초 만에 시속 8(급제동 1회)
- 28초부터 시속 20으로 동쪽으로 장소 밖(150m)까지 나가 48초까지 → 48–55초 밖에서 정지 → 시속 20으로 돌아와 장소 안에서 정지

결과는 시험 전용 자산(tarang-android/app/src/test/resources/place/)에 쓴다.
- place_replay.json: 4.3 형식 로그(courseId는 장소 세션 id 꼴 "P-fixture")
- place_replay.expected.json: 장소(area)와 feedback_sim이 낸 기록 [시각 ms, 종류], 발화 [시각 ms, 종류], 장소 밖 상태 바뀜 [시각 ms, 밖인가]

앱 PlaceSessionFixtureTest와 course-engine tests/test_place_session.py가 같은 기대 파일을 본다.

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


if __name__ == "__main__":
    main()
