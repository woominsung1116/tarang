"""연습 길 유형 판별(README 3장 "연습 길 유형", docs/research/PRACTICE_PLACES_20261201.md 5장). 순수 함수와 표 읽기만 둔다.

- F 편도 2차로 차선 변경 구간(3단계): lane_change_way(도로 타일 way), lane_change_runs(경로), lane_fill(출발지 주변 차로 채움)
- K 소형 회전교차로(3단계): Roundabout, roundabouts_near(시설 레이어 + 도로 타일 차로 수), roundabout_passes(경로)
- D 2단계 연습 구역 표: PracticeZones(data/practice_zones_korea.json, scripts/build_practice_zones.py가 만든다)

숫자(코칭 가설값)는 levels.py 한 곳에 있다. "모름"을 근거로 쓰지 않는다: 차로 수를 모르는 길은 편도 2차로로 세지 않고, 차로 채움이
낮은 지역에서는 규칙을 끈다(engine이 본다). 회전교차로 크기를 모르면(차로 모름 + 반지름 큼) 소형도 다차로도 아니다.
"""

import json
import math
from dataclasses import dataclass
from pathlib import Path

from .geo import bearing, haversine
from .levels import (
    MULTI_LANE_CLASSES,
    MULTI_LANE_ESTIMATED_KMH,
    MULTI_LANE_MAX_KMH,
    MULTI_LANE_MIN_M,
    MULTI_LANE_OBSERVED_CLASSES,
    MULTI_LANE_ONE_WAY,
    ROUNDABOUT_SAME_ARM_DEG,
    SMALL_ROUNDABOUT_RADIUS_M,
)
from .roads import MERGE_GAP_M, SAMPLE_M, VERIFIED_SOURCES, _one_way_lanes

# --- F 편도 2차로 ---


def lane_change_way(w: dict) -> bool:
    """차선 변경 연습에 쓰는 way: 편도 MULTI_LANE_ONE_WAY(2)차로(일방통행은 lanes, 양방향은 lanes/2), 제한속도 관측값
    MULTI_LANE_MAX_KMH 이하 또는 5030 어림값 MULTI_LANE_ESTIMATED_KMH 이하, 등급 secondary·tertiary(primary는 관측 제한속도가
    있을 때만). 차로·제한속도를 모르면 아니다."""
    if _one_way_lanes(w) != MULTI_LANE_ONE_WAY:
        return False
    highway, kmh, source = w.get("highway"), w.get("maxSpeedKmh"), w.get("speedSource")
    observed = source in VERIFIED_SOURCES
    if kmh is None or not (highway in MULTI_LANE_CLASSES or (highway in MULTI_LANE_OBSERVED_CLASSES and observed)):
        return False
    if observed:
        return kmh <= MULTI_LANE_MAX_KMH
    return source == "default_5030" and kmh <= MULTI_LANE_ESTIMATED_KMH


def _layer_for_path(roads, path: list[list[float]]):
    """경로를 덮는 RoadLayer(타일 레이어면 그 범위 묶음). 모르면 None."""
    if not hasattr(roads, "layer_for"):
        return roads
    pad = 30 / 111_320
    lats, lons = [p[0] for p in path], [p[1] for p in path]
    return roads.layer_for(min(lats) - pad, min(lons) - pad, max(lats) + pad, max(lons) + pad)


def lane_change_runs(path: list[list[float]], roads) -> list[tuple[int, int]]:
    """경로에서 차선 변경 연습 way(lane_change_way)가 MULTI_LANE_MIN_M 이상 이어진 구간 [(시작 m, 끝 m)], 진행 거리순.
    도로 매칭은 분석의 큰길 판정과 같다(roads.RoadLayer.match: 10m 표본, 15m·방향 ±30°). MERGE_GAP_M 이하로 끊긴 곳은 잇는다."""
    if roads is None or len(path) < 2:
        return []
    layer = _layer_for_path(roads, path)
    if layer is None or not layer.ways:
        return []
    idx = layer.match(path)
    flags = [i >= 0 and lane_change_way(layer.ways[i]) for i in idx.tolist()]
    runs: list[list[int]] = []
    for k, on in enumerate(flags):
        if not on:
            continue
        if runs and (k - runs[-1][1]) * SAMPLE_M <= MERGE_GAP_M:
            runs[-1][1] = k + 1
        else:
            runs.append([k, k + 1])
    return [(a * SAMPLE_M, b * SAMPLE_M) for a, b in runs if (b - a) * SAMPLE_M >= MULTI_LANE_MIN_M]


def _way_length(coords) -> float:
    return sum(haversine(*a, *b) for a, b in zip(coords, coords[1:]))


