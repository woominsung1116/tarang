"""실제 보호구역 경계 레이어(폴리곤). zones.py의 "시설 중심 원" 어림을 경계가 있는 곳에서 대신한다.

이 모듈은 같은 모양의 조회(school_entries → zones.SchoolEntry)를 폴리곤으로 하고, entries_with_fallback이 "경계가 있는 구역은
실제 경계(VERIFIED), 없는 곳은 원 어림(ESTIMATED)"으로 합친다. 서버는 BoundedZoneLayer(구역 레이어 + 경계)를 구역 레이어 자리에
그대로 넣어 쓴다(설정 TARAANG_ZONE_BOUNDARIES_FILE, 기본 꺼짐). 원문·변환·한계는 data/public/zones/PROVENANCE.md "실제 경계".

파일: data/public/zones/korea_zone_boundaries.geojson — FeatureCollection, Feature마다 Polygon/MultiPolygon(lon, lat)과
properties {zoneKind: child|elderly|disabled, speedLimitKmh: int|null, zoneId: str, source: str}. scripts/build_zone_boundaries.py가
경찰청 전국 보호구역 현황(공공데이터포털 15142010) 수집분으로 만든다.
"""

import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import shape

from .geo import cumulative
from .zones import ESTIMATED, REENTRY_GAP_M, SAMPLE_M, SCHOOL_DEFAULT_KMH, VERIFIED, ZONES_DIR, Facility, SchoolEntry, ZoneEntry, ZoneLayer

BOUNDARY_FILE = "korea_zone_boundaries.geojson"
BOUNDARY_ATTRIBUTION = "보호구역 경계: 경찰청, 공공데이터포털(data.go.kr) 전국 보호구역 현황"
CHILD = "child"
# 원문 시설 점이 없는 경계: 시설 원(buffer_m) 바깥 이 거리 안에 있으면 그 시설은 경계가 입력된 구역으로 보고 원 어림을 버린다
COVERED_M = 200
# 원문 시설 점이 있는 경계: 그 점이 표준데이터 시설에서 이 거리 안이어야 그 시설의 경계다(covered_facilities). 원문 시설 점과 표준데이터
# 시설 좌표의 거리는 이름·시도가 같은 6,704쌍에서 중앙 35.0m, p90 117.7m(build_report_boundaries.json crsCheck, 2026-12-01)라
# p90보다 조금 넓게 둔다. 이웃 시설의 경계(예: 56m 옆 어린이집 경계)가 이 시설의 원을 지우지 않게 한다
FACILITY_MATCH_M = 150
POLYGON_TYPES = ("Polygon", "MultiPolygon")
LIMIT_KMH = (10, 120)  # 앱 speedLimits 검증 범위(ARCHITECTURE.md 4.1). 밖이면 모름
M_PER_DEG_LAT = 111_320.0


