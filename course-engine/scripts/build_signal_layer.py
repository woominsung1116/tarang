"""신호 교차로 레이어를 만든다.

--region korea(기본): data/signals_korea.json. 한국 전체 OSM highway=traffic_signals 노드 중 차량 신호로 볼 수 있는 것
  + 부산 공공 신호제어기(signals_busan_merged.json에서 busan_public 출처 점). 부산 밖 공공 신호 데이터는 없다(PROVENANCE).
  보행 신호 제외: crossing 태그가 있는(횡단보도 신호) 노드는 자동차 도로 교차점(선분 3개 이상)일 때만 남긴다.
  자동차 도로 위에 없는 노드(보행로·service 도로)는 뺀다.
--region busan: 아래 입력으로 data/signals_busan_merged.json(부산 범위, 지금까지의 방식 그대로).
--region crossroads: data/signals_crossroads.json. 교통안전 신호등 실시간 정보의 교차로 맵 정보(15157604, 원문
  data/public/signals/rti/crsrd_map_info/<최신 날짜>/)의 교차로 중심점을 60m 안 가장 가까운 자동차 도로 교차점으로 옮긴다.
  (상시점멸) 교차로는 뺀다(신호 좌회전 연습 대상이 아니다). 옮기지 못한 점은 버린다. 서버 설정 TARAANG_CROSSROAD_SIGNALS_FILE.

입력
- data/south-korea-latest.osm.pbf: 자동차 도로 교차점(연결 선분 3개 이상인 노드)
- data/signals_busan.json: OSM highway=traffic_signals 노드
- data/public/signals/busan_signals.json: 부산 공공 신호제어기(kind별)

사용: uv run --with osmium python scripts/build_signal_layer.py [--region korea|busan|crossroads]
"""

import argparse
import gzip
import json
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from tarang_course import regions
from tarang_course import signal_layer as sl

ROOT = Path(__file__).resolve().parents[1]
PBF = ROOT / "data" / "south-korea-latest.osm.pbf"
PUBLIC = ROOT / "data" / "public" / "signals" / "busan_signals.json"
RTI_RAW = ROOT / "data" / "public" / "signals" / "rti" / "crsrd_map_info"
PUBLIC_LIGHTS = ROOT / "data" / "facilities_korea" / "public_signals.json"  # 비교용(겹침 집계)만
ATTRIBUTION_RTI = "신호 교차로 데이터: 행정안전부 한국지역정보개발원, 공공데이터포털(data.go.kr)"
FLASHING = "상시점멸"
BUSAN_BBOX = (128.75, 34.88, 129.32, 35.40)  # min lon, min lat, max lon, max lat (generate_course.py와 같다)
# GraphHopper config의 ignored_highways를 뺀 자동차 도로
CAR_ROADS = {
    "motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential", "living_street",
    "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link",
}


def junctions(pbf: Path) -> list[tuple[float, float]]:
    """부산 범위 자동차 도로에서 선분 3개 이상이 만나는 노드. 길 두 개가 지나가는 교차(4)와 T자(3) 모두 포함."""
    import osmium

    minlon, minlat, maxlon, maxlat = BUSAN_BBOX
    degree: Counter[int] = Counter()
    where: dict[int, tuple[float, float]] = {}
    fp = osmium.FileProcessor(str(pbf)).with_locations().with_filter(osmium.filter.KeyFilter("highway"))
    for obj in fp:
        if not obj.is_way() or obj.tags.get("highway") not in CAR_ROADS:
            continue
        nodes = [n for n in obj.nodes if n.location.valid()]
        for a, b in zip(nodes, nodes[1:]):
            if a.ref == b.ref:
                continue
            for n in (a, b):
                if minlon <= n.lon <= maxlon and minlat <= n.lat <= maxlat:
                    degree[n.ref] += 1
                    where[n.ref] = (round(n.lat, 7), round(n.lon, 7))
    return [where[ref] for ref, d in degree.items() if d >= 3]


