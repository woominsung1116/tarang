"""조건 기반 코스 구성(1단계): 연습 구역(practice_graph.Area) 안에서 단계 제약을 지키며 닫히는 순환을 직접 찾는다.

왜 생성 후 검사가 아니라 구성인가: round_trip은 요청 좌표에서 무작위 방향으로 순환을 만들어, 좌표가 큰길 위·큰길 사이면 거의
모든 순환이 큰길 구간이나 큰길과 만나는 비보호 좌회전을 낀다(README 3장 실측). 이면도로 망은 대개 바로 옆에 있다.

알고리즘(제약 있는 사이클 탐색, 결정적):
- 우측통행에서 블록(평면 도로망의 면)을 시계 방향으로 돌면 모든 교차로가 우회전이다. 교차로마다 오른쪽을 먼저 펼치는 깊이 우선
  탐색은 가장 작은 블록을 먼저 닫고, 직진을 섞으면 이웃 블록을 합친 더 큰 순환(합친 면의 테두리)을 찾는다.
- 제약(Constraints): 되돌아가기(150° 넘게) 금지, 같은 사슬 두 번 금지, 좌회전은 한적한 교차로에서 max_lefts번까지,
  길이 min_m..max_m. 길이 + 출발 교차로까지 직선거리가 max_m을 넘으면 자른다.
- 시작: 허용 구역 중 요청 좌표에서 가까운 교차로(start_max_m 안)부터. 시작 교차로당 펼치는 상태 수를 budget으로 묶는다.
복잡도: 시작 사슬 S개 × budget 상태, 상태마다 나가는 사슬 수(대개 ≤ 3)만큼. 13곳 실측 0.01–0.15초.
"""

import heapq
import math
from dataclasses import dataclass

from .geo import bearing, haversine
from .levels import ROUNDABOUT_EXIT_M, ROUNDABOUT_SAME_ARM_DEG
from .practice_graph import Chain, Point

STRAIGHT_DEG = 30
PER_START_FACTOR = 4  # 시작 교차로 하나에서 찾는 순환 수 상한 = 이 값 × k.limit
MERGE_M = 30  # 이보다 짧은 사슬(큰 교차로 안 조각)은 회전을 셀 때 건너뛴다(compose_nav_loops의 signal 방식)
VIA_AFTER_M = 30  # 경유지는 이음매 교차로를 지난 직후에 둔다(analysis.WAYPOINT_AFTER_TURN_M과 같은 이유)
U_TURN_DEG = 150


@dataclass(frozen=True)
class Constraints:
    min_m: float
    max_m: float
    max_lefts: int
    start_max_m: float = 600  # 순환 시작점은 요청 좌표에서 이 안. 내비가 요청 좌표 → 시작점을 안내한다
    limit: int = 12  # 찾을 순환 수
    max_start_chains: int = 36
    budget_per_start: int = 1500
    # 아래는 compose_nav_loops에 신호 판정(signal)을 줄 때만(2·3단계): 좌회전 합계 하한, 신호 좌회전 수 범위
    min_lefts: int = 0
    min_signal_lefts: int = 0
    max_signal_lefts: int = 99


@dataclass(frozen=True)
class Loop:
    start: Point  # 시작·끝 교차로
    start_offset_m: float  # 요청 좌표 → 시작점 직선거리
    length_m: float
    rights: int
    lefts: int
    points: tuple[Point, ...]  # 한 바퀴(끝점 = 시작점은 넣지 않음)
    # 지름길 수: 순환에 없는 길(등급 무관)로 순환 위 두 교차로를 바로 잇는 사슬 수. 경유지 2개뿐인 차량 내비가 이 길로
    # 질러가기 쉽다(engine이 같은 조건이면 적은 쪽을 먼저 내비 확인한다)
    chords: int = 0
    # 내비 경유지 후보 쌍들(compose_nav_loops만, 먼저 시험할 순서): 세 최단 구간의 이음매 W1·W2를 VIA_AFTER_M 지난 점,
    # VIA_AFTER_M 앞 점, 이음매 그 자리. 이음매 자리는 구성상 최단 경로이고, 앞뒤 점은 교차로 한가운데를 피한 것이다
    via: tuple[tuple[Point, Point], ...] = ()
    # 연습 길 유형(compose_nav_loops에 rings·prefer_lane을 줄 때만 뜻이 있다): 회전교차로(rings)를 지나 나가는 순환인지(그러면 via 첫
    # 경유지는 진출 후 ROUNDABOUT_EXIT_M 지점), 차선 변경 연습 사슬(Chain.lane_change)이 가장 길게 이어진 길이
    roundabout: bool = False
    lane_m: float = 0.0

    def waypoints(self, spacing_m: float, max_points: int = 24) -> list[Point]:
        """시작점 → spacing_m마다 순환 위 점 → 시작점. GraphHopper가 순환을 벗어나 지름길로 가지 않게 촘촘히 찍는다."""
        out, acc = [self.start], 0.0
        for a, b in zip(self.points, self.points[1:]):
            acc += haversine(*a, *b)
            if acc >= spacing_m and len(out) < max_points:
                out.append(b)
                acc = 0.0
        return [*out, self.start]


