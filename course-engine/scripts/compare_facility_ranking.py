"""시설 순위 보탬(TARAANG_FACILITY_RANKING) 끔/켬 비교: 21곳 × 1–3단계. 로컬 GraphHopper가 떠 있어야 한다(운영 서버 금지).

설정은 README 3장 실측 구성(회전 제한 그래프 8990 + 금지 회전 + 공공 신호등 + 신호 교차로 + 시설 레이어)이고, 내비 확인 마감을
넉넉히 둬(50초) 같은 입력이면 같은 결과가 나오게 한다. 칸마다 끔·켬을 번갈아 먼저 돌려 경로 엔진 캐시 덕을 한쪽만 보지 않게 한다.

칸마다 남기는 것: 미충족(앱 기본 count 3 안에 위반 있는 코스), 1위 seed·경로 해시·내비 일치·시설 수(감속 시설·신호 없는
횡단보도·속도 단속 카메라), 응답 시간, 끔 응답의 sha1(고정 시각으로 render한 count 5 JSON. 바꾸기 전 코드와 바이트 비교용).

사용: uv run python scripts/compare_facility_ranking.py out.jsonl [--gh http://127.0.0.1:8990] [--off-only]
--off-only: 끔만 돌린다(시설 순위 보탬이 없는 이전 코드로 같은 스크립트를 돌려 끔 응답 해시를 비교할 때)
"""

import argparse
import asyncio
import hashlib
import json
import sys
import time
from dataclasses import replace
from datetime import UTC, datetime

from tarang_course import engine
from tarang_course.server import Settings, create_app

# README 3장 실측 21곳(요청 좌표)
PLACES = {
    "강남역": (37.498, 127.028), "양재": (37.485, 127.034), "잠실": (37.511, 127.086), "목동": (37.527, 126.875),
    "상계": (37.660, 127.070), "판교": (37.413, 127.095), "정자": (37.366, 127.108), "주엽": (37.670, 126.762),
    "송도": (37.392, 126.645), "해운대": (35.170, 129.176), "둔산": (36.351, 127.385), "상무": (35.152, 126.851),
    "세종": (36.504, 127.265), "부산대": (35.231, 129.084), "노원": (37.655, 127.061), "수성": (35.858, 128.630),
    "삼산": (35.540, 129.338), "영통": (37.255, 127.071), "전주": (35.824, 127.148), "청주": (36.635, 127.489),
    "제주": (33.499, 126.531),
}  # fmt: skip
APP_COUNT = 3  # 앱 기본 count. 미충족 칸은 이 안에 위반 있는 코스가 있는 칸
NOW = datetime(2026, 12, 1, tzinfo=UTC)


def facility_counts(path, store) -> dict:
    from tarang_course.facilities import calming_hits, course_hits

    hits = course_hits(path, store)
    return {"calming": len(calming_hits(hits)), "unsig": len(hits["unsignalizedCrossings"]), "cams": len(hits["speedCameras"])}


async def one(state, st, lat, lon, level, ranking: bool | None) -> dict:
    features = state.features if ranking is None else replace(state.features, facility_ranking=ranking)
    loop = asyncio.get_running_loop()
    t0 = time.perf_counter()
    p = await engine.plan(state.client, state.layers, lat, lon, level, engine.MAX_COUNT, st.seeds, now=NOW,
                          nav_deadline=loop.time() + st.nav_deadline_s, features=features)  # fmt: skip
    secs = time.perf_counter() - t0
    body = engine.render(p, engine.MAX_COUNT)
    top = p.chosen[0]
    out = {
        "secs": round(secs, 3),
        "unmet": any(c.violations for c in p.chosen[:APP_COUNT]),
        "strict": sum(1 for c in p.chosen[:APP_COUNT] if not c.violations),
        "top": {"seed": top.seed, "hash": engine.path_hash(top.analysis.path), "nav": p.nav[top.seed][1],
                "km": round(top.analysis.distance_m / 1000, 2), "penalty": top.penalty},
        "sha1": hashlib.sha1(json.dumps(body, ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
    }  # fmt: skip
    if ranking is not None and state.layers.facilities is not None:
        out["top"]["fac"] = facility_counts(top.analysis.path, state.layers.facilities)
    return out


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--gh", default="http://127.0.0.1:8990")
    ap.add_argument("--off-only", action="store_true")
    args = ap.parse_args()
    st = Settings(
        gh_url=args.gh, turns_file="data/turn_restrictions_korea.json", extra_signals_file="data/facilities_korea/public_signals.json",
        crossroad_signals_file="data/signals_crossroads.json", facilities_dir="data/facilities_korea",
        gh_timeout_s=8, deadline_s=60, nav_deadline_s=50,
    )  # fmt: skip
    app = create_app(st)
    async with app.router.lifespan_context(app):
        state = app.state
        with open(args.out, "w") as f:
            i = 0
            for level in (1, 2, 3):
                for name, (lat, lon) in PLACES.items():
                    row = {"place": name, "level": level}
                    if args.off_only:
                        row["off"] = await one(state, st, lat, lon, level, None)
                    else:
                        order = (False, True) if i % 2 == 0 else (True, False)
                        for ranking in order:
                            row["on" if ranking else "off"] = await one(state, st, lat, lon, level, ranking)
                    i += 1
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
                    f.flush()
                    print(name, level, file=sys.stderr)


if __name__ == "__main__":
    asyncio.run(main())
