"""금지 회전 레이어 data/turn_restrictions_korea.json: 표준노드링크 TURNINFO + OSM 회전 제한 관계.

행 하나 = 교차로 한 곳에서 "이 방향으로 들어와 저 방향으로 나가는 회전"에 대한 규칙.
- lat·lon: 회전이 일어나는 점(노드링크는 NODE_ID 좌표, OSM은 via 노드. via가 way면 from way가 via에 닿는 점)
- inBearing: 그 점으로 들어오는 진행 방위각(북 0·시계 방향), outBearing: 나가는 진행 방위각
- exitLat·exitLon: 나가는 길이 시작하는 점이 lat·lon과 다를 때만(노드링크의 방향별 노드, OSM의 via way). 같으면 null
- kind: no_left_turn·no_right_turn·no_straight_on·no_u_turn·no_turn / only_* / u_turn_allowed·p_turn·unprotected_turn·bus_only_turn
- prohibited: 승용차에게 금지인가. no_*·bus_only_turn은 true. only_*는 false(그 회전만 허용: 같은 진입 방향의 다른 진출이 금지).
  u_turn_allowed·p_turn·unprotected_turn은 금지가 아니라 정보다
- source: nodelink | osm. codeEstimated: 노드링크 TURN_TYPE 코드 뜻이 추정인 행(아래)
- fromWays·toWays: OSM way id 목록. OSM 행은 관계의 from·to, 노드링크 행은 그 링크에 매칭된 way(build_road_layer_v2.py 결과, 없을 수 있다)

**TURN_TYPE 코드표는 추정이다.** 지능형교통체계 표준 노드·링크 구축기준 별표 원문을 대조하지 못했다. 이 스크립트는 코드마다
실제 회전각(진입→진출) 분포를 재서 방향 뜻(좌·직진·우·유턴)이 맞는지 데이터로 확인하고 stats.nodelink.turnAngleByCode에 남긴다.
"금지인지 허용인지"는 분포로 확인할 수 없다(011 U턴을 허용 지점으로 본 것, 001을 비보호회전으로 본 것).

입력
- data/public/roadnet/raw/extracted/{TURNINFO.dbf,MOCT_NODE.*,MOCT_LINK.*}
- data/public/roadnet/cache/way_links_korea.json.gz (build_road_layer_v2.py)
- data/public/facilities/osm/restrictions.json (collect_osm_facilities.py)

사용: uv run --with pyproj --with pyshp python scripts/build_turn_restrictions.py
"""

import gzip
import json
import math
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

import nodelink

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "turn_restrictions_korea.json"
OSM_RESTRICTIONS = ROOT / "data" / "public" / "facilities" / "osm" / "restrictions.json"
WAY_LINKS = nodelink.CACHE / "way_links_korea.json.gz"

# (kind, 승용차 금지 여부). 코드 뜻은 추정(모듈 설명)
TURN_TYPE = {
    "001": ("unprotected_turn", False), "002": ("bus_only_turn", True), "003": ("no_turn", True),
    "011": ("u_turn_allowed", False), "012": ("p_turn", False),
    "101": ("no_left_turn", True), "102": ("no_straight_on", True), "103": ("no_right_turn", True),
}
BEARING_REACH_M = 15
MAX_NODE_GAP_M = 100  # TURNINFO 노드와 ED 링크 시작점 사이 허용 간격(같은 교차로의 방향별 노드)
FIELDS = ["lat", "lon", "kind", "prohibited", "inBearing", "outBearing", "source", "codeEstimated", "fromWays", "toWays", "exitLat", "exitLon", "ref"]
ATTRIBUTION = [
    "회전 제한: 국토교통부 국가교통정보센터 표준노드링크(2026-10-14) 회전제한정보, 공공데이터포털(data.go.kr)",
    "회전 제한: © OpenStreetMap contributors (ODbL 1.0)",
]