def turn(into: float, out: float) -> float:
    """방위 차(시계 방향 +, 우회전이 +)."""
    return (out - into + 540) % 360 - 180


def _chords(chains: dict[Point, list[Chain]], path: tuple[Chain, ...]) -> int:
    on = {c.start for c in path}
    used = {(c.start, c.end) for c in path} | {(c.end, c.start) for c in path}
    return sum(1 for j in on for c in chains.get(j, ()) if c.end in on and (c.start, c.end) not in used)


def compose_loops(chains: dict[Point, list[Chain]], allowed, junction_quiet, lat: float, lon: float, k: Constraints) -> list[Loop]:
    """allowed(chain) 사슬만으로 제약을 지키는 순환. junction_quiet(lat, lon) → bool | None(좌회전 허용 교차로 판정)."""
    starts = sorted(
        (
            (haversine(lat, lon, *j), j, c)
            for j, cs in chains.items()
            for c in cs
            if allowed(c) and haversine(lat, lon, *j) <= k.start_max_m
        ),
        key=lambda s: s[0],
    )[: k.max_start_chains]
    quiet_cache: dict[Point, bool] = {}

    def quiet(p: Point) -> bool:
        if p not in quiet_cache:
            quiet_cache[p] = junction_quiet(*p) is True
        return quiet_cache[p]

    loops: list[Loop] = []
    seen: set[frozenset] = set()
    for offset, j0, c0 in starts:
        if len(loops) >= k.limit:
            break
        stack = [(c0, c0.length_m, 0, 0, (c0,))]
        budget = k.budget_per_start
        while stack and budget > 0 and len(loops) < k.limit:
            c, length, rights, lefts, path = stack.pop()
            budget -= 1
            # 왼쪽 꺾기부터 쌓아 오른쪽 꺾기가 먼저 나오게 한다
            for c2 in sorted((x for x in chains.get(c.end, ()) if allowed(x)), key=lambda x: turn(c.last_bearing, x.first_bearing)):
                t = turn(c.last_bearing, c2.first_bearing)
                if abs(t) > U_TURN_DEG:
                    continue
                left, right = t < -STRAIGHT_DEG, t > STRAIGHT_DEG
                if left and (lefts + 1 > k.max_lefts or not quiet(c.end)):
                    continue
                if c2 is c0:
                    key = frozenset(x.start for x in path)
                    if k.min_m <= length <= k.max_m and key not in seen:
                        seen.add(key)
                        pts = tuple(p for x in path for p in x.points[:-1])
                        loops.append(Loop(j0, offset, length, rights + right, lefts + left, pts, _chords(chains, path)))
                    continue
                if any(c2 is x for x in path) or length + c2.length_m + haversine(*c2.end, *j0) > k.max_m:
                    continue
                stack.append((c2, length + c2.length_m, rights + right, lefts + left, path + (c2,)))
    return loops


Tree = dict[Point, tuple[float, float, Chain | None]]


def _shortest(edges: dict[Point, list[Chain]], src: Point, max_m: float, toward: bool = False) -> Tree:
    """src에서(toward면 src로 가는) 내비 비용(Chain.cost) 최단 경로 나무. 반환: 교차로 → (비용, 길이, 그 교차로에 닿는 사슬).
    toward일 때 edges는 끝 교차로 → 들어오는 사슬 목록(뒤집은 그래프)이다. 길이가 max_m을 넘는 가지는 버린다."""
    best: Tree = {src: (0.0, 0.0, None)}
    heap: list[tuple[float, int, Point]] = [(0.0, 0, src)]
    done: set[Point] = set()
    n = 0
    while heap:
        cost, _, u = heapq.heappop(heap)
        if u in done:
            continue
        done.add(u)
        length = best[u][1]
        for c in edges.get(u, ()):
            v = c.start if toward else c.end
            nc, nl = cost + c.cost, length + c.length_m
            if nl <= max_m and (v not in best or nc < best[v][0]):
                best[v] = (nc, nl, c)
                n += 1
                heapq.heappush(heap, (nc, n, v))
    return best


