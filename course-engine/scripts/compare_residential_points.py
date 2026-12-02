"""주택가 표본(scripts/sample_residential_points.py)에서 1단계 연습 장소에서 시작하는 후보 측정(README 3장 "주택가 표본"). 로컬
GraphHopper가 떠 있어야 한다(운영 서버 금지).

레이어 변형마다(--layer 이름=파일): 가장 가까운 장소까지 직선 거리 분포(500m·1km·1.5km·3km 안 비율), 그리고 1.5km 안에 장소가 있는
점마다 가장 가까운 장소(코스가 쓸 장소 기준)까지 1단계 접근 검사 통과, 장소 시작 후보가 생겼는지, count 3에 들었는지, 1위가 됐는지,
원래 1위가 남았는지. 설정은 compare_practice_place_courses.py와 같다(운영 레이어 조합 + 큰길 전국 판정, 내비 마감 4초, 화요일 14시).
--save 폴더를 주면 count 3에 든 점의 켬·끔 응답(count 5)을 pp4r_<변형>_<n>_<끔|켬>.json으로 남긴다.

사용: uv run python scripts/compare_residential_points.py points.json out.json --layer A50B=data/practice_places_korea.json [--save 폴더]
"""

import argparse
import asyncio
import json
import sys
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tarang_course import engine, places  # noqa: E402
from tarang_course.graphhopper import GraphHopperClient  # noqa: E402
from tarang_course.server import Settings, features_of, load_layers  # noqa: E402

NOW = datetime(2026, 12, 1, 14, 0, tzinfo=ZoneInfo("Asia/Seoul"))
BANDS_M = (500, 1000, 1500, 3000)
NEAR_M = 1500
APP_COUNT = 3
found: list = []


async def run_plan(client, layers, base, st, lat, lon, on: bool):
    found.clear()
    t0 = time.perf_counter()
    try:
        p = await engine.plan(client, layers, lat, lon, 1, engine.MAX_COUNT, st.seeds, now=NOW,
                              nav_deadline=asyncio.get_running_loop().time() + st.nav_deadline_s,
                              features=replace(base, wide_road_national=True, practice_place_courses=on))  # fmt: skip
    except engine.NoCourse:
        p = None
    return p, time.perf_counter() - t0, list(found)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("points", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--layer", action="append", default=[], help="이름=레이어 파일")
    ap.add_argument("--gh", default="http://127.0.0.1:8990")
    ap.add_argument("--save", type=Path)
    args = ap.parse_args()
    places.now_kst = lambda: NOW
    original = engine.place_start_candidates

    async def capture(*a, **kw):
        out = await original(*a, **kw)
        found.extend(out[0])
        return out

    engine.place_start_candidates = capture
    st = Settings(
        gh_url=args.gh, turns_file="data/turn_restrictions_korea.json", extra_signals_file="data/facilities_korea/public_signals.json",
        crossroad_signals_file="data/signals_crossroads.json", facilities_dir="data/facilities_korea", speed_roads_file="data/roads_korea_v3",
    )  # fmt: skip
    layers, base = load_layers(st), features_of(st)
    client = GraphHopperClient(st.gh_url, st.gh_timeout_s, st.gh_max_concurrency)
    points = json.loads(args.points.read_text())["points"]
    off_cache: dict = {}
    report = {}
    for spec in args.layer:
        name, path = spec.split("=", 1)
        store = places.read_places(Path(path))
        lv = replace(layers, practice_places=store)
        rows = []
        for pt in points:
            lat, lon = pt["lat"], pt["lon"]
            near = sorted(store.near(lat, lon, 50_000), key=lambda dp: dp[0])
            row = {"n": pt["n"], "lat": lat, "lon": lon, "nearestM": round(near[0][0]) if near else None}
            usable = store.course_places(lat, lon, 1, NOW, radius_m=NEAR_M, nearest=True)
            if usable:
                pl = usable[0]
                a = await engine.level1_approach(client, lv, replace(base, wide_road_national=True), (lat, lon), pl.course_entry)
                row["approachOk"] = None if a is None else a.level_ok
                if (lat, lon) not in off_cache:
                    off_cache[(lat, lon)] = await run_plan(client, layers, base, st, lat, lon, False)
                off, off_s, _ = off_cache[(lat, lon)]
                on, on_s, cands = await run_plan(client, lv, base, st, lat, lon, True)
                ranks = [k + 1 for k, c in enumerate(on.chosen) if "practicePlace" in c.features] if on else []
                row |= {
                    "place": pl.name, "candidates": len(cands), "approachViolating": sum(1 for c in cands if c.features.get("approachViolations")),
                    "ranks": ranks, "in3": any(r <= APP_COUNT for r in ranks), "top": 1 in ranks,
                    "origTopKept": off is None or on is None or engine.path_hash(off.chosen[0].analysis.path) in
                    [engine.path_hash(c.analysis.path) for c in on.chosen],
                    "secs": [round(off_s, 3), round(on_s, 3)],
                }  # fmt: skip
                if args.save and row["in3"]:
                    for key, p in (("off", off), ("on", on)):
                        if p is not None:
                            (args.save / f"pp4r_{name}_{pt['n']}_{key}.json").write_text(
                                json.dumps(engine.render(p, engine.MAX_COUNT), ensure_ascii=False, indent=1) + "\n")
            rows.append(row)
            print(name, pt["n"], row.get("nearestM"), row.get("candidates"), row.get("ranks"), file=sys.stderr, flush=True)
        report[name] = {"places": len(store), "rows": rows}
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n")


if __name__ == "__main__":
    asyncio.run(main())
