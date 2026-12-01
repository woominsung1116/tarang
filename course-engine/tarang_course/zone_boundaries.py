"""실제 보호구역 경계 레이어(폴리곤). zones.py의 "시설 중심 원" 어림을 경계가 있는 곳에서 대신한다.

이 모듈은 같은 모양의 조회(school_entries → zones.SchoolEntry)를 폴리곤으로 하고, entries_with_fallback이 "경계가 있는 구역은
실제 경계(VERIFIED), 없는 곳은 원 어림(ESTIMATED)"으로 합친다. 서버는 BoundedZoneLayer(구역 레이어 + 경계)를 구역 레이어 자리에
그대로 넣어 쓴다(설정 TARAANG_ZONE_BOUNDARIES_FILE, 기본 꺼짐). 원문·변환·한계는 data/public/zones/PROVENANCE.md "실제 경계".

파일: data/public/zones/korea_zone_boundaries_v2.geojson — FeatureCollection(최상위 taraangLayer에 형식 버전, format_version), Feature마다 Polygon/MultiPolygon(lon, lat)과
properties {zoneKind: child|elderly|disabled, speedLimitKmh: int|null, zoneId: str, source: str, name, memberNames, address,
facilityLat, facilityLon}. 경계 없는 경찰청 구역은 Point Feature(geometrySource: FACILITY_POINT_SOURCE)로 같은 파일에 든다.
scripts/build_zone_boundaries.py가 경찰청 전국 보호구역 현황(공공데이터포털 15142010) 수집분으로 만든다.
"""

import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import shape

from .geo import cumulative
from .regions import KOREA_BBOX
from .zones import (
    ESTIMATED,
    REENTRY_GAP_M,
    SAMPLE_M,
    SCHOOL_DEFAULT_KMH,
    VERIFIED,
    ZONES_DIR,
    Facility,
    SchoolEntry,
    ZoneEntry,
    ZoneLayer,
    facility_name_keys,
    names_match,
    region_key,
    same_facility,
)

# 형식 버전. 파일 최상위 "taraangLayer": {"name": LAYER_NAME, "version": N, "builtFrom": {...}}. 머리가 없는 파일은 v1(폴리곤만,
# 2026-11 형식). v2는 경계 없는 경찰청 구역의 점 Feature를 더한다. 형식을 바꿀 때마다 버전과 파일 이름을 함께 올린다: 옛 서버는
# 옛 이름의 파일만 읽으므로 새 데이터를 깔아도 롤백(설정 경로를 옛 파일로)이 막히지 않는다(README 2장 배포 순서)
LAYER_NAME = "zone_boundaries"
FORMAT_VERSION = 2
SUPPORTED_VERSIONS = (1, 2)  # 이 서버가 읽는 범위
BOUNDARY_FILE = f"korea_zone_boundaries_v{FORMAT_VERSION}.geojson"
BOUNDARY_ATTRIBUTION = "보호구역 경계: 경찰청, 공공데이터포털(data.go.kr) 전국 보호구역 현황"
CHILD = "child"
# 원문 시설 점이 없는 경계: 시설 원(buffer_m) 바깥 이 거리 안에 있으면 그 시설은 경계가 입력된 구역으로 보고 원 어림을 버린다
COVERED_M = 200
# 원문 시설 점이 있는 경계: 그 점이 표준데이터 시설에서 이 거리 안이어야 그 시설의 경계다(covered_facilities). 원문 시설 점과 표준데이터
# 시설 좌표의 거리는 이름·시도가 같은 6,704쌍에서 중앙 35.0m, p90 117.7m(build_report_boundaries.json crsCheck, 2026-12-01)라
# p90보다 조금 넓게 둔다. 이웃 시설의 경계(예: 56m 옆 어린이집 경계)가 이 시설의 원을 지우지 않게 한다
FACILITY_MATCH_M = 150
# 이름 임자와 이 거리 안의 표준데이터 시설은 같은 자리(학교와 병설유치원이 한 주소 좌표로 실린 경우: "유달초등학교"와
# "유달병설유치원")로 보고 같은 구역을 쓴다. 이 규칙이 없으면 이름 임자가 생긴 경계에서 그 병설유치원의 원이 다시 나왔다
# (2026-12-01 직선 800개 검사에서 이름이 같은 시설의 이중 안내가 이 규칙 없이 10개, 있으면 2개). 10m는 같은 주소를 지오코딩한
# 좌표의 차이 정도다(10m → 30m로 넓혀도 덮이는 시설이 7곳 늘 뿐이다)
SAME_SITE_M = 10
POLYGON_TYPES = ("Polygon", "MultiPolygon")
# 경계 없이 시설 점만 있는 경찰청 구역의 점 Feature 표시(scripts/build_zone_boundaries.py가 쓴다)
FACILITY_POINT_SOURCE = "police_facility_point"
LIMIT_KMH = (10, 120)  # 앱 speedLimits 검증 범위(ARCHITECTURE.md 4.1). 밖이면 모름
M_PER_DEG_LAT = 111_320.0


