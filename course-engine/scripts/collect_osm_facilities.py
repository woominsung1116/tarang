"""OSM 한국 추출본에서 코스 선택·코칭에 쓸 시설과 회전 제한을 뽑는다(키 불필요, pbf만 읽는다).

출력: data/public/facilities/osm/<layer>.json — {"fields": [...], "rows": [[...]], "stats": {...}}
- speed_bumps: traffic_calming=* 노드·way(way는 중점)
- crossings: highway=crossing 노드. signals는 crossing=traffic_signals·crossing:signals=yes면 true, uncontrolled·unmarked·marked·zebra나 signals=no면 false, 그 밖은 null(모름)
- stop_give_way: highway=stop / give_way 노드
- speed_cameras: highway=speed_camera 노드(전국 737개뿐. 본체는 공공 표준데이터)
- parking: amenity=parking(노드·닫힌 way·멀티폴리곤, 중심점)과 amenity=parking_entrance 노드
- roundabouts: junction=roundabout|circular 자동차 도로 way를 이어진 것끼리 묶은 중심·반지름, highway=mini_roundabout 노드
- schools: amenity=school|kindergarten(노드·닫힌 way·멀티폴리곤, 중심점)
- barriers: barrier=gate|lift_gate 노드
- restrictions: type=restriction 관계. via 지점 좌표, 진입 방향(from way가 via로 들어오는 방위각)·진출 방향(to way로 나가는 방위각)

노드 레이어의 road 필드: 그 노드가 놓인 길의 highway 값(자동차 도로가 있으면 그것). GraphHopper가 쓰는 도로(CAR_ROADS) 위인지 가리는 데 쓴다.
보행로·service 길 위의 방지턱·횡단보도도 들어 있다. 경로 위 조회는 거리로 하므로 옆길 시설이 섞이지 않게 road로 거른다.

사용: uv run --with osmium python scripts/collect_osm_facilities.py
"""

import argparse
import json
import math
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PBF = ROOT / "data" / "south-korea-latest.osm.pbf"
OUT = ROOT / "data" / "public" / "facilities" / "osm"

# GraphHopper config의 ignored_highways를 뺀 자동차 도로(build_road_layer.CAR_ROADS와 같다)
CAR_ROADS = {
    "motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential", "living_street",
    "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link",
}
UNSIGNALIZED = {"uncontrolled", "unmarked", "marked", "zebra"}
BEARING_REACH_M = 15  # 방위각을 재는 거리. 교차로 모서리의 짧은 첫 선분에 휘둘리지 않게
ATTRIBUTION = "© OpenStreetMap contributors (ODbL 1.0)"


def haversine(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(math.radians, (lat1, lon1, lat2, lon2))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6_371_000 * math.asin(math.sqrt(h))


def bearing(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def outward_bearing(coords: list[tuple[float, float]]) -> float | None:
    """coords[0]에서 선을 따라 BEARING_REACH_M쯤 나간 점까지의 방위각."""
    if len(coords) < 2:
        return None
    far, run = coords[1], 0.0
    for a, b in zip(coords, coords[1:]):
        run += haversine(*a, *b)
        far = b
        if run >= BEARING_REACH_M:
            break
    return None if far == coords[0] else round(bearing(*coords[0], *far), 1)


def leg(way: dict, node: int) -> list[tuple[float, float]] | None:
    """way에서 node를 출발점으로 바깥쪽으로 나가는 좌표열. node가 way 끝이 아니면(가운데) None. 닫힌 way는 앞쪽으로."""
    refs, coords = way["refs"], way["coords"]
    if refs[0] == node:
        return coords
    if refs[-1] == node:
        return coords[::-1]
    return None


def centroid(coords: list[tuple[float, float]]) -> tuple[float, float]:
    return sum(c[0] for c in coords) / len(coords), sum(c[1] for c in coords) / len(coords)


def area_m2(coords: list[tuple[float, float]]) -> int | None:
    """닫힌 way 넓이(평면 근사, 신발끈 공식)."""
    if len(coords) < 4 or coords[0] != coords[-1]:
        return None
    lat0 = coords[0][0]
    kx, ky = 111_320.0 * math.cos(math.radians(lat0)), 111_320.0
    xy = [((lon - coords[0][1]) * kx, (lat - lat0) * ky) for lat, lon in coords]
    return round(abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(xy, xy[1:]))) / 2)


def r6(v: float) -> float:
    return round(v, 6)