def _leg(tree: Tree, node: Point, toward: bool = False) -> tuple[Chain, ...]:
    """나무의 뿌리 → node 경로(toward면 node → 뿌리)를 달리는 순서의 사슬로."""
    out = []
    while (c := tree[node][2]) is not None:
        out.append(c)
        node = c.end if toward else c.start
    return tuple(out) if toward else tuple(reversed(out))


def compose_nav_loops(
    chains: dict[Point, list[Chain]], allowed, junction_quiet, lat: float, lon: float, k: Constraints, max_starts: int = 6,
    max_first: int = 24, signal=None, forbidden=None, expired=None, rings=None, prefer_lane: tuple[float, int] | None = None,
) -> list[Loop]:  # fmt: skip
    """내비가 따라가는 순환을 직접 만든다: 시작 교차로 S와 두 교차로 W1·W2를 골라 S → W1 → W2 → S를 각각 내비 비용 최단 경로
    (모든 길을 쓰는 그래프에서, Chain.cost)로 잇는다. 차량 내비는 경유지 2개 사이를 최단 경로로 잇기 때문에, 세 구간이 모두
    최단 경로인 순환은 경유지를 W1·W2에 두면 내비가 그대로 따라간다(생성 단계의 내비 추종 제약).

    남기는 순환: 세 구간이 모두 allowed 사슬이고, 같은 길(양방향 포함)·같은 교차로를 두 번 지나지 않으며, 제약(Constraints:
    길이, 되돌아가기 금지, 한적한 교차로의 좌회전 max_lefts번까지)을 지킨다. 결정적: 시작은 요청 좌표에서 가까운 순,
    W1은 S에서 먼 순으로 max_first개. 순위는 좌회전 적은 순 → 시작이 가까운 순 → 짧은 순, k.limit개.

    signal(lat, lon) → bool(그 교차로에 신호가 있는지)을 주면 2·3단계 방식이다: 좌회전은 신호 교차로(신호 좌회전)이거나 한적한
    교차로(max_lefts번까지)여야 하고, 신호 좌회전 수는 k.min_signal_lefts..max_signal_lefts, 좌회전 합계는 k.min_lefts 이상.
    큰 교차로는 짧은 사슬 여럿으로 나뉘므로 MERGE_M보다 짧은 사슬을 건너뛰어 앞뒤 긴 사슬의 방위 차로 회전을 센다.

    forbidden(교차로, 들어오는 방위, 나가는 방위) → bool(금지 회전 레이어)을 주면 금지된 회전이 든 순환은 만들지 않는다.
    expired() → bool(시간 상한)을 주면 시작 교차로·W1을 바꿀 때마다 확인해, 넘겼으면 그때까지 찾은 순환으로 끝낸다(보통 걸리지 않는
    안전 장치다. 걸리면 결과가 그만큼 줄어든다).

    연습 길 유형(선택, 주지 않으면 결과가 예전과 같다):
    - rings: [(중심, 회전교차로 위 교차로 묶음)](소형 회전교차로). W1 후보 맨 앞을 회전교차로에서 나가는 사슬의 끝 교차로로 채우고,
      회전교차로를 지나 나가는 순환(_ring_exit: 들어온 팔로 되돌아 나가는 한 바퀴는 아니다)을 Loop.roundabout으로 표시해 순위 맨 앞에
      둔다. 그 순환의 via 첫 경유지는 진출 후 ROUNDABOUT_EXIT_M 지점이다(진출이 W2 앞일 때만 표시한다).
    - prefer_lane: (이어진 길이 하한 m, 자리 수). 시작점에서 최단 경로로 오는 마지막 차선 변경 연습 사슬(Chain.lane_change)이 하한
      이상 이어지는 교차로로 W1 후보 앞 자리 수만큼을 채우고, 그만큼 이어지는 순환(Loop.lane_m)을 회전교차로 다음 순위로 둔다."""
    quiet_cache: dict[Point, bool] = {}

    def quiet(p: Point) -> bool:
        if p not in quiet_cache:
            quiet_cache[p] = junction_quiet(*p) is True
        return quiet_cache[p]

    def turns(path: tuple[Chain, ...]) -> tuple[int, int] | None:
        """(우회전, 좌회전) 수. 되돌아가기나 허용되지 않는 좌회전이 있으면 None. 마지막 사슬 → 첫 사슬(닫는 곳)도 본다."""
        rights = lefts = 0
        for a, b in zip(path, path[1:] + path[:1]):
            t = turn(a.last_bearing, b.first_bearing)
            if abs(t) > U_TURN_DEG:
                return None
            if t < -STRAIGHT_DEG:
                lefts += 1
                if lefts > k.max_lefts or not quiet(a.end):
                    return None
            elif t > STRAIGHT_DEG:
                rights += 1
        return rights, lefts

    def signal_turns(path: tuple[Chain, ...]) -> tuple[int, int] | None:
        """signal이 있을 때의 (우회전, 좌회전 합계). 제약에 어긋나면 None."""
        long_ = [i for i, c in enumerate(path) if c.length_m >= MERGE_M]
        if len(long_) < 3:
            return None
        rights = quiet_lefts = signal_lefts = 0
        for i, j in zip(long_, long_[1:] + [long_[0] + len(path)]):
            t = turn(path[i].last_bearing, path[j % len(path)].first_bearing)
            if abs(t) > U_TURN_DEG:
                return None
            if t > STRAIGHT_DEG:
                rights += 1
            elif t < -STRAIGHT_DEG:
                between = [path[m % len(path)].end for m in range(i, j)]
                if any(signal(*p) for p in between):
                    signal_lefts += 1
                elif all(quiet(p) for p in between):
                    quiet_lefts += 1
                else:
                    return None
        if quiet_lefts > k.max_lefts or not k.min_signal_lefts <= signal_lefts <= k.max_signal_lefts:
            return None
        return (rights, quiet_lefts + signal_lefts) if quiet_lefts + signal_lefts >= k.min_lefts else None

    def open_nodes(tree: Tree, toward: bool = False) -> set[Point]:
        """나무에서 뿌리까지의 길이 모두 allowed 사슬인 교차로(뿌리 포함). 비용 순으로 한 번 훑는다."""
        ok: set[Point] = set()
        for node, (_, _, c) in sorted(tree.items(), key=lambda kv: kv[1][0]):
            if c is None or (allowed(c) and (c.end if toward else c.start) in ok):
                ok.add(node)
        return ok

    # 시작 교차로: 가까운 순. 허용 사슬로 이어진 덩어리의 길이가 순환 하나(min_m)도 안 되는 곳은 건너뛴다(자투리 길이
    # 시작점 자리를 다 차지해 조금 먼 쓸 만한 덩어리에 닿지 못하게 하지 않는다)
    size = _component_lengths(chains, allowed)
    starts = sorted({(haversine(lat, lon, *j), j) for j, cs in chains.items() if any(allowed(c) for c in cs)})
    starts = [(d, j) for d, j in starts if d <= k.start_max_m and size.get(j, 0.0) >= k.min_m][:max_starts]
    half = k.max_m / 2
    incoming: dict[Point, list[Chain]] = {}
    for cs in chains.values():
        for c in cs:
            incoming.setdefault(c.end, []).append(c)
    found: dict[frozenset, Loop] = {}

    lane_min = prefer_lane[0] if prefer_lane else math.inf

    def ranked() -> list[Loop]:
        return distinct_loops(
            sorted(found.values(), key=lambda x: (not x.roundabout, x.lane_m < lane_min, x.lefts, round(x.start_offset_m / 100), x.length_m, x.points))
        )

    for offset, s in starts:
        if expired is not None and expired():
            break
        if len(found) >= k.limit and len(ranked()) >= k.limit:
            break  # 가까운 시작점들에서 서로 다른 순환을 충분히 찾았다(촘촘한 동네에서 계산을 아낀다)
        out_tree = _shortest(chains, s, half)
        back_tree = _shortest(incoming, s, half, toward=True)
        out_ok, back_ok = open_nodes(out_tree), open_nodes(back_tree, toward=True)
        # W1 후보: 1단계(짧은 순환)는 S에서 먼 순. 신호 방식(2·3단계)은 순환이 목표 길이쯤 되게 S에서 (min + max) / 6에 가까운 순과
        # 먼 순을 번갈아 쓴다(먼 순으로만 고르면 세 구간 합이 대개 max_m을 넘는다)
        reach = [(length, w) for w, (_, length, c) in out_tree.items() if c is not None and length >= k.min_m / 4 and w in out_ok]
        far = [w for _, w in sorted((-length, w) for length, w in reach)]
        if signal is None:
            firsts = far
        else:
            third = (k.min_m + k.max_m) / 6
            near_third = [w for _, w in sorted((abs(length - third), w) for length, w in reach)]
            firsts = list(dict.fromkeys(w for pair in zip(near_third, far) for w in pair))
        reachable = {w for _, w in reach}
        preferred: list[Point] = []
        if rings:
            # 회전교차로에서 나가는 사슬의 끝 교차로(거기까지 최단 경로가 회전교차로를 지나 나갈 수 있는 곳)
            preferred += [c.end for _, nodes in rings for n in sorted(nodes) for c in chains.get(n, ()) if c.end not in nodes and c.end in reachable]
        if prefer_lane:
            runs = _lane_runs(out_tree)
            preferred += [w for w in sorted(runs, key=lambda w: (-runs[w], w)) if runs[w] >= prefer_lane[0] and w in reachable][: prefer_lane[1]]
        if preferred:
            firsts = list(dict.fromkeys([*preferred, *firsts]))
        back_legs: dict[Point, tuple[tuple[Chain, ...], frozenset]] = {}  # W2 → (돌아오는 구간, 그 구간이 지나는 교차로)
        found_here = 0
        for w1 in firsts[:max_first]:
            if found_here >= PER_START_FACTOR * k.limit or (expired is not None and expired()):
                break  # 이 시작점에서는 충분히 찾았다(큰 그래프에서 W1 × W2 조합을 다 펼치지 않는다)
            leg1 = _leg(out_tree, w1)
            used = {c.start for c in leg1}
            mid_tree = _shortest(chains, w1, half)
            mid_ok = open_nodes(mid_tree)
            # W2 후보: 가는 길(mid)·돌아오는 길(back)이 모두 허용 사슬이고 나가는 구간에 없는 교차로. 나무에 들어간 순서로 본다(결정적)
            usable = (mid_ok & back_ok) - used
            for w2, (_, mid_m, c) in mid_tree.items():
                if w2 not in usable or c is None:
                    continue
                length = out_tree[w1][1] + mid_m + back_tree[w2][1]
                if not k.min_m <= length <= k.max_m:
                    continue
                if w2 not in back_legs:
                    leg = _leg(back_tree, w2, toward=True)
                    back_legs[w2] = (leg, frozenset(x.start for x in leg))
                leg3, back_nodes = back_legs[w2]
                if len(back_nodes) != len(leg3) or (back_nodes - {w2}) & used:
                    continue  # 돌아오는 구간이 나가는 구간의 교차로를 다시 지난다(구간을 다 만들기 전에 거른다)
                path = leg1 + _leg(mid_tree, w2) + leg3
                junctions = [x.start for x in path]
                if len(set(junctions)) != len(junctions):
                    continue
                key = frozenset(junctions)
                t = turns(path) if signal is None else signal_turns(path)
                if t is None or key in found:
                    continue
                if forbidden is not None and any(forbidden(a.end, a.last_bearing, b.first_bearing) for a, b in zip(path, path[1:] + path[:1])):
                    continue
                pts = tuple(p for x in path for p in x.points[:-1])
                at1, at2 = out_tree[w1][1], out_tree[w1][1] + mid_m
                via = tuple((_point_after(pts, at1 + d), _point_after(pts, at2 + d)) for d in (VIA_AFTER_M, -VIA_AFTER_M, 0))
                exit_m = _ring_exit(path, rings) if rings else None
                roundabout = exit_m is not None and exit_m + ROUNDABOUT_EXIT_M < at2 - VIA_AFTER_M
                if roundabout:
                    exit_point = _point_after(pts, exit_m + ROUNDABOUT_EXIT_M)
                    via = tuple((exit_point, w2_point) for _, w2_point in via)
                lane_m = _lane_length(path) if prefer_lane else 0.0
                found[key] = Loop(s, offset, length, t[0], t[1], pts, _chords(chains, path), via, roundabout, lane_m)
                found_here += 1
    return ranked()[: k.limit]


