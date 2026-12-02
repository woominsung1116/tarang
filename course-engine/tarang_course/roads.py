"""도로 속성(차로 수·제한속도) 레이어. 원문·방법·한계는 data/public/roadnet/PROVENANCE.md, 만들기는 scripts/build_road_layer.py.

GraphHopper 경로에는 OSM way id가 없다(그래프를 다시 만들어야 한다). 그래서 경로를 SAMPLE_M 간격으로 짚어
MATCH_M 안·진행 방향 ±MAX_HEADING_DIFF° 안의 가장 가까운 way 선분에 붙인다. 방향 조건이 없으면 큰길을 가로지를 때
그 큰길에 붙는다.

제한속도 출처: osm·nodelink는 관측값(VERIFIED), default_5030은 법·정책에서 어림한 값(ESTIMATED)이다.
단계 판정(빠른 길)에는 관측값만 쓴다. 지금은 금정구만 있다. 밖의 구간은 "모름"이다.
"""

import json
import math
import threading
from collections import OrderedDict
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import shapely

from .geo import cumulative

ROAD_FILE = Path(__file__).resolve().parent.parent / "data" / "roads_geumjeong.json"
# 한국 전체 타일 레이어(scripts/build_road_layer.py --region korea). 서버 기본값, 없으면 ROAD_FILE
ROADS_DIR = Path(__file__).resolve().parent.parent / "data" / "roads_korea"
TILE_DEG = 0.05  # 위도 약 5.6km × 경도 약 4.5km. 순환 코스(반경 3km 안쪽) 하나가 타일 4개 안팎에 든다
TILE_CACHE = 64  # 읽어 둔 타일 수 상한(타일 하나 평균 수백 KB)
LAYER_CACHE = 16  # 타일 묶음별로 만든 RoadLayer(공간 인덱스) 상한. 같은 출발지 후보 24개가 하나를 나눠 쓴다
ATTRIBUTION = "차로 수·제한속도: 국토교통부 국가교통정보센터 표준노드링크(2026-10-14), 공공데이터포털(data.go.kr)"

SAMPLE_M = 10
MATCH_M = 15  # 노드링크 매칭(enrich_osm_with_nodelink.py)과 같은 반경
MAX_HEADING_DIFF = 30
# 교차로 판정(junction_arms) 반경. GraphHopper 경로 점과 이 레이어는 같은 OSM 노드 좌표(소수 6자리, 약 0.1m)라 몇 m면 된다
JUNCTION_M = 3
VERIFIED_SOURCES = {"osm", "nodelink"}
ESTIMATED_SOURCES = {"default_5030", "class_unverified"}
# 제한속도 관측값이 없는 간선(한국 전체 레이어의 금정구 밖). 표준노드링크 결합이 금정구에만 있어 여기에는 관측값이 거의 없다.
# "모름"을 위반 아님으로 두면 1단계 코스에 빠른 큰길이 경고 없이 들어가므로, 이 등급은 따로 세어 1단계에서 피한다
MAJOR_CLASSES = {"motorway", "motorway_link", "trunk", "trunk_link", "primary", "primary_link"}