class BoundaryLayer:
    def __init__(
        self,
        polygons: list,
        kinds: list[str],
        speed_limits: list[int | None],
        facility_points: list[tuple[float, float] | None] | None = None,
        names: list[tuple[str, ...]] | None = None,
        regions: list[str] | None = None,
        facilities: list[Facility] | None = None,
    ):
        self.polygons = np.asarray(polygons, dtype=object)  # shapely (lon, lat)
        self.kinds = kinds
        self.speed_limits = speed_limits
        # 경계마다 원문 시설 점 (lat, lon). 없으면 None
        self.facility_points = list(facility_points) if facility_points is not None else [None] * len(polygons)
        # 경계마다 그 구역의 시설 이름들(대표 시설 + 같은 경계를 쓰는 시설)과 시군구(zones.region_key). 없으면 ()·""
        self.names = list(names) if names is not None else [()] * len(polygons)
        self.regions = list(regions) if regions is not None else [""] * len(polygons)
        # 경계 없이 시설 점만 있는 경찰청 구역(표준데이터에 없는 곳). 표준데이터 시설처럼 원 어림으로 쓴다(BoundedZoneLayer)
        self.facilities = list(facilities) if facilities is not None else []
        self._tree = shapely.STRtree(self.polygons) if len(polygons) else None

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


def format_version(doc: dict) -> int:
    """파일의 형식 버전. 머리(taraangLayer)가 없으면 1. 이름이 다르거나 버전이 SUPPORTED_VERSIONS 밖이면 ValueError(까닭을 적는다)."""
    meta = doc.get("taraangLayer")
    if meta is None:
        return 1
    if meta.get("name") != LAYER_NAME:
        raise ValueError(f"경계 레이어 파일이 아닙니다: taraangLayer.name={meta.get('name')!r}")
    version = meta.get("version")
    if type(version) is not int:
        raise ValueError(f"경계 파일 형식 버전이 정수가 아닙니다: {version!r}")
    if version not in SUPPORTED_VERSIONS:
        raise ValueError(
            f"경계 파일 형식 v{version}은 이 서버가 읽지 못합니다(v{SUPPORTED_VERSIONS[0]}–v{SUPPORTED_VERSIONS[-1]}). "
            "새 형식이면 서버 코드를 먼저 올리고, 롤백이면 TARAANG_ZONE_BOUNDARIES_FILE을 옛 파일로 돌리세요"
        )
    return version


def _no_constant(name: str):
    raise ValueError(f"경계 파일에 {name} 값이 있습니다")


def _check_in_korea(bounds: tuple[float, float, float, float]) -> None:
    west, south, east, north = bounds
    if not (KOREA_BBOX[0] <= west and east <= KOREA_BBOX[2] and KOREA_BBOX[1] <= south and north <= KOREA_BBOX[3]):
        raise ValueError(f"경계 좌표가 한국 범위 밖입니다: {bounds}")


