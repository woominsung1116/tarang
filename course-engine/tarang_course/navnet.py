"""차량 내비 경로의 근사를 GraphHopper 없이 낸다: 도로 레이어 위 자체 최단 경로(다익스트라). 순수 함수·결정적.

왜: 내비 경유지 확인(engine.nav_waypoints)은 코스마다 경유지 후보 16쌍을 GraphHopper에 보내 가장 잘 맞는 쌍을 찾았다
(생성 1건에 최대 240요청). 같은 OSM에서 만든 도로 레이어로 같은 비용 모델의 최단 경로를 직접 내면 16쌍의 일치도를 요청 없이
예측할 수 있고, GraphHopper에는 예측 1위만 보내 확인한다(README 3장 실측: 986코스 15,776쌍에서 예측과 실측 일치도 차이 평균 0.011).

비용 모델은 GraphHopper 기본 차량 프로필(car, 회전 비용 없음)을 따른다: 구간 비용 = 시간 + 거리 × distance_influence.
- 속도: 도로 등급 기본값(GH_SPEED_KMH), OSM maxspeed가 있으면 그 0.9배
- distance_influence 90(1km에 90초): 경로 응답의 weight·time·distance로 확인(weight = 10 × (time_s + 0.09 × distance_m))
경유지는 가장 가까운 선분 위 점으로 붙이고(SNAP_MAX_M 안), 거기서 양쪽으로 떠날 수 있다(GraphHopper도 경유지에서 되돌아간다).
"""

import heapq
import math
from collections import defaultdict

import shapely

Point = tuple[float, float]

GH_SPEED_KMH = {
    "motorway": 100, "motorway_link": 70, "trunk": 70, "trunk_link": 65, "primary": 65, "primary_link": 60,
    "secondary": 60, "secondary_link": 50, "tertiary": 50, "tertiary_link": 40, "unclassified": 30, "residential": 30,
    "living_street": 5, "road": 20,
}  # fmt: skip
DEFAULT_SPEED_KMH = 30
DISTANCE_INFLUENCE_S_PER_M = 0.09
SNAP_MAX_M = 30  # 경유지(코스 위 점)가 길에서 이보다 멀면 붙이지 않는다(그 쌍은 예측 없음)
# 출발·도착점은 요청 좌표(소수 3자리 반올림, 길에서 수십 m 벗어난다)라 GraphHopper처럼 가장 가까운 길에 넉넉히 붙인다
ENDPOINT_SNAP_MAX_M = 500
M_PER_DEG_LAT = 111_320.0


def cost_per_m(way: dict) -> float:
    """way 1m를 달리는 비용(초 + 거리 가중)."""
    kmh = GH_SPEED_KMH.get(way.get("highway"), DEFAULT_SPEED_KMH)
    if way.get("speedSource") == "osm" and way.get("maxSpeedKmh"):
        kmh = max(1.0, way["maxSpeedKmh"] * 0.9)
    return 3.6 / kmh + DISTANCE_INFLUENCE_S_PER_M