FAST_KMH = 50  # 이보다 빠른 제한속도(관측값)는 1단계에서 피한다. 도시부 일반도로 상한(도로교통법 시행규칙 제19조)
# 한적한 길(junction_quiet): 1단계가 허용하는 "한적한 길의 좌회전"은 교차로에 모인 길이 모두 이 등급이고 좁고 느릴 때만이다.
# 차로·제한속도는 대부분 모르는 값이라(한국 전체 레이어 무작위 타일 200개 표본에서 way의 87%가 차로 모름, 제한속도는 대부분 5030 어림값) 도로 등급이 1차 근거다.
# tertiary(지방도·구도로 연결로)는 왕복 4차로·버스 노선도 흔해 차로를 몰라도 한적하다고 보지 않는다(보수 판정)
QUIET_CLASSES = {"residential", "living_street", "unclassified"}
QUIET_MAX_LANES_ONE_WAY = 1  # 편도 1차로 이하
QUIET_MAX_KMH = 50
WIDE_LANES = 6  # 왕복 기준 차로 수가 이 이상이면 큰길(편도 3차로 이상). 1단계 조건
MULTI_LANES = 4  # 편도 2차로. 보통 시내 주행이라 조건·경고에는 쓰지 않고 debug에만 센다
MIN_STRETCH_M = 30  # 이보다 짧게 스치는 구간(교차로 안 등)은 세지 않는다
MERGE_GAP_M = 20  # 이보다 짧게 끊긴 같은 종류 구간은 하나로 본다
# 출발·도착 도로는 사용자가 고른 곳이라 어느 코스나 같다. 앞뒤 이 거리는 구간 수에 넣지 않는다(속도·비율에는 넣는다)
ENDPOINT_EXEMPT_M = 150

FAST_ROAD = "FAST_ROAD"
WIDE_ROAD = "WIDE_ROAD"
MULTI_LANE_ROAD = "MULTI_LANE_ROAD"
SPEED_UNKNOWN, SPEED_ESTIMATED, SPEED_OBSERVED = 0, 1, 2  # speed_samples의 출처 코드
MAJOR_ROAD = "MAJOR_ROAD"  # 제한속도 정보가 없는 간선(source class_unverified). 구간이 있을 때만 stretches에 넣는다

M_PER_DEG_LAT = 111_320.0


@dataclass(frozen=True)
class RoadSummary:
    """코스 하나의 도로 속성 요약. 길이 비율은 경로 전체 길이 대비."""

    max_speed_kmh: int | None  # 붙은 구간 중 가장 높은 제한속도(관측·어림 모두)
    max_speed_confidence: str | None  # VERIFIED | ESTIMATED
    matched_share: float  # 도로 레이어에 붙은 길이 비율
    speed_verified_share: float  # 관측 제한속도가 있는 길이 비율
    speed_estimated_share: float  # 5030 어림값만 있는 길이 비율
    stretches: dict[str, int]  # FAST_ROAD/WIDE_ROAD/MULTI_LANE_ROAD 구간 수

    def as_debug(self) -> dict:
        return {
            "maxSpeedKmh": self.max_speed_kmh,
            "maxSpeedConfidence": self.max_speed_confidence,
            "matchedShare": self.matched_share,
            "speedVerifiedShare": self.speed_verified_share,
            "speedEstimatedShare": self.speed_estimated_share,
            "stretches": self.stretches,
        }


