"""한국 전체 도로 속성 타일 v2: OSM 자동차 도로 way 전부에 표준노드링크(전국 156만 링크)의 차로 수·제한속도·도로 등급을 붙인다.

기존 data/roads_korea/(build_road_layer.py)는 금정구 way 516개에만 노드링크 값이 있다. 이 스크립트는 같은 타일 형식으로
data/roads_korea_v2/를 새로 만든다(기존 폴더는 건드리지 않는다). 서버는 TARAANG_ROADS_FILE=data/roads_korea_v2 로 바꿔 끼운다.

매칭·값 규칙은 금정구 때와 같다(enrich_osm_with_nodelink.py, build_way_attributes.py). 전국 2천만 점을 돌리려고 배열 연산으로 옮겼다.
- way를 10m 간격으로 찍고, 점마다 15m 안·진행 방향 ±30° 안의 가장 가까운 링크. 일방통행 way는 통행 방향 링크만, 양방향 way는 양쪽 모두.
- 점의 50% 이상이 잡힌 way만 매칭. 대표 링크 = 가장 많은 점을 차지한 링크.
- 차로 수(OSM 관례: 일방통행은 통행 방향, 양방향은 양쪽 합): 일방통행은 대표 링크 LANES, 양방향은 양쪽 대표 링크 LANES의 합,
  한쪽만 잡히면 그 링크의 반대 방향 짝(같은 도로명·150° 이상 반대·40m 안)과의 합, 짝도 없으면 비운다.
- 버리는 매칭: name_conflict(OSM 이름과 링크 도로명이 둘 다 있고 다르다), expressway_on_local(고속국도·도시고속국도 링크가 motorway/trunk가 아닌 way에).
- 값 우선순위(필드마다): OSM 태그 → 노드링크 → 제한속도만 5030 기본값. 제한속도 관측값이 없는 간선은 class_unverified.
- --rules 3(data/roads_korea_v3/): 노드링크 제한속도 가운데 믿기 어려운 두 가지를 "값 없음"으로 본다(그러면 5030 기본값, 출처 default_5030).
  ① MAX_SPD 10 이하(채움값으로 보임). ② residential·living_street way에 붙은 50 초과 값: 2021-04 안전속도 5030 시행 뒤 도시부 이면도로는
  30(지정)·50(상한)인데 울산 삼산동 같은 도심 "번길"에 60이 남아 있다. 링크 UPDATEDATE는 96%가 같은 날짜(20250512)라 오래된 값을 가리는 데 못 쓴다.
  도시 지역 여부는 용도지역 자료가 없어 OSM 등급(residential = 주거지 길)으로 대신했다: 비도시 마을길의 실제 60도 30 어림값이 된다(느린 쪽으로 틀린다).
  ③ 이면도로 등급(residential·living_street·unclassified) way는 일반국도·국지도·지방도 링크(arterial_on_local_street)와
  점 비율 0.9 미만 매칭(weak_match_on_local_street)을 버린다: 옆 큰길에 붙은 것으로 보이는 경우다(OSM lanes 태그 검산).
  그 밖의 "왕복 4차로" 이면도로는 그대로 둔다: 표본(송도·세종·강남)에서 이름이 같은 링크였고 OSM lanes 태그와도 맞았다(roadnet PROVENANCE).
- 금정구 레이어(roads_geumjeong.json)에 있는 way는 그 값을 그대로 쓴다(번들 시연 지역의 코스가 바뀌지 않게). 전국 매칭 값과의 일치 수는 보고서에.

출력
- data/roads_korea_v2/index.json + tiles/*.json: way마다 기존 필드 + roadRank(노드링크 도로 등급 코드, 없으면 null)
- data/public/roadnet/nodelink_match_korea.json: 등급별 매칭률·채움률·버린 수, 금정구 기존 레이어와의 일치율
- data/public/roadnet/cache/way_links_korea.json.gz: way별 매칭 링크 ID(build_turn_restrictions.py가 TURNINFO를 OSM way에 잇는 데 쓴다)

사용: uv run --with osmium --with pyproj --with pyshp python scripts/build_road_layer_v2.py
"""

import argparse
import gzip
import json
import math
import re
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import shapely

