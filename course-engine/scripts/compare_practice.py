"""연습 길 유형 스위치 끔/켬 비교(README 3장 "연습 길 유형"): 21곳 × 해당 단계. 로컬 GraphHopper가 떠 있어야 한다(운영 서버 금지).

- 3단계: 끔 / F(multi_lane_practice) / K(roundabout_practice) / F+K
- 2단계: 끔 / D(practice_zones, data/practice_zones_korea.json)

설정은 시설 순위 비교(scripts/compare_facility_ranking.py)와 같은 실측 구성(회전 제한 그래프 8990 + 금지 회전 + 공공 신호등 + 신호
교차로 + 시설 레이어)이고 내비 확인 마감을 넉넉히(50초) 둔다. 칸마다 변형 순서를 돌려 경로 엔진 캐시 덕을 한쪽만 보지 않게 한다.
서버 설정(Settings)에 아직 스위치가 없어도 돌게 레이어·스위치 묶음을 직접 만든다(server.load_layers + features_of + dataclasses.replace).

칸마다 남기는 것: 미충족(앱 기본 count 3 안에 위반 있는 코스), 1위 seed·경로 해시·내비 일치, 1위의 연습 값(편도 2차로 최장 m, 소형·
다차로 회전교차로 수, 시작점까지 거리), 응답 시간, 끔 응답 sha1(고정 시각 count 5 JSON. 바꾸기 전 코드와 바이트 비교용).

사용: uv run python scripts/compare_practice.py out.jsonl [--gh http://127.0.0.1:8990] [--levels 2,3] [--zones 표]
"""

import argparse
import asyncio
import hashlib
import json
import sys
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from compare_facility_ranking import APP_COUNT, PLACES  # noqa: E402

from tarang_course import engine, practice  # noqa: E402
from tarang_course.geo import haversine  # noqa: E402
from tarang_course.graphhopper import GraphHopperClient  # noqa: E402
from tarang_course.server import Settings, features_of, load_layers  # noqa: E402

NOW = datetime(2026, 12, 1, tzinfo=UTC)
ZONES = ROOT / "data" / "practice_zones_korea.json"
VARIANTS = {
    3: {"off": {}, "F": {"multi_lane_practice": True}, "K": {"roundabout_practice": True},
        "FK": {"multi_lane_practice": True, "roundabout_practice": True}},
    2: {"off": {}, "D": {"practice_zones": True}},
}  # fmt: skip


def practice_values(p, c, roads, facilities) -> dict:
    """1위 코스의 연습 값(스위치와 상관없이 같은 판별로 잰다: 끔 칸과 비교할 수 있게)."""
    runs = practice.lane_change_runs(c.analysis.path, roads)
    rbs = practice.roundabouts_near(facilities.layer("roundabouts"), lambda la, lo, r: engine.ways_near(roads, la, lo, r), p.lat, p.lon, 4000)
    small, multi = practice.roundabout_passes(c.analysis.path, rbs)
    return {"laneM": max((b - a for a, b in runs), default=0), "small": small, "multi": multi,
            "startM": round(haversine(p.lat, p.lon, *c.start)) if c.start else 0}  # fmt: skip


async def one(client, layers, base, st, lat, lon, level, switches: dict) -> dict:
    features = replace(base, **switches)
    loop = asyncio.get_running_loop()
    t0 = time.perf_counter()
    p = await engine.plan(client, layers, lat, lon, level, engine.MAX_COUNT, st.seeds, now=NOW,
                          nav_deadline=loop.time() + st.nav_deadline_s, features=features)  # fmt: skip
    secs = time.perf_counter() - t0
    body = engine.render(p, engine.MAX_COUNT)
    top = p.chosen[0]
    return {
        "secs": round(secs, 3),
        "unmet": any(c.violations for c in p.chosen[:APP_COUNT]),
        "strict": sum(1 for c in p.chosen[:APP_COUNT] if not c.violations),
        "top": {"seed": top.seed, "hash": engine.path_hash(top.analysis.path), "nav": p.nav[top.seed][1],
                "km": round(top.analysis.distance_m / 1000, 2), "penalty": top.penalty,
                **practice_values(p, top, layers.roads, layers.facilities)},
        "sha1": hashlib.sha1(json.dumps(body, ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
        # 2단계 연습 구역: 고른 구역 코스 수, 시작점까지 1단계 경고(seed → 문장), 근처 대체 코스 seed
        "zone": sum(c.seed >= engine.COMPOSED_ZONE_SEED_BASE for c in p.chosen),
        "startWarnings": p.start_warnings or {},
        "nearby": [c.seed for c in p.chosen if c.seed < engine.COMPOSED_ZONE_SEED_BASE] if any(c.seed >= engine.COMPOSED_ZONE_SEED_BASE for c in p.chosen) else [],
    }  # fmt: skip


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--gh", default="http://127.0.0.1:8990")
    ap.add_argument("--levels", default="3,2")
    ap.add_argument("--zones", type=Path, default=ZONES, help="2단계 연습 구역 표(기본 data/practice_zones_korea.json)")
    args = ap.parse_args()
    st = Settings(
        gh_url=args.gh, turns_file="data/turn_restrictions_korea.json", extra_signals_file="data/facilities_korea/public_signals.json",
        crossroad_signals_file="data/signals_crossroads.json", facilities_dir="data/facilities_korea",
        gh_timeout_s=8, deadline_s=60, nav_deadline_s=50,
    )  # fmt: skip
    layers = load_layers(st)
    if args.zones.exists():
        layers = replace(layers, practice_zones=practice.PracticeZones.load(args.zones))
    base = features_of(st)
    client = GraphHopperClient(st.gh_url, st.gh_timeout_s, st.gh_max_concurrency)
    with open(args.out, "w") as f:
        i = 0
        for level in map(int, args.levels.split(",")):
            names = list(VARIANTS[level])
            for place, (lat, lon) in PLACES.items():
                row = {"place": place, "level": level}
                order = names[i % len(names) :] + names[: i % len(names)]
                for name in order:
                    row[name] = await one(client, layers, base, st, lat, lon, level, VARIANTS[level][name])
                i += 1
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
                f.flush()
                print(place, level, file=sys.stderr, flush=True)


if __name__ == "__main__":
    asyncio.run(main())