class RoadLayer:
    def __init__(self, ways: list[dict], attribution: list[str] | None = None):
        self.attribution = [ATTRIBUTION] if attribution is None else attribution
        self.ways = ways
        if not ways:
            self._tree = None
            return
        lats = [p[0] for w in ways for p in w["coords"]]
        lons = [p[1] for w in ways for p in w["coords"]]
        self.lat0, self.lon0 = (min(lats) + max(lats)) / 2, (min(lons) + max(lons)) / 2
        self.kx = M_PER_DEG_LAT * math.cos(math.radians(self.lat0))
        pad = MATCH_M / M_PER_DEG_LAT
        self.bbox = (min(lats) - pad, min(lons) - pad * 1.3, max(lats) + pad, max(lons) + pad * 1.3)
        seg_way, starts, ends = [], [], []
        for i, w in enumerate(ways):
            xy = [self._xy(lat, lon) for lat, lon in w["coords"]]
            for a, b in zip(xy, xy[1:]):
                if a != b:
                    seg_way.append(i)
                    starts.append(a)
                    ends.append(b)
        self._seg_way = np.array(seg_way)
        # way 끝점(교차로 판정에서 끝나는 way는 팔 1개, 지나가는 way는 2개)
        self._way_ends = [(self._xy(*w["coords"][0]), self._xy(*w["coords"][-1])) for w in ways]
        a, b = np.array(starts), np.array(ends)
        self._seg_heading = np.degrees(np.arctan2(b[:, 0] - a[:, 0], b[:, 1] - a[:, 1]))  # 북쪽 기준
        self._tree = shapely.STRtree(shapely.linestrings(np.stack([a, b], axis=1)))
        self._speed = np.array([w["maxSpeedKmh"] if w["maxSpeedKmh"] is not None else -1 for w in ways])
        self._verified = np.array([w["speedSource"] in VERIFIED_SOURCES for w in ways])
        self._estimated = np.array([w["speedSource"] in ESTIMATED_SOURCES for w in ways])
        lanes = np.array([w["lanes"] if w["lanes"] is not None else -1 for w in ways])
        oneway = np.array([bool(w["oneway"]) for w in ways])
        # 왕복 기준 차로 수: 일방통행 way의 차로 수는 한 방향이라 두 배로 본다
        two_way_equiv = np.where(oneway, lanes * 2, lanes)
        self._wide = (lanes > 0) & (two_way_equiv >= WIDE_LANES)
        self._multi = (lanes > 0) & (two_way_equiv >= MULTI_LANES)
        self._fast = self._verified & (self._speed > FAST_KMH) & ~np.array([_stale_speed(w) for w in ways])
        self._major = np.array([w["speedSource"] == "class_unverified" for w in ways])
        self._quiet = np.array([_quiet_way(w) for w in ways])
        # 의심스러운 높은 제한속도(speed_samples가 모름으로 둔다). 레이어를 만들 때 한 번: 여러 스레드가 나눠 쓰는 레이어라 늦게 만들지 않는다
        self._speed_doubtful = np.array([doubtful_fast_limit(w) for w in ways], dtype=bool)

    def __len__(self) -> int:
        return len(self.ways)

    def attribution_at(self, lat: float, lon: float) -> list[str]:
        return self.attribution

    def _xy(self, lat, lon):
        return (lon - self.lon0) * self.kx, (lat - self.lat0) * M_PER_DEG_LAT

    def junction_arms(self, lat: float, lon: float) -> int | None:
        """그 점에서 만나는 도로 팔 수: JUNCTION_M 안을 지나는 way는 2, 거기서 끝나는 way는 1. 3 이상이면 교차로.

        레이어 범위 밖이거나 근처에 way가 없으면 None(모름). 레이어에 없는 길(service 등)은 세지 못한다."""
        if self._tree is None:
            return None
        lat_lo, lon_lo, lat_hi, lon_hi = self.bbox
        if not (lat_lo <= lat <= lat_hi and lon_lo <= lon <= lon_hi):
            return None
        x, y = self._xy(lat, lon)
        hits = self._tree.query(shapely.Point(x, y), predicate="dwithin", distance=JUNCTION_M)
        if len(hits) == 0:
            return None
        arms = 0
        for w in set(self._seg_way[hits].tolist()):
            ends = self._way_ends[w]
            arms += 1 if any(math.hypot(ex - x, ey - y) <= JUNCTION_M for ex, ey in ends) else 2
        return arms

    def junction_quiet(self, lat: float, lon: float) -> bool | None:
        """그 점(교차로)에 모인 길이 모두 한적한 길인가(_quiet_way). 근처에 길이 없거나 레이어 범위 밖이면 None(모름)."""
        if self._tree is None:
            return None
        lat_lo, lon_lo, lat_hi, lon_hi = self.bbox
        if not (lat_lo <= lat <= lat_hi and lon_lo <= lon <= lon_hi):
            return None
        x, y = self._xy(lat, lon)
        hits = self._tree.query(shapely.Point(x, y), predicate="dwithin", distance=JUNCTION_M)
        if len(hits) == 0:
            return None
        return bool(self._quiet[np.unique(self._seg_way[hits])].all())

    def match(self, path: list[list[float]]) -> np.ndarray:
        """경로를 SAMPLE_M 간격으로 짚은 점마다 붙은 way 인덱스(없으면 -1)."""
        if self._tree is None or len(path) < 2:
            return np.full(0, -1)
        pts = np.asarray(path, dtype=float)
        cum = np.asarray(cumulative(path))
        s = np.arange(SAMPLE_M / 2, cum[-1], SAMPLE_M)
        if len(s) == 0:
            return np.full(0, -1)
        seg = np.clip(np.searchsorted(cum, s, side="left") - 1, 0, len(path) - 2)
        length = cum[seg + 1] - cum[seg]
        f = np.divide(s - cum[seg], length, out=np.zeros_like(s), where=length > 0)
        lat = pts[seg, 0] + (pts[seg + 1, 0] - pts[seg, 0]) * f
        lon = pts[seg, 1] + (pts[seg + 1, 1] - pts[seg, 1]) * f
        out = np.full(len(s), -1)
        lat_lo, lon_lo, lat_hi, lon_hi = self.bbox
        inside = (lat >= lat_lo) & (lat <= lat_hi) & (lon >= lon_lo) & (lon <= lon_hi)
        if not inside.any():
            return out
        x, y = self._xy(lat, lon)
        dx = (pts[seg + 1, 1] - pts[seg, 1]) * self.kx
        dy = (pts[seg + 1, 0] - pts[seg, 0]) * M_PER_DEG_LAT
        heading = np.degrees(np.arctan2(dx, dy))
        idx = np.flatnonzero(inside)
        points = shapely.points(x[idx], y[idx])
        pi, si = self._tree.query(points, predicate="dwithin", distance=MATCH_M)
        if len(pi) == 0:
            return out
        diff = np.abs((heading[idx][pi] - self._seg_heading[si] + 180) % 360 - 180)
        diff = np.minimum(diff, 180 - diff)  # way 선분 방향과 같거나 반대(양방향 통행)
        ok = diff <= MAX_HEADING_DIFF
        pi, si = pi[ok], si[ok]
        if len(pi) == 0:
            return out
        dist = shapely.distance(points[pi], self._tree.geometries[si])
        order = np.lexsort((dist, pi))  # 점마다 가장 가까운 선분이 먼저
        first = np.ones(len(order), dtype=bool)
        first[1:] = pi[order][1:] != pi[order][:-1]
        best = order[first]
        out[idx[pi[best]]] = self._seg_way[si[best]]
        return out

    def speed_samples(self, path: list[list[float]]) -> tuple[np.ndarray, np.ndarray]:
        """경로를 SAMPLE_M 간격으로 짚은 점마다 (제한속도 km/h, 출처). 표본 i는 진행 거리 [i, i + 1) × SAMPLE_M 구간을 대표한다.
        제한속도는 모르면 0. 출처: SPEED_OBSERVED(OSM maxspeed·표준노드링크 관측값), SPEED_ESTIMATED(5030 어림값 등), SPEED_UNKNOWN."""
        ways = self.match(path)
        kmh = np.zeros(len(ways), dtype=int)
        source = np.full(len(ways), SPEED_UNKNOWN)
        matched = ways >= 0
        w = ways[matched]
        speed = np.where(self._speed_doubtful[w], -1, self._speed[w])  # 의심스러운 높은 값은 모름으로
        known = speed > 0
        kmh[matched] = np.where(known, speed, 0)
        source[matched] = np.where(known & self._verified[w], SPEED_OBSERVED, np.where(known, SPEED_ESTIMATED, SPEED_UNKNOWN))
        return kmh, source

    def wide_samples(self, path: list[list[float]]) -> np.ndarray:
        """경로 표본(SAMPLE_M)마다 큰길(편도 3차로 이상) way에 붙었는지. 출발·도착 ENDPOINT_EXEMPT_M 표본은 False(summarize와 같은 셈)."""
        ways = self.match(path)
        counted = ways >= 0
        edge = ENDPOINT_EXEMPT_M // SAMPLE_M
        counted[:edge] = False
        counted[max(len(ways) - edge, 0) :] = False
        return np.where(counted, self._wide[np.maximum(ways, 0)], False) if len(ways) else np.zeros(0, dtype=bool)

    def summarize(self, path: list[list[float]]) -> RoadSummary:
        ways = self.match(path)
        n = len(ways)
        matched = ways >= 0
        if n == 0 or not matched.any():
            return RoadSummary(None, None, 0.0, 0.0, 0.0, {FAST_ROAD: 0, WIDE_ROAD: 0, MULTI_LANE_ROAD: 0})
        w = ways[matched]
        # 출발·도착 근처 표본은 구간 수에서 뺀다
        counted = matched.copy()
        edge = ENDPOINT_EXEMPT_M // SAMPLE_M
        counted[:edge] = False
        counted[max(n - edge, 0) :] = False
        speeds = self._speed[w]
        known = speeds > 0
        max_speed = max_conf = None
        if known.any():
            max_speed = int(speeds[known].max())
            top = known & (speeds == max_speed)
            max_conf = "VERIFIED" if self._verified[w][top].any() else "ESTIMATED"
        return RoadSummary(
            max_speed_kmh=max_speed,
            max_speed_confidence=max_conf,
            matched_share=round(float(matched.mean()), 3),
            speed_verified_share=round(float((self._verified[w] & known).sum()) / n, 3),
            speed_estimated_share=round(float((self._estimated[w] & known).sum()) / n, 3),
            stretches={
                FAST_ROAD: _stretches(np.where(counted, self._fast[np.maximum(ways, 0)], False)),
                WIDE_ROAD: _stretches(np.where(counted, self._wide[np.maximum(ways, 0)], False)),
                MULTI_LANE_ROAD: _stretches(np.where(counted, self._multi[np.maximum(ways, 0)], False)),
                **({MAJOR_ROAD: major} if (major := _stretches(np.where(counted, self._major[np.maximum(ways, 0)], False))) else {}),
            },
        )


