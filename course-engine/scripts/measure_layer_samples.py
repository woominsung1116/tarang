"""표본 7곳 반경 1km에서 레이어별 개수와 도로 타일 채움률·한적한 길 길이(roads_korea ↔ v2 ↔ v3)을 잰다. 읽기만 한다.

사용: uv run python scripts/measure_layer_samples.py [--json out.json]
"""

import argparse
import json
from collections import Counter
from pathlib import Path

from tarang_course import facilities, roads
from tarang_course.geo import haversine

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = {
    "강남역": (37.498, 127.028), "잠실": (37.511, 127.086), "목동": (37.527, 126.875), "판교": (37.413, 127.095),
    "일산 주엽": (37.670, 126.762), "해운대 신시가지": (35.170, 129.176), "부산대": (35.231, 129.084),
}
# 도로 타일 비교에만 쓰는 곳(v2에서 한적한 길이 크게 준 곳). 좌표는 알고리즘 실측 21곳과 같다
ROAD_ONLY = {"송도": (37.392, 126.645), "삼산": (35.540, 129.338), "제주": (33.499, 126.531), "세종": (36.504, 127.265)}
ROAD_DIRS = {"v1": "roads_korea", "v2": "roads_korea_v2", "v3": "roads_korea_v3"}
RADIUS_M = 1000
LAYERS = [facilities.SPEED_BUMPS, facilities.CROSSINGS, facilities.CAMERAS, facilities.PARKING, facilities.SIGNS,
          facilities.PUBLIC_SIGNALS, facilities.STOP_GIVE_WAY, facilities.ROUNDABOUTS, facilities.SCHOOLS, facilities.BARRIERS,
          "oneway_roads"]


def road_stats(directory: Path, lat: float, lon: float) -> dict | None:
    """반경 안에 꼭짓점이 하나라도 든 way의 차로·관측 제한속도 채움(개수 기준)."""
    if not (directory / "index.json").exists():
        return None
    tiled = roads.load_road_layer(directory)
    pad = RADIUS_M / 111_320 * 1.3
    layer = tiled.layer_for(lat - pad, lon - pad, lat + pad, lon + pad)
    if layer is None:
        return None
    ways = [w for w in layer.ways if any(haversine(lat, lon, *c) <= RADIUS_M for c in w["coords"])]
    n = len(ways) or 1
    by_class = Counter(w["highway"] for w in ways)
    quiet = sum(roads._quiet_way(w) for w in ways)
    local = [w for w in ways if w["highway"] in roads.QUIET_CLASSES]

    def km_inside(group):
        """선분 중점이 반경 안인 부분의 길이 합(km)."""
        total = 0.0
        for w in group:
            for a, b in zip(w["coords"], w["coords"][1:]):
                if haversine(lat, lon, (a[0] + b[0]) / 2, (a[1] + b[1]) / 2) <= RADIUS_M:
                    total += haversine(*a, *b)
        return round(total / 1000, 1)

    return {
        "localKm": km_inside(local), "quietKm": km_inside([w for w in local if roads._quiet_way(w)]),
        "localNotQuiet": sum(not roads._quiet_way(w) for w in local),
        "ways": len(ways),
        "lanesPct": round(100 * sum(w["lanes"] is not None for w in ways) / n, 1),
        "speedVerifiedPct": round(100 * sum(w["speedSource"] in roads.VERIFIED_SOURCES for w in ways) / n, 1),
        "tertiaryLanesPct": round(100 * sum(w["lanes"] is not None for w in ways if w["highway"] == "tertiary") / (by_class["tertiary"] or 1), 1),
        "classUnverified": sum(w["speedSource"] == "class_unverified" for w in ways),
        "quietWays": quiet,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()
    store = facilities.FacilityStore()
    out = {}
    for name, (lat, lon) in ROAD_ONLY.items():
        out[name] = {"roads": {v: road_stats(ROOT / "data" / d, lat, lon) for v, d in ROAD_DIRS.items()}}
        print(name, json.dumps(out[name], ensure_ascii=False))
    for name, (lat, lon) in SAMPLES.items():
        row: dict = {"roads": {v: road_stats(ROOT / "data" / d, lat, lon) for v, d in ROAD_DIRS.items()}}
        turns = store.turns().near(lat, lon, RADIUS_M)
        row["turnRules"] = dict(Counter(f"{t.source}:{t.kind}" for t in turns))
        row["layers"] = {}
        for layer in LAYERS:
            rows = store.layer(layer).near(lat, lon, RADIUS_M)
            cell: dict = {"n": len(rows)}
            if rows and "sources" in rows[0]:
                cell["bySource"] = dict(Counter("+".join(r["sources"]) for r in rows))
            if rows and "carRoad" in rows[0]:
                cell["onCourseRoad"] = sum(r["carRoad"] is not False for r in rows)
            if layer == facilities.CROSSINGS:
                cell["unsignalized"] = sum(r["signals"] is False for r in rows)
            if layer == facilities.CAMERAS:
                cell["speed"] = sum(bool(r["speedLimitKmh"]) for r in rows)
            if layer == facilities.SIGNS:
                cell["unprotectedLeft329"] = sum(r["signNo"] == facilities.SIGN_UNPROTECTED_LEFT for r in rows)
            if layer == facilities.PARKING:
                cell["public"] = sum(bool(r["public"]) for r in rows)
            if layer == facilities.PUBLIC_SIGNALS:
                cell["leftArrow"] = sum(bool(r["leftArrow"]) for r in rows)
            row["layers"][layer] = cell
        out[name] = row
        print(name, json.dumps(row, ensure_ascii=False))
    if args.json:
        args.json.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n")


if __name__ == "__main__":
    main()