def junctions_near(pbf: Path, points: list[tuple[float, float]], radius_m: float) -> list[tuple[float, float]]:
    """points 반경 안 칸(약 110m 격자)에 든 자동차 도로 교차점(선분 3개 이상 노드). 한국 전체 노드를 세지 않으려고 칸으로 거른다."""
    import math

    import osmium

    cell = sl.GridIndex.CELL_DEG
    span = math.ceil(radius_m / (cell * 90_000))
    cells = {(math.floor(lat / cell) + di, math.floor(lon / cell) + dj)
             for lat, lon in points for di in range(-span, span + 1) for dj in range(-span, span + 1)}
    degree: Counter[int] = Counter()
    where: dict[int, tuple[float, float]] = {}
    fp = osmium.FileProcessor(str(pbf)).with_locations().with_filter(osmium.filter.KeyFilter("highway"))
    for obj in fp:
        if not obj.is_way() or obj.tags.get("highway") not in CAR_ROADS:
            continue
        nodes = [n for n in obj.nodes if n.location.valid()]
        for a, b in zip(nodes, nodes[1:]):
            if a.ref == b.ref:
                continue
            for n in (a, b):
                if (math.floor(n.lat / cell), math.floor(n.lon / cell)) in cells:
                    degree[n.ref] += 1
                    where[n.ref] = (round(n.lat, 7), round(n.lon, 7))
    return [where[ref] for ref, d in degree.items() if d >= 3]


def crossroad_rows() -> tuple[list[dict], dict]:
    """가장 최근 날짜 폴더의 원문 행. 반환: (행, manifest)."""
    day = max(p for p in RTI_RAW.iterdir() if (p / "manifest.json").exists())
    manifest = json.loads((day / "manifest.json").read_text())
    rows = []
    for page in manifest["pages"]:
        doc = json.loads(gzip.decompress((day / page["file"]).read_bytes()))
        rows += (doc["body"].get("items") or {}).get("item") or []
    return rows, manifest


