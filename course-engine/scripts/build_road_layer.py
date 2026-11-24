"""도로 속성 레이어를 만든다: OSM 자동차 도로 way 선형 + 차로 수·제한속도.

- --region korea(기본): data/roads_korea/ 타일 폴더(index.json + tiles/*.json). 한국 전체 OSM way.
  값은 OSM 태그 → 안전속도 5030 기본값(build_way_attributes.py와 같은 규칙). 표준노드링크 결합은 금정구만 있어서
  금정구 레이어(roads_geumjeong.json)에 있는 way는 그 값(노드링크 포함)을 그대로 쓴다. 서버는 경로 근처 타일만 읽는다.
- --region geumjeong: data/roads_geumjeong.json(금정구 way, OSM → 표준노드링크 → 5030). 아래 입력이 필요하다.

코스 경로를 OSM way에 붙이려면 way 선형이 필요하다. GraphHopper `osm_way_id` 경로 정보는 그래프를 다시
만들어야(한국 전체 수 분, 서버 중단) 쓸 수 있어서, 선형을 OSM pbf에서 한 번 뽑아 두고 공간 매칭한다(roads.py).

입력
- data/public/roadnet/osm_way_attributes_geumjeong.json: way별 lanes·maxSpeedKmh·source(README.md 표)
- data/public/roadnet/osm_way_enrichment_geumjeong.json: way별 oneway
- data/south-korea-latest.osm.pbf: way 선형

사용: uv run --with osmium python scripts/build_road_layer.py [--region korea|geumjeong]
"""

import argparse
import json
import math
import re
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from tarang_course import roads

ROOT = Path(__file__).resolve().parents[1]
PBF = ROOT / "data" / "south-korea-latest.osm.pbf"
ROADNET = ROOT / "data" / "public" / "roadnet"


def way_geometry(pbf: Path, ids: set[int]) -> dict[int, list[list[float]]]:
    import osmium

    out = {}
    fp = osmium.FileProcessor(str(pbf)).with_locations().with_filter(osmium.filter.KeyFilter("highway"))
    for obj in fp:
        if obj.is_way() and obj.id in ids:
            out[obj.id] = [[round(n.lat, 6), round(n.lon, 6)] for n in obj.nodes if n.location.valid()]
    return out


# build_way_attributes.DEFAULT_SPEED와 같은 값. 안전속도 5030(2021-04-17 전국 시행): 도시부 일반도로 50, 이면도로 30
DEFAULT_SPEED = {
    "residential": 30, "unclassified": 30,
    **{c: 50 for c in ("primary", "primary_link", "secondary", "secondary_link", "tertiary", "tertiary_link")},
}
# GraphHopper config의 ignored_highways를 뺀 자동차 도로(build_signal_layer.CAR_ROADS와 같다)
CAR_ROADS = {
    "motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential", "living_street",
    "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link",
}


def _int_tag(v: str | None) -> int | None:
    m = re.match(r"\s*(\d+)\s*$", v or "")
    return int(m.group(1)) if m else None


def _oneway(tags) -> int:
    v = tags.get("oneway")
    if v in ("yes", "1", "true", "-1"):
        return 1
    if v == "no":
        return 0
    return 1 if tags.get("junction") == "roundabout" or tags.get("highway") == "motorway" else 0


