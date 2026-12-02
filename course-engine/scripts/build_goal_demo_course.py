"""4단계(내 길) 시연 목표 번들을 실행 중인 GraphHopper로 만든다(ARCHITECTURE.md 4.1 `demo_goal.json`).

출력: tarang-android/app/src/main/assets/courses/demo_goal.json
  4.1 코스 형식(4단계 코스 1개) + "demoGoal": {name, destination(= 코스 destination), hardSpots[{label, lat, lon}]}
사용: uv run python scripts/build_goal_demo_course.py [--gh http://localhost:8989]
  도로 레이어는 서버 설정 그대로 읽는다. 전국 타일(data/roads_korea)이 이 작업 폴더에 없으면 TARAANG_ROADS_FILE로 가리킨다
  (없이 돌리면 금정구 파일만 써서 debug.road의 matchedShare가 1보다 낮게 나온다).

서버 `/v1/goal-course`와 같은 방식으로 만든다: 레이어는 서버 로더(server.load_*), 출발·도착은 소수 3자리로 반올림해
넘긴다(코스 id가 서버 응답과 같아야 재생 로그와 짝이 맞는다). generatedAt은 고정값이라 경로·레이어가 같으면 같은 파일이 나온다.

어려운 지점(사용자가 찍은 지점 시연값)은 이 스크립트가 고른다:
  ① 출발에서 선을 따라 250m 이상 떨어진 실제 좌회전 하나("겁나는 좌회전")
  ② 경로 끝(SPOT_END_LABEL)
그리고 재생 로그(build_replays.py)가 방향지시등을 놓칠 회전 T가 따로 있어야 한다. 세 지점은 서로 MIN_APART_M 이상
떨어져야 한다(앱 최소 발화 간격 20초를 40km/h로 달리는 거리). 조건을 못 맞추면 파일을 쓰지 않고 멈춘다.
"""

import argparse
import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

from tarang_course import engine
from tarang_course.geo import cumulative
from tarang_course.graphhopper import GraphHopperClient
from tarang_course.server import ORIGIN_DECIMALS, Settings, load_roads, load_signals, load_zones

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT.parent / "tarang-android" / "app" / "src" / "main" / "assets" / "courses" / "demo_goal.json"

ORIGIN = (35.2205, 129.0868)  # 집. 반올림한 값이 파일 `origin`이 되고 앱 "시연값 채우기"가 그것을 출발지로 쓴다
# 부산대 넉넉한터(지하주차장). 캠퍼스 안은 경로가 없어 코스는 정문으로 들어가는 길(부산대학로64번길)에서 끝난다.
# 반올림 격자를 하나 옮기면 경로 끝이 달라진다: (35.232, 129.084)는 마지막 우회전 40m 뒤에서 끝나 ② 예고가 그 회전 안내와
# 붙어 나오고, (35.232, 129.082)는 T와 ② 사이가 MIN_APART_M보다 짧다
DESTINATION = (35.2318, 129.0826)
GOAL_NAME = "등굣길"
SPOT_END_LABEL = "넉넉한터 지하주차장 입구"
GENERATED_AT = datetime(2026, 11, 24, tzinfo=UTC)  # 재현용 고정 시각
NAV_MAX_PAIRS = 64  # 서버(16)보다 넉넉히 확인한다. 번들은 생성 비용이 상관없다

FIRST_SPOT_MIN_M = 250.0  # ① 앞에 예고 창(150m)과 출발 정차가 들어갈 자리
MIN_APART_M = 230.0  # 20초 × 40km/h ≈ 222m
TURN_MIN_GAP_M = 80.0  # T는 앞 회전과 이만큼 떨어져야 깜빡이 판정이 앞 회전과 섞이지 않는다(build_replays.separated_turns)
LEFT_SKILLS = ("LEFT_TURN_SIGNALIZED", "LEFT_TURN_UNKNOWN")
TURN_SKILLS = ("RIGHT_TURN", *LEFT_SKILLS)