# 좁은 길 규칙(차로·제한속도가 채워진 도로 타일 roads_korea_v2용. 서버 설정 TARAANG_NARROW_ROAD_RULES=1이면 서버가 도로 레이어를
# 읽기 전에 이 값을 True로 둔다: server.create_app. 기본은 끔):
# - 이면도로 등급의 편도 1차로 이하 길에 붙은 표준노드링크 제한속도는 한적한 길·빠른 길 판정에 쓰지 않는다. 안전속도 5030 이전 값
#   (시내 도로 60)이 많이 남아 있다(삼산 반경 1km: 왕복 2차로 이면도로 26개가 60km/h)
# - tertiary라도 차로를 알고 편도 1차로 이하이며 제한속도를 알고 50km/h 이하면 한적한 길로 본다(차로를 모르면 전처럼 아니다)
NARROW_ROAD_RULES = False


def _one_way_lanes(w: dict) -> float | None:
    lanes = w.get("lanes")
    if lanes is None or lanes <= 0:
        return None
    return lanes if w.get("oneway") else lanes / 2


def _stale_speed(w: dict) -> bool:
    """좁은 길 규칙: 이 way의 제한속도(표준노드링크, 편도 1차로 이하 이면도로)는 믿지 않는다."""
    one_way = _one_way_lanes(w)
    return (
        NARROW_ROAD_RULES and w.get("speedSource") == "nodelink" and w.get("highway") in QUIET_CLASSES
        and one_way is not None and one_way <= QUIET_MAX_LANES_ONE_WAY
    )  # fmt: skip


