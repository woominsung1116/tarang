"""시설 앞 감속(복기 코칭) 두 구현 맞춤용 시험 자산을 만든다(ARCHITECTURE.md 5장 "시설 앞 감속").

발표 하이라이트 로그(demo_pt_highlight.json)와 그 코스(번들 s1002, 시설 없음)를 바탕으로:
- 코스에 시설 8곳을 넣는다: 과속방지턱 A(내비도 알림 → 짝, 내비 판정 하나), 과속방지턱 B와 25m 뒤 B2(코스 항목끼리는 다른 시설 → 둘 다),
  신호 없는 횡단보도 C, 고원식 횡단보도 D, 과속방지턱 F(20m 뒤 내비만 아는 G가 있음 → 둘 다), 고원식 횡단보도 R(내비 E가 과속방지턱으로 알림
  → 짝, 내비 판정이지만 종류·기준은 고원식), 코스 끝 바로 앞 과속방지턱 H(내비는 12m 멀게 알려 짝 → 내비가 판정하기 전에 주행이 끝나
  보류한 코스 결과를 주행 끝에 기록).
- 로그 프레임에 내비 SPEED_BUMP 주의 지점을 넣는다: A 자리(id "bump-a"), G(id "bump-g"), R 자리의 E(id 없음), H보다 12m 먼 "bump-h".
  남은 거리는 그 프레임의 코스 위 진행 거리로 재고(정수 m), 300m 앞부터 지난 뒤 20m까지 목록에 둔다.

결과는 시험 전용 자산(tarang-android/app/src/test/resources/facility/)에 쓴다. 앱 시연 목록·번들 코스는 바꾸지 않는다.
- facility_course.json: 4.1 응답 형식, 코스 1개
- facility_replay.json: 4.3 형식 로그
- facility_replay.expected.json: feedback_sim이 낸 시설 판정 [시각 ms, 종류, 출처, 줄임 여부, 속도 km/h(소수 1자리)]

앱 FacilityFixtureTest와 course-engine tests/test_facility_fixture.py가 같은 기대 파일을 본다.

사용: uv run python scripts/build_facility_fixture.py
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "course-engine" / "tests"))

import feedback_sim  # noqa: E402

ASSETS = ROOT / "tarang-android" / "app" / "src" / "main" / "assets"
OUT = ROOT / "tarang-android" / "app" / "src" / "test" / "resources" / "facility"
COURSE_ID = "L1-35.2310-129.0840-s1002-f7d240c9"
# 코스 위 진행 거리(m). 하이라이트의 속도 변화(과속 직선·회전 감속·보호구역)에 걸치도록 고른 자리다.
FACILITIES = [("A", "speedBumps", 150.0, None), ("B", "speedBumps", 420.0, None), ("B2", "speedBumps", 445.0, None),
              ("F", "speedBumps", 980.0, None), ("C", "unsignalizedCrossings", 640.0, None), ("D", "unsignalizedCrossings", 880.0, True),
              ("R", "unsignalizedCrossings", 1100.0, True), ("H", "speedBumps", 1255.0, None)]
NAVI_BUMPS = [("bump-a", 152.0), ("bump-g", 1000.0), ("", 1103.0), ("bump-h", 1267.0)]
NAVI_AHEAD_M = 300
NAVI_AFTER_M = 20


def point_at(path: feedback_sim.CoursePath, along: float) -> tuple[float, float]:
    """코스 선 위 진행 거리 [along]의 점(선형 보간)."""
    pts, cum = path.points, path.cum
    for i in range(len(cum) - 1):
        if cum[i] <= along <= cum[i + 1]:
            r = 0.0 if cum[i + 1] == cum[i] else (along - cum[i]) / (cum[i + 1] - cum[i])
            return (round(pts[i][0] + r * (pts[i + 1][0] - pts[i][0]), 7), round(pts[i][1] + r * (pts[i + 1][1] - pts[i][1]), 7))
    raise ValueError(along)


def main() -> None:
    bundle = json.loads((ASSETS / "courses" / "demo_pnu.json").read_text())
    course = next(c for c in bundle["courses"] if c["id"] == COURSE_ID)
    path = feedback_sim.CoursePath(course["path"])
    facilities: dict[str, list] = {}
    for _, key, along, raised in sorted(FACILITIES, key=lambda f: f[2]):
        lat, lon = point_at(path, along)
        item = {"lat": lat, "lon": lon, "alongM": int(along)}
        if raised:
            item["raised"] = True
        facilities.setdefault(key, []).append(item)
    course = {**course, "facilities": facilities}
    response = {k: v for k, v in bundle.items() if k != "courses"} | {"courses": [course]}

    log = json.loads((ASSETS / "replay" / "demo_pt_highlight.json").read_text())
    progress = feedback_sim.PathProgress(path)
    frames = []
    for f in log["frames"]:
        p = progress.update((f["lat"], f["lon"]))
        cautions = [c for c in f["caution"] if c["type"] != "SPEED_BUMP"]
        if p is not None:
            for cid, at in NAVI_BUMPS:
                remain = at - p
                if -NAVI_AFTER_M <= remain <= NAVI_AHEAD_M:
                    cautions.append({"type": "SPEED_BUMP", "remainM": int(remain), **({"id": cid} if cid else {})})
        frames.append({**f, "caution": cautions})
    replay = {**log, "title": "시험: 시설 앞 감속(내비·코스 시설)", "frames": frames}

    result = feedback_sim.run(course, frames)
    passes = [[t, p.seq, p.kind, p.source, p.slowed, round(p.speed_kmh, 1), p.limit_kmh] for t, p in result.facility_passes]
    # 시나리오 약속(진행 거리순): A 내비 / B·B2 코스 둘 / C / D / F 코스 + G 내비 / R은 내비 판정이지만 고원식 종류·기준. 줄임·안 줄임이 섞인다.
    promised = [("SPEED_BUMP", "NAVI"), ("SPEED_BUMP", "COURSE"), ("SPEED_BUMP", "COURSE"), ("UNSIGNALIZED_CROSSING", "COURSE"),
                ("RAISED_CROSSING", "COURSE"), ("SPEED_BUMP", "COURSE"), ("SPEED_BUMP", "NAVI"), ("RAISED_CROSSING", "NAVI"),
                ("SPEED_BUMP", "COURSE")]
    if [(p[2], p[3]) for p in passes] != promised or len({p[4] for p in passes}) != 2:
        sys.exit(f"시나리오 약속이 깨졌다: {passes}")

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "facility_course.json").write_text(json.dumps(response, ensure_ascii=False, indent=1) + "\n")
    (OUT / "facility_replay.json").write_text(json.dumps(replay, ensure_ascii=False) + "\n")
    expected = {"replay": "facility_replay.json", "course": "facility_course.json", "courseId": COURSE_ID, "facilityPasses": passes,
                "events": dict(sorted({e: result.event_types().count(e) for e in set(result.event_types())}.items()))}
    (OUT / "facility_replay.expected.json").write_text(json.dumps(expected, ensure_ascii=False, indent=1) + "\n")
    print(json.dumps(passes, ensure_ascii=False))


if __name__ == "__main__":
    main()