def amenity_row(tags, lat, lon, kind_hint=None):
    return {
        "name": tags.get("name"), "access": tags.get("access"), "parking": tags.get("parking") or kind_hint,
        "capacity": tags.get("capacity"), "fee": tags.get("fee"), "lat": r6(lat), "lon": r6(lon),
    }


def main() -> None:
    import osmium

    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--pbf", type=Path, default=PBF)
    args = ap.parse_args()
    started = time.time()

    nodes: dict[int, dict] = {}  # 관심 노드 id → {layer, lat, lon, ..., road}
    bump_ways, parking, schools = [], [], []
    rb_ways: list[tuple[list[int], list[tuple[float, float]]]] = []
    relations, multipolygons = [], []
    need_ways: set[int] = set()

    fp = osmium.FileProcessor(str(args.pbf)).with_locations().with_filter(osmium.filter.EmptyTagFilter())
    for o in fp:
        t = o.tags
        if o.is_node():
            if not o.location.valid():
                continue
            lat, lon = r6(o.location.lat), r6(o.location.lon)
            hw, am, tc, barrier = t.get("highway"), t.get("amenity"), t.get("traffic_calming"), t.get("barrier")
            rec = None
            if tc and tc != "no":
                rec = {"layer": "speed_bumps", "kind": tc}
                if hw == "crossing":  # 고원식 횡단보도: 방지턱이면서 횡단보도
                    rec["alsoCrossing"] = True
            elif hw == "crossing":
                rec = {"layer": "crossings"}
            elif hw in ("stop", "give_way"):
                rec = {"layer": "stop_give_way", "kind": hw, "direction": t.get("direction")}
            elif hw == "speed_camera":
                rec = {"layer": "speed_cameras", "maxspeed": t.get("maxspeed")}
            elif hw == "mini_roundabout":
                rec = {"layer": "mini_roundabouts"}
            elif barrier in ("gate", "lift_gate"):
                rec = {"layer": "barriers", "kind": barrier, "access": t.get("access")}
            elif am == "parking_entrance":
                parking.append({**amenity_row(t, lat, lon, "entrance"), "kind": "entrance", "osm": f"n{o.id}", "areaM2": None})
            elif am == "parking":
                parking.append({**amenity_row(t, lat, lon), "kind": "parking", "osm": f"n{o.id}", "areaM2": None})
            elif am in ("school", "kindergarten"):
                schools.append({"lat": lat, "lon": lon, "kind": am, "name": t.get("name"), "osm": f"n{o.id}"})
            if rec is None:
                continue
            if hw == "crossing":
                c, sig = t.get("crossing"), t.get("crossing:signals")
                rec["signals"] = True if c == "traffic_signals" or sig == "yes" else (False if c in UNSIGNALIZED or sig == "no" else None)
                rec["raised"] = bool(tc == "table") or None
            nodes[o.id] = {**rec, "lat": lat, "lon": lon, "road": None}
        elif o.is_way():
            hw, am = t.get("highway"), t.get("amenity")
            if hw:
                car = hw in CAR_ROADS
                for nd in o.nodes:
                    rec = nodes.get(nd.ref)
                    if rec is not None and (rec["road"] is None or (car and rec["road"] not in CAR_ROADS)):
                        rec["road"] = hw
                tc = t.get("traffic_calming")
                pts = None
                if (tc and tc != "no") or (car and t.get("junction") in ("roundabout", "circular")):
                    pts = [(nd.ref, (r6(nd.lat), r6(nd.lon))) for nd in o.nodes if nd.location.valid()]
                if pts and tc and tc != "no":
                    mid = pts[len(pts) // 2][1]
                    bump_ways.append({"lat": mid[0], "lon": mid[1], "kind": tc, "road": hw, "osm": f"w{o.id}"})
                if pts and car and t.get("junction") in ("roundabout", "circular"):
                    rb_ways.append(([p[0] for p in pts], [p[1] for p in pts]))
            if am in ("parking", "school", "kindergarten"):
                coords = [(r6(nd.lat), r6(nd.lon)) for nd in o.nodes if nd.location.valid()]
                if len(coords) >= 3:
                    lat, lon = centroid(coords[:-1] if coords[0] == coords[-1] else coords)
                    if am == "parking":
                        parking.append({**amenity_row(t, lat, lon), "kind": "parking", "osm": f"w{o.id}", "areaM2": area_m2(coords)})
                    else:
                        schools.append({"lat": r6(lat), "lon": r6(lon), "kind": am, "name": t.get("name"), "osm": f"w{o.id}"})
        elif o.is_relation():
            typ = t.get("type")
            if typ == "restriction":
                members = [(m.type, m.ref, m.role) for m in o.members]
                relations.append({
                    "id": o.id, "restriction": t.get("restriction"), "except": t.get("except"),
                    "otherKeys": sorted(k.k for k in t if k.k.startswith("restriction:")), "members": members,
                })
                need_ways.update(ref for typ_, ref, _ in members if typ_ == "w")
            elif typ == "multipolygon" and t.get("amenity") in ("parking", "school", "kindergarten"):
                outers = [m.ref for m in o.members if m.type == "w" and m.role in ("outer", "")]
                if outers:
                    multipolygons.append({"id": o.id, "amenity": t.get("amenity"), "outers": outers, "row": amenity_row(t, 0, 0)})
                    need_ways.update(outers)
    print(f"pass 1: nodes {len(nodes)}, restrictions {len(relations)}, need ways {len(need_ways)} {time.time() - started:.0f}s", flush=True)

    ways: dict[int, dict] = {}
    fp = osmium.FileProcessor(str(args.pbf), osmium.osm.NODE | osmium.osm.WAY).with_locations()
    for o in fp:
        if o.is_way() and o.id in need_ways:
            pts = [(nd.ref, (r6(nd.lat), r6(nd.lon))) for nd in o.nodes if nd.location.valid()]
            ways[o.id] = {"refs": [p[0] for p in pts], "coords": [p[1] for p in pts],
                          "highway": o.tags.get("highway"), "oneway": o.tags.get("oneway")}
    print(f"pass 2: ways {len(ways)} {time.time() - started:.0f}s", flush=True)

    for mp in multipolygons:
        coords = [c for w in mp["outers"] if w in ways for c in ways[w]["coords"]]
        if not coords:
            continue
        lat, lon = centroid(coords)
        if mp["amenity"] == "parking":
            parking.append({**mp["row"], "lat": r6(lat), "lon": r6(lon), "kind": "parking", "osm": f"r{mp['id']}", "areaM2": None})
        else:
            schools.append({"lat": r6(lat), "lon": r6(lon), "kind": mp["amenity"], "name": mp["row"]["name"], "osm": f"r{mp['id']}"})

    # ---- 회전 제한 ----
    restrictions, skipped, inferred = [], Counter(), Counter()
    kinds: Counter[str] = Counter()
    for rel in relations:
        kind = rel["restriction"]
        if not kind:
            skipped["no_plain_restriction_tag" if rel["otherKeys"] else "no_restriction_tag"] += 1
            continue
        if not kind.startswith(("no_", "only_")):
            skipped["unknown_kind"] += 1
            continue
        if "motorcar" in (rel["except"] or "") or "motor_vehicle" in (rel["except"] or ""):
            skipped["except_motorcar"] += 1
            continue
        frm = [ref for typ, ref, role in rel["members"] if typ == "w" and role == "from"]
        to = [ref for typ, ref, role in rel["members"] if typ == "w" and role == "to"]
        via_nodes = [ref for typ, ref, role in rel["members"] if typ == "n" and role == "via"]
        via_ways = [ref for typ, ref, role in rel["members"] if typ == "w" and role == "via"]
        if len(frm) != 1 or len(to) != 1:
            skipped["members_incomplete"] += 1  # from이나 to가 없거나 여럿(no_entry/no_exit 형식 포함)
            continue
        f, tw = ways.get(frm[0]), ways.get(to[0])
        if f is None or tw is None or any(w not in ways for w in via_ways):
            skipped["way_missing"] += 1
            continue
        if not via_nodes and not via_ways:
            # via가 빠진 관계: from과 to가 끝 노드 하나를 나눠 쓰면 그 노드가 via다
            shared = {f["refs"][0], f["refs"][-1]} & {tw["refs"][0], tw["refs"][-1]}
            if len(shared) != 1:
                skipped["members_incomplete"] += 1
                continue
            via_nodes = [shared.pop()]
            inferred["via_from_shared_end"] += 1
        if via_nodes:
            entry = exit_ = via_nodes[0]
        else:
            first, last = ways[via_ways[0]], ways[via_ways[-1]]
            entry = next((n for n in (f["refs"][0], f["refs"][-1]) if n in first["refs"]), None)
            exit_ = next((n for n in (tw["refs"][0], tw["refs"][-1]) if n in last["refs"]), None)
            if entry is None or exit_ is None:
                skipped["via_way_not_connected"] += 1
                continue
        in_leg, out_leg = leg(f, entry), leg(tw, exit_)
        if in_leg is None or out_leg is None:
            skipped["via_not_at_way_end"] += 1  # way가 via에서 끊기지 않았다: 어느 쪽에서 오는지 알 수 없다
            continue
        back, out_b = outward_bearing(in_leg), outward_bearing(out_leg)
        if back is None or out_b is None:
            skipped["degenerate_geometry"] += 1
            continue
        elat, elon = in_leg[0]
        xlat, xlon = out_leg[0]
        kinds[kind] += 1
        restrictions.append({
            "lat": elat, "lon": elon, "kind": kind, "inBearing": round((back + 180) % 360, 1), "outBearing": out_b,
            "exitLat": xlat if via_ways else None, "exitLon": xlon if via_ways else None,
            "fromWay": frm[0], "toWay": to[0], "viaNode": via_nodes[0] if via_nodes else None,
            "viaWays": via_ways or None, "conditional": bool(rel["otherKeys"]), "id": rel["id"],
        })

    # ---- 회전교차로: 노드를 나눠 쓰는 way끼리 묶는다 ----
    parent = list(range(len(rb_ways)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    owner: dict[int, int] = {}
    for i, (refs, _) in enumerate(rb_ways):
        for ref in refs:
            j = owner.setdefault(ref, i)
            if j != i:
                parent[find(i)] = find(j)
    groups = defaultdict(list)
    for i, (_, coords) in enumerate(rb_ways):
        groups[find(i)] += coords
    roundabouts = []
    for coords in groups.values():
        lat, lon = centroid(coords)
        roundabouts.append({"lat": r6(lat), "lon": r6(lon), "kind": "roundabout",
                            "radiusM": round(max(haversine(lat, lon, *c) for c in coords), 1)})
    roundabouts += [{"lat": n["lat"], "lon": n["lon"], "kind": "mini_roundabout", "radiusM": None}
                    for n in nodes.values() if n["layer"] == "mini_roundabouts"]

    def node_rows(layer):
        return [n for n in nodes.values() if n["layer"] == layer]

    bumps = [{"lat": n["lat"], "lon": n["lon"], "kind": n["kind"], "road": n["road"], "osm": "node"} for n in node_rows("speed_bumps")]
    bumps += [{**b, "osm": "way"} for b in bump_ways]
    crossings = [{"lat": n["lat"], "lon": n["lon"], "signals": n["signals"], "raised": n["raised"], "road": n["road"]}
                 for n in nodes.values() if n["layer"] == "crossings" or n.get("alsoCrossing")]
    layers = {
        "speed_bumps": (["lat", "lon", "kind", "road", "osm"], bumps),
        "crossings": (["lat", "lon", "signals", "raised", "road"], crossings),
        "stop_give_way": (["lat", "lon", "kind", "direction", "road"], node_rows("stop_give_way")),
        "speed_cameras": (["lat", "lon", "maxspeed", "road"], node_rows("speed_cameras")),
        "barriers": (["lat", "lon", "kind", "access", "road"], node_rows("barriers")),
        "parking": (["lat", "lon", "kind", "parking", "access", "capacity", "fee", "name", "areaM2", "osm"], parking),
        "roundabouts": (["lat", "lon", "kind", "radiusM"], roundabouts),
        "schools": (["lat", "lon", "kind", "name", "osm"], schools),
        "restrictions": (["lat", "lon", "kind", "inBearing", "outBearing", "exitLat", "exitLon", "fromWay", "toWay",
                          "viaNode", "viaWays", "conditional", "id"], restrictions),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    generated = datetime.now(UTC).strftime("%Y-%m-%d")
    for name, (fields, rows) in layers.items():
        stats: dict = {"rows": len(rows)}
        if rows and "kind" in fields:
            stats["kind"] = dict(Counter(r["kind"] for r in rows).most_common(12))
        if rows and "road" in fields:
            stats["onCarRoad"] = sum(r["road"] in CAR_ROADS for r in rows)
            stats["noRoad"] = sum(r["road"] is None for r in rows)
        if name == "crossings":
            stats["signals"] = {str(k): v for k, v in Counter(r["signals"] for r in rows).items()}
        if name == "restrictions":
            stats["relations"] = len(relations)
            stats["skipped"] = dict(skipped)
            stats["inferred"] = dict(inferred)
        doc = {"generated": generated, "source": args.pbf.name, "attribution": [ATTRIBUTION], "stats": stats,
               "fields": fields, "rows": [[r.get(f) for f in fields] for r in rows]}
        (OUT / f"{name}.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n")
        print(name, json.dumps(stats, ensure_ascii=False))
    print(f"-> {OUT} {time.time() - started:.0f}s")


if __name__ == "__main__":
    main()