def build_korea(out_dir: Path) -> None:
    import osmium

    started = time.time()
    tile_deg = roads.TILE_DEG
    known = {w["id"]: w for w in json.loads(roads.ROAD_FILE.read_text())["ways"]}  # 금정구(노드링크 결합)
    tiles: dict[str, list[dict]] = {}
    speed_source: Counter[str] = Counter()
    n = reused = 0
    fp = osmium.FileProcessor(str(PBF)).with_locations().with_filter(osmium.filter.KeyFilter("highway"))
    for obj in fp:
        if not obj.is_way():
            continue
        tags = obj.tags
        highway = tags.get("highway")
        if highway not in CAR_ROADS:
            continue
        coords = [[round(nd.lat, 6), round(nd.lon, 6)] for nd in obj.nodes if nd.location.valid()]
        if len(coords) < 2:
            continue
        if obj.id in known:
            k = known[obj.id]
            way = {**k, "coords": coords}
            reused += 1
        else:
            lanes, speed = _int_tag(tags.get("lanes")), _int_tag(tags.get("maxspeed"))
            if speed:
                source = "osm"
            elif highway in roads.MAJOR_CLASSES:
                source = "class_unverified"  # 제한속도 모르는 간선: 1단계에서 피한다(roads.MAJOR_ROAD)
            else:
                source = "default_5030" if highway in DEFAULT_SPEED else "none"
            way = {
                "id": obj.id, "coords": coords, "oneway": _oneway(tags), "lanes": lanes,
                "maxSpeedKmh": speed or DEFAULT_SPEED.get(highway), "speedSource": source,
                "lanesSource": "osm" if lanes else None, "highway": highway,
            }
        speed_source[way["speedSource"]] += 1
        n += 1
        lats = [c[0] for c in coords]
        lons = [c[1] for c in coords]
        for i in range(math.floor(min(lats) / tile_deg), math.floor(max(lats) / tile_deg) + 1):
            for j in range(math.floor(min(lons) / tile_deg), math.floor(max(lons) / tile_deg) + 1):
                tiles.setdefault(f"{i}_{j}", []).append(way)
    tile_dir = out_dir / "tiles"
    tile_dir.mkdir(parents=True, exist_ok=True)
    for key, ways in tiles.items():
        (tile_dir / f"{key}.json").write_text(json.dumps({"ways": ways}, ensure_ascii=False, separators=(",", ":")))
    index = {
        "generated": datetime.now(UTC).strftime("%Y-%m-%d"),
        "description": "한국 OSM 자동차 도로 way 선형 + 차로 수·제한속도(OSM → 5030 기본값, 금정구는 표준노드링크 포함). "
        f"{tile_deg}° 격자 타일, way는 bbox가 걸치는 모든 타일에 들어간다",
        "source": PBF.name,
        "attribution": [],
        # 금정구 way(표준노드링크 결합) 범위. 출발지가 이 안이면 노드링크 출처를 붙인다(TiledRoadLayer.attribution_at)
        "attributionAreas": [{"text": roads.ATTRIBUTION, "bbox": [
            min(c[1] for w in known.values() for c in w["coords"]), min(c[0] for w in known.values() for c in w["coords"]),
            max(c[1] for w in known.values() for c in w["coords"]), max(c[0] for w in known.values() for c in w["coords"])]}],
        "tileDeg": tile_deg,
        "stats": {"ways": n, "tiles": len(tiles), "geumjeong_ways_reused": reused, "speed_source": dict(speed_source)},
        "tiles": sorted(tiles),
    }
    (out_dir / "index.json").write_text(json.dumps(index, ensure_ascii=False, separators=(",", ":")) + "\n")
    size = sum(f.stat().st_size for f in tile_dir.iterdir())
    print(json.dumps(index["stats"], ensure_ascii=False))
    print(f"-> {out_dir} ({len(tiles)} tiles, {size // 1024 // 1024}MB, {time.time() - started:.0f}s)")


def build_geumjeong() -> None:
    attrs = json.loads((ROADNET / "osm_way_attributes_geumjeong.json").read_text())["ways"]
    enrich = json.loads((ROADNET / "osm_way_enrichment_geumjeong.json").read_text())["ways"]
    geometry = way_geometry(PBF, {int(k) for k in attrs})
    ways = []
    for key, a in sorted(attrs.items(), key=lambda kv: int(kv[0])):
        coords = geometry.get(int(key))
        if not coords or len(coords) < 2:
            continue
        ways.append(
            {
                "id": int(key),
                "coords": coords,
                "oneway": int(enrich.get(key, {}).get("oneway") or 0),
                "lanes": a["lanes"],
                "maxSpeedKmh": a["maxSpeedKmh"],
                "speedSource": a["source"],
                "lanesSource": a["fieldSources"]["lanes"],
                "highway": a["highway"],
            }
        )
    layer = {
        "generated": datetime.now(UTC).strftime("%Y-%m-%d"),
        "description": "금정구 OSM 자동차 도로 way 선형 + 차로 수·제한속도(OSM → 표준노드링크 → 5030 기본값)",
        "attribution": [roads.ATTRIBUTION],
        "stats": {
            "attribute_ways": len(attrs),
            "ways_with_geometry": len(ways),
            "speed_source": dict(Counter(w["speedSource"] for w in ways)),
        },
        "ways": ways,
    }
    tmp = roads.ROAD_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(layer, ensure_ascii=False, separators=(",", ":")) + "\n")
    tmp.replace(roads.ROAD_FILE)
    print(json.dumps(layer["stats"], ensure_ascii=False))
    print(f"-> {roads.ROAD_FILE} ({roads.ROAD_FILE.stat().st_size // 1024}KB)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", choices=["korea", "geumjeong"], default="korea")
    ap.add_argument("--out", type=Path, default=roads.ROADS_DIR, help="korea 타일 폴더")
    args = ap.parse_args()
    if args.region == "korea":
        build_korea(args.out)
    else:
        build_geumjeong()


if __name__ == "__main__":
    main()
