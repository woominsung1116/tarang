"""앱 번들 코스(오프라인 대체 + 에뮬레이터 시연)를 실행 중인 GraphHopper로 다시 만든다.

출력: tarang-android/app/src/main/assets/courses/demo_pnu.json (ARCHITECTURE.md 4.1). --out으로 다른 곳에 쓸 수 있다(후보 확인용).
사용: uv run python scripts/build_demo_courses.py [--gh http://localhost:8989] [--turns data/turn_restrictions_korea.json]
      [--facilities data/facilities_korea] [--out 경로]

서버와 같은 레이어(server.Settings: 신호·구역·도로 타일)와 같은 엔진으로 만든다. 번들에는 단계마다 조건에 딱 맞고(위반 0) 내비가
따라가는(일치 ≥ engine.NAV_MIN_MATCH) 서로 다른 코스만 COUNT개까지 넣는다. 모자라면 그만큼만 넣고 알린다(위반 코스로 채우지 않는다).
형식: dataNotes는 [](운전자에게 필요한 안내만, 4.1), 출처는 attributions. 코스마다 선택 필드 speedLimits(구간별 제한속도)가 실린다. 단계별 엔진 사정 설명은 코스 debug.notes에만 남는다.
"""

import argparse
import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

from tarang_course import engine
from tarang_course.graphhopper import GraphHopperClient
from tarang_course.server import Settings, data_path, load_facilities, load_roads, load_signals, load_turn_rules, load_zones

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT.parent / "tarang-android" / "app" / "src" / "main" / "assets" / "courses" / "demo_pnu.json"

ORIGIN = (35.2310, 129.0840)  # 부산대 정문 앞
PLACE = "부산대 앞"
LEVELS = (1, 2, 3)
COUNT = 3
SCENE_TURNS = (3, 4)  # 시연 재생 로그의 "보호구역 속도" 장면에 맞는 1단계 코스: 회전 수
SCENE_RANGE_M = (1300, 1700)  # 그 코스의 길이
POOL = 12  # 엔진에 청하는 코스 수(서로 다른 조건 충족 코스를 넉넉히 받아 고른다)
# 서버(24)보다 많다. 내비가 경유지 2개로 코스대로 도는(일치도 0.95 이상) 코스만 넣으려면 후보가 더 필요하다.
# 번들은 오프라인 대체·시연용이라 생성 비용은 상관없다
SEEDS = 96
NAV_CHECK_FACTOR = 32  # 경유지를 확인하는 후보 수(× POOL). 서버는 3


def distinguish_titles(courses: list[dict]) -> None:
    """도로명·거리까지 같으면 신호 좌회전 수를, 그래도 같으면 순번을 붙인다. 목록에서 같은 제목 두 개는 고를 수 없다."""
    for key in ("signal", "number"):
        seen: dict[str, list[dict]] = {}
        for c in courses:
            seen.setdefault(c["title"], []).append(c)
        for same in (group for group in seen.values() if len(group) > 1):
            for n, c in enumerate(same, 1):
                if key == "signal":
                    c["title"] += f" · 신호 좌회전 {c['skillCounts'].get('LEFT_TURN_SIGNALIZED', 0)}곳"
                else:
                    c["title"] += f" ({n})"


def bundle_ok(course: dict, nav_follow: bool = True) -> bool:
    """번들에 넣을 코스: 단계 조건 위반 0. nav_follow(차량 내비에 코스를 넘기는 흐름)면 내비 일치를 쟀고 engine.NAV_MIN_MATCH 이상."""
    nav = course["debug"]["navMatch"]
    return not course["debug"]["violations"] and (not nav_follow or (nav is not None and nav >= engine.NAV_MIN_MATCH))


def turn_count(course: dict) -> int:
    return sum(1 for m in course["maneuvers"] if m["skill"] != "SCHOOL_ZONE")


def start_offset(course: dict) -> int:
    return course["debug"].get("composed", {}).get("startOffsetM", 0)


def pick_level1(good: list[dict]) -> list[dict]:
    """1단계 번들 COUNT개(시연 진입 순서): ① 요청 좌표에서 바로 시작하는 코스(없으면 엔진 1위) ② 엔진 순위대로
    ③ 마지막 자리는 시연의 "보호구역 속도" 장면용 코스(어린이보호구역 1곳 + 회전 SCENE_TURNS곳, SCENE_RANGE_M에 가까운 것)가 있으면 그것."""
    if not good:
        return []
    first = next((c for c in good if start_offset(c) == 0), good[0])
    rest = [c for c in good if c is not first]
    scenes = [c for c in rest if c["skillCounts"].get("SCHOOL_ZONE", 0) == 1 and SCENE_TURNS[0] <= turn_count(c) <= SCENE_TURNS[1]]
    scene = min(scenes, key=lambda c: max(SCENE_RANGE_M[0] - c["distanceM"], c["distanceM"] - SCENE_RANGE_M[1], 0), default=None)
    middle = [c for c in rest if c is not scene][: COUNT - 1 - (scene is not None)]
    return [first, *middle, *([scene] if scene is not None else [])]


