"""보호구역·사고다발지역 레이어. 원문과 한계는 data/public/zones/PROVENANCE.md.

두 곳에 쓴다.
1. 코스 생성: 요청 지역의 구역을 GraphHopper custom_model `areas`로 만들어 단계별로 피하거나 감점한다(levels.ZONE_PRIORITY).
2. 코스 분석: 경로가 어린이보호구역에 들어가는 지점(school_entries)을 SCHOOL_ZONE maneuver로 만든다.

어린이·노인보호구역 데이터는 시설 좌표만 있다(실제 구역은 시설 주변 도로 구간). 시설 중심 원으로 근사하는데,
300m 원을 막으면 부산대 앞 순환 코스가 만들어지지 않아(6/6 seed 실패) 기본 반경은 150m다.
사고다발지역은 원문 폴리곤(대부분 반경 약 200m)이고, 도로가 바뀌었을 수 있는 오래된 해는 빼고 2020년 이후만 쓴다.
"""

import json
import math
import re
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
import shapely
from shapely.geometry import Point, mapping, shape
from shapely.ops import unary_union

from .geo import cumulative, haversine

ZONES_DIR = Path(__file__).resolve().parent.parent / "data" / "public" / "zones"
# 파일 이름은 {범위}_{종류}.geojson(scripts/collect_zones.py build --region busan|korea). 서버 기본은 korea, 없으면 busan
SCHOOL_FILE = "busan_school_zones.geojson"
ELDERLY_FILE = "busan_elderly_zones.geojson"
HOTSPOT_FILE = "busan_accident_hotspots.geojson"
REGIONS = ("korea", "busan")

SCHOOL_ZONES = "school_zones"
ELDERLY_ZONES = "elderly_zones"
ACCIDENT_HOTSPOTS = "accident_hotspots"

DEFAULT_BUFFER_M = 150
HOTSPOT_MIN_YEAR = 2020
SCHOOL_DEFAULT_KMH = 30  # 도로교통법 제12조. 원문에 제한속도 필드가 없다
SIMPLIFY_M = 10
CIRCLE_QUAD_SEGS = 4  # 원을 16각형으로. 150m 원에서 변 중앙이 원보다 약 3m 안쪽
# 출발지가 막힌 구역 안이면 GraphHopper가 출발 도로를 못 찾는다. 출발지에서 이 거리 안의 막는 구역은 뺀다
ORIGIN_CLEAR_M = 100
SAMPLE_M = 5  # 경로를 이 간격으로 짚어 보호구역 진입을 찾는다
REENTRY_GAP_M = 50  # 구역을 나와 이보다 짧게 달리고 다시 들어가면 같은 구역으로 본다

VERIFIED = "VERIFIED"  # 실제 구역 경계로 잡은 진입(zone_boundaries.BoundedZoneLayer)
ESTIMATED = "ESTIMATED"  # 시설 중심 원으로 어림한 진입

ATTRIBUTION = "보호구역·사고다발지역: 공공데이터포털(data.go.kr) 전국어린이보호구역·노인장애인보호구역·교통사고다발지역 표준데이터"

M_PER_DEG_LAT = 111_320.0


@dataclass(frozen=True)
class Facility:
    lat: float
    lon: float
    speed_limit_kmh: int
    name: str = ""  # 시설 이름(원문 그대로). 실제 경계와 짝지을 때 facility_name_keys로 대조한다
    region: str = ""  # 시군구(region_key). 모르면 ""


# 시설 이름 대조(실제 경계 ↔ 표준데이터 시설). 표기 차이: 괄호 메모, 여러 시설을 "/"·"+"로 이은 이름, 구간 번호("-1구간"),
# 병설·부설·부속 유치원(그 학교와 같은 구역), 초등학교 줄임(초교·초등·초), 분교장↔분교
_BRACKETS = re.compile(r"[(\[{（［｛【〈<][^)\]}）］｝】〉>]*[)\]}）］｝】〉>]")
_SEPARATORS = re.compile(r"[/+,·&]")
_SEGMENT = re.compile(r"[-_]?\d+구간$")
_ATTACHED = re.compile(r"[-_]?(?:병설|부설|부속)(?:유치원)?$")
_ELEMENTARY = re.compile(r"초(?:등학교|교|등)")
NAME_SUFFIX_MIN = 3  # 한 이름이 다른 이름의 끝과 같을 때(시·도를 앞에 붙인 정식 이름 "서울재동초") 같은 시설로 볼 짧은 쪽 최소 글자 수
# 끝 일치에서 앞에 붙어도 되는 시·도 이름(줄임·정식). "대한빛초"와 "한빛초"처럼 앞 글자가 지역 이름이 아니면 다른 시설이다
_PROVINCE = re.compile(
    r"^(?:서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충청북|충청남|충북|충남|전라북|전라남|전북|전남|경상북|경상남|경북|경남|제주)"
    r"(?:특별자치시|특별자치도|특별시|광역시|도)?"
)
DISTRICT_STEM_MIN = 2  # 시군구 이름에서 시·군·구를 뗀 줄기가 이보다 짧으면("중구" → "중") 줄기는 지역 이름으로 보지 않는다