def lane_fill(ways: list[dict], lat: float, lon: float, radius_m: float) -> float | None:
    """출발지 반경 안(점이 하나라도 든 way) 후보 등급(secondary·tertiary·primary) 도로 길이 중 차로 수를 아는 비율. 후보 등급 길이
    없으면 None. 이면도로는 보지 않는다: 차선 변경 구간을 찾는 길에 차로 자료가 있는지가 기준이다(이면도로 차로는 거의 비어 있다)."""
    known = total = 0.0
    for w in ways:
        if w.get("highway") not in MULTI_LANE_CLASSES | MULTI_LANE_OBSERVED_CLASSES:
            continue
        if not any(haversine(lat, lon, *p) <= radius_m for p in w["coords"]):
            continue
        length = _way_length(w["coords"])
        total += length
        known += length if (w.get("lanes") or 0) > 0 else 0.0
    return known / total if total > 0 else None


# --- K 회전교차로 ---

RING_SLACK_M = 10  # 회전교차로 way로 보는 범위: 중심에서 max(1.5 × 반지름, 반지름 + 이 값) 안에 점이 모두 든 way
PASS_SLACK_M = 10  # 경로가 회전교차로를 지난다: 중심에서 반지름 + 이 값 안을 지나는 구간


@dataclass(frozen=True)
class Roundabout:
    lat: float
    lon: float
    radius_m: float
    kind: str  # roundabout | mini_roundabout
    lanes: float | None  # 회전 차로 수(도로 타일 회전교차로 way의 편도 차로 수 중 아는 최대값). 모르면 None

    @property
    def small(self) -> bool:
        """소형: mini_roundabout, 회전 차로 1개, 또는 차로를 모르면 반지름 SMALL_ROUNDABOUT_RADIUS_M 이하."""
        if self.kind == "mini_roundabout":
            return True
        if self.lanes is not None:
            return self.lanes <= 1
        return self.radius_m <= SMALL_ROUNDABOUT_RADIUS_M

    @property
    def multi_lane(self) -> bool:
        """다차로: 회전 차로를 알고 MULTI_LANE_ONE_WAY 이상. 모르면 아니다."""
        return self.kind != "mini_roundabout" and self.lanes is not None and self.lanes >= MULTI_LANE_ONE_WAY


def ring_lanes(ways: list[dict], lat: float, lon: float, radius_m: float) -> float | None:
    """회전교차로 way(중심 둘레에 점이 모두 든 way)의 편도 차로 수 중 아는 최대값. 모르면 None."""
    if radius_m <= 0:
        return None
    reach = ring_reach(radius_m)
    lanes = [
        n for w in ways
        if len(w["coords"]) >= 2 and all(haversine(lat, lon, *p) <= reach for p in w["coords"])
        and (n := _one_way_lanes(w)) is not None
    ]  # fmt: skip
    return max(lanes) if lanes else None


def roundabouts_near(layer, ways_at, lat: float, lon: float, radius_m: float) -> list[Roundabout]:
    """시설 레이어(facilities.PointLayer "roundabouts": lat, lon, kind, radiusM) 중 반경 안의 회전교차로, 가까운 순. 차로 수는
    ways_at(위도, 경도, 반경 m) → 도로 타일 way 목록(practice_graph.ways_near)에서 읽는다."""
    out = []
    for row in layer.near(lat, lon, radius_m):
        r = float(row.get("radiusM") or 0.0)
        lanes = ring_lanes(ways_at(row["lat"], row["lon"], ring_reach(r)), row["lat"], row["lon"], r) if r > 0 else None
        out.append(Roundabout(row["lat"], row["lon"], r, row.get("kind") or "roundabout", lanes))
    return out


def _angle(a: float, b: float) -> float:
    return abs((a - b + 180) % 360 - 180)


PASS_STEP_M = 2  # 회전교차로 통과를 볼 때 경로를 이 간격으로 다시 찍는다(경로 점이 성긴 곳에서도 들어간·나온 자리를 잡게)


def _resample(path: list[list[float]], step_m: float) -> list[tuple[float, float]]:
    out = [tuple(path[0])]
    for a, b in zip(path, path[1:]):
        n = max(1, math.ceil(haversine(*a, *b) / step_m))
        out += [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(1, n + 1)]
    return out


def ring_reach(radius_m: float) -> float:
    """회전교차로 위로 보는 범위(중심에서): max(1.5 × 반지름, 반지름 + RING_SLACK_M). mini_roundabout(반지름 0)은 RING_SLACK_M."""
    return max(1.5 * radius_m, radius_m + RING_SLACK_M)