def bearing(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def turn_angle(inb: float, outb: float) -> float:
    """진입→진출 회전각. 오른쪽 +, 왼쪽 -, 유턴 ±180."""
    return (outb - inb + 540) % 360 - 180


def angle_class(a: float) -> str:
    if abs(a) <= 45:
        return "straight"
    if abs(a) >= 135:
        return "u_turn"
    return "right" if a > 0 else "left"


def reach_point(xy: np.ndarray) -> np.ndarray:
    """xy[0]에서 선을 따라 BEARING_REACH_M쯤 나간 꼭짓점."""
    run = np.cumsum(np.hypot(*np.diff(xy, axis=0).T))
    k = int(np.searchsorted(run, BEARING_REACH_M))
    return xy[min(k + 1, len(xy) - 1)]


def nodelink_rows() -> tuple[list[dict], dict]:
    from pyproj import Transformer

    links = nodelink.load_links()
    nodes = nodelink.load_nodes()
    turns = nodelink.load_turninfo()
    to_wgs = Transformer.from_crs(5186, 4326, always_xy=True)
    link_idx = {lid: i for i, lid in enumerate(links["link_id"].tolist())}
    node_idx = {nid: i for i, nid in enumerate(nodes["node_id"].tolist())}
    starts = np.concatenate(([0], np.cumsum(links["n"])))
    link_ways: dict[str, list[int]] = defaultdict(list)
    if WAY_LINKS.exists():
        with gzip.open(WAY_LINKS, "rt") as f:
            for way, lids in json.load(f).items():
                for lid in lids:
                    link_ways[lid].append(int(way))

    def ll(p):
        lon, lat = to_wgs.transform(p[0], p[1])
        return lat, lon

    rows, stats = [], Counter()
    angles: dict[str, Counter] = defaultdict(Counter)
    for t in turns:
        code = t["TURN_TYPE"]
        stats[f"code_{code}"] += 1
        st, ed, nd = link_idx.get(t["ST_LINK"]), link_idx.get(t["ED_LINK"]), node_idx.get(t["NODE_ID"])
        if st is None or ed is None or nd is None:
            stats["missing_link_or_node"] += 1
            continue
        if code not in TURN_TYPE:
            stats["unknown_code"] += 1
            continue
        if links["t_node"][st] != t["NODE_ID"]:
            stats["st_link_not_ending_at_node"] += 1
            continue
        sxy = links["xy"][starts[st]:starts[st + 1]][::-1]  # 노드에서 거꾸로
        exy = links["xy"][starts[ed]:starts[ed + 1]]
        # 노드링크는 방향마다 노드가 따로라 ED 링크는 대개 같은 교차로의 다른 노드에서 시작한다(전체의 94%). 그 간격이 크면 버린다
        gap = float(np.hypot(*(exy[0] - nodes["xy"][nd])))
        if gap > MAX_NODE_GAP_M:
            stats["ed_link_far_from_node"] += 1
            continue
        stats["ed_starts_at_same_node" if gap < 0.5 else "ed_starts_at_twin_node"] += 1
        node_ll = ll(nodes["xy"][nd])
        inb = (bearing(*ll(reach_point(sxy)), *node_ll)) % 360
        outb = bearing(*ll(exy[0]), *ll(reach_point(exy)))
        angles[code][angle_class(turn_angle(inb, outb))] += 1
        kind, prohibited = TURN_TYPE[code]
        rows.append({
            "lat": round(node_ll[0], 6), "lon": round(node_ll[1], 6), "kind": kind, "prohibited": prohibited,
            "inBearing": round(inb, 1), "outBearing": round(outb, 1), "source": "nodelink", "codeEstimated": True,
            "fromWays": sorted(link_ways.get(t["ST_LINK"], [])), "toWays": sorted(link_ways.get(t["ED_LINK"], [])),
            "exitLat": None if gap < 0.5 else round(ll(exy[0])[0], 6), "exitLon": None if gap < 0.5 else round(ll(exy[0])[1], 6),
            "ref": f"{t['NODE_ID']}:{t['ST_LINK']}>{t['ED_LINK']}:{code}" + ("" if t["TURN_OPER"] == "0" else f":oper{t['TURN_OPER']}"),
        })
    stats["rows"] = len(rows)
    stats["with_osm_ways"] = sum(bool(r["fromWays"] and r["toWays"]) for r in rows)
    return rows, {**stats, "turnAngleByCode": {c: dict(v) for c, v in sorted(angles.items())}}


def osm_rows() -> tuple[list[dict], dict]:
    doc = json.loads(OSM_RESTRICTIONS.read_text())
    rows = []
    angles: dict[str, Counter] = defaultdict(Counter)
    for raw in doc["rows"]:
        r = dict(zip(doc["fields"], raw))
        angles[r["kind"]][angle_class(turn_angle(r["inBearing"], r["outBearing"]))] += 1
        rows.append({
            "lat": r["lat"], "lon": r["lon"], "kind": r["kind"], "prohibited": r["kind"].startswith("no_"),
            "inBearing": r["inBearing"], "outBearing": r["outBearing"], "source": "osm", "codeEstimated": False,
            "fromWays": [r["fromWay"]], "toWays": [r["toWay"]], "exitLat": r["exitLat"], "exitLon": r["exitLon"],
            "ref": f"relation/{r['id']}",
        })
    return rows, {**doc["stats"], "turnAngleByKind": {k: dict(v) for k, v in sorted(angles.items())}}


def overlap(nl: list[dict], osm: list[dict]) -> dict:
    """노드링크 금지 회전 중 40m 안·진입/진출 방위 45° 안에 같은 종류 OSM 제한이 있는 수."""
    cell = 0.0005
    grid = defaultdict(list)
    for r in osm:
        grid[(math.floor(r["lat"] / cell), math.floor(r["lon"] / cell))].append(r)

    def diff(a, b):
        d = abs(a - b) % 360
        return min(d, 360 - d)

    out = Counter()
    for r in nl:
        if not r["prohibited"]:
            continue
        out[f"{r['kind']}_total"] += 1
        ci, cj = math.floor(r["lat"] / cell), math.floor(r["lon"] / cell)
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                for o in grid.get((ci + di, cj + dj), ()):
                    if (o["kind"] == r["kind"] and abs(o["lat"] - r["lat"]) < 0.00036 and abs(o["lon"] - r["lon"]) < 0.00045
                            and diff(o["inBearing"], r["inBearing"]) <= 45 and diff(o["outBearing"], r["outBearing"]) <= 45):
                        out[f"{r['kind']}_also_in_osm"] += 1
                        break
                else:
                    continue
                break
            else:
                continue
            break
    return dict(out)


def main() -> None:
    nl, nl_stats = nodelink_rows()
    osm, osm_stats = osm_rows()
    rows = nl + osm
    doc = {
        "generated": datetime.now(UTC).strftime("%Y-%m-%d"),
        "description": "교차로별 회전 규칙(금지 회전, 지정 회전, U턴 지점). 표준노드링크 TURNINFO + OSM type=restriction 관계. 출처는 행의 source",
        "attribution": ATTRIBUTION,
        "nodelinkCodeTable": {
            "status": "ESTIMATED",
            "note": "TURN_TYPE 뜻은 구축기준 별표 원문 미대조. 방향(좌·직진·우·유턴)은 stats.nodelink.turnAngleByCode로 확인, 금지/허용 구분은 미확인",
            "codes": {c: {"kind": k, "prohibited": p} for c, (k, p) in TURN_TYPE.items()},
        },
        "stats": {
            "rows": len(rows), "prohibited": sum(r["prohibited"] for r in rows),
            "kind": dict(Counter(f"{r['source']}:{r['kind']}" for r in rows).most_common()),
            "nodelink": nl_stats, "osm": osm_stats, "nodelinkProhibitionsAlsoInOsm": overlap(nl, osm),
        },
        "fields": FIELDS,
        "rows": [[r[f] for f in FIELDS] for r in rows],
    }
    OUT.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(json.dumps(doc["stats"], ensure_ascii=False, indent=1))
    print(f"-> {OUT} ({OUT.stat().st_size // 1024}KB)")


if __name__ == "__main__":
    main()