def _quiet_way(w: dict) -> bool:
    """한적한 길: 등급이 QUIET_CLASSES이고, 차로를 알면 편도 1차로 이하, 제한속도를 알면 50km/h 이하(5030 어림값 포함).
    좁은 길 규칙(NARROW_ROAD_RULES)을 켜면 위 설명대로 조금 다르다."""
    one_way = _one_way_lanes(w)
    speed = w.get("maxSpeedKmh")
    if w.get("highway") not in QUIET_CLASSES:
        narrow_tertiary = NARROW_ROAD_RULES and w.get("highway") == "tertiary" and one_way is not None and speed is not None
        return narrow_tertiary and one_way <= QUIET_MAX_LANES_ONE_WAY and speed <= QUIET_MAX_KMH
    if one_way is not None and one_way > QUIET_MAX_LANES_ONE_WAY:
        return False
    return speed is None or speed <= QUIET_MAX_KMH or _stale_speed(w)


# 안내용 제한속도(speed_samples)에서 믿지 않는 높은 값: 60km/h를 넘는데 그럴 만한 길이 아닌 경우.
# - 이면도로 등급(residential·living_street·unclassified)의 60 초과: 출처와 상관없이
# - 표준노드링크 값인데 간선(motorway·trunk·primary와 그 연결로)이 아닌 길의 60 초과: 링크가 옆 큰길에서 잘못 붙었거나 옛 값
#   (실측: 부산대 2km 안 80km/h way 15개 중 secondary 7개·residential 1개가 표준노드링크 값)
# OSM maxspeed가 직접 붙은 secondary·tertiary의 70은 둔다(21곳 반경 2km: 89개, 넓은 시내 간선·외곽 도로에 실제로 있다)
SPEED_TRUST_MAX_KMH = 60
ARTERIAL_CLASSES = {"motorway", "motorway_link", "trunk", "trunk_link", "primary", "primary_link"}