class BoundaryLayer:
    def __init__(
        self,
        polygons: list,
        kinds: list[str],
        speed_limits: list[int | None],
        facility_points: list[tuple[float, float] | None] | None = None,
    ):
        self.polygons = np.asarray(polygons, dtype=object)  # shapely (lon, lat)
        self.kinds = kinds
        self.speed_limits = speed_limits
        # 경계마다 원문 시설 점 (lat, lon). 없으면 None
        self.facility_points = list(facility_points) if facility_points is not None else [None] * len(polygons)
        self._tree = shapely.STRtree(self.polygons) if len(polygons) else None
        self._point_index = np.array([i for i, q in enumerate(self.facility_points) if q is not None], dtype=int)
        self._point_tree = (
            shapely.STRtree(shapely.points([(self.facility_points[i][1], self.facility_points[i][0]) for i in self._point_index]))
            if len(self._point_index)
            else None
        )

    def __len__(self) -> int:
        return len(self.polygons)

    def covers(self, lat: float, lon: float, radius_m: float = COVERED_M, kind: str = CHILD, among: np.ndarray | None = None) -> bool:
        """그 점에서 radius_m 안에 실제 경계(kind)가 있는가. among(경계마다 bool)을 주면 그 경계만 본다."""
        if self._tree is None:
            return False
        point = shapely.Point(lon, lat)
        kx = M_PER_DEG_LAT * np.cos(np.radians(lat))
        for i in self._tree.query(point.buffer(_search_deg(radius_m, lat))):
            if self.kinds[i] != kind or (among is not None and not among[i]):
                continue
            near = shapely.shortest_line(point, self.polygons[i])
            (x1, y1), (x2, y2) = shapely.get_coordinates(near)
            if np.hypot((x2 - x1) * kx, (y2 - y1) * M_PER_DEG_LAT) <= radius_m:
                return True
        return False

    def matches_facility(self, lat: float, lon: float, radius_m: float = FACILITY_MATCH_M, kind: str = CHILD) -> bool:
        """그 점에서 radius_m 안에 원문 시설 점이 있는 실제 경계(kind)가 있는가(그 시설의 경계인가)."""
        if self._point_tree is None:
            return False
        kx = M_PER_DEG_LAT * np.cos(np.radians(lat))
        for j in self._point_tree.query(shapely.Point(lon, lat).buffer(_search_deg(radius_m, lat))):
            i = self._point_index[j]
            plat, plon = self.facility_points[i]
            if self.kinds[i] == kind and np.hypot((plon - lon) * kx, (plat - lat) * M_PER_DEG_LAT) <= radius_m:
                return True
        return False

    def school_entries(self, path: list[list[float]], kind: str = CHILD) -> list[SchoolEntry]:
        """경로가 실제 보호구역 경계 안으로 들어가는 지점. zones.ZoneLayer.school_entries와 같은 규칙(SAMPLE_M 간격, REENTRY_GAP_M)."""
        if len(path) < 2 or self._tree is None:
            return []
        cum = np.asarray(cumulative(path))
        s = np.append(np.arange(0.0, cum[-1], SAMPLE_M), cum[-1])
        seg, lat, lon = _points_at(path, cum, s)
        limits = self._limits_at(lat, lon, kind)
        out: list[SchoolEntry] = []
        last_inside_at: float | None = None
        for k in sorted(limits):
            if last_inside_at is None or s[k] - last_inside_at > REENTRY_GAP_M:
                out.append(SchoolEntry(int(seg[k]), round(float(s[k]), 1), round(float(lat[k]), 6), round(float(lon[k]), 6), limits[k]))
            elif limits[k] < out[-1].speed_limit_kmh:
                out[-1] = SchoolEntry(out[-1].path_index, out[-1].distance_m, out[-1].lat, out[-1].lon, limits[k])
            last_inside_at = s[k]
        return out

    def school_limits(self, path: list[list[float]], along_m, kind: str = CHILD) -> np.ndarray:
        """진행 거리 along_m 지점마다 실제 경계(kind) 안이면 그 제한속도(없으면 SCHOOL_DEFAULT_KMH, 겹치면 낮은 값), 밖이면 0.
        school_entries와 같은 판정(점이 폴리곤 안)."""
        along = np.asarray(along_m, dtype=float)
        out = np.zeros(len(along), dtype=int)
        if len(path) < 2 or self._tree is None or len(along) == 0:
            return out
        cum = np.asarray(cumulative(path))
        _, lat, lon = _points_at(path, cum, np.clip(along, 0, cum[-1]))
        for k, limit in self._limits_at(lat, lon, kind).items():
            out[k] = limit
        return out

    def _limits_at(self, lat: np.ndarray, lon: np.ndarray, kind: str) -> dict[int, int]:
        """경계(kind) 안에 든 점 인덱스 → 제한속도(겹치면 낮은 값)."""
        pi, gi = self._tree.query(shapely.points(lon, lat), predicate="within")
        limits: dict[int, int] = {}
        for k, g in zip(pi.tolist(), gi.tolist()):
            if self.kinds[g] == kind:
                limit = self.speed_limits[g] or SCHOOL_DEFAULT_KMH
                limits[k] = min(limits.get(k, limit), limit)
        return limits


def _search_deg(radius_m: float, lat: float) -> float:
    """radius_m를 담는 후보 검색 반경(도). 경도 1도가 cos(위도)만큼 짧아 동서 방향에 맞춰 잡는다(남북은 그보다 넉넉하다).
    후보만 고르고 거리는 부르는 쪽이 잰다."""
    return radius_m / (M_PER_DEG_LAT * np.cos(np.radians(abs(lat)))) * 1.01