async def build(
    gh: str, turns: str = "", nav_follow: bool = True, facilities: str = "", speed_roads: str = ""
) -> tuple[dict, dict[int, list[dict]]]:
    """반환: (번들 JSON, 단계 → 번들 조건에 맞는 코스 전체(시연 장면용 후보를 고를 때 본다))."""
    # 번들은 생성 비용이 상관없다: 구성기를 늘 돌리고(compose_always) 탐색·확정 범위를 서버보다 넓힌다
    engine.COMPOSE_NAV_STARTS = engine.COMPOSE_WIDE_STARTS = 24
    engine.COMPOSE_WIDE_FIRSTS = 48
    engine.COMPOSE_WIDE_START_MAX_M = engine.COMPOSE_START_MAX_M
    engine.COMPOSE_MAX_ROUTES = 96
    engine.COMPOSE_TIMEOUT_S = 30.0
    st = Settings.from_env()
    signals, zones, roads = load_signals(st.signals_file), load_zones(st.zones_dir, st.school_zone_buffer_m), load_roads(st.roads_file)
    turn_rules = load_turn_rules(data_path(turns, "turns_file"))
    store = load_facilities(data_path(facilities, "facilities_dir"))
    speed_layer = load_roads(data_path(speed_roads, "speed_roads_file")) if speed_roads else None
    client = GraphHopperClient(gh, timeout_s=10)
    try:
        results = [
            await engine.generate(
                client, signals, *ORIGIN, level, POOL, seeds=SEEDS, zones=zones, roads=roads,
                nav_check_factor=NAV_CHECK_FACTOR, turn_rules=turn_rules, compose_always=True, nav_follow=nav_follow, facilities=store, speed_roads=speed_layer,
            )
            for level in LEVELS
        ]  # fmt: skip
    finally:
        await client.aclose()
    courses, pool, attributions = [], {}, []
    for level, r in zip(LEVELS, results):
        good = [c for c in r["courses"] if bundle_ok(c, nav_follow)]
        for c in good:
            c["title"] = f"{PLACE} {c['title']} {c['distanceM'] / 1000:.1f}km"  # 같은 단계에 도로명이 같은 코스가 생기므로 거리로 구분한다
        pool[level] = good
        picked = pick_level1(good) if level == 1 else good[:COUNT]
        distinguish_titles(picked)
        courses += picked
        attributions = r["attributions"]
    return {
        "schemaVersion": engine.SCHEMA_VERSION,
        "origin": {"lat": ORIGIN[0], "lon": ORIGIN[1]},
        "generatedAt": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dataNotes": [],
        "attributions": attributions,
        "courses": courses,
    }, pool


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gh", default="http://localhost:8989")
    ap.add_argument("--turns", default="", help="금지 회전 레이어 파일(서버 TARAANG_TURNS_FILE과 같게)")
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--facilities", default="", help="시설 레이어 폴더(서버 TARAANG_FACILITIES_DIR과 같게). 주면 코스에 facilities를 싣는다")
    ap.add_argument("--speed-roads", default="", help="제한속도에만 쓰는 도로 타일 폴더(서버 TARAANG_SPEED_ROADS_FILE과 같게)")
    ap.add_argument("--nav-follow", choices=("required", "off"), default="required", help="서버 TARAANG_NAV_FOLLOW와 같게")
    args = ap.parse_args()
    data, pool = asyncio.run(build(args.gh, args.turns, args.nav_follow != "off", args.facilities, args.speed_roads))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    # 앱이 반쯤 쓴 파일을 번들하지 않도록 임시 파일에 쓰고 바꿔 끼운다
    tmp = args.out.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    tmp.replace(args.out)
    print(f"{len(data['courses'])} courses -> {args.out}")
    for level in LEVELS:
        n = sum(1 for c in data["courses"] if c["level"] == level)
        print(f"  {level}단계: {n}/{COUNT}개(번들 조건에 맞는 후보 {len(pool[level])}개)")
    for c in data["courses"]:
        print(f"  {c['id']:<34} {c['distanceM']:>5}m  {c['title']}  {c['skillCounts']}  nav {c['debug']['navMatch']}")


if __name__ == "__main__":
    main()