def build_crossroads() -> None:
    started = time.time()
    rows, manifest = crossroad_rows()
    stats: Counter[str] = Counter(rows=len(rows))
    controllers = []
    for r in rows:
        if FLASHING in r["crsrdNm"]:
            stats["excluded_flashing"] += 1
            continue
        try:
            lat, lon = float(r["mapCtptIntLat"]), float(r["mapCtptIntLot"])
        except (TypeError, ValueError):
            stats["no_coordinates"] += 1
            continue
        if not regions.in_bbox(regions.KOREA_BBOX, lat, lon):
            stats["outside_korea"] += 1
            continue
        controllers.append({"lat": lat, "lon": lon, "kind": "intersection", "id": f"rti:{r['stdgCd']}:{r['crsrdId']}",
                            "region": r["lclgvNm"]})
    junction_points = junctions_near(PBF, [(c["lat"], c["lon"]) for c in controllers], sl.SNAP_RADIUS_M)
    snapped, snap_stats = sl.snap_controllers(controllers, junction_points, source="rti_crossroads")
    region_of = {c["id"]: c["region"] for c in controllers}
    by_region: dict[str, Counter[str]] = {}
    for c in controllers:
        by_region.setdefault(c["region"], Counter())["input"] += 1
    for p in snapped:
        reg = region_of[p["ids"][0]]
        by_region[reg]["snapped"] += len(p["ids"])
        by_region[reg]["points"] += 1
    # 기존 신호 점(기본 레이어·공공 신호등)과 30m 안에 겹치는지: 집계만 한다(파일은 이 레이어 점을 모두 담아 따로 켜고 끌 수 있게)
    base = sl.GridIndex([(p["lat"], p["lon"]) for p in json.loads(sl.KOREA_FILE.read_text())["points"]])
    lights = []
    if PUBLIC_LIGHTS.exists():
        raw = json.loads(PUBLIC_LIGHTS.read_text())
        la, lo, ar = (raw["fields"].index(k) for k in ("lat", "lon", "leftArrow"))
        lights = [(row[la], row[lo]) for row in raw["rows"] if row[ar] is not None]
    lights_index = sl.GridIndex(lights)
    overlap: Counter[str] = Counter()
    for p in snapped:
        b = base.nearest(p["lat"], p["lon"], sl.DEDUPE_RADIUS_M) is not None
        v = lights_index.nearest(p["lat"], p["lon"], sl.DEDUPE_RADIUS_M) is not None
        overlap["base_layer" if b else "no_base"] += 1
        overlap["public_lights" if v else "no_public_lights"] += 1
        overlap["new_vs_both"] += not b and not v
        if not b and not v:
            by_region[region_of[p["ids"][0]]]["new"] += 1
    areas = []
    for reg in sorted(by_region):
        pts = [(p["lat"], p["lon"]) for p in snapped if region_of[p["ids"][0]] == reg]
        if pts:
            areas.append({"text": ATTRIBUTION_RTI, "region": reg, "bbox": [min(q[1] for q in pts), min(q[0] for q in pts),
                                                                           max(q[1] for q in pts), max(q[0] for q in pts)]})
    snap_d = sorted(p["snapDistanceM"] for p in snapped)
    layer = {
        "generated": datetime.now(UTC).strftime("%Y-%m-%d"),
        "description": "신호 교차로(교통안전 신호등 실시간 정보의 교차로 맵 정보 15157604, 상시점멸 제외)를 가장 가까운 자동차 도로 교차점에 붙인 것",
        "attribution": [],
        "attributionAreas": areas,
        "source": {"publicDataPk": manifest["publicDataPk"], "retrievedAt": manifest["retrievedAt"], "rows": manifest["rows"]},
        "method": {"snap_radius_m": sl.SNAP_RADIUS_M, "excluded": f"교차로명에 '{FLASHING}'", "overlap_radius_m": sl.DEDUPE_RADIUS_M,
                   "junction": "자동차 도로 선분 3개 이상이 만나는 OSM 노드"},
        "stats": {**stats, **{("candidates" if k == "input" else k): v for k, v in snap_stats.items() if k != "excluded_kind"}, "junctions_considered": len(junction_points),
                  "points": len(snapped), "snap_distance_m_median": snap_d[len(snap_d) // 2] if snap_d else None,
                  "overlap": dict(overlap), "by_region": {k: dict(v) for k, v in by_region.items()}},
        "points": snapped,
    }
    tmp = sl.CROSSROADS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(layer, ensure_ascii=False, separators=(",", ":")) + "\n")
    tmp.replace(sl.CROSSROADS_FILE)
    print(json.dumps(layer["stats"], ensure_ascii=False, indent=1))
    print(f"-> {sl.CROSSROADS_FILE} ({sl.CROSSROADS_FILE.stat().st_size // 1024}KB, {time.time() - started:.0f}s)")


def signals_korea(pbf: Path) -> tuple[list[list[float]], dict[str, int]]:
    """한국 전체 OSM 신호 노드 중 차량 신호로 볼 것. 반환: ([lat, lon] 목록, 집계)."""
    import osmium

    nodes: dict[int, tuple[float, float, bool]] = {}  # id → (lat, lon, 횡단보도 신호 태그)
    for n in osmium.FileProcessor(str(pbf), osmium.osm.NODE).with_filter(osmium.filter.TagFilter(("highway", "traffic_signals"))):
        crossing = n.tags.get("crossing") not in (None, "no") or n.tags.get("traffic_signals") == "pedestrian_crossing"
        nodes[n.id] = (round(n.lat, 7), round(n.lon, 7), crossing)
    degree: Counter[int] = Counter()
    for w in osmium.FileProcessor(str(pbf), osmium.osm.WAY).with_filter(osmium.filter.KeyFilter("highway")):
        if w.tags.get("highway") not in CAR_ROADS:
            continue
        refs = [nd.ref for nd in w.nodes]
        for a, b in zip(refs, refs[1:]):
            if a == b:
                continue
            for r in (a, b):
                if r in nodes:
                    degree[r] += 1
    stats = {"osm_signal_nodes": len(nodes), "not_on_car_road": 0, "pedestrian_crossing_not_junction": 0, "kept": 0}
    out = []
    for ref, (lat, lon, crossing) in nodes.items():
        d = degree.get(ref, 0)
        if d == 0:
            stats["not_on_car_road"] += 1
        elif crossing and d < 3:
            stats["pedestrian_crossing_not_junction"] += 1
        else:
            stats["kept"] += 1
            out.append([lat, lon])
    return out, stats