def facility_name_keys(name: str | None) -> set[str]:
    """시설 이름 → 대조 열쇠 집합(이름 하나에 시설이 여럿이면 여럿). 정규화 규칙은 모두 여기 둔다: NFKC·소문자, 공백·괄호 안
    메모 제거, "/"·"+" 등으로 나누기, 끝의 구간 번호·병설(부설·부속) 유치원 떼기, 초등학교 줄임을 "초"로, 분교장을 분교로."""
    text = _BRACKETS.sub("", unicodedata.normalize("NFKC", name or "").lower())
    keys = set()
    for part in _SEPARATORS.split(re.sub(r"\s+", "", text)):
        part = _ATTACHED.sub("", _SEGMENT.sub("", part))
        part = _ELEMENTARY.sub("초", part).replace("분교장", "분교").strip("-_.")
        if part:
            keys.add(part)
    return keys


def _district_names(regions: tuple[str, ...]) -> set[str]:
    """시군구(region_key 값들) → 이름 앞에 붙을 수 있는 꼴: 낱말 그대로("종로구"), 시·군·구를 뗀 줄기("종로"), 줄기의 앞부분
    ("마산회원" → "마산": 통합 전 시 이름이 구 이름 앞에 남은 곳). 줄기·앞부분은 DISTRICT_STEM_MIN자 이상만."""
    out = set()
    for word in (w for r in regions for w in (r or "").split()):
        out.add(word)
        stem = word[:-1] if word.endswith(("시", "군", "구")) else word
        out.update(stem[:k] for k in range(DISTRICT_STEM_MIN, len(stem) + 1))
    return out


def _region_prefix(prefix: str, districts: set[str]) -> bool:
    """끝 일치에서 앞에 붙은 부분이 지역 이름인가: 시·도 이름(_PROVINCE) 다음에, 비었거나 그 시설의 시군구 이름(들)이다."""
    rest = _PROVINCE.sub("", prefix, count=1)
    while rest:
        word = next((d for d in sorted(districts, key=len, reverse=True) if rest.startswith(d)), None)
        if word is None:
            return False
        rest = rest[len(word):]
    return True


def names_match(a: set[str], b: set[str], regions: tuple[str, ...] = ()) -> bool:
    """두 열쇠 집합이 같은 시설을 가리키는가: 같은 열쇠가 있거나, 한 열쇠가 다른 열쇠의 끝과 같고(짧은 쪽 NAME_SUFFIX_MIN자 이상) 앞에
    붙은 부분이 지역 이름이다(시·도 이름, 그리고 regions로 준 그 시설들의 시군구 이름. "서울재동초"·"구미신당초"(구미시)는 같고
    "대한빛초"·"한빛초"는 다르다)."""
    districts = _district_names(regions)
    for x in a:
        for y in b:
            short, long_ = (x, y) if len(x) <= len(y) else (y, x)
            if short == long_:
                return True
            if len(short) >= NAME_SUFFIX_MIN and long_.endswith(short) and _region_prefix(long_[: len(long_) - len(short)], districts):
                return True
    return False


def region_key(address: str | None) -> str:
    """주소 → 시군구("종로구", "천안시 서북구"). 첫 낱말은 시·도로 보고 건너뛴다. 시군구 낱말이 없으면 ""(모름)."""
    words = (address or "").split()
    if len(words) < 2 or not words[1].endswith(("시", "군", "구")):
        return ""
    if words[1].endswith("시") and len(words) > 2 and words[2].endswith("구"):
        return f"{words[1]} {words[2]}"
    return words[1]


def same_region(a: str, b: str) -> bool:
    """시군구가 맞는가. 한쪽이 모름이면 맞는 것으로 본다. "화성시"와 "화성시 만세구"처럼 한쪽이 시 이름만이면 맞다(구가 새로 생긴 시)."""
    return not a or not b or a == b or a.startswith(b + " ") or b.startswith(a + " ")