import nodelink
from tarang_course import roads

ROOT = Path(__file__).resolve().parents[1]
PBF = ROOT / "data" / "south-korea-latest.osm.pbf"
OUT_DIR = ROOT / "data" / "roads_korea_v2"
REPORT = nodelink.ROADNET / "nodelink_match_korea.json"
WAY_LINKS = nodelink.CACHE / "way_links_korea.json.gz"

# build_road_layer.py와 같은 값
CAR_ROADS = {
    "motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential", "living_street",
    "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link",
}
DEFAULT_SPEED = {
    "residential": 30, "unclassified": 30,
    **{c: 50 for c in ("primary", "primary_link", "secondary", "secondary_link", "tertiary", "tertiary_link")},
}
# enrich_osm_with_nodelink.py·build_way_attributes.py와 같은 값
SAMPLE_M, MAX_DIST_M, MAX_ANGLE, MIN_SCORE = 10.0, 15.0, 30.0, 0.5
OPPOSITE_SEARCH_M = 40
EXPRESSWAY_RANKS = {101, 102}
FAST_CLASSES = {"motorway", "motorway_link", "trunk", "trunk_link"}
# --rules 3에서 버리는 노드링크 제한속도
PLACEHOLDER_KMH = 10  # MAX_SPD=10: 47,747 링크(시·군도 81%, 1차로 99%, 이름이 "…길"인 좁은 길). 고시된 제한속도가 아니라 채움값으로 보인다
# --rules 3에서 이면도로 등급(roads.QUIET_CLASSES) way의 매칭을 버리는 조건. OSM lanes 태그가 있는 way로 검산한 결과
# (nodelink_match_korea.json quietClassWideCheck): "편도 2차로 이상"이 붙었을 때 OSM도 그렇다고 한 비율이
# 일반국도·국지도·지방도 링크 10/58, 점 비율 0.9 미만 22/90, 그 밖(특별·광역시도·시군도, 0.9 이상)은 약 72%였다
ARTERIAL_RANKS = {103, 105, 106}
LOCAL_MIN_SCORE = 0.9
LOCAL_STREET_CLASSES = {"residential", "living_street"}  # 이 등급에 붙은 50 초과 값은 안전속도 5030 이전 값으로 본다
CHUNK = 40_000  # 한 번에 매칭하는 way 수(점 약 120만 개)


def _int_tag(v: str | None) -> int | None:
    m = re.match(r"\s*(\d+)\s*$", v or "")
    return int(m.group(1)) if m else None


def _direction(tags) -> int:
    """1: way 방향 일방통행, -1: 역방향 일방통행, 0: 양방향 (enrich_osm_with_nodelink.osm_oneway)."""
    v = tags.get("oneway")
    if v in ("yes", "1", "true"):
        return 1
    if v == "-1":
        return -1
    if v == "no":
        return 0
    return 1 if tags.get("junction") == "roundabout" or tags.get("highway") in ("motorway", "motorway_link") else 0


def _tile_oneway(tags) -> int:
    """타일의 oneway 값. build_road_layer._oneway와 같다(motorway_link는 태그가 없으면 0)."""
    v = tags.get("oneway")
    if v in ("yes", "1", "true", "-1"):
        return 1
    if v == "no":
        return 0
    return 1 if tags.get("junction") == "roundabout" or tags.get("highway") == "motorway" else 0


def read_ways(pbf: Path) -> dict:
    import osmium

    ids, highway, name, lanes, speed, direction, oneway, counts, lat, lon = [], [], [], [], [], [], [], [], [], []
    fp = osmium.FileProcessor(str(pbf)).with_locations().with_filter(osmium.filter.KeyFilter("highway"))
    for obj in fp:
        if not obj.is_way():
            continue
        tags = obj.tags
        hw = tags.get("highway")
        if hw not in CAR_ROADS:
            continue
        pts = [(round(nd.lat, 6), round(nd.lon, 6)) for nd in obj.nodes if nd.location.valid()]
        if len(pts) < 2:
            continue
        ids.append(obj.id)
        highway.append(hw)
        name.append(tags.get("name"))
        lanes.append(_int_tag(tags.get("lanes")))
        speed.append(_int_tag(tags.get("maxspeed")))
        direction.append(_direction(tags))
        oneway.append(_tile_oneway(tags))
        counts.append(len(pts))
        lat.extend(p[0] for p in pts)
        lon.extend(p[1] for p in pts)
    return {
        "id": ids, "highway": highway, "name": name, "lanes": lanes, "speed": speed,
        "direction": np.asarray(direction), "oneway": oneway, "n": np.asarray(counts),
        "lat": np.asarray(lat), "lon": np.asarray(lon),
    }