def doubtful_fast_limit(w: dict) -> bool:
    speed = w.get("maxSpeedKmh")
    if speed is None or speed <= SPEED_TRUST_MAX_KMH:
        return False
    highway = w.get("highway")
    return highway in QUIET_CLASSES or (w.get("speedSource") == "nodelink" and highway not in ARTERIAL_CLASSES)


def _calm_way(w: dict) -> bool:
    """1단계 순환이 달려도 되는 길(좌회전 판정과는 별개): 한적한 길이거나, 좁은 길 규칙(NARROW_ROAD_RULES)을 켰을 때 이면도로 등급의
    편도 2차로 이하·50km/h 이하 길. 편도 3차로 이상·50 초과(큰길 구간)는 아니다. 좌회전은 여전히 한적한 교차로(junction_quiet)에서만."""
    if _quiet_way(w):
        return True
    if not NARROW_ROAD_RULES or w.get("highway") not in QUIET_CLASSES:
        return False
    one_way = _one_way_lanes(w)
    speed = w.get("maxSpeedKmh")
    return one_way is not None and one_way <= 2 and (speed is None or speed <= QUIET_MAX_KMH)


def _stretches(flags: np.ndarray) -> int:
    """True가 이어진 구간 수. MERGE_GAP_M 이하로 끊긴 것은 잇고, MIN_STRETCH_M보다 짧은 것은 뺀다."""
    runs: list[list[int]] = []  # [시작, 끝) 샘플 인덱스
    for k in np.flatnonzero(flags):
        if runs and (k - runs[-1][1]) * SAMPLE_M <= MERGE_GAP_M:
            runs[-1][1] = k + 1
        else:
            runs.append([int(k), int(k) + 1])
    return sum(1 for a, b in runs if (b - a) * SAMPLE_M >= MIN_STRETCH_M)


EMPTY_SUMMARY = RoadSummary(None, None, 0.0, 0.0, 0.0, {FAST_ROAD: 0, WIDE_ROAD: 0, MULTI_LANE_ROAD: 0})


