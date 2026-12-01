"""연습용 도로 그래프(조건 기반 코스 구성의 1단계, composer가 쓴다). 순수 함수만 둔다.

도로 레이어(roads.py) way 좌표는 OSM 노드 좌표(소수 6자리)라 같은 좌표가 같은 교차로다. 교차로(이웃 수 ≠ 2) 사이의 길을
사슬(Chain) 하나로 묶고, 사슬마다 난이도 속성(한적한 길인지, 등급·차로·제한속도)을 단다. 일방통행은 방향을 지킨다.
연습 구역(Area)은 단계가 허용하는 사슬만 남긴 부분 그래프의 연결 성분이다(1단계: 한적한 길 roads._quiet_way).
"""

import math
from collections import defaultdict
from dataclasses import dataclass

from .geo import bearing, haversine
from .navnet import cost_per_m
from .practice import lane_change_way
from .roads import _calm_way, _one_way_lanes, _quiet_way

SEARCH_RADIUS_M = 1000  # 요청 좌표 반경. 진단(README 3장): 21곳 중 15곳은 이 안에 길이 5km 넘는 한적한 길 덩어리가 있다

Point = tuple[float, float]


@dataclass(frozen=True)
class Chain:
    """교차로 start → 교차로 end 한 방향 길."""

    start: Point
    end: Point
    length_m: float
    first_bearing: float  # start를 떠나는 방위
    last_bearing: float  # end로 들어가는 방위
    points: tuple[Point, ...]  # start ~ end
    quiet: bool  # 사슬의 모든 way가 한적한 길
    # 고속도로·자동차전용도로(motorway·trunk)나 연결로(_link)가 섞인 사슬. 2·3단계 구성에서도 쓰지 않는다
    expressway: bool = False
    calm: bool = False  # 1단계 순환이 달려도 되는 길(roads._calm_way). 한적한 길이면 늘 True
    cost: float = 0.0  # 차량 내비가 보는 비용(navnet.cost_per_m × 길이의 합). 내비가 따라가는 순환 구성(composer.compose_nav_loops)에 쓴다
    lanes: float | None = None  # 편도 차로 수(사슬의 모든 구간이 아는 같은 값일 때만. 모르거나 섞이면 None)
    lane_change: bool = False  # 모든 구간이 차선 변경 연습 길(practice.lane_change_way: 편도 2차로·느린 secondary·tertiary)


@dataclass(frozen=True)
class Area:
    """연습 구역: 허용 사슬로 서로 이어진 교차로 묶음."""

    junctions: frozenset[Point]
    length_m: float  # 구역 안 허용 사슬 길이 합(한 방향만 센다)
    distance_m: float  # 요청 좌표에서 가장 가까운 교차로까지