def build_korea() -> None:
    started = time.time()
    osm, stats = signals_korea(PBF)
    busan = json.loads(sl.MERGED_FILE.read_text())["points"]
    public = [
        {"lat": p["lat"], "lon": p["lon"], "sources": ["busan_public"], "ids": p["ids"], "snapDistanceM": p["snapDistanceM"]}
        for p in busan
        if "busan_public" in p["sources"]
    ]
    points = sl.merge(osm, public)
    layer = {
        "generated": datetime.now(UTC).strftime("%Y-%m-%d"),
        "description": "한국 전체 신호 교차로(차량 신호). OSM traffic_signals(보행 신호 제외) + 부산 공공 신호제어기(부산만)",
        "attribution": [],
        # 범위가 있는 출처는 경로가 그 범위에 있을 때만 응답 dataNotes에 붙인다(SignalIndex.attribution_at)
        "attributionAreas": [{"text": sl.ATTRIBUTION_BUSAN, "bbox": list(regions.BUSAN_BBOX)}],
        "method": {
            "osm": "highway=traffic_signals, 자동차 도로 위, crossing 태그가 있으면 교차점(선분 3개 이상)만",
            "busan_public": f"{sl.MERGED_FILE.name}의 busan_public 점(교차점에 붙인 것)",
            "dedupe_radius_m": sl.DEDUPE_RADIUS_M,
        },
        "stats": {**stats, "busan_public_points": len(public), "merged_points": len(points),
                  "by_source": dict(Counter("+".join(sorted(p["sources"])) for p in points))},
        "points": points,
    }
    tmp = sl.KOREA_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(layer, ensure_ascii=False, separators=(",", ":")) + "\n")
    tmp.replace(sl.KOREA_FILE)
    print(json.dumps(layer["stats"], ensure_ascii=False, indent=1))
    print(f"-> {sl.KOREA_FILE} ({sl.KOREA_FILE.stat().st_size // 1024}KB, {time.time() - started:.0f}s)")


def build_busan() -> None:
    junction_points = junctions(PBF)
    osm = json.loads(sl.OSM_ONLY_FILE.read_text())
    public = json.loads(PUBLIC.read_text())
    snapped, stats = sl.snap_controllers(public, junction_points)
    points = sl.merge(osm, snapped)
    by_source = Counter("+".join(sorted(p["sources"])) for p in points)
    snap_d = sorted(p["snapDistanceM"] for p in snapped)
    layer = {
        "generated": datetime.now(UTC).strftime("%Y-%m-%d"),
        "description": "신호 교차로(차량 신호). OSM traffic_signals + 부산 공공 신호제어기를 가장 가까운 도로 교차점에 붙인 것",
        "attribution": [sl.ATTRIBUTION_BUSAN],
        "method": {
            "public_kinds": sorted(sl.VEHICLE_KINDS),
            "snap_radius_m": sl.SNAP_RADIUS_M,
            "dedupe_radius_m": sl.DEDUPE_RADIUS_M,
            "junction": "자동차 도로 선분 3개 이상이 만나는 OSM 노드",
        },
        "stats": {
            **stats,
            "junctions": len(junction_points),
            "snapped_points": len(snapped),
            "snap_distance_m_median": snap_d[len(snap_d) // 2] if snap_d else None,
            "osm_points": len(osm),
            "merged_points": len(points),
            "by_source": dict(by_source),
            "public_kind_counts": dict(Counter(p["kind"] for p in public)),
        },
        "points": points,
    }
    tmp = sl.MERGED_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(layer, ensure_ascii=False, separators=(",", ":")) + "\n")
    tmp.replace(sl.MERGED_FILE)
    print(json.dumps(layer["stats"], ensure_ascii=False, indent=1))
    print(f"-> {sl.MERGED_FILE} ({sl.MERGED_FILE.stat().st_size // 1024}KB)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", choices=["korea", "busan", "crossroads"], default="korea")
    args = ap.parse_args()
    {"korea": build_korea, "busan": build_busan, "crossroads": build_crossroads}[args.region]()


if __name__ == "__main__":
    main()