class TiledRoadLayer:
    """한국 전체 도로 레이어. 경로·점 근처 타일만 읽어 RoadLayer를 만들고 캐시한다(전국을 메모리에 다 올리지 않는다).

    RoadLayer와 같은 summarize·junction_arms를 준다. 타일이 없는 곳(바다, 레이어 범위 밖)은 "모름"이다."""

    def __init__(self, directory: Path):
        index = json.loads((directory / "index.json").read_text())
        self.directory = directory
        self.tile_deg = float(index["tileDeg"])
        self.available = set(index["tiles"])
        self.attribution = list(index.get("attribution", []))
        # 표준노드링크 값은 금정구에만 있다. 출처 표기는 그 범위 출발지에만 붙인다
        self.attribution_areas = [(a["text"], tuple(a["bbox"])) for a in index.get("attributionAreas", [])]
        self._n_ways = int(index["stats"]["ways"])
        self._tiles: OrderedDict[str, list[dict]] = OrderedDict()
        self._layers: OrderedDict[tuple[str, ...], RoadLayer] = OrderedDict()
        # 타일·묶음 캐시 조회·갱신을 한 번에 하나씩. 엔진은 계산 스레드(engine._cpu)에서만 부르고, 데우기 등 다른 스레드도 쓸 수 있다
        self._lock = threading.Lock()

    def __len__(self) -> int:
        return self._n_ways

    def attribution_at(self, lat: float, lon: float) -> list[str]:
        return self.attribution + [
            text for text, (minlon, minlat, maxlon, maxlat) in self.attribution_areas
            if minlon <= lon <= maxlon and minlat <= lat <= maxlat
        ]

    def _tile(self, key: str) -> list[dict]:
        ways = self._tiles.get(key)
        if ways is None:
            ways = json.loads((self.directory / "tiles" / f"{key}.json").read_text())["ways"]
            self._tiles[key] = ways
            while len(self._tiles) > TILE_CACHE:
                self._tiles.popitem(last=False)
        else:
            self._tiles.move_to_end(key)
        return ways

    def layer_for(self, lat_lo: float, lon_lo: float, lat_hi: float, lon_hi: float) -> RoadLayer | None:
        with self._lock:
            return self._layer_for(lat_lo, lon_lo, lat_hi, lon_hi)

    def _layer_for(self, lat_lo: float, lon_lo: float, lat_hi: float, lon_hi: float) -> RoadLayer | None:
        d = self.tile_deg
        keys = tuple(
            key
            for i in range(math.floor(lat_lo / d), math.floor(lat_hi / d) + 1)
            for j in range(math.floor(lon_lo / d), math.floor(lon_hi / d) + 1)
            if (key := f"{i}_{j}") in self.available
        )
        if not keys:
            return None
        layer = self._layers.get(keys)
        if layer is None:
            # 이미 만든 더 큰 묶음이 이 타일들을 다 담고 있으면 그것을 쓴다(공간 인덱스를 묶음마다 새로 만들지 않는다:
            # 코스 요청 하나가 교차로·경로·반경 조회로 서로 다른 묶음 5–10개를 만들어 첫 요청이 0.1–0.26초 느렸다)
            wanted = set(keys)
            for have in reversed(self._layers):
                if wanted <= set(have):
                    self._layers.move_to_end(have)
                    return self._layers[have]
            seen, ways = set(), []
            for key in keys:
                for w in self._tile(key):
                    if w["id"] not in seen:  # 타일 경계를 넘는 way는 여러 타일에 있다
                        seen.add(w["id"])
                        ways.append(w)
            layer = RoadLayer(ways, self.attribution)
            self._layers[keys] = layer
            while len(self._layers) > LAYER_CACHE:
                self._layers.popitem(last=False)
        else:
            self._layers.move_to_end(keys)
        return layer

    def summarize(self, path: list[list[float]]) -> RoadSummary:
        if len(path) < 2:
            return EMPTY_SUMMARY
        pad = MATCH_M / M_PER_DEG_LAT * 2
        lats, lons = [p[0] for p in path], [p[1] for p in path]
        layer = self.layer_for(min(lats) - pad, min(lons) - pad, max(lats) + pad, max(lons) + pad)
        return EMPTY_SUMMARY if layer is None else layer.summarize(path)

    def speed_samples(self, path: list[list[float]]) -> tuple[np.ndarray, np.ndarray]:
        if len(path) < 2:
            return np.zeros(0, dtype=int), np.zeros(0, dtype=int)
        pad = MATCH_M / M_PER_DEG_LAT * 2
        lats, lons = [p[0] for p in path], [p[1] for p in path]
        layer = self.layer_for(min(lats) - pad, min(lons) - pad, max(lats) + pad, max(lons) + pad)
        if layer is None:
            n = len(np.arange(SAMPLE_M / 2, cumulative(path)[-1], SAMPLE_M))
            return np.zeros(n, dtype=int), np.zeros(n, dtype=int)
        return layer.speed_samples(path)

    def wide_samples(self, path: list[list[float]]) -> np.ndarray:
        if len(path) < 2:
            return np.zeros(0, dtype=bool)
        pad = MATCH_M / M_PER_DEG_LAT * 2
        lats, lons = [p[0] for p in path], [p[1] for p in path]
        layer = self.layer_for(min(lats) - pad, min(lons) - pad, max(lats) + pad, max(lons) + pad)
        return np.zeros(0, dtype=bool) if layer is None else layer.wide_samples(path)

    def junction_quiet(self, lat: float, lon: float) -> bool | None:
        pad = JUNCTION_M / M_PER_DEG_LAT * 2
        layer = self.layer_for(lat - pad, lon - pad, lat + pad, lon + pad)
        return None if layer is None else layer.junction_quiet(lat, lon)

    def junction_arms(self, lat: float, lon: float) -> int | None:
        pad = JUNCTION_M / M_PER_DEG_LAT * 2
        layer = self.layer_for(lat - pad, lon - pad, lat + pad, lon + pad)
        return None if layer is None else layer.junction_arms(lat, lon)