# 이 거리 안에서는 이름만 맞으면 같은 시설이다(시군구 표기 차이는 자료 오류로 본다). 실제 경계와 이름이 맞는 표준데이터 시설
# 13,591쌍(경계에서 350m 안) 가운데 시군구가 어긋난 12쌍은 모두 경계에서 95m 안이었고, 같은 도로명 주소를 표준데이터는 의창구,
# 경찰청은 성산구로 적는 식의 표기 차이였다(2026-12-01). 원문 시설 점과 표준데이터 좌표의 차이(p90 117.7m)보다 조금 넓게 둔다
NAME_ONLY_M = 150


def same_facility(a_keys: set[str], a_region: str, b_keys: set[str], b_region: str, distance_m: float) -> bool:
    """이름 열쇠(facility_name_keys)가 맞고, NAME_ONLY_M보다 떨어져 있으면 시군구도 맞는가(같은 이름의 다른 시설을 거른다)."""
    return names_match(a_keys, b_keys, (a_region, b_region)) and (distance_m <= NAME_ONLY_M or same_region(a_region, b_region))


@dataclass(frozen=True)
class SchoolEntry:
    """경로가 어린이보호구역에 들어가는 지점."""

    path_index: int  # 진입 지점이 속한 path 구간 시작 인덱스
    distance_m: float
    lat: float
    lon: float
    speed_limit_kmh: int


@dataclass(frozen=True)
class ZoneEntry:
    """진입 지점과 그 근거(VERIFIED 실제 경계 | ESTIMATED 원 어림)."""

    entry: SchoolEntry
    confidence: str


class LocalFrame:
    """출발지 중심 평면(m). 수 km 범위라 등장방형 근사로 충분하고, 버퍼·단순화를 미터로 할 수 있다."""

    def __init__(self, lat: float, lon: float):
        self.lat0, self.lon0 = lat, lon
        self.ky = M_PER_DEG_LAT
        self.kx = M_PER_DEG_LAT * math.cos(math.radians(lat))

    def xy(self, lat, lon):
        """float 또는 numpy 배열."""
        return (lon - self.lon0) * self.kx, (lat - self.lat0) * self.ky

    def to_local(self, geom_lonlat):
        return shapely.transform(geom_lonlat, lambda c: (c - (self.lon0, self.lat0)) * (self.kx, self.ky))

    def to_lonlat(self, geom_xy):
        return shapely.transform(geom_xy, lambda c: c / (self.kx, self.ky) + (self.lon0, self.lat0))