def read_boundaries(path: Path) -> BoundaryLayer:
    """경계 파일 하나에서 어린이보호구역(child)만 싣는다(노인·장애인보호구역은 쓰지 않는다). 폴리곤은 실제 경계, geometrySource가
    FACILITY_POINT_SOURCE인 점(v2부터)은 경계 없는 경찰청 구역의 시설 점(원 어림 시설, BoundaryLayer.facilities). 제한속도가 LIMIT_KMH
    범위 밖이면 모름(None, 서버는 30으로 본다). 파일이 없으면 FileNotFoundError. 형식 버전이 범위 밖(format_version)이거나, JSON이
    깨졌거나 NaN·Infinity가 있거나, 폴리곤도 표시된 시설 점도 아닌 도형이 있거나, 좌표가 한국 범위(KOREA_BBOX) 밖이거나, child
    폴리곤이 하나도 없으면 ValueError, 필드가 없으면 KeyError: 서버는 기동에 실패한다."""
    doc = json.loads(path.read_text(), parse_constant=_no_constant)
    version = format_version(doc)
    polygons, limits, points, names, regions, facilities = [], [], [], [], [], []
    for f in doc["features"]:
        geometry, p = f["geometry"], f["properties"]
        is_point = geometry.get("type") == "Point" and p.get("geometrySource") == FACILITY_POINT_SOURCE
        if is_point and version < 2:
            raise ValueError("v1 경계 파일(머리 없음)에 점 Feature가 있습니다: 점 Feature는 v2 형식이다")
        if geometry.get("type") not in POLYGON_TYPES and not is_point:
            raise ValueError(f"경계가 폴리곤이 아닙니다: {geometry.get('type')}")
        if (p.get("zoneKind") or CHILD) != CHILD:
            continue
        kmh = p.get("speedLimitKmh")
        limit = int(kmh) if kmh is not None and LIMIT_KMH[0] <= int(kmh) <= LIMIT_KMH[1] else None
        region = region_key(p.get("address"))
        if is_point:
            lon, lat = (float(v) for v in geometry["coordinates"][:2])
            _check_in_korea((lon, lat, lon, lat))
            facilities.append(Facility(lat, lon, limit or SCHOOL_DEFAULT_KMH, (p.get("name") or "").strip(), region))
            continue
        polygon = shape(geometry)
        _check_in_korea(polygon.bounds)
        polygons.append(polygon)
        limits.append(limit)
        flat, flon = p.get("facilityLat"), p.get("facilityLon")
        points.append((float(flat), float(flon)) if flat is not None and flon is not None else None)
        names.append(tuple(n for n in [p.get("name"), *(p.get("memberNames") or [])] if n))
        regions.append(region)
    if not polygons:
        raise ValueError("어린이보호구역 경계가 하나도 없습니다")
    return BoundaryLayer(polygons, [CHILD] * len(polygons), limits, points, names, regions, facilities)


def _distance_m(lat: float, lon: float, geom) -> float:
    """점 (lat, lon)에서 도형(lon, lat)까지 m(그 위도의 등장방형 근사)."""
    (x1, y1), (x2, y2) = shapely.get_coordinates(shapely.shortest_line(shapely.Point(lon, lat), geom))
    return float(np.hypot((x2 - x1) * M_PER_DEG_LAT * np.cos(np.radians(lat)), (y2 - y1) * M_PER_DEG_LAT))