def build_chains(ways: list[dict], lat: float, lon: float, radius_m: float = SEARCH_RADIUS_M, max_chain_m: float = 3000) -> dict[Point, list[Chain]]:
    """교차로 → 나가는 사슬 목록. 요청 좌표 반경 안에 점이 하나라도 있는 way만. 결과 순서는 입력 way 순서로 정해진다(결정적)."""
    out: dict[Point, list[Point]] = defaultdict(list)
    nb: dict[Point, set[Point]] = defaultdict(set)
    quiet_seg: dict[tuple[Point, Point], bool] = {}
    cost_seg: dict[tuple[Point, Point], float] = {}
    express_seg: set[tuple[Point, Point]] = set()
    rough_seg: set[tuple[Point, Point]] = set()  # calm이 아닌 구간
    lanes_seg: dict[tuple[Point, Point], float | None] = {}  # 구간의 편도 차로 수(겹친 way끼리 다르면 None)
    lane_seg: set[tuple[Point, Point]] = set()  # 차선 변경 연습 길이 아닌 구간
    for w in ways:
        pts = [tuple(p) for p in w["coords"]]
        if not any(haversine(lat, lon, *p) <= radius_m for p in pts):
            continue
        q = _quiet_way(w)
        calm = _calm_way(w)
        per_m = cost_per_m(w)
        highway = w.get("highway") or ""
        express = highway in ("motorway", "trunk") or highway.endswith("_link")
        oneway = w.get("oneway") or 0
        lanes = _one_way_lanes(w)
        lane_ok = lane_change_way(w)
        for a, b in zip(pts, pts[1:]):
            if a == b:
                continue
            nb[a].add(b)
            nb[b].add(a)
            cost = haversine(*a, *b) * per_m
            if express:
                express_seg.update(((a, b), (b, a)))
            if not calm:
                rough_seg.update(((a, b), (b, a)))
            if not lane_ok:
                lane_seg.update(((a, b), (b, a)))
            for key in ((a, b), (b, a)):
                lanes_seg[key] = lanes if lanes_seg.get(key, lanes) == lanes else None
            if oneway != -1:
                out[a].append(b)
                quiet_seg[(a, b)] = quiet_seg.get((a, b), True) and q
                cost_seg[(a, b)] = min(cost_seg.get((a, b), cost), cost)
            if oneway != 1:
                out[b].append(a)
                quiet_seg[(b, a)] = quiet_seg.get((b, a), True) and q
                cost_seg[(b, a)] = min(cost_seg.get((b, a), cost), cost)
    junctions = [p for p in nb if len(nb[p]) != 2]
    is_junction = set(junctions)
    chains: dict[Point, list[Chain]] = defaultdict(list)
    for j in junctions:
        for n in out[j]:
            prev, cur, length, pts, quiet, cost = j, n, haversine(*j, *n), [j, n], quiet_seg[(j, n)], cost_seg[(j, n)]
            express = (j, n) in express_seg
            rough = (j, n) in rough_seg
            lanes, lane_off = lanes_seg[(j, n)], (j, n) in lane_seg
            ok = True
            while cur not in is_junction:
                nxt = [x for x in out[cur] if x != prev]
                if not nxt or length > max_chain_m:
                    ok = False  # 막다른 길이거나 너무 긴 사슬
                    break
                prev, cur = cur, nxt[0]
                length += haversine(*prev, *cur)
                quiet = quiet and quiet_seg[(prev, cur)]
                cost += cost_seg[(prev, cur)]
                express = express or (prev, cur) in express_seg
                rough = rough or (prev, cur) in rough_seg
                lanes = lanes if lanes_seg[(prev, cur)] == lanes else None
                lane_off = lane_off or (prev, cur) in lane_seg
                pts.append(cur)
            if ok and cur != j:
                chains[j].append(
                    Chain(j, cur, length, bearing(*pts[0], *pts[1]), bearing(*pts[-2], *pts[-1]), tuple(pts), quiet, express, not rough, cost,
                          lanes, not lane_off)
                )  # fmt: skip
    return chains


def areas(chains: dict[Point, list[Chain]], allowed, lat: float, lon: float) -> list[Area]:
    """allowed(chain) 사슬로 이어진 연결 성분. 요청 좌표에서 가까운 순(같으면 긴 순)."""
    parent: dict[Point, Point] = {}

    def find(x: Point) -> Point:
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    kept = [c for cs in chains.values() for c in cs if allowed(c)]
    for c in kept:
        ra, rb = find(c.start), find(c.end)
        if ra != rb:
            parent[ra] = rb
    members: dict[Point, set[Point]] = defaultdict(set)
    length: dict[Point, float] = defaultdict(float)
    for c in kept:
        r = find(c.start)
        members[r] |= {c.start, c.end}
        length[r] += c.length_m
    out = [
        Area(frozenset(m), length[r] / 2, min(haversine(lat, lon, *p) for p in m))
        for r, m in members.items()
    ]
    return sorted(out, key=lambda a: (a.distance_m, -a.length_m))


def ways_near(roads, lat: float, lon: float, radius_m: float = SEARCH_RADIUS_M) -> list[dict]:
    """도로 레이어(RoadLayer·TiledRoadLayer)에서 요청 좌표 반경의 way. 레이어가 그 지역을 모르면 []."""
    d = radius_m / 111_000
    dlon = d / max(math.cos(math.radians(lat)), 0.01)
    if hasattr(roads, "layer_for"):
        layer = roads.layer_for(lat - d, lon - dlon, lat + d, lon + dlon)
        return [] if layer is None else list(layer.ways)
    return list(getattr(roads, "ways", []))