def _points_at(path: list[list[float]], cum: np.ndarray, s: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """진행 거리 s마다 (구간 시작 인덱스, 위도, 경도). 구간 안은 선형 보간."""
    pts = np.asarray(path, dtype=float)
    seg = np.clip(np.searchsorted(cum, s, side="left") - 1, 0, len(path) - 2)
    length = cum[seg + 1] - cum[seg]
    f = np.divide(s - cum[seg], length, out=np.zeros_like(s), where=length > 0)
    return seg, pts[seg, 0] + (pts[seg + 1, 0] - pts[seg, 0]) * f, pts[seg, 1] + (pts[seg + 1, 1] - pts[seg, 1]) * f


def load_boundaries(directory: Path = ZONES_DIR) -> BoundaryLayer | None:
    """경계 파일이 없으면 None(실제 경계 정보 없음)."""
    path = directory / BOUNDARY_FILE
    if not path.exists():
        return None
    return read_boundaries(path)


def read_boundaries(path: Path) -> BoundaryLayer:
    """경계 파일 하나에서 어린이보호구역(child) 폴리곤만 싣는다(노인·장애인보호구역 경계는 쓰지 않는다). 제한속도가 LIMIT_KMH 범위
    밖이면 모름(None, 서버는 30으로 본다). 파일이 없으면 FileNotFoundError, JSON이 깨졌거나 폴리곤이 아닌 도형이 있거나 child
    폴리곤이 하나도 없으면 ValueError, 필드가 없으면 KeyError: 서버는 기동에 실패한다."""
    polygons, limits, points = [], [], []
    for f in json.loads(path.read_text())["features"]:
        geometry, p = f["geometry"], f["properties"]
        if geometry.get("type") not in POLYGON_TYPES:
            raise ValueError(f"경계가 폴리곤이 아닙니다: {geometry.get('type')}")
        if (p.get("zoneKind") or CHILD) != CHILD:
            continue
        polygons.append(shape(geometry))
        kmh = p.get("speedLimitKmh")
        limits.append(int(kmh) if kmh is not None and LIMIT_KMH[0] <= int(kmh) <= LIMIT_KMH[1] else None)
        flat, flon = p.get("facilityLat"), p.get("facilityLon")
        points.append((float(flat), float(flon)) if flat is not None and flon is not None else None)
    if not polygons:
        raise ValueError("어린이보호구역 경계가 하나도 없습니다")
    return BoundaryLayer(polygons, [CHILD] * len(polygons), limits, points)


def covered_facilities(facilities: list[Facility], boundaries: BoundaryLayer, buffer_m: float) -> np.ndarray:
    """시설마다 그 원이 실제 경계로 덮였는가(그 시설의 경계가 입력됐는가). 덮인 시설의 원은 진입(entries_with_fallback)과 제한속도
    구간(BoundedZoneLayer.zone_limits)에서 함께 빠진다.
    1. 원문 시설 점이 이 시설에서 FACILITY_MATCH_M 안인 경계가 있으면 덮였다(그 시설의 경계).
    2. 아니면 시설 중심에서 buffer_m + COVERED_M 안에 "임자 없는" 경계가 있으면 덮였다. 임자 없는 경계 = 원문 시설 점이 없거나,
       그 점에서 FACILITY_MATCH_M 안에 표준데이터 시설이 하나도 없는 경계(좌표가 어긋난 이 시설의 경계일 수 있다).
       다른 시설이 차지한 경계(그 시설의 점이 FACILITY_MATCH_M 안)는 이웃 시설의 원을 지우지 않는다."""
    if not facilities:
        return np.zeros(0, dtype=bool)
    tree = shapely.STRtree(shapely.points([(f.lon, f.lat) for f in facilities]))
    lat = np.array([f.lat for f in facilities])
    lon = np.array([f.lon for f in facilities])
    unclaimed = np.ones(len(boundaries), dtype=bool)
    for i, q in enumerate(boundaries.facility_points):
        if q is None:
            continue
        near = tree.query(shapely.Point(q[1], q[0]).buffer(_search_deg(FACILITY_MATCH_M, q[0])))
        kx = M_PER_DEG_LAT * np.cos(np.radians(q[0]))
        unclaimed[i] = not (np.hypot((lon[near] - q[1]) * kx, (lat[near] - q[0]) * M_PER_DEG_LAT) <= FACILITY_MATCH_M).any()
    return np.array(
        [boundaries.matches_facility(f.lat, f.lon) or boundaries.covers(f.lat, f.lon, buffer_m + COVERED_M, among=unclaimed) for f in facilities],
        dtype=bool,
    )


def uncovered_circles(zones: ZoneLayer, boundaries: BoundaryLayer) -> ZoneLayer:
    """경계로 덮이지 않은 어린이보호구역 시설만 담은 원 어림 레이어(진입·제한속도 조회용)."""
    covered = covered_facilities(zones.school, boundaries, zones.buffer_m)
    return ZoneLayer([f for f, c in zip(zones.school, covered) if not c], [], [], zones.buffer_m, attribution=[])


def _entries(path: list[list[float]], circles: ZoneLayer, circle_limits, boundaries: BoundaryLayer) -> list[ZoneEntry]:
    """실제 경계 진입(VERIFIED) + 덮이지 않은 원의 진입(ESTIMATED), 진행 거리순. 경계 진입의 제한속도는 그 지점의 원 어림 제한속도
    (덮인 시설 포함, circle_limits)가 더 낮으면 그 값(zone_limits와 같은 규칙)."""
    verified = boundaries.school_entries(path)
    if verified:
        at = circle_limits(path, [e.distance_m for e in verified])
        verified = [replace(e, speed_limit_kmh=int(min(e.speed_limit_kmh, c))) if c else e for e, c in zip(verified, at)]
    out = [ZoneEntry(e, VERIFIED) for e in verified] + [ZoneEntry(e, ESTIMATED) for e in circles.school_entries(path)]
    return sorted(out, key=lambda z: z.entry.distance_m)


def entries_with_fallback(path: list[list[float]], zones: ZoneLayer | None, boundaries: BoundaryLayer | None) -> list[ZoneEntry]:
    """어린이보호구역 진입 지점: 실제 경계 진입(VERIFIED) + 경계가 입력되지 않은 시설의 원 어림 진입(ESTIMATED), 진행 거리순.
    경계로 덮인 시설(covered_facilities)의 원은 버린다(같은 구역을 두 번 알리지 않는다)."""
    if boundaries is None:
        return [ZoneEntry(e, ESTIMATED) for e in zones.school_entries(path)] if zones is not None else []
    zones = zones if zones is not None else ZoneLayer([], [], [])
    return _entries(path, uncovered_circles(zones, boundaries), zones.school_limits, boundaries)


class BoundedZoneLayer(ZoneLayer):
    """구역 레이어(원 어림) + 실제 경계 한 묶음. ZoneLayer 자리에 그대로 들어가 "이 경로의 보호구역 진입"(zone_entries)과
    "구간별 구역 제한속도"(zone_limits)를 같은 규칙으로 답한다: 실제 경계 안은 경계(겹친 원이 더 낮으면 그 값), 경계로 덮인 시설
    (covered_facilities)의 원은 버리고, 경계 없는 시설은 원 어림. 경로 탐색 회피 영역(custom_model)은 원 어림 그대로다."""

    def __init__(self, zones: ZoneLayer, boundaries: BoundaryLayer):
        super().__init__(zones.school, zones.elderly, zones.hotspots, zones.buffer_m, zones.attribution)
        self.boundaries = boundaries
        self._circles = uncovered_circles(zones, boundaries)  # 기동 때 한 번(시설마다 경계까지 거리)

    def zone_entries(self, path: list[list[float]]) -> list[ZoneEntry]:
        return _entries(path, self._circles, super().school_limits, self.boundaries)

    def school_limits(self, path: list[list[float]], along_m) -> np.ndarray:
        return self.zone_limits(path, along_m)[0]

    def zone_limits(self, path: list[list[float]], along_m) -> tuple[np.ndarray, np.ndarray]:
        """(구역 제한속도, 실제 경계 안인지). 경계 안이면 경계 제한속도(그 자리 원 어림이 더 낮으면 그 값), 밖이면 덮이지 않은
        원의 제한속도."""
        along = np.asarray(along_m, dtype=float)
        real = self.boundaries.school_limits(path, along)
        every_circle = super().school_limits(path, along)
        inside = np.where(every_circle > 0, np.minimum(real, every_circle), real)
        return np.where(real > 0, inside, self._circles.school_limits(path, along)), real > 0