class ZoneLayer:
    def __init__(
        self,
        school: list[Facility],
        elderly: list[Facility],
        hotspots: list[Any],
        buffer_m: float = DEFAULT_BUFFER_M,
        attribution: list[str] | None = None,
    ):
        self.school = school
        self._school_lat = np.array([f.lat for f in school])
        self._school_lon = np.array([f.lon for f in school])
        self._school_kmh = np.array([f.speed_limit_kmh for f in school])
        self.elderly = elderly
        self._elderly_lat = np.array([f.lat for f in elderly])
        self._elderly_lon = np.array([f.lon for f in elderly])
        self.hotspots = hotspots  # shapely Polygon (lon, lat)
        centroids = [h.centroid for h in hotspots]
        self._hot_lat = np.array([c.y for c in centroids])
        self._hot_lon = np.array([c.x for c in centroids])
        self.buffer_m = buffer_m
        self.attribution = [ATTRIBUTION] if attribution is None else attribution

    def __len__(self) -> int:
        return len(self.school) + len(self.elderly) + len(self.hotspots)

    def custom_model(self, base: dict[str, Any], factors: dict[str, str], lat: float, lon: float, radius_m: float) -> dict[str, Any]:
        """base custom_model에 구역 감점 규칙과 areas를 더한 새 dict. 반경 안에 구역이 없으면 base 그대로.

        factors: 구역 id → multiply_by("0"이면 막기). 막는 구역은 출발지 ORIGIN_CLEAR_M 안의 것을 뺀다.
        """
        if not factors:
            return base
        frame = LocalFrame(lat, lon)
        features, rules = [], []
        for area_id, factor in factors.items():
            geom = self._area(area_id, frame, radius_m, clear_origin=float(factor) == 0)
            if geom is None:
                continue
            features.append({"type": "Feature", "id": area_id, "properties": {}, "geometry": mapping(geom)})
            rules.append({"if": f"in_{area_id}", "multiply_by": factor})
        if not features:
            return base
        return {
            **base,
            "priority": list(base.get("priority", [])) + rules,
            "areas": {"type": "FeatureCollection", "features": features},
        }

    def _area(self, area_id: str, frame: LocalFrame, radius_m: float, clear_origin: bool):
        """반경 안 구역을 합치고 단순화한 (lon, lat) 도형. 없으면 None."""
        reach = radius_m + self.buffer_m
        # 한국 전체 레이어는 시설 수만 개라 위경도 사각형으로 먼저 거르고(numpy) 남은 것만 거리를 잰다
        if area_id == ACCIDENT_HOTSPOTS:
            parts = [
                frame.to_local(self.hotspots[i])
                for i in self._near(self._hot_lat, self._hot_lon, frame, reach + 500)
                if haversine(frame.lat0, frame.lon0, self._hot_lat[i], self._hot_lon[i]) <= reach + 500
            ]
        else:
            facilities = self.school if area_id == SCHOOL_ZONES else self.elderly
            lat, lon = (self._school_lat, self._school_lon) if area_id == SCHOOL_ZONES else (self._elderly_lat, self._elderly_lon)
            parts = [
                Point(frame.xy(f.lat, f.lon)).buffer(self.buffer_m, quad_segs=CIRCLE_QUAD_SEGS)
                for f in (facilities[i] for i in self._near(lat, lon, frame, reach))
                if haversine(frame.lat0, frame.lon0, f.lat, f.lon) <= reach
            ]
        if clear_origin:
            origin = Point(0, 0)
            parts = [p for p in parts if p.distance(origin) > ORIGIN_CLEAR_M]
        if not parts:
            return None
        merged = unary_union(parts).simplify(SIMPLIFY_M, preserve_topology=True)
        if merged.is_empty:
            return None
        return shapely.set_precision(frame.to_lonlat(merged), 1e-5)  # 약 1m. 요청 본문을 줄인다

    @staticmethod
    def _near(lat: np.ndarray, lon: np.ndarray, frame: "LocalFrame", reach_m: float) -> np.ndarray:
        """frame 중심에서 reach_m 사각형 안 인덱스(원래 순서). 거리 판정은 부르는 쪽이 한다."""
        if len(lat) == 0:
            return np.zeros(0, dtype=int)
        dlat = reach_m / M_PER_DEG_LAT * 1.01
        dlon = reach_m / frame.kx * 1.01
        return np.flatnonzero((np.abs(lat - frame.lat0) <= dlat) & (np.abs(lon - frame.lon0) <= dlon))

    def school_limits(self, path: list[list[float]], along_m: np.ndarray) -> np.ndarray:
        """경로의 진행 거리 along_m 지점마다 어린이보호구역(시설 중심 buffer_m 원) 안이면 그 제한속도(km/h, 겹치면 낮은 값),
        밖이면 0. 원은 실제 구역의 어림이다(school_entries와 같은 판정)."""
        out = np.zeros(len(along_m), dtype=int)
        if len(path) < 2 or not self.school or len(along_m) == 0:
            return out
        pts = np.asarray(path, dtype=float)
        pad = self.buffer_m / M_PER_DEG_LAT * 2
        lat_lo, lon_lo = pts.min(axis=0) - pad
        lat_hi, lon_hi = pts.max(axis=0) + pad
        near = (self._school_lat >= lat_lo) & (self._school_lat <= lat_hi) & (self._school_lon >= lon_lo) & (self._school_lon <= lon_hi)
        if not near.any():
            return out
        frame = LocalFrame(*path[0])
        cx, cy = frame.xy(self._school_lat[near], self._school_lon[near])
        kmh = self._school_kmh[near]
        cum = np.asarray(cumulative(path))
        s = np.clip(np.asarray(along_m, dtype=float), 0, cum[-1])
        seg = np.clip(np.searchsorted(cum, s, side="left") - 1, 0, len(path) - 2)
        length = cum[seg + 1] - cum[seg]
        f = np.divide(s - cum[seg], length, out=np.zeros_like(s), where=length > 0)
        x, y = frame.xy(pts[seg, 0] + (pts[seg + 1, 0] - pts[seg, 0]) * f, pts[seg, 1] + (pts[seg + 1, 1] - pts[seg, 1]) * f)
        inside = (x[:, None] - cx) ** 2 + (y[:, None] - cy) ** 2 <= self.buffer_m**2
        limits = np.where(inside, kmh[None, :], 10_000).min(axis=1)
        return np.where(limits < 10_000, limits, 0).astype(int)

    def zone_entries(self, path: list[list[float]]) -> list[ZoneEntry]:
        """이 경로의 어린이보호구역 진입 지점과 근거. 분석(SCHOOL_ZONE maneuver)은 이것만 묻는다. 이 레이어는 원 어림뿐이라 전부
        ESTIMATED이고, 실제 경계를 함께 쓰는 레이어(zone_boundaries.BoundedZoneLayer)가 이 답을 바꾼다."""
        return [ZoneEntry(e, ESTIMATED) for e in self.school_entries(path)]

    def zone_limits(self, path: list[list[float]], along_m) -> tuple[np.ndarray, np.ndarray]:
        """(구역 제한속도, 실제 경계 안인지) — 진행 거리 along_m 지점마다. 이 레이어는 원 어림뿐이라 실제 경계 안은 늘 False.
        제한속도 구간(engine.speed_limits)은 이것만 묻는다."""
        return self.school_limits(path, along_m), np.zeros(len(along_m), dtype=bool)

    def school_entries(self, path: list[list[float]]) -> list[SchoolEntry]:
        """경로가 어린이보호구역(시설 중심 buffer_m 원)에 들어가는 지점. 출발지가 구역 안이면 0m 지점.

        경로를 SAMPLE_M 간격으로 짚어 시설까지 거리를 한꺼번에(numpy) 잰다. 후보 24개 × 수백 점이라 점마다
        haversine을 부르면 요청 하나에 수 초가 걸린다.
        """
        if len(path) < 2 or not self.school:
            return []
        pts = np.asarray(path, dtype=float)
        pad = self.buffer_m / M_PER_DEG_LAT * 2
        lat_lo, lon_lo = pts.min(axis=0) - pad
        lat_hi, lon_hi = pts.max(axis=0) + pad
        near = (self._school_lat >= lat_lo) & (self._school_lat <= lat_hi) & (self._school_lon >= lon_lo) & (self._school_lon <= lon_hi)
        if not near.any():
            return []
        frame = LocalFrame(*path[0])
        cx, cy = frame.xy(self._school_lat[near], self._school_lon[near])
        kmh = self._school_kmh[near]
        cum = np.asarray(cumulative(path))
        s = np.append(np.arange(0.0, cum[-1], SAMPLE_M), cum[-1])
        seg = np.clip(np.searchsorted(cum, s, side="left") - 1, 0, len(path) - 2)
        length = cum[seg + 1] - cum[seg]
        f = np.divide(s - cum[seg], length, out=np.zeros_like(s), where=length > 0)
        lat = pts[seg, 0] + (pts[seg + 1, 0] - pts[seg, 0]) * f
        lon = pts[seg, 1] + (pts[seg + 1, 1] - pts[seg, 1]) * f
        x, y = frame.xy(lat, lon)
        inside = (x[:, None] - cx) ** 2 + (y[:, None] - cy) ** 2 <= self.buffer_m**2
        out: list[SchoolEntry] = []
        last_inside_at: float | None = None
        for k in np.flatnonzero(inside.any(axis=1)):
            limit = int(kmh[inside[k]].min())
            if last_inside_at is None or s[k] - last_inside_at > REENTRY_GAP_M:
                out.append(SchoolEntry(int(seg[k]), round(float(s[k]), 1), round(float(lat[k]), 6), round(float(lon[k]), 6), limit))
            elif limit < out[-1].speed_limit_kmh:
                # 이어진 구간 안에서 더 낮은 제한속도를 만나면 진입 지점에 그 값을 둔다(가장 엄격한 값으로 안내)
                out[-1] = replace(out[-1], speed_limit_kmh=limit)
            last_inside_at = s[k]
        return out


