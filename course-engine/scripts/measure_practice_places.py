"""연습 장소 추천(GET /v1/practice-places) 실측: 21곳 표본(compare_facility_ranking.PLACES) + 예시 응답. 로컬 GraphHopper만(운영 서버 금지).

칸마다 남기는 것: 3km 안 후보 수, 추천 1위(이름·종류·거리·면수·무료·운영 중), 후보 중 지금 운영 중 비율(모름 제외 전·후),
검사한 접근 경로 중 1단계 위반 비율과 그 경고 문장. 시각은 고정(평일 낮)이라 같은 데이터면 같은 결과다. 접근 검사 마감은 넉넉히 둔다.

사용: uv run python scripts/measure_practice_places.py out.json [--gh http://127.0.0.1:8990] [--no-gh]
--no-gh: 경로 엔진 없이(접근 검사 null) 후보·순서만
"""

import argparse
import asyncio
import json
import re
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_facility_ranking import PLACES  # noqa: E402

from tarang_course import places  # noqa: E402
from tarang_course.server import Settings, create_app  # noqa: E402

NOW = datetime(2026, 12, 1, 14, 0, tzinfo=places.KST)  # 화요일 14시(KST)
EXAMPLES = {"UX 스튜디오": (37.49398, 127.02989), "부산대": (35.2310, 129.0840)}


class NoGH:
    async def route(self, points, custom_model=None, pass_through=False):
        raise places.RouteNotFound("no graphhopper")  # 접근 null(검사 못 함). 무응답이면 recommend가 요청 전체를 실패시킨다


async def one(state, store, client, lat, lon) -> dict:
    lat, lon = round(lat, 3), round(lon, 3)  # 서버와 같이 반올림한 출발지
    found = store.near(lat, lon, places.RADIUS_M)
    opens = [places.open_now(p.schedule, NOW) for _, p in found]
    t0 = time.perf_counter()
    try:
        r = await places.recommend(client, state.layers, store, lat, lon, now=NOW, approach_timeout_s=30, features=state.features)
    except places.NoPlace:
        return {"candidates": 0}
    secs = time.perf_counter() - t0
    body = r.body(places.MAX_PLACES)
    checked = [p["approach"] for p in body["places"] if p["approach"] is not None]
    top = body["places"][0]
    return {
        "candidates": len(found),
        "underground": sum(1 for _, p in found if p.kind == places.UNDERGROUND),
        "openShare": round(sum(o is True for o in opens) / len(opens), 2),
        "unknownShare": round(sum(o is None for o in opens) / len(opens), 2),
        "approachChecked": len(checked),
        "approachViolations": sum(1 for a in checked if not a["levelOk"]),
        # 위반 접근의 경고 문장(숫자는 N으로). 문장 없는 위반(신호 좌회전 3회 이상 등)은 "(문장 없음)"
        "violationWarnings": dict(Counter(
            w for a in checked if not a["levelOk"] for w in ([re.sub(r"\d+", "N", x) for x in a["warnings"]] or ["(문장 없음)"])
        )),
        "top": {k: top[k] for k in ("name", "kind", "distanceM", "capacity", "free", "openNow", "hours")}
        | {"approachOk": top["approach"]["levelOk"] if top["approach"] else None},
        "secs": round(secs, 2),
        "body": body,
    }


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--gh", default="http://127.0.0.1:8990")
    ap.add_argument("--no-gh", action="store_true")
    args = ap.parse_args()
    st = Settings(
        gh_url=args.gh, turns_file="data/turn_restrictions_korea.json", extra_signals_file="data/facilities_korea/public_signals.json",
        crossroad_signals_file="data/signals_crossroads.json", practice_places_file="data/practice_places_korea.json",
        gh_timeout_s=8, deadline_s=60, nav_deadline_s=50,
    )  # fmt: skip
    app = create_app(st)
    async with app.router.lifespan_context(app):
        state = app.state
        store = state.server_layers.practice_places
        client = NoGH() if args.no_gh else state.client
        out = {"now": NOW.isoformat(), "graphhopper": None if args.no_gh else args.gh, "samples": {}, "examples": {}}
        for name, (lat, lon) in {**PLACES, **EXAMPLES}.items():
            row = await one(state, store, client, lat, lon)
            (out["examples"] if name in EXAMPLES else out["samples"])[name] = row
            print(name, json.dumps({k: v for k, v in row.items() if k != "body"}, ensure_ascii=False), flush=True)
    for row in out["samples"].values():
        row.pop("body", None)
    args.out.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n")


if __name__ == "__main__":
    asyncio.run(main())