def pick_spots(course: dict) -> tuple[dict, dict, float]:
    """(① 좌회전, T, 경로 끝 누적 거리). T는 연습 기술(좌회전)을 먼저 본다: 2회차에서 지난 실수 지점이 그 회전의
    연습 기술 예고를 대신해 "지난번 깜빡이를 놓친 … 구간" 한 문장이 된다."""
    end = cumulative(course["path"])[-1]
    turns = [m for m in course["maneuvers"] if m["skill"] in TURN_SKILLS]
    separated, prev = [], 0.0
    for m in turns:
        if m["distanceFromStartM"] - prev >= TURN_MIN_GAP_M:
            separated.append(m)
        prev = m["distanceFromStartM"]
    for first in (m for m in turns if m["skill"] in LEFT_SKILLS and m["distanceFromStartM"] >= FIRST_SPOT_MIN_M):
        a = first["distanceFromStartM"]
        if end - a < 2 * MIN_APART_M:
            continue
        candidates = [
            t for t in separated
            if t is not first and t["distanceFromStartM"] - a >= MIN_APART_M and end - t["distanceFromStartM"] >= MIN_APART_M
        ]
        candidates.sort(key=lambda t: (t["skill"] not in LEFT_SKILLS, t["distanceFromStartM"]))
        if candidates:
            return first, candidates[0], end
    raise SystemExit(
        f"{course['id']}: 조건을 만족하는 지점이 없습니다(① {FIRST_SPOT_MIN_M:.0f}m 이후 좌회전, 따로 떨어진 회전 T, "
        f"세 지점 사이 {MIN_APART_M:.0f}m 이상). 도착지를 바꿔 다시 실행하세요"
    )


async def build(gh: str) -> tuple[dict, dict]:
    settings = Settings.from_env()
    signals = load_signals(settings.signals_file)
    zones = load_zones(settings.zones_dir, settings.school_zone_buffer_m)
    roads = load_roads(settings.roads_file)
    engine.NAV_MAX_PAIRS = NAV_MAX_PAIRS
    origin = (round(ORIGIN[0], ORIGIN_DECIMALS), round(ORIGIN[1], ORIGIN_DECIMALS))
    destination = (round(DESTINATION[0], ORIGIN_DECIMALS), round(DESTINATION[1], ORIGIN_DECIMALS))
    client = GraphHopperClient(gh, timeout_s=10)
    try:
        data = await engine.goal_course(client, engine.Layers(signals, zones, roads), origin, destination, now=GENERATED_AT)
    finally:
        await client.aclose()
    course = data["courses"][0]
    first, t, _ = pick_spots(course)
    end = course["destination"]
    data["demoGoal"] = {
        "name": GOAL_NAME,
        "destination": end,
        "hardSpots": [
            {"label": "겁나는 좌회전", "lat": first["lat"], "lon": first["lon"]},
            {"label": SPOT_END_LABEL, "lat": end["lat"], "lon": end["lon"]},
        ],
    }
    return data, t


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gh", default="http://localhost:8989")
    args = ap.parse_args()
    data, t = asyncio.run(build(args.gh))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUT.with_suffix(".tmp")  # 앱이 반쯤 쓴 파일을 번들하지 않도록 임시 파일에 쓰고 바꿔 끼운다
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    tmp.replace(OUT)
    c = data["courses"][0]
    print(f"{c['id']} {c['distanceM']}m {c['title']} {c['skillCounts']} navMatch={c['debug']['navMatch']} -> {OUT}")
    for m in c["maneuvers"]:
        print(f"  #{m['index']} {m['skill']:<22} {m['distanceFromStartM']:>7.1f}m")
    spots = data["demoGoal"]["hardSpots"]
    print(f"  지점: {[(s['label'], s['lat'], s['lon']) for s in spots]}, 깜빡이 놓칠 회전 T: #{t['index']} {t['skill']} {t['distanceFromStartM']:.0f}m")


if __name__ == "__main__":
    main()