class NationalWide:
    """큰길(편도 3차로 이상, WIDE_ROAD) 판정만 차로 레이어 하나를 더 보는 도로 레이어(스위치 wide_road_national, engine.level1_layers).

    base(코스 선택 도로 레이어, 금정구 밖은 차로를 거의 모른다)의 큰길 표본과 lanes(roads_korea_v3: 전국 표준노드링크 차로)의 큰길
    표본을 합쳐(어느 한쪽이라도 큰길) 구간을 센다. 다른 판정(한적한 길·빠른 길·교차로·제한속도·구성 그래프)은 모두 base 그대로다:
    v3를 그 판정에 쓰면 이면도로가 한적하지 않게 되는 부작용이 있어 채택하지 않았다(README 3장)."""

    def __init__(self, base, lanes):
        self.base, self.lanes = base, lanes

    def __getattr__(self, name):
        return getattr(self.base, name)

    def __len__(self) -> int:
        return len(self.base)

    def summarize(self, path: list[list[float]]) -> RoadSummary:
        summary = self.base.summarize(path)
        a, b = self.base.wide_samples(path), self.lanes.wide_samples(path)
        n = max(len(a), len(b))
        flags = np.zeros(n, dtype=bool)
        flags[: len(a)] |= a
        flags[: len(b)] |= b
        return replace(summary, stretches={**summary.stretches, WIDE_ROAD: _stretches(flags)})


def load_road_layer(path: Path = ROAD_FILE) -> "RoadLayer | TiledRoadLayer":
    """파일이 없으면 FileNotFoundError. 폴더(index.json이 있는 타일 레이어)면 TiledRoadLayer."""
    if path.is_dir():
        return TiledRoadLayer(path)
    raw = json.loads(path.read_text())
    return RoadLayer(raw["ways"], list(raw.get("attribution", [ATTRIBUTION])))