def _facilities(path: Path, default_kmh: int) -> list[Facility]:
    out = []
    for f in json.loads(path.read_text())["features"]:
        p = f["properties"]
        out.append(Facility(
            float(p["lat"]), float(p["lon"]), int(p.get("speedLimitKmh") or default_kmh),
            (p.get("name") or "").strip(), region_key(p.get("address") or p.get("managedBy")),
        ))
    return out


def load_zone_layer(directory: Path = ZONES_DIR, buffer_m: float = DEFAULT_BUFFER_M, region: str = "busan") -> ZoneLayer:
    """{region}_*.geojson 3종을 읽는다(busan: 부산, korea: 한국 전체). 파일이 없으면 FileNotFoundError."""
    if region not in REGIONS:
        raise ValueError(f"region: {region}")
    school = _facilities(directory / f"{region}_school_zones.geojson", SCHOOL_DEFAULT_KMH)
    elderly = _facilities(directory / f"{region}_elderly_zones.geojson", SCHOOL_DEFAULT_KMH)
    hotspots = [
        shape(f["geometry"])
        for f in json.loads((directory / f"{region}_accident_hotspots.geojson").read_text())["features"]
        if (f["properties"].get("year") or 0) >= HOTSPOT_MIN_YEAR
    ]
    return ZoneLayer(school, elderly, hotspots, buffer_m)