def roundabout_passes(path: list[list[float]], roundabouts: list[Roundabout]) -> tuple[int, int]:
    """경로가 지나는 (소형, 다차로) 회전교차로 수. 중심에서 반지름 + PASS_SLACK_M 안을 지나는 구간마다 들어간 점과 나온 점의
    방위(중심에서 본)가 ROUNDABOUT_SAME_ARM_DEG보다 가까우면 한 바퀴 돌아 들어온 팔로 나간 것(사실상 유턴)이라 세지 않는다.
    출발·도착이 그 안이면(구간이 경로 끝에 걸치면) 세지 않는다."""
    small = multi = 0
    if len(path) < 2:
        return 0, 0
    pad = 0.001  # 약 100m: 경로 범위 밖 회전교차로는 다시 찍기 전에 거른다
    lat_lo, lat_hi = min(p[0] for p in path) - pad, max(p[0] for p in path) + pad
    lon_lo, lon_hi = min(p[1] for p in path) - pad, max(p[1] for p in path) + pad
    nearby = [r for r in roundabouts if (r.small or r.multi_lane) and lat_lo <= r.lat <= lat_hi and lon_lo <= r.lon <= lon_hi]
    if not nearby:
        return 0, 0
    path = _resample(path, PASS_STEP_M)
    for r in nearby:
        reach = r.radius_m + PASS_SLACK_M
        inside = [haversine(r.lat, r.lon, *p) <= reach for p in path]
        k = 0
        while k < len(path):
            if not inside[k]:
                k += 1
                continue
            start = k
            while k < len(path) and inside[k]:
                k += 1
            if start == 0 or k == len(path):
                continue
            into = bearing(r.lat, r.lon, *path[start])
            out = bearing(r.lat, r.lon, *path[k - 1])
            if _angle(into, out) < ROUNDABOUT_SAME_ARM_DEG:
                continue
            small += r.small
            multi += r.multi_lane
    return small, multi


# --- D 2단계 연습 구역 표 ---

ZONES_LAYER = "practice_zones"
ZONES_VERSION = 1
ZONES_FIELDS = ["lat", "lon", "loops", "signalShare", "junctions"]


class PracticeZones:
    """격자 칸 중심마다 2단계 구성 순환 수를 미리 잰 표(data/practice_zones_korea.json). 머리 "taraangLayer": {"name":
    ZONES_LAYER, "version": ZONES_VERSION, ...}. 필드는 ZONES_FIELDS(loops: 조건 충족 구성 순환 수, signalShare: 그래프 교차로 중
    신호 교차로 비율, junctions: 그래프 교차로 수)."""

    def __init__(self, rows: list[list], meta: dict | None = None):
        self.rows = [r for r in rows if r[2] > 0]  # 순환이 없는 칸은 고를 일이 없다
        self.meta = meta or {}

    def __len__(self) -> int:
        return len(self.rows)

    @classmethod
    def load(cls, path: Path) -> "PracticeZones":
        """형식이 다르면(이름·버전·필드) ValueError(까닭을 적는다). 없으면 FileNotFoundError."""
        doc = json.loads(Path(path).read_text())
        meta = doc.get("taraangLayer")
        if not isinstance(meta, dict) or meta.get("name") != ZONES_LAYER:
            raise ValueError(f"연습 구역 표가 아닙니다: taraangLayer={meta!r}")
        if meta.get("version") != ZONES_VERSION:
            raise ValueError(f"연습 구역 표 형식 v{meta.get('version')}은 이 서버가 읽지 못합니다(v{ZONES_VERSION})")
        if doc.get("fields") != ZONES_FIELDS:
            raise ValueError(f"연습 구역 표 필드가 다릅니다: {doc.get('fields')!r}")
        rows = doc.get("rows")
        if not isinstance(rows, list) or any(
            not isinstance(r, list) or len(r) != len(ZONES_FIELDS) or not all(type(v) in (int, float) and math.isfinite(v) for v in r)
            for r in rows
        ):
            raise ValueError("연습 구역 표 행이 깨졌습니다")
        return cls(rows, meta)

    def nearest(self, lat: float, lon: float, max_m: float, min_loops: int) -> tuple[float, float, float] | None:
        """요청 좌표 max_m 안에서 순환이 min_loops개 이상인 가장 가까운 칸 (중심 위도, 경도, 거리 m). 없으면 None."""
        best = None
        dlat = max_m / 111_000
        for r in self.rows:
            if r[2] < min_loops or abs(r[0] - lat) > dlat:
                continue
            d = haversine(lat, lon, r[0], r[1])
            if d <= max_m and (best is None or d < best[2]):
                best = (r[0], r[1], d)
        return best