class NavNet:
    """범위(bbox) 안 way로 만든 방향 그래프. 노드는 way 좌표(OSM 노드), 일방통행은 방향을 지킨다."""

    def __init__(self, ways: list[dict], lat_lo: float, lon_lo: float, lat_hi: float, lon_hi: float):
        self.lat0, self.lon0 = (lat_lo + lat_hi) / 2, (lon_lo + lon_hi) / 2
        self.kx = M_PER_DEG_LAT * math.cos(math.radians(self.lat0))
        adj: dict[Point, dict[Point, float]] = defaultdict(dict)
        for w in ways:
            pts = [(p[0], p[1]) for p in w["coords"]]
            if not any(lat_lo <= la <= lat_hi and lon_lo <= lo <= lon_hi for la, lo in pts):
                continue
            c = cost_per_m(w)
            oneway = w.get("oneway") or 0
            for a, b in zip(pts, pts[1:]):
                if a == b:
                    continue
                cost = self._dist(a, b) * c
                if oneway != -1 and cost < adj[a].get(b, math.inf):
                    adj[a][b] = cost
                if oneway != 1 and cost < adj[b].get(a, math.inf):
                    adj[b][a] = cost
                adj[b]  # 나가는 길이 없는 노드도 둔다
        self._adj = {a: list(nb.items()) for a, nb in adj.items()}
        self._cost = adj
        self._segs = sorted({(a, b) if a <= b else (b, a) for a, nb in adj.items() for b in nb})
        self._tree = shapely.STRtree(shapely.linestrings([[self._xy(a), self._xy(b)] for a, b in self._segs])) if self._segs else None

    def __len__(self) -> int:
        return len(self._adj)

    def _xy(self, p: Point) -> tuple[float, float]:
        return (p[1] - self.lon0) * self.kx, (p[0] - self.lat0) * M_PER_DEG_LAT

    def _dist(self, a: Point, b: Point) -> float:
        (ax, ay), (bx, by) = self._xy(a), self._xy(b)
        return math.hypot(bx - ax, by - ay)

    def _snap(self, p: Point, virtual: dict, max_m: float = SNAP_MAX_M) -> object | None:
        """점을 가장 가까운 선분 위 노드로. 선분 끝이면 그 노드, 아니면 가상 노드를 virtual에 넣는다. 멀면 None."""
        if self._tree is None:
            return None
        x, y = self._xy(p)
        a, b = self._segs[int(self._tree.nearest(shapely.Point(x, y)))]
        (ax, ay), (bx, by) = self._xy(a), self._xy(b)
        seg2 = (bx - ax) ** 2 + (by - ay) ** 2
        f = min(1.0, max(0.0, ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / seg2))
        if math.hypot(ax + f * (bx - ax) - x, ay + f * (by - ay) - y) > max_m:
            return None
        length = math.sqrt(seg2)
        if f * length < 1.0:
            return a
        if (1 - f) * length < 1.0:
            return b
        on = (round(a[0] + f * (b[0] - a[0]), 6), round(a[1] + f * (b[1] - a[1]), 6))
        node = ("via", *on)
        if node not in virtual:
            out, into = [], {}
            if b in self._cost[a]:  # a → b 방향으로 달릴 수 있다
                into[a] = self._cost[a][b] * f
                out.append((b, self._cost[a][b] * (1 - f)))
            if a in self._cost[b]:
                into[b] = self._cost[b][a] * (1 - f)
                out.append((a, self._cost[b][a] * f))
            virtual[node] = (out, into, on, (a, b), f)
        return node

    def _link_same_segment(self, virtual: dict) -> None:
        """같은 선분 위 가상 노드끼리 바로 잇는다(끝 노드를 돌아오지 않게)."""
        by_seg: dict = defaultdict(list)
        for node, (_, _, _, seg, f) in virtual.items():
            by_seg[seg].append((f, node))
        for (a, b), on in by_seg.items():
            on.sort(key=lambda x: (x[0], str(x[1])))
            for (f1, n1), (f2, n2) in zip(on, on[1:]):
                if b in self._cost[a]:
                    virtual[n1][0].append((n2, self._cost[a][b] * (f2 - f1)))
                if a in self._cost[b]:
                    virtual[n2][0].append((n1, self._cost[b][a] * (f2 - f1)))

    def _dijkstra(self, src, targets: set, virtual: dict, entries: dict) -> dict:
        """src에서 targets가 모두 정해질 때까지. 반환: 앞 노드 표(prev)."""
        dist = {src: 0.0}
        prev: dict = {}
        heap = [(0.0, 0, src)]
        left = set(targets) - {src}
        done = set()
        n = 0
        while heap and left:
            d, _, u = heapq.heappop(heap)
            if u in done:
                continue
            done.add(u)
            left.discard(u)
            edges = virtual[u][0] if u in virtual else self._adj[u] + entries.get(u, [])
            for v, c in edges:
                nd = d + c
                if nd < dist.get(v, math.inf):
                    dist[v] = nd
                    prev[v] = u
                    n += 1
                    heapq.heappush(heap, (nd, n, v))
        return prev

    @staticmethod
    def _walk(prev: dict, src, dst, virtual: dict) -> list[list[float]] | None:
        nodes = [dst]
        while nodes[-1] != src:
            if nodes[-1] not in prev:
                return None
            nodes.append(prev[nodes[-1]])
        return [list(virtual[n][2]) if n in virtual else [n[0], n[1]] for n in reversed(nodes)]

    def routes(self, origin: Point, pairs: list, end: Point | None = None) -> list[list[list[float]] | None]:
        """경유지 쌍마다 origin → 경유지1 → 경유지2 → end(없으면 origin) 최단 경로의 (lat, lon) 목록. 낼 수 없으면 None."""
        virtual: dict = {}
        o = self._snap((origin[0], origin[1]), virtual, ENDPOINT_SNAP_MAX_M)
        e = o if end is None else self._snap((end[0], end[1]), virtual, ENDPOINT_SNAP_MAX_M)
        nodes = [(self._snap((a[0], a[1]), virtual), self._snap((b[0], b[1]), virtual)) for a, b in pairs]
        if o is None or e is None:
            return [None] * len(pairs)
        # 가상 노드로 들어가는 간선(실제 노드 쪽)
        entries: dict = defaultdict(list)
        self._link_same_segment(virtual)
        for node, (_, into, *_) in virtual.items():
            for a, cost in into.items():
                entries[a].append((node, cost))
        usable = [(a, b) for a, b in nodes if a is not None and b is not None]
        firsts = sorted({a for a, _ in usable}, key=str)
        seconds = sorted({b for _, b in usable}, key=str)
        from_origin = self._dijkstra(o, set(firsts), virtual, entries)
        between = {a: self._dijkstra(a, {b for x, b in usable if x == a}, virtual, entries) for a in firsts}
        to_end = {b: self._dijkstra(b, {e}, virtual, entries) for b in seconds}
        out: list[list[list[float]] | None] = []
        for a, b in nodes:
            if a is None or b is None:
                out.append(None)
                continue
            legs = (self._walk(from_origin, o, a, virtual), self._walk(between[a], a, b, virtual), self._walk(to_end[b], b, e, virtual))
            out.append(None if None in legs else legs[0] + legs[1][1:] + legs[2][1:])
        return out