def _bearing(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.degrees(np.arctan2(b[:, 0] - a[:, 0], b[:, 1] - a[:, 1])) % 360


def _angle_diff(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    d = np.abs(a - b) % 360
    return np.minimum(d, 360 - d)


def opposite_links(lines, names: np.ndarray) -> np.ndarray:
    """같은 도로명이고 진행 방향(끝점 기준)이 150° 이상 다른 링크 중 가장 가까운 것의 인덱스, 없으면 -1 (collect_roadnet.opposite_links)."""
    tree = shapely.STRtree(lines)
    first = shapely.get_coordinates(shapely.get_point(lines, 0))
    last = shapely.get_coordinates(shapely.get_point(lines, -1))
    bear = _bearing(first, last)
    centroid = shapely.centroid(lines)
    out = np.full(len(lines), -1)
    for lo in range(0, len(lines), 200_000):
        idx = np.arange(lo, min(lo + 200_000, len(lines)))
        idx = idx[names[idx] != ""]
        i, j = tree.query(lines[idx], predicate="dwithin", distance=OPPOSITE_SEARCH_M)
        i = idx[i]
        ok = (i != j) & (names[i] == names[j]) & (_angle_diff(bear[i], bear[j]) >= 150)
        i, j = i[ok], j[ok]
        dist = shapely.distance(centroid[i], lines[j])
        ok = dist < OPPOSITE_SEARCH_M + 1
        i, j, dist = i[ok], j[ok], dist[ok]
        order = np.lexsort((dist, i))
        i, j = i[order], j[order]
        keep = np.ones(len(i), dtype=bool)
        keep[1:] = i[1:] != i[:-1]
        out[i[keep]] = j[keep]
    return out


def _top_per_way(way: np.ndarray, link: np.ndarray, n_ways: int) -> np.ndarray:
    """way마다 가장 많이 나온 link(없으면 -1)."""
    out = np.full(n_ways, -1)
    if len(way) == 0:
        return out
    key, count = np.unique(way.astype(np.int64) << 32 | link.astype(np.int64), return_counts=True)
    w, l = key >> 32, key & 0xFFFFFFFF
    order = np.lexsort((-count, w))
    w, l = w[order], l[order]
    keep = np.ones(len(w), dtype=bool)
    keep[1:] = w[1:] != w[:-1]
    out[w[keep]] = l[keep]
    return out


def match_chunk(lines, direction: np.ndarray, tree, link_geoms, link_len: np.ndarray):
    """way 묶음 하나를 링크에 매칭. 반환: (score, main, fwd, bwd, way별 걸린 링크 쌍 (way, link))."""
    n_ways = len(lines)
    length = shapely.length(lines)
    n = np.maximum((length // SAMPLE_M).astype(int), 1)
    wi = np.repeat(np.arange(n_ways), n)
    k = np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n)
    wlen = length[wi]
    offs = np.where(wlen < SAMPLE_M, wlen / 2, k * SAMPLE_M + SAMPLE_M / 2)
    wl = lines[wi]
    pts = shapely.line_interpolate_point(wl, offs)
    a = shapely.get_coordinates(shapely.line_interpolate_point(wl, np.maximum(offs - 2, 0)))
    b = shapely.get_coordinates(shapely.line_interpolate_point(wl, np.minimum(offs + 2, wlen)))
    wb = _bearing(a, b)
    wdir = direction[wi]
    wb = np.where(wdir == -1, (wb + 180) % 360, wb)

    pi, lj = tree.query(pts, predicate="dwithin", distance=MAX_DIST_M)
    P, G = pts[pi], link_geoms[lj]
    proj = shapely.line_locate_point(G, P)
    la = shapely.get_coordinates(shapely.line_interpolate_point(G, np.maximum(proj - 2, 0)))
    lb = shapely.get_coordinates(shapely.line_interpolate_point(G, np.minimum(proj + 2, link_len[lj])))
    diff = _angle_diff(wb[pi], _bearing(la, lb))
    fwd = diff <= MAX_ANGLE
    bwd = ~fwd & (wdir[pi] == 0) & (diff >= 180 - MAX_ANGLE)
    ok = fwd | bwd
    pi, lj, side = pi[ok], lj[ok], bwd[ok]
    dist = shapely.distance(link_geoms[lj], pts[pi])
    order = np.lexsort((dist, pi))
    pi, lj, side = pi[order], lj[order], side[order]
    keep = np.ones(len(pi), dtype=bool)
    keep[1:] = pi[1:] != pi[:-1]
    pi, lj, side = pi[keep], lj[keep], side[keep]  # 점마다 가장 가까운 링크 하나

    w = wi[pi]
    score = np.bincount(w, minlength=n_ways) / n
    main = _top_per_way(w, lj, n_ways)
    f = _top_per_way(w[~side], lj[~side], n_ways)
    r = _top_per_way(w[side], lj[side], n_ways)
    pairs = np.unique(w.astype(np.int64) << 32 | lj.astype(np.int64))
    return score, main, f, r, np.column_stack((pairs >> 32, pairs & 0xFFFFFFFF)), length


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--pbf", type=Path, default=PBF)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--rules", type=int, choices=[2, 3], default=2,
                    help="2: 노드링크 값 그대로(roads_korea_v2). 3: 믿기 어려운 제한속도를 버린다(roads_korea_v3, 모듈 설명)")
    args = ap.parse_args()
    v3 = args.rules == 3
    args.out = args.out or (ROOT / "data" / "roads_korea_v3" if v3 else OUT_DIR)
    report_path = REPORT.with_name("nodelink_match_korea_v3.json") if v3 else REPORT
    if args.out.resolve() == roads.ROADS_DIR.resolve():
        raise SystemExit("기존 roads_korea/는 덮어쓰지 않는다. 다른 --out을 준다")
    from pyproj import Transformer

    started = time.time()
    links = nodelink.load_links()
    L = nodelink.link_lines(links)
    link_len = shapely.length(L)
    tree = shapely.STRtree(L)
    opp = opposite_links(L, links["name"])
    print(f"links {len(L)} (반대 방향 짝 {int((opp >= 0).sum())}) {time.time() - started:.0f}s", flush=True)

    ways = read_ways(args.pbf)
    n_ways = len(ways["id"])
    x, y = Transformer.from_crs(4326, 5186, always_xy=True).transform(ways["lon"], ways["lat"])
    starts = np.concatenate(([0], np.cumsum(ways["n"])))
    print(f"ways {n_ways} {time.time() - started:.0f}s", flush=True)

    score = np.zeros(n_ways)
    length = np.zeros(n_ways)
    main_l, fwd_l, bwd_l = (np.full(n_ways, -1) for _ in range(3))
    way_links: dict[int, list[int]] = defaultdict(list)
    for lo in range(0, n_ways, CHUNK):
        hi = min(lo + CHUNK, n_ways)
        seg = slice(starts[lo], starts[hi])
        lines = shapely.linestrings(np.column_stack((x[seg], y[seg])), indices=np.repeat(np.arange(hi - lo), ways["n"][lo:hi]))
        s, m, f, r, pairs, ln = match_chunk(lines, ways["direction"][lo:hi], tree, L, link_len)
        score[lo:hi], main_l[lo:hi], fwd_l[lo:hi], bwd_l[lo:hi], length[lo:hi] = s, m, f, r, ln
        for w, l in pairs.tolist():
            way_links[lo + w].append(l)
        print(f"  matched {hi}/{n_ways} {time.time() - started:.0f}s", flush=True)

    lanes_l, spd_l, rank_l, name_l = links["lanes"], links["spd"], links["rank"], links["name"]
    tile_deg = roads.TILE_DEG
    tiles: dict[str, list[dict]] = {}
    stats = defaultdict(lambda: defaultdict(float))
    speed_source: Counter[str] = Counter()
    rejected: Counter[str] = Counter()
    dropped_speed: Counter[str] = Counter()
    agreement = defaultdict(Counter)
    wide_check = defaultdict(Counter)
    quiet_overridden = 0  # 이면도로 등급 way에 편도 2차로 이상 또는 50 초과 링크 값이 붙은 수(옆 큰길 링크에 붙었을 가능성)
    links_out: dict[str, list[str]] = {}
    known = {w["id"]: w for w in json.loads(roads.ROAD_FILE.read_text())["ways"]} if roads.ROAD_FILE.exists() else {}
    parity: Counter[str] = Counter()
    for i in range(n_ways):
        hw, osm_name, direction = ways["highway"][i], ways["name"][i], int(ways["direction"][i])
        km = length[i] / 1000
        nl_lanes = nl_speed = nl_rank = None
        reason = None
        matched = score[i] >= MIN_SCORE and main_l[i] >= 0
        if matched:
            m = int(main_l[i])
            link_name = str(name_l[m])
            if osm_name and link_name and link_name != "-" and osm_name != link_name:
                reason = "name_conflict"
            elif int(rank_l[m]) in EXPRESSWAY_RANKS and hw not in FAST_CLASSES:
                reason = "expressway_on_local"
            elif v3 and hw in roads.QUIET_CLASSES and int(rank_l[m]) in ARTERIAL_RANKS:
                reason = "arterial_on_local_street"
            elif v3 and hw in roads.QUIET_CLASSES and score[i] < LOCAL_MIN_SCORE:
                reason = "weak_match_on_local_street"
            if reason:
                rejected[reason] += 1
            else:
                if direction:
                    nl_lanes, basis = int(lanes_l[m]) or None, "one_way"
                elif fwd_l[i] >= 0 and bwd_l[i] >= 0:
                    a, b = int(lanes_l[fwd_l[i]]), int(lanes_l[bwd_l[i]])
                    nl_lanes, basis = (a + b if a and b else None), "both_directions"
                elif opp[m] >= 0:
                    nl_lanes, basis = int(lanes_l[m]) + int(lanes_l[opp[m]]), "paired_link"
                nl_speed = int(spd_l[m]) or None
                if v3 and nl_speed:
                    if nl_speed <= PLACEHOLDER_KMH:
                        dropped_speed["placeholder_10"] += 1
                        nl_speed = None
                    elif nl_speed > roads.QUIET_MAX_KMH and hw in LOCAL_STREET_CLASSES:
                        dropped_speed[f"local_street_{nl_speed}"] += 1
                        nl_speed = None
                nl_rank = int(rank_l[m]) or None
                links_out[str(ways["id"][i])] = [str(links["link_id"][j]) for j in way_links[i]]
        osm_lanes, osm_speed = ways["lanes"][i], ways["speed"][i]
        if osm_lanes and nl_lanes:  # 두 출처가 모두 있는 way: 노드링크 차로 수가 믿을 만한지 보는 표본
            for key in (hw, "QUIET" if hw in roads.QUIET_CLASSES else "OTHER"):
                a = agreement[key]
                a["compared"] += 1
                a["exact"] += osm_lanes == nl_lanes
                a["within1"] += abs(osm_lanes - nl_lanes) <= 1
                if nl_lanes >= 4:
                    a["nodelink4plus"] += 1
                    a["nodelink4plusOsm4plus"] += osm_lanes >= 4
            if hw in roads.QUIET_CLASSES and (nl_lanes if direction else nl_lanes / 2) > 1:
                # 이면도로 등급에 "편도 2차로 이상"이 붙은 way를 OSM 태그로 검산: 어떤 조건에서 어긋나는지
                gil = "gil" if link_name.endswith("길") else "ro"
                for key in (f"basis={basis}", f"rank={int(rank_l[m])}", f"name={gil}", f"score>={0.9 if score[i] >= 0.9 else 0.5}"):
                    wide_check[key]["n"] += 1
                    wide_check[key]["osmAgrees"] += (osm_lanes if direction else osm_lanes / 2) > 1
        lanes = osm_lanes or nl_lanes
        lanes_source = "osm" if osm_lanes else ("nodelink" if nl_lanes else None)
        if osm_speed:
            speed, source = osm_speed, "osm"
        elif nl_speed:
            speed, source = nl_speed, "nodelink"
        elif hw in roads.MAJOR_CLASSES:
            speed, source = DEFAULT_SPEED.get(hw), "class_unverified"
        else:
            speed, source = DEFAULT_SPEED.get(hw), ("default_5030" if hw in DEFAULT_SPEED else "none")
        if hw in roads.QUIET_CLASSES and nl_rank and (
            (source == "nodelink" and speed > roads.QUIET_MAX_KMH)
            or (lanes_source == "nodelink" and (lanes if direction else lanes / 2) > roads.QUIET_MAX_LANES_ONE_WAY)
        ):
            quiet_overridden += 1
        seg = slice(starts[i], starts[i + 1])
        coords = np.column_stack((ways["lat"][seg], ways["lon"][seg])).tolist()
        way = {
            "id": ways["id"][i], "coords": coords, "oneway": ways["oneway"][i], "lanes": lanes,
            "maxSpeedKmh": speed, "speedSource": source, "lanesSource": lanes_source, "highway": hw,
            "roadRank": str(nl_rank) if nl_rank else None,
        }
        old = known.get(way["id"])
        if old is not None:
            # 금정구(번들 시연 지역): 기존 레이어 값을 그대로 둔다(build_road_layer.build_korea와 같다). 같은 규칙으로 만든 값이라
            # 거의 같지만(geumjeongParity), 제한속도 모르는 간선의 출처 표기(none/default_5030 ↔ class_unverified)가 달라 코스가 바뀐다
            for key in ("lanes", "maxSpeedKmh", "speedSource", "lanesSource", "oneway"):
                parity[key] += old[key] == way[key]
            way.update({k: old[k] for k in ("oneway", "lanes", "maxSpeedKmh", "speedSource", "lanesSource")})
            lanes, source = way["lanes"], way["speedSource"]
        speed_source[source] += 1
        for key in (hw, "TOTAL"):
            s = stats[key]
            s["ways"] += 1
            s["km"] += km
            s["matchedKm"] += km if matched else 0
            s["usedKm"] += km if matched and not reason else 0
            s["lanesOsmKm"] += km if osm_lanes else 0
            s["lanesKm"] += km if lanes else 0
            s["speedOsmKm"] += km if osm_speed else 0
            s["speedVerifiedKm"] += km if source in roads.VERIFIED_SOURCES else 0
            s["waysLanesBefore"] += 1 if osm_lanes else 0
            s["waysLanesAfter"] += 1 if lanes else 0
            s["waysSpeedBefore"] += 1 if osm_speed else 0
            s["waysSpeedAfter"] += 1 if source in roads.VERIFIED_SOURCES else 0
        lat, lon = ways["lat"][seg], ways["lon"][seg]
        for ti in range(math.floor(lat.min() / tile_deg), math.floor(lat.max() / tile_deg) + 1):
            for tj in range(math.floor(lon.min() / tile_deg), math.floor(lon.max() / tile_deg) + 1):
                tiles.setdefault(f"{ti}_{tj}", []).append(way)

    tile_dir = args.out / "tiles"
    tile_dir.mkdir(parents=True, exist_ok=True)
    for old in tile_dir.glob("*.json"):
        old.unlink()
    for key, tile_ways in tiles.items():
        (tile_dir / f"{key}.json").write_text(json.dumps({"ways": tile_ways}, ensure_ascii=False, separators=(",", ":")))

    pct = lambda a, b: round(100 * a / b, 1) if b else None
    by_class = {
        cls: {
            "ways": int(s["ways"]), "km": round(s["km"], 1),
            "matchedLengthPct": pct(s["matchedKm"], s["km"]), "usedLengthPct": pct(s["usedKm"], s["km"]),
            "lanesLengthPct": {"before": pct(s["lanesOsmKm"], s["km"]), "after": pct(s["lanesKm"], s["km"])},
            "speedVerifiedLengthPct": {"before": pct(s["speedOsmKm"], s["km"]), "after": pct(s["speedVerifiedKm"], s["km"])},
            "lanesWayPct": {"before": pct(s["waysLanesBefore"], s["ways"]), "after": pct(s["waysLanesAfter"], s["ways"])},
            "speedVerifiedWayPct": {"before": pct(s["waysSpeedBefore"], s["ways"]), "after": pct(s["waysSpeedAfter"], s["ways"])},
        }
        for cls, s in sorted(stats.items(), key=lambda kv: -kv[1]["km"])
    }

    # 금정구 기존 레이어(같은 규칙, 금정구 링크만으로 만든 것)와 전국 매칭 값이 같았던 way 수. 타일에는 기존 값을 넣었다
    parity = {"ways": len(known), **{f"{k}Equal": v for k, v in parity.items()}}

    index_stats = {
        "ways": n_ways, "tiles": len(tiles), "speed_source": dict(speed_source),
        "nodelink_rejected": dict(rejected), "nodelink_used_ways": len(links_out), "geumjeong_ways_reused": len(known),
    }
    index = {
        "generated": datetime.now(UTC).strftime("%Y-%m-%d"),
        "description": "한국 OSM 자동차 도로 way 선형 + 차로 수·제한속도·도로 등급(OSM → 표준노드링크 전국 결합 → 5030 기본값). "
        f"{tile_deg}° 격자 타일, way는 bbox가 걸치는 모든 타일에 들어간다",
        "source": args.pbf.name,
        "nodelink": nodelink.VERSION,
        "rules": args.rules,
        "attribution": [roads.ATTRIBUTION],  # 노드링크 값이 전국에 있으므로 어디서나 붙인다
        "attributionAreas": [],
        "tileDeg": tile_deg,
        "stats": index_stats,
        "tiles": sorted(tiles),
    }
    (args.out / "index.json").write_text(json.dumps(index, ensure_ascii=False, separators=(",", ":")) + "\n")
    report_path.write_text(json.dumps({
        "generated": index["generated"],
        "source": {"nodelink": f"[{nodelink.VERSION}]NODELINKDATA.zip", "osm": args.pbf.name},
        "params": {"sampleM": SAMPLE_M, "maxDistM": MAX_DIST_M, "maxAngleDeg": MAX_ANGLE, "minScore": MIN_SCORE},
        "rules": args.rules, "droppedNodelinkSpeed": dict(dropped_speed),
        "lanesAgreementOsmVsNodelink": {k: dict(v) for k, v in sorted(agreement.items(), key=lambda kv: -kv[1]["compared"])},
        "quietClassWideCheck": {k: dict(v) for k, v in sorted(wide_check.items())},
        "stats": index_stats, "quietClassWithMajorLinkValues": quiet_overridden,
        "geumjeongParity": parity, "byClass": by_class,
    }, ensure_ascii=False, indent=1) + "\n")
    nodelink.CACHE.mkdir(parents=True, exist_ok=True)
    with gzip.open(WAY_LINKS, "wt") as f:
        json.dump(links_out, f, separators=(",", ":"))

    size = sum(f.stat().st_size for f in tile_dir.iterdir())
    print(json.dumps(index_stats, ensure_ascii=False))
    print(f"{'class':<16}{'km':>9}{'match%':>8}{'used%':>7}{'lanes b→a':>14}{'speed b→a':>14}")
    for cls, r in by_class.items():
        print(f"{cls:<16}{r['km']:>9}{r['matchedLengthPct']:>8}{r['usedLengthPct']:>7}"
              f"{r['lanesLengthPct']['before']:>7}→{r['lanesLengthPct']['after']:<6}"
              f"{r['speedVerifiedLengthPct']['before']:>7}→{r['speedVerifiedLengthPct']['after']:<6}")
    print(f"geumjeong parity {parity}, quiet class with major link values {quiet_overridden}, dropped speeds {dict(dropped_speed)}")
    print("quiet wide check", {k: dict(v) for k, v in sorted(wide_check.items())})
    print("lanes agreement", {k: dict(v) for k, v in agreement.items() if k in ("QUIET", "OTHER", "residential", "tertiary")})
    print(f"-> {args.out} ({len(tiles)} tiles, {size // 1024 // 1024}MB, {time.time() - started:.0f}s)")


if __name__ == "__main__":
    main()