def _lane_runs(tree: Tree) -> dict[Point, float]:
    """최단 경로 나무에서 교차로마다, 거기로 들어오는 차선 변경 연습 사슬(Chain.lane_change)이 끊이지 않고 이어진 길이."""
    runs: dict[Point, float] = {}
    for node, (_, _, c) in sorted(tree.items(), key=lambda kv: kv[1][0]):
        runs[node] = runs.get(c.start, 0.0) + c.length_m if c is not None and c.lane_change else 0.0
    return runs


def _lane_length(path: tuple[Chain, ...]) -> float:
    """순환에서 차선 변경 연습 사슬이 가장 길게 이어진 길이(닫힌 순환이라 끝과 처음도 잇는다)."""
    best = run = 0.0
    for c in path + path:
        run = run + c.length_m if c.lane_change else 0.0
        best = max(best, run)
    return min(best, sum(c.length_m for c in path))


def _ring_exit(path: tuple[Chain, ...], rings) -> float | None:
    """순환이 회전교차로(rings)를 지나 나가는 첫 진출 사슬의 시작 지점까지 거리(m). 들어온 팔과 나간 팔의 방위(중심에서 본)가
    ROUNDABOUT_SAME_ARM_DEG보다 가까우면(한 바퀴 돌아 들어온 팔로 나감, 사실상 유턴) 세지 않는다. 없으면 None."""
    n = len(path)
    at = 0.0
    for i, out in enumerate(path):
        for center, nodes in rings:
            if out.start not in nodes or out.end in nodes:
                continue
            j = (i - 1) % n
            while path[j].start in nodes and path[j].end in nodes and j != i:
                j = (j - 1) % n  # 회전교차로 안 사슬을 거슬러 들어온 사슬까지
            into = path[j]
            if into.end not in nodes or into.start in nodes:
                continue
            arm_in = bearing(*center, *into.points[-2])
            arm_out = bearing(*center, *out.points[1])
            if abs((arm_in - arm_out + 180) % 360 - 180) >= ROUNDABOUT_SAME_ARM_DEG:
                return at
        at += out.length_m
    return None


