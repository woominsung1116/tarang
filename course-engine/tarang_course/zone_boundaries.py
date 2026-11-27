"""실제 보호구역 경계 레이어(폴리곤). zones.py의 "시설 중심 원" 어림을 경계가 있는 곳에서 대신한다.

zones.py는 건드리지 않는다. 이 모듈은 같은 모양의 조회(school_entries → zones.SchoolEntry)를 폴리곤으로 하고,
entries_with_fallback이 "경계가 있는 구역은 실제 경계(VERIFIED), 없는 곳은 원 어림(ESTIMATED)"으로 합친다.

파일: data/public/zones/korea_zone_boundaries.geojson — FeatureCollection, Feature마다 Polygon/MultiPolygon(lon, lat)과
properties {zoneKind: child|elderly|disabled, speedLimitKmh: int|null, zoneId: str, source: str}.
**이 파일은 아직 없다.** 경찰청 전국 보호구역 시설물 현황(공공데이터포털 15142023)의 polygonlist 응답을 이 형식으로 바꾸는
변환은 응답을 실제로 받아 본 뒤에 쓴다(data/public/zones/PROVENANCE.md "실제 경계"). 파일이 없으면 load_boundaries는 None이고
entries_with_fallback은 지금과 똑같이 원 어림만 돌려준다.
"""

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import shape

from .geo import cumulative
from .zones import REENTRY_GAP_M, SAMPLE_M, SCHOOL_DEFAULT_KMH, ZONES_DIR, SchoolEntry, ZoneLayer

BOUNDARY_FILE = "korea_zone_boundaries.geojson"
CHILD = "child"
VERIFIED = "VERIFIED"  # 실제 경계
ESTIMATED = "ESTIMATED"  # 시설 중심 원 어림
# 원 어림 진입 지점 근처(이 거리 안)에 실제 경계가 있으면 그 시설은 경계가 입력된 구역으로 보고 어림 진입을 버린다
COVERED_M = 200
M_PER_DEG_LAT = 111_320.0


@dataclass(frozen=True)
class ZoneEntry:
    entry: SchoolEntry
    confidence: str  # VERIFIED | ESTIMATED


class BoundaryLayer:
    def __init__(self, polygons: list, kinds: list[str], speed_limits: list[int | None]):
        self.polygons = np.asarray(polygons, dtype=object)  # shapely (lon, lat)
        self.kinds = kinds
        self.speed_limits = speed_limits
        self._tree = shapely.STRtree(self.polygons) if len(polygons) else None

    def __len__(self) -> int:
        return len(self.polygons)

    def covers(self, lat: float, lon: float, radius_m: float = COVERED_M, kind: str = CHILD) -> bool:
        """그 점에서 radius_m 안에 실제 경계(kind)가 있는가."""
        if self._tree is None:
            return False
        deg = radius_m / (M_PER_DEG_LAT * 0.8)  # 경도 방향이 더 길어지는 만큼 넉넉히. 후보만 고르고 거리는 아래에서 잰다
        point = shapely.Point(lon, lat)
        kx = M_PER_DEG_LAT * np.cos(np.radians(lat))
        for i in self._tree.query(point.buffer(deg)):
            if self.kinds[i] != kind:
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
        pts = np.asarray(path, dtype=float)
        cum = np.asarray(cumulative(path))
        s = np.append(np.arange(0.0, cum[-1], SAMPLE_M), cum[-1])
        seg = np.clip(np.searchsorted(cum, s, side="left") - 1, 0, len(path) - 2)
        length = cum[seg + 1] - cum[seg]
        f = np.divide(s - cum[seg], length, out=np.zeros_like(s), where=length > 0)
        lat = pts[seg, 0] + (pts[seg + 1, 0] - pts[seg, 0]) * f
        lon = pts[seg, 1] + (pts[seg + 1, 1] - pts[seg, 1]) * f
        pi, gi = self._tree.query(shapely.points(lon, lat), predicate="within")
        limits: dict[int, int] = {}
        for k, g in zip(pi.tolist(), gi.tolist()):
            if self.kinds[g] == kind:
                limit = self.speed_limits[g] or SCHOOL_DEFAULT_KMH
                limits[k] = min(limits.get(k, limit), limit)
        out: list[SchoolEntry] = []
        last_inside_at: float | None = None
        for k in sorted(limits):
            if last_inside_at is None or s[k] - last_inside_at > REENTRY_GAP_M:
                out.append(SchoolEntry(int(seg[k]), round(float(s[k]), 1), round(float(lat[k]), 6), round(float(lon[k]), 6), limits[k]))
            elif limits[k] < out[-1].speed_limit_kmh:
                out[-1] = SchoolEntry(out[-1].path_index, out[-1].distance_m, out[-1].lat, out[-1].lon, limits[k])
            last_inside_at = s[k]
        return out


def load_boundaries(directory: Path = ZONES_DIR) -> BoundaryLayer | None:
    """경계 파일이 없으면 None(실제 경계 정보 없음)."""
    path = directory / BOUNDARY_FILE
    if not path.exists():
        return None
    polygons, kinds, limits = [], [], []
    for f in json.loads(path.read_text())["features"]:
        p = f["properties"]
        polygons.append(shape(f["geometry"]))
        kinds.append(p.get("zoneKind") or CHILD)
        limits.append(int(p["speedLimitKmh"]) if p.get("speedLimitKmh") else None)
    return BoundaryLayer(polygons, kinds, limits)


def entries_with_fallback(path: list[list[float]], zones: ZoneLayer | None, boundaries: BoundaryLayer | None) -> list[ZoneEntry]:
    """어린이보호구역 진입 지점: 실제 경계 진입(VERIFIED) + 경계가 입력되지 않은 시설의 원 어림 진입(ESTIMATED), 진행 거리순.

    원 어림 진입 지점에서 COVERED_M 안에 실제 경계가 있으면 그 어림은 버린다(같은 구역을 두 번 알리지 않는다)."""
    verified = boundaries.school_entries(path) if boundaries is not None else []
    out = [ZoneEntry(e, VERIFIED) for e in verified]
    for e in zones.school_entries(path) if zones is not None else []:
        if boundaries is None or not boundaries.covers(e.lat, e.lon):
            out.append(ZoneEntry(e, ESTIMATED))
    return sorted(out, key=lambda z: z.entry.distance_m)