def boundary_owners(facilities: list[Facility], boundaries: BoundaryLayer, buffer_m: float) -> list[set[int]]:
    """경계마다 그 경계의 시설(facilities 인덱스). 이름이 근거가 될 때는 이름, 아니면 원문 시설 점과의 거리로 정한다.
    1. 이름 임자: 경계에서 원 반경 + COVERED_M 안이고 경계의 시설 이름(대표 + 같은 경계를 쓰는 시설)과 같은 시설인
       (zones.same_facility: 이름이 맞고, 경계에서 NAME_ONLY_M보다 멀면 시군구도 맞는) 시설과 그와 같은 자리(SAME_SITE_M)의 시설.
       하나라도 있으면 그 시설들만 임자다(원문 시설 점이 150m 넘게 어긋난 같은 학교를 찾고, 시설 점 옆의 다른 이름 시설이 경계를
       가져가지 않게 한다).
    2. 이름 임자가 없으면 원문 시설 점에서 FACILITY_MATCH_M 안의 시설(이름이 다르게 적힌 같은 시설일 수 있다).
    어린이보호구역이 아닌 경계는 임자를 정하지 않는다."""
    owners: list[set[int]] = [set() for _ in range(len(boundaries))]
    if not facilities:
        return owners
    tree = shapely.STRtree(shapely.points([(f.lon, f.lat) for f in facilities]))
    keys = [facility_name_keys(f.name) for f in facilities]
    reach = buffer_m + COVERED_M
    for i, polygon in enumerate(boundaries.polygons):
        if boundaries.kinds[i] != CHILD:
            continue
        mine = set()
        own_keys = set().union(*(facility_name_keys(n) for n in boundaries.names[i])) if boundaries.names[i] else set()
        if own_keys:
            lat0 = polygon.centroid.y
            for j in tree.query(polygon, predicate="dwithin", distance=_search_deg(reach, lat0)).tolist():
                f = facilities[j]
                if not names_match(keys[j], own_keys, (f.region, boundaries.regions[i])):
                    continue
                d = _distance_m(f.lat, f.lon, polygon)
                if d <= reach and same_facility(keys[j], f.region, own_keys, boundaries.regions[i], d):
                    mine.add(j)
        if mine:
            # 이름 임자와 같은 자리의 시설(학교와 병설유치원이 한 좌표로 실린 경우 등)은 같은 구역을 쓴다
            for j in list(mine):
                f = facilities[j]
                kx = M_PER_DEG_LAT * np.cos(np.radians(f.lat))
                for k in tree.query(shapely.Point(f.lon, f.lat), predicate="dwithin", distance=_search_deg(SAME_SITE_M, f.lat)).tolist():
                    g = facilities[k]
                    if np.hypot((g.lon - f.lon) * kx, (g.lat - f.lat) * M_PER_DEG_LAT) <= SAME_SITE_M:
                        mine.add(k)
        q = boundaries.facility_points[i]
        if not mine and q is not None:
            kx = M_PER_DEG_LAT * np.cos(np.radians(q[0]))
            for j in tree.query(shapely.Point(q[1], q[0]), predicate="dwithin", distance=_search_deg(FACILITY_MATCH_M, q[0])).tolist():
                f = facilities[j]
                if np.hypot((f.lon - q[1]) * kx, (f.lat - q[0]) * M_PER_DEG_LAT) <= FACILITY_MATCH_M:
                    mine.add(j)
        owners[i] = mine
    return owners


def covered_facilities(facilities: list[Facility], boundaries: BoundaryLayer, buffer_m: float) -> np.ndarray:
    """시설마다 그 원이 실제 경계로 덮였는가(그 시설의 경계가 입력됐는가). 덮인 시설의 원은 진입(entries_with_fallback)과 제한속도
    구간(BoundedZoneLayer.zone_limits)에서 함께 빠진다.
    1. 어떤 경계의 임자(boundary_owners: 이름, 아니면 원문 시설 점 거리)면 덮였다.
    2. 아니면 시설 중심에서 buffer_m + COVERED_M 안에 "임자 없는" 경계(어느 시설도 임자가 아닌 경계: 좌표가 어긋난 이 시설의
       경계일 수 있다)가 있으면 덮였다. 다른 시설이 임자인 경계는 이웃 시설의 원을 지우지 않는다."""
    if not facilities:
        return np.zeros(0, dtype=bool)
    owners = boundary_owners(facilities, boundaries, buffer_m)
    owned = set().union(*owners) if owners else set()
    unclaimed = np.array([not o for o in owners], dtype=bool)
    return np.array(
        [j in owned or boundaries.covers(f.lat, f.lon, buffer_m + COVERED_M, among=unclaimed) for j, f in enumerate(facilities)],
        dtype=bool,
    )


def uncovered_circles(zones: ZoneLayer, boundaries: BoundaryLayer) -> ZoneLayer:
    """경계로 덮이지 않은 어린이보호구역 시설(표준데이터 + 경계 없는 경찰청 구역)만 담은 원 어림 레이어(진입·제한속도 조회용)."""
    school = zones.school + boundaries.facilities
    covered = covered_facilities(school, boundaries, zones.buffer_m)
    return ZoneLayer([f for f, c in zip(school, covered) if not c], [], [], zones.buffer_m, attribution=[])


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
        # 경계 없는 경찰청 구역의 시설 점도 표준데이터 시설처럼 원 어림(진입·제한속도·회피 영역)에 넣는다
        super().__init__(zones.school + boundaries.facilities, zones.elderly, zones.hotspots, zones.buffer_m, zones.attribution)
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