SAME_LOOP_SHARE = 0.8  # 두 순환이 점의 이 비율 이상을 함께 지나면 같은 코스로 본다(사용자 눈에는 같은 블록을 도는 코스다)


def distinct_loops(loops: list[Loop], kept: list[Loop] = ()) -> list[Loop]:
    """순서대로 보며, 앞서 남긴 순환(kept 포함)과 SAME_LOOP_SHARE 이상 겹치는 순환을 뺀다."""
    seen = [frozenset(x.points) for x in kept]
    out = []
    for loop in loops:
        pts = frozenset(loop.points)
        if any(len(pts & other) >= SAME_LOOP_SHARE * min(len(pts), len(other)) for other in seen):
            continue
        seen.append(pts)
        out.append(loop)
    return out


def _component_lengths(chains: dict[Point, list[Chain]], allowed) -> dict[Point, float]:
    """교차로 → 그 교차로가 속한 허용 사슬 덩어리의 길이(한 방향만 센다)."""
    parent: dict[Point, Point] = {}

    def find(x: Point) -> Point:
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    kept = [c for cs in chains.values() for c in cs if allowed(c)]
    for c in kept:
        parent[find(c.start)] = find(c.end)
    total: dict[Point, float] = {}
    for c in kept:
        root = find(c.start)
        total[root] = total.get(root, 0.0) + c.length_m / 2
    return {j: total[find(j)] for j in parent}


def _point_after(points: tuple[Point, ...], distance_m: float) -> Point:
    """순환 점들을 따라 distance_m 간 곳의 점(선분 위 보간, 소수 6자리)."""
    acc = 0.0
    ring = (*points, points[0])
    for a, b in zip(ring, ring[1:]):
        d = haversine(*a, *b)
        if d > 0 and acc + d >= distance_m:
            f = (distance_m - acc) / d
            return (round(a[0] + (b[0] - a[0]) * f, 6), round(a[1] + (b[1] - a[1]) * f, 6))
        acc += d
    return points[0]
