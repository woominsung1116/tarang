"""연습 코스 생성 CLI. 엔진은 tarang_course 패키지에 있다.

사용:
  uv run --no-project --with osmium python generate_course.py signals data/south-korea-latest.osm.pbf [--region busan|korea]
    OSM highway=traffic_signals 노드만(보행 신호 제외 없음). busan → data/signals_busan.json, korea → data/signals_osm_korea.json.
    서버가 쓰는 한국 전체 신호 레이어(보행 신호 제외 + 부산 공공 신호)는 scripts/build_signal_layer.py --region korea
  uv run python generate_course.py course 35.2310 129.0840 --level 1
"""

import argparse
import asyncio
import json
from pathlib import Path

from tarang_course.regions import REGIONS

SIGNALS_FILES = {"busan": Path(__file__).parent / "data" / "signals_busan.json",
                 "korea": Path(__file__).parent / "data" / "signals_osm_korea.json"}


def extract_signals(pbf: str, region: str = "busan") -> None:
    import osmium

    SIGNALS_FILE = SIGNALS_FILES[region]
    minlon, minlat, maxlon, maxlat = REGIONS[region]
    pts = []
    for n in osmium.FileProcessor(pbf, osmium.osm.NODE).with_filter(osmium.filter.TagFilter(("highway", "traffic_signals"))):
        if minlon <= n.lon <= maxlon and minlat <= n.lat <= maxlat:
            pts.append([n.lat, n.lon])
    SIGNALS_FILE.write_text(json.dumps(pts))
    print(f"{len(pts)} signals -> {SIGNALS_FILE}")


async def course(lat: float, lon: float, level: int, count: int, seeds: int, gh: str) -> None:
    from tarang_course import engine
    from tarang_course.graphhopper import GraphHopperClient
    from tarang_course.server import Settings, load_roads, load_signals, load_zones

    s = Settings()  # 서버와 같은 레이어(한국 전체가 있으면 그것, 없으면 부산)
    signals = load_signals(s.signals_file)
    client = GraphHopperClient(gh)
    try:
        result = await engine.generate(client, signals, lat, lon, level, count, seeds=seeds,
                                       zones=load_zones(s.zones_dir, s.school_zone_buffer_m), roads=load_roads(s.roads_file))
    finally:
        await client.aclose()
    for note in result["dataNotes"]:
        print(f"* {note}")
    for c in result["courses"]:
        print(f"{c['id']}  {c['distanceM']}m  {c['title']}  {c['skillCounts']}")
        for w in c["warnings"]:
            print(f"    ! {w}")
        for m in c["maneuvers"]:
            print(f"    {m['index']:>2}. {m['distanceFromStartM']:>7.0f}m {m['skill']:<21} {m['confidence']:<8} {m['street']}")


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("signals")
    s.add_argument("pbf")
    # 기본값 busan: build_all.py와 부산 신호 레이어(signals_busan_merged.json)가 이 출력을 입력으로 쓴다
    s.add_argument("--region", choices=sorted(SIGNALS_FILES), default="busan")
    c = sub.add_parser("course")
    c.add_argument("lat", type=float)
    c.add_argument("lon", type=float)
    c.add_argument("--level", type=int, default=1, choices=[1, 2, 3, 4])
    c.add_argument("--count", type=int, default=3)
    c.add_argument("--seeds", type=int, default=20)
    c.add_argument("--gh", default="http://localhost:8989")
    args = ap.parse_args()
    if args.cmd == "signals":
        extract_signals(args.pbf, args.region)
    else:
        asyncio.run(course(args.lat, args.lon, args.level, args.count, args.seeds, args.gh))


if __name__ == "__main__":
    main()
