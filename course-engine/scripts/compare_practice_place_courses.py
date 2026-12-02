"""1단계 연습 장소에서 시작하는 후보(practice_place_courses) 끔/켬 비교(README 3장 "연습 장소에서 시작하는 후보"). 로컬 GraphHopper가
떠 있어야 한다(운영 서버 금지).

설정은 운영 레이어 조합(회전 제한 그래프 8990 + 금지 회전 + 공공 신호등 + 신호 교차로 + 시설 + 제한속도 타일 v3) + 연습 장소 레이어
(data/practice_places_korea.json)이고 큰길 전국 판정(wide_road_national)을 켠다. 내비 확인 마감 4초(서버 기본), 장소 운영 중 판단은
화요일 14시(KST) 고정. 칸마다 끔·켬 순서를 번갈아 경로 엔진 캐시 덕을 한쪽만 보지 않게 한다.

칸마다: 장소 시작 후보(접근 위반 포함), count 3·5 응답에 든 장소 코스와 순위, 1위 변화와 그 이유(위반·좌회전·회전·거리·시작 거리),
원래 1위가 남았는지, 접근 위반 때문에 원래 1위 뒤로 간 장소 코스, 응답 시간. --save 폴더를 주면 장소 코스가 응답에 든 칸과 UX·부산대의
켬·끔 응답(count 5)을 pp4_<곳>_<끔|켬>.json으로 남긴다.

사용: uv run python scripts/compare_practice_place_courses.py out.json [--gh http://127.0.0.1:8990] [--save 폴더]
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
sys.path.insert(0, str(ROOT / "scripts"))

from compare_facility_ranking import APP_COUNT, PLACES  # noqa: E402

from tarang_course import engine, places  # noqa: E402
from tarang_course.graphhopper import GraphHopperClient  # noqa: E402
from tarang_course.server import Settings, features_of, load_layers  # noqa: E402

NOW = datetime(2026, 12, 1, 14, 0, tzinfo=ZoneInfo("Asia/Seoul"))
EXAMPLES = {"UX": (37.494, 127.030), "부산대": (35.231, 129.084)}
found: list = []


def summary(c, p) -> dict:
    v = engine.rank_violations(c)
    return {"seed": c.seed, "hash": engine.path_hash(c.analysis.path), "m": c.analysis.distance_m, "startM": round(c.start_offset_m),
            "violations": [(x.skill, x.count) for x in c.violations], "rankViolations": [(x.skill, x.count) for x in v],
            "fallbackCost": engine.fallback_cost(c), "lefts": engine._lefts(c), "turns": engine._turns(c), "nav": p.nav[c.seed][1],
            "place": c.features.get("practicePlace", {}).get("id"), "aisle": "aisle" in c.features}  # fmt: skip


async def one(client, layers, base, st, lat, lon, on: bool):
    found.clear()
    t0 = time.perf_counter()
    p = await engine.plan(client, layers, lat, lon, 1, engine.MAX_COUNT, st.seeds, now=NOW,
                          nav_deadline=asyncio.get_running_loop().time() + st.nav_deadline_s,
                          features=replace(base, wide_road_national=True, practice_place_courses=on))  # fmt: skip
    return p, time.perf_counter() - t0, list(found)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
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
        practice_places_file="data/practice_places_korea.json",
    )  # fmt: skip
    layers, base = load_layers(st), features_of(st)
    client = GraphHopperClient(st.gh_url, st.gh_timeout_s, st.gh_max_concurrency)
    rows = {}
    for i, (name, (lat, lon)) in enumerate({**EXAMPLES, **PLACES}.items()):
        runs = {}
        for on in (False, True) if i % 2 == 0 else (True, False):
            runs[on] = await one(client, layers, base, st, lat, lon, on)
        (off, off_s, _), (pon, on_s, cands) = runs[False], runs[True]
        top = off.chosen[0]
        ids = [engine.path_hash(c.analysis.path) for c in pon.chosen]
        place_rank = {k + 1: c for k, c in enumerate(pon.chosen) if "practicePlace" in c.features}
        demoted = [c for c in cands if c.features.get("approachViolations") and
                   (not place_rank or all(c.seed != x.seed for x in place_rank.values()) or
                    ids.index(engine.path_hash(c.analysis.path)) > ids.index(engine.path_hash(top.analysis.path)))]  # fmt: skip
        rows[name] = {
            "candidates": [summary(c, pon) if c.seed in pon.nav else {"seed": c.seed, "place": c.features["practicePlace"]["id"],
                           "m": c.analysis.distance_m, "startM": round(c.start_offset_m),
                           "rankViolations": [(x.skill, x.count) for x in engine.rank_violations(c)]} for c in cands],  # fmt: skip
            "in3": {r: c.features["practicePlace"]["id"] for r, c in place_rank.items() if r <= APP_COUNT},
            "in5": {r: c.features["practicePlace"]["id"] for r, c in place_rank.items()},
            "topChanged": engine.path_hash(pon.chosen[0].analysis.path) != engine.path_hash(top.analysis.path),
            "offTop": summary(top, off), "onTop": summary(pon.chosen[0], pon),
            "origTopKept": engine.path_hash(top.analysis.path) in ids,
            "approachDemoted": [c.features["practicePlace"]["id"] for c in demoted],
            "secs": [round(off_s, 3), round(on_s, 3)],
        }
        if args.save and (name in EXAMPLES or place_rank):
            for key, p in (("off", off), ("on", pon)):
                (args.save / f"pp4_{name}_{key}.json").write_text(json.dumps(engine.render(p, engine.MAX_COUNT), ensure_ascii=False, indent=1) + "\n")
        print(name, len(cands), rows[name]["in5"], file=sys.stderr, flush=True)
    args.out.write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n")


if __name__ == "__main__":
    asyncio.run(main())
