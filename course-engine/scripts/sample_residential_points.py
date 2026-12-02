"""주택가 표본 점(README 3장 "주택가 표본"): OSM landuse=residential 면 안의 무작위 점 N개(시드 고정)를 아파트 단지 밖에서 고른다.

- 면 고르기: 넓이 × 그 면에서 가장 가까운 시·구 인구(OSM place=city|borough 점의 population 태그, popnodes.json)에 비례. 인구가
  많은 곳에서 더 뽑힌다. 가까운 인구 점이 POP_REACH_M 밖이면 가장 작은 인구값을 쓴다.
- 점: 고른 면 안의 균등 무작위 점(거절 표집).
- 아파트 단지 밖: 면 이름에 "아파트"가 들어 있지 않고, 점에서 APT_NEAR_M 안에 building=apartments 건물이 APT_CLUSTER개 미만인
  점만(단독·다세대 주거지). 버린 사유별 수를 남긴다.

사용: uv run --with osmium python scripts/sample_residential_points.py popnodes.json out.json [--n 200] [--seed 20261202]
"""

import argparse
import json
import math
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PBF = ROOT / "data" / "south-korea-latest.osm.pbf"
POP_REACH_M = 30_000
APT_NEAR_M = 100
APT_CLUSTER = 2
CELL = 0.01


def haversine(lat1, lon1, lat2, lon2) -> float:
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def inside(lat, lon, ring) -> bool:
    hit = False
    for (la1, lo1), (la2, lo2) in zip(ring, ring[1:] + ring[:1]):
        if (la1 > lat) != (la2 > lat) and lon < lo1 + (lat - la1) * (lo2 - lo1) / (la2 - la1):
            hit = not hit
    return hit


def area_m2(ring) -> float:
    lat0 = sum(p[0] for p in ring) / len(ring)
    kx, ky = 111_320.0 * math.cos(math.radians(lat0)), 111_320.0
    xy = [(lo * kx, la * ky) for la, lo in ring]
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(xy, xy[1:] + xy[:1]))) / 2


def read(pbf: Path):
    import osmium

    residential, apartments = [], []
    for o in osmium.FileProcessor(str(pbf), osmium.osm.NODE | osmium.osm.WAY).with_locations():
        if not o.is_way():
            continue
        if o.tags.get("landuse") != "residential" and o.tags.get("building") != "apartments":
            continue
        line = [(n.lat, n.lon) for n in o.nodes if n.location.valid()]
        if len(line) < 4 or line[0] != line[-1]:
            continue
        if o.tags.get("landuse") == "residential":
            residential.append({"name": o.tags.get("name") or "", "ring": line[:-1]})
        else:
            apartments.append((sum(p[0] for p in line) / len(line), sum(p[1] for p in line) / len(line)))
    return residential, apartments


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("popnodes", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--n", type=int, default=200)
    ap.add_argument("--seed", type=int, default=20261202)
    args = ap.parse_args()
    rng = random.Random(args.seed)
    pop = [x for x in json.loads(args.popnodes.read_text()) if x["place"] in ("city", "borough") and 33 < x["lat"] < 39]
    floor = min(x["pop"] for x in pop)
    residential, apartments = read(PBF)
    print(f"residential {len(residential)} · apartments {len(apartments)}", file=sys.stderr, flush=True)
    apt_grid = defaultdict(list)
    for la, lo in apartments:
        apt_grid[(int(la // CELL), int(lo // CELL))].append((la, lo))

    def weight(face) -> float:
        la, lo = face["ring"][0]
        near = min(pop, key=lambda x: haversine(la, lo, x["lat"], x["lon"]))
        w = near["pop"] if haversine(la, lo, near["lat"], near["lon"]) <= POP_REACH_M else floor
        return area_m2(face["ring"]) * w

    weights = [weight(f) for f in residential]
    drops, out = Counter(), []
    while len(out) < args.n:
        face = rng.choices(residential, weights)[0]
        lats, lons = [p[0] for p in face["ring"]], [p[1] for p in face["ring"]]
        for _ in range(50):
            la, lo = rng.uniform(min(lats), max(lats)), rng.uniform(min(lons), max(lons))
            if inside(la, lo, face["ring"]):
                break
        else:
            drops["noPoint"] += 1
            continue
        if "아파트" in face["name"]:
            drops["apartmentName"] += 1
            continue
        ci, cj = int(la // CELL), int(lo // CELL)
        near = sum(1 for i in (ci - 1, ci, ci + 1) for j in (cj - 1, cj, cj + 1) for a in apt_grid.get((i, j), ())
                   if haversine(la, lo, *a) <= APT_NEAR_M)  # fmt: skip
        if near >= APT_CLUSTER:
            drops["apartmentCluster"] += 1
            continue
        out.append({"n": len(out) + 1, "lat": round(la, 3), "lon": round(lo, 3), "face": face["name"]})
    args.out.write_text(json.dumps({"seed": args.seed, "drops": dict(drops), "points": out}, ensure_ascii=False, indent=1) + "\n")
    print(f"-> {args.out} {len(out)} drops {dict(drops)}", file=sys.stderr)


if __name__ == "__main__":
    main()
