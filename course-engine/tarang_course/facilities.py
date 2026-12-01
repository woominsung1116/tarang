"""도로 시설 레이어(과속방지턱·횡단보도·무인단속카메라·주차장·안전표지 등)와 회전 규칙 레이어를 읽고 조회한다.

원문·한계는 data/public/facilities/PROVENANCE.md, 만들기는 scripts/build_facility_layers.py·build_turn_restrictions.py.
엔진은 금지 회전 걸러내기(TurnRules), 코스 facilities 필드와 시설 순위 보탬(course_hits)에 쓴다. 여기 함수는 파일을 읽는 것 말고는 순수 함수다.

- PointLayer: 점 레이어 하나. near(좌표 주변), along(경로 위: 진행 거리·옆 거리)
- TurnRules: 교차로별 회전 규칙. near, prohibited(이 진입·진출 방위의 회전이 금지인가), violations(경로가 한 금지 회전)
- FacilityStore: data/facilities_korea/ 폴더에서 레이어를 이름으로 처음 쓸 때 읽는다
- summarize_route: 경로 하나에 대해 "과속방지턱 N곳(위치·진행 거리), 단속카메라 N곳, 횡단보도 N곳, 금지 회전 N곳"
- course_hits·calming_hits·calming_near: 코칭·코스 고르기에 쓰는 시설만 거른 경로 위 시설(응답 facilities와 한 출처), 감속 시설,
  좌표 주변 감속 시설 수

모든 레이어는 "있는 것만 안다". 레이어에 없다고 그 시설이 없는 것이 아니다(지역마다 채움이 다르다).
"""

import json
import math
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from .geo import cumulative, haversine

DATA = Path(__file__).resolve().parent.parent / "data"
FACILITIES_DIR = DATA / "facilities_korea"
TURNS_FILE = DATA / "turn_restrictions_korea.json"

SPEED_BUMPS = "speed_bumps"
CROSSINGS = "crossings"
CAMERAS = "cameras"
PARKING = "parking"
SIGNS = "signs"
STOP_GIVE_WAY = "stop_give_way"
ROUNDABOUTS = "roundabouts"
SCHOOLS = "schools"
BARRIERS = "barriers"
PUBLIC_SIGNALS = "public_signals"

# 경로 위 조회 반경(m). OSM 노드는 길 위에 있고(0m), 공공데이터 좌표는 길가·보도 쪽으로 몇 m 벗어나 있다
BUMP_M = 15
CROSSING_M = 12
CAMERA_M = 30  # 카메라 좌표는 지주(길가) 위치
SIGN_M = 30
TURN_M = 30  # 회전 규칙 점(노드링크 노드, OSM via)과 경로 사이
# 진입·진출 방위 허용 오차(도). 40이면 부산대 앞 Y자 교차로(두 길이 39° 차이)에서 옆 길의 유턴 금지를 이 경로의 위반으로 잘못 잡았다
TURN_ANGLE_TOLERANCE = 30
TURN_REACH_M = 25  # 경로의 진입·진출 방위를 재는 거리
SAME_PASS_GAP_M = 60  # 경로가 같은 점 옆을 이보다 짧은 간격으로 다시 스치면 한 번 지난 것으로 본다

# 안전표지 종별 일련번호(도로교통법 시행규칙 별표 6). 여기 쓰는 것만
SIGN_UNPROTECTED_LEFT = 329
SIGN_NO_LEFT_TURN = 214
SIGN_NO_U_TURN = 216
SIGN_U_TURN = 311
SIGN_SPEED_LIMIT = 224
# 무인교통단속카메라 단속구분: 표준 정의서 미대조. 제한속도가 0인 행(주정차 단속으로 보임)은 속도 예고에 쓰지 않는다

M_PER_DEG_LAT = 111_320.0


def _angle_diff(a: float, b: float) -> float:
    d = abs(a - b) % 360
    return min(d, 360 - d)


@dataclass(frozen=True)
class PathHit:
    """경로가 지나는 시설 하나. along_m: 출발점부터의 진행 거리, offset_m: 경로에서 떨어진 거리."""

    row: dict[str, Any]
    along_m: float
    offset_m: float

    def as_dict(self) -> dict[str, Any]:
        return {**self.row, "alongM": round(self.along_m), "offsetM": round(self.offset_m, 1)}


class _Grid:
    """위경도 격자(약 220m) 색인. 점 수십만 개에서 반경 수십 m 조회용."""

    CELL_DEG = 0.002

    def __init__(self, lats: np.ndarray, lons: np.ndarray):
        self.cells: dict[tuple[int, int], list[int]] = defaultdict(list)
        for i, (ci, cj) in enumerate(zip(np.floor(lats / self.CELL_DEG).astype(int).tolist(), np.floor(lons / self.CELL_DEG).astype(int).tolist())):
            self.cells[(ci, cj)].append(i)

    def candidates(self, lat_lo: float, lon_lo: float, lat_hi: float, lon_hi: float) -> list[int]:
        out: list[int] = []
        for ci in range(math.floor(lat_lo / self.CELL_DEG), math.floor(lat_hi / self.CELL_DEG) + 1):
            for cj in range(math.floor(lon_lo / self.CELL_DEG), math.floor(lon_hi / self.CELL_DEG) + 1):
                out += self.cells.get((ci, cj), ())
        return out


def _pad(lat: float, radius_m: float) -> tuple[float, float]:
    return radius_m / M_PER_DEG_LAT, radius_m / (M_PER_DEG_LAT * max(math.cos(math.radians(lat)), 0.01))


def _passes(path: list[list[float]], lat: float, lon: float, within_m: float) -> list[tuple[float, float]]:
    """경로가 점 (lat, lon) 옆을 within_m 안으로 지나는 곳마다 (진행 거리, 옆 거리). 같은 곳을 두 번 지나면 두 개."""
    pts = np.asarray(path, dtype=float)
    kx = M_PER_DEG_LAT * math.cos(math.radians(lat))
    x, y = (pts[:, 1] - lon) * kx, (pts[:, 0] - lat) * M_PER_DEG_LAT
    ax, ay, bx, by = x[:-1], y[:-1], x[1:], y[1:]
    dx, dy = bx - ax, by - ay
    seg2 = dx * dx + dy * dy
    t = np.clip(np.divide(-(ax * dx + ay * dy), seg2, out=np.zeros_like(seg2), where=seg2 > 0), 0, 1)
    dist = np.hypot(ax + t * dx, ay + t * dy)
    close = np.flatnonzero(dist <= within_m)
    if len(close) == 0:
        return []
    cum = np.asarray(cumulative(path))
    along = cum[close] + t[close] * np.sqrt(seg2[close])
    out: list[tuple[float, float]] = []
    start = 0
    for k in range(1, len(close) + 1):
        if k == len(close) or along[k] - along[k - 1] > SAME_PASS_GAP_M:
            best = start + int(np.argmin(dist[close[start:k]]))
            out.append((float(along[best]), float(dist[close[best]])))
            start = k
    return out


class PointLayer:
    """점 레이어. rows는 {"lat", "lon", ...} 사전 목록.

    안에서는 필드 이름 목록 + 값 목록(행마다 list)으로 들고 있다가 조회 결과만 사전으로 만든다.
    행마다 사전을 두면 전국 레이어(수만~십수만 점)가 레이어 하나에 수십 MB씩 더 든다."""

    def __init__(self, rows: list[dict[str, Any]], attribution: list[str] | None = None, meta: dict[str, Any] | None = None):
        fields = list(dict.fromkeys(k for r in rows for k in r))
        self._init(fields, [[r.get(f) for f in fields] for r in rows], attribution, meta)

    def _init(self, fields: list[str], table: list, attribution: list[str] | None, meta: dict[str, Any] | None) -> None:
        self.fields = fields
        self._table = table
        self.attribution = attribution or []
        self.meta = meta or {}
        ilat, ilon = (fields.index("lat"), fields.index("lon")) if table else (0, 1)
        self._lat = np.asarray([r[ilat] for r in table], dtype=float)
        self._lon = np.asarray([r[ilon] for r in table], dtype=float)
        self._grid = _Grid(self._lat, self._lon)

    def __len__(self) -> int:
        return len(self._table)

    def row(self, i: int) -> dict[str, Any]:
        return dict(zip(self.fields, self._table[i]))

    @classmethod
    def from_table(cls, fields: list[str], table: list, attribution: list[str] | None = None, meta: dict[str, Any] | None = None) -> "PointLayer":
        layer = cls.__new__(cls)
        layer._init(list(fields), table, attribution, meta)
        return layer

    @classmethod
    def load(cls, path: Path) -> "PointLayer":
        """{"fields": [...], "rows": [[...]], "attribution": [...]} 형식 파일. 없으면 FileNotFoundError."""
        raw = json.loads(path.read_text())
        meta = {k: v for k, v in raw.items() if k not in ("fields", "rows")}
        # 같은 값("osm", "hump", ["osm", "std"] …)이 행마다 따로 생기지 않게 하나로 모은다. 목록 값은 튜플이 된다
        shared: dict[tuple, tuple] = {}

        def share(v):
            if type(v) is str:
                return sys.intern(v)
            if type(v) is list:
                t = tuple(v)
                return shared.setdefault(t, t)
            return v

        table = [tuple(share(v) for v in r) for r in raw["rows"]]
        return cls.from_table(raw["fields"], table, list(raw.get("attribution", [])), meta)

    def near(self, lat: float, lon: float, radius_m: float) -> list[dict[str, Any]]:
        """반경 안의 점, 가까운 순. 각 행에 distanceM을 붙인다."""
        dlat, dlon = _pad(lat, radius_m)
        out = []
        for i in self._grid.candidates(lat - dlat, lon - dlon, lat + dlat, lon + dlon):
            d = haversine(lat, lon, self._lat[i], self._lon[i])
            if d <= radius_m:
                out.append({**self.row(i), "distanceM": round(d, 1)})
        return sorted(out, key=lambda r: r["distanceM"])

    def along(self, path: list[list[float]], within_m: float) -> list[PathHit]:
        """경로([lat, lon] 목록)에서 within_m 안의 점, 진행 거리순. 같은 점을 두 번 지나면 두 번 나온다."""
        if len(path) < 2 or not self._table:
            return []
        lats, lons = [p[0] for p in path], [p[1] for p in path]
        dlat, dlon = _pad(lats[0], within_m)
        hits = []
        for i in set(self._grid.candidates(min(lats) - dlat, min(lons) - dlon, max(lats) + dlat, max(lons) + dlon)):
            for along_m, offset_m in _passes(path, self._lat[i], self._lon[i], within_m):
                hits.append(PathHit(self.row(i), along_m, offset_m))
        return sorted(hits, key=lambda h: h.along_m)


@dataclass(frozen=True, slots=True)
class TurnRule:
    """교차로 한 곳의 회전 규칙 하나(data/turn_restrictions_korea.json의 한 행)."""

    lat: float
    lon: float
    kind: str  # no_left_turn | no_right_turn | no_straight_on | no_u_turn | no_turn | only_* | u_turn_allowed | p_turn | unprotected_turn | bus_only_turn
    prohibited: bool  # 이 진입→진출 회전이 승용차에게 금지인가(no_*·bus_only_turn)
    in_bearing: float
    out_bearing: float
    source: str  # nodelink | osm
    estimated: bool  # 노드링크 코드표가 추정인 행
    ref: str
    exit_lat: float | None = None
    exit_lon: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "lat": self.lat, "lon": self.lon, "kind": self.kind, "prohibited": self.prohibited,
            "inBearing": self.in_bearing, "outBearing": self.out_bearing, "source": self.source,
            "confidence": "ESTIMATED" if self.estimated else "VERIFIED", "ref": self.ref,
        }


class TurnRules:
    def __init__(self, rules: list[TurnRule], attribution: list[str] | None = None):
        self.rules = rules
        self.attribution = attribution or []
        self._layer = PointLayer.from_table(["lat", "lon", "i"], [[r.lat, r.lon, i] for i, r in enumerate(rules)])

    def __len__(self) -> int:
        return len(self.rules)

    @classmethod
    def load(cls, path: Path = TURNS_FILE) -> "TurnRules":
        raw = json.loads(path.read_text())
        rules = []
        for values in raw["rows"]:
            r = dict(zip(raw["fields"], values))
            rules.append(TurnRule(
                r["lat"], r["lon"], sys.intern(r["kind"]), bool(r["prohibited"]), r["inBearing"], r["outBearing"],
                sys.intern(r["source"]), bool(r.get("codeEstimated")), str(r.get("ref", "")), r.get("exitLat"), r.get("exitLon"),
            ))
        return cls(rules, list(raw.get("attribution", [])))

    def near(self, lat: float, lon: float, radius_m: float = TURN_M) -> list[TurnRule]:
        return [self.rules[r["i"]] for r in self._layer.near(lat, lon, radius_m)]

    def prohibited(
        self, lat: float, lon: float, in_bearing: float, out_bearing: float,
        radius_m: float = TURN_M, tolerance: float = TURN_ANGLE_TOLERANCE,
    ) -> TurnRule | None:
        """(lat, lon) 교차로에서 in_bearing으로 들어와 out_bearing으로 나가는 회전을 막는 규칙. 없으면 None.

        no_*: 진입·진출 방위가 모두 맞는 규칙. only_*: 진입 방위가 맞는데 진출 방위가 그 규칙의 것이 아닐 때.
        None은 "허용 확인"이 아니라 "금지 기록 없음"이다."""
        for rule in self.near(lat, lon, radius_m):
            if _angle_diff(rule.in_bearing, in_bearing) > tolerance:
                continue
            out_ok = _angle_diff(rule.out_bearing, out_bearing) <= tolerance
            if rule.prohibited and out_ok:
                return rule
            if rule.kind.startswith("only_") and not out_ok:
                return rule
        return None

    def u_turn_points(self, lat: float, lon: float, radius_m: float) -> list[TurnRule]:
        """반경 안의 노드링크 U턴 기록(TURN_TYPE 011). 허용 지점이라는 해석은 확인되지 않았다(OSM 유턴 금지와 겹치는 곳이 있다,
        data/public/roadnet/PROVENANCE.md): 유턴 연습 지점으로 쓰기 전에 원문 대조가 필요하다."""
        return [r for r in self.near(lat, lon, radius_m) if r.kind == "u_turn_allowed"]

    def violations(self, path: list[list[float]], radius_m: float = TURN_M) -> list[PathHit]:
        """경로가 실제로 한 금지 회전. row는 규칙(as_dict), along_m은 그 교차로까지의 진행 거리."""
        if len(path) < 2:
            return []
        cum = cumulative(path)
        out, seen = [], set()
        for hit in self._layer.along(path, radius_m):
            rule = self.rules[hit.row["i"]]
            if not (rule.prohibited or rule.kind.startswith("only_")):
                continue
            inb = _path_bearing(path, cum, hit.along_m - TURN_REACH_M, hit.along_m - 3)
            outb = _path_bearing(path, cum, hit.along_m + 3, hit.along_m + TURN_REACH_M)
            if inb is None or outb is None:
                continue
            if _angle_diff(rule.in_bearing, inb) > TURN_ANGLE_TOLERANCE:
                continue
            out_ok = _angle_diff(rule.out_bearing, outb) <= TURN_ANGLE_TOLERANCE
            if (rule.prohibited and out_ok) or (rule.kind.startswith("only_") and not out_ok):
                key = (rule.ref, round(hit.along_m / SAME_PASS_GAP_M))
                if key not in seen:
                    seen.add(key)
                    out.append(PathHit(rule.as_dict(), hit.along_m, hit.offset_m))
        return out


def _point_at(path: list[list[float]], cum: list[float], s: float) -> tuple[float, float]:
    s = min(max(s, 0.0), cum[-1])
    i = int(np.clip(np.searchsorted(cum, s, side="right") - 1, 0, len(path) - 2))
    seg = cum[i + 1] - cum[i]
    f = 0.0 if seg == 0 else (s - cum[i]) / seg
    return path[i][0] + (path[i + 1][0] - path[i][0]) * f, path[i][1] + (path[i + 1][1] - path[i][1]) * f


def _path_bearing(path: list[list[float]], cum: list[float], s1: float, s2: float) -> float | None:
    """경로의 진행 거리 s1→s2 사이 방위각. 경로 끝에 걸려 두 점이 같으면 None."""
    a, b = _point_at(path, cum, s1), _point_at(path, cum, s2)
    if haversine(*a, *b) < 1:
        return None
    dx = (b[1] - a[1]) * math.cos(math.radians(a[0]))
    return math.degrees(math.atan2(dx, b[0] - a[0])) % 360


class FacilityStore:
    """data/facilities_korea/<이름>.json을 처음 쓸 때 읽어 둔다. 파일이 없는 레이어는 빈 레이어(정보 없음)."""

    def __init__(self, directory: Path = FACILITIES_DIR, turns_file: Path = TURNS_FILE):
        self.directory = directory
        self.turns_file = turns_file
        self._layers: dict[str, PointLayer] = {}
        self._turns: TurnRules | None = None

    def layer(self, name: str) -> PointLayer:
        if name not in self._layers:
            path = self.directory / f"{name}.json"
            self._layers[name] = PointLayer.load(path) if path.exists() else PointLayer([])
        return self._layers[name]

    def turns(self) -> TurnRules:
        if self._turns is None:
            self._turns = TurnRules.load(self.turns_file) if self.turns_file.exists() else TurnRules([])
        return self._turns

    # --- 좌표 주변 ---
    def speed_bumps_near(self, lat: float, lon: float, radius_m: float) -> list[dict[str, Any]]:
        return self.layer(SPEED_BUMPS).near(lat, lon, radius_m)

    def crossings_near(self, lat: float, lon: float, radius_m: float) -> list[dict[str, Any]]:
        return self.layer(CROSSINGS).near(lat, lon, radius_m)

    def cameras_near(self, lat: float, lon: float, radius_m: float) -> list[dict[str, Any]]:
        return self.layer(CAMERAS).near(lat, lon, radius_m)

    def parking_near(self, lat: float, lon: float, radius_m: float, public_only: bool = True) -> list[dict[str, Any]]:
        """주차장(출발·도착 후보), 가까운 순. public_only: 공공 표준데이터의 노외·부설 주차장과 OSM에서 access가 막히지 않은 주차장만."""
        rows = self.layer(PARKING).near(lat, lon, radius_m)
        return [r for r in rows if r.get("public")] if public_only else rows

    def unprotected_left_signs_near(self, lat: float, lon: float, radius_m: float = SIGN_M) -> list[dict[str, Any]]:
        """비보호 좌회전 표지(종별 329). 제출한 지자체만 있다: 없다고 비보호가 아닌 것은 아니다."""
        return [r for r in self.layer(SIGNS).near(lat, lon, radius_m) if r.get("signNo") == SIGN_UNPROTECTED_LEFT]

    def prohibited_turns_near(self, lat: float, lon: float, radius_m: float = TURN_M) -> list[dict[str, Any]]:
        """그 교차로의 금지·지정 회전(진입 방위 → 진출 방위)."""
        return [r.as_dict() for r in self.turns().near(lat, lon, radius_m) if r.prohibited or r.kind.startswith("only_")]

    def turn_prohibited(self, lat: float, lon: float, in_bearing: float, out_bearing: float) -> dict[str, Any] | None:
        rule = self.turns().prohibited(lat, lon, in_bearing, out_bearing)
        return None if rule is None else rule.as_dict()


def _on_course_road(row: dict[str, Any]) -> bool:
    """코스가 다니는 자동차 도로 위(또는 모름)인가. carRoad가 false인 OSM 점(보행로·service 길 위)은 옆길 시설이라 뺀다."""
    return row.get("carRoad") is not False


def _precise_bump(row: dict[str, Any]) -> bool:
    """코스 위 과속방지턱으로 말할 만한 점: 자동차 도로 위(또는 모름)이고 주소 대표점 좌표(approx)가 아니다."""
    return _on_course_road(row) and not row.get("approx")


def _unsignalized_crossing(row: dict[str, Any]) -> bool:
    """코스 위 신호 없는 횡단보도로 말할 만한 점: 자동차 도로 위(또는 모름)이고 신호 없음(false)이 확인됐다(신호 모름 null은 아니다)."""
    return _on_course_road(row) and row.get("signals") is False


def _calming_crossing(row: dict[str, Any]) -> bool:
    """감속 시설로 세는 횡단보도: 신호 없는 고원식 횡단보도. 응답 facilities의 unsignalizedCrossings에 "raised": true로 실리는 것과
    같다(근거와 응답이 한 거르기). 신호 있는 고원식은 신호가 정지를 정하고, 신호 모르는 고원식은 응답에 실을 자리가 없어 앱이
    그 앞에서 코칭하지 못한다. 그래서 둘 다 세지 않는다(README 3장 "시설 순위 보탬")."""
    return _unsignalized_crossing(row) and row.get("raised") is True


def course_hits(path: list[list[float]], store) -> dict[str, list[PathHit]]:
    """코스가 지나는 시설(코칭·코스 고르기에 쓰는 것만), 종류별 진행 거리순. 코스 facilities 필드와 시설 순위 보탬이 함께 쓰는
    한 출처다: 순위의 근거가 된 시설은 모두 응답 facilities에 실린다.

    speedBumps: 과속방지턱(approx·옆길 제외), speedCameras: 제한속도를 아는 단속 카메라, unsignalizedCrossings: 신호 없음(false)이
    확인된 횡단보도(옆길 제외, 신호 모름은 넣지 않는다. 고원식이면 row["raised"]가 True). store는 layer(이름)만 쓴다."""
    return {
        "speedBumps": [h for h in store.layer(SPEED_BUMPS).along(path, BUMP_M) if _precise_bump(h.row)],
        "speedCameras": [h for h in store.layer(CAMERAS).along(path, CAMERA_M) if h.row.get("speedLimitKmh")],
        "unsignalizedCrossings": [h for h in store.layer(CROSSINGS).along(path, CROSSING_M) if _unsignalized_crossing(h.row)],
    }


def calming_hits(hits: dict[str, list[PathHit]]) -> list[PathHit]:
    """감속 시설(과속방지턱 + 신호 없는 고원식 횡단보도), 진행 거리순. 같은 자리(진행 거리 BUMP_M 안)의 둘은 한 곳으로 센다
    (고원식 과속방지턱 table과 고원식 횡단보도가 같은 시설을 두 레이어에 담는 일이 있다). 같은 시설을 두 번 지나면 두 번 센다."""
    raised = [h for h in hits["unsignalizedCrossings"] if _calming_crossing(h.row)]
    out: list[PathHit] = []
    for h in sorted(hits["speedBumps"] + raised, key=lambda h: h.along_m):
        if not out or h.along_m - out[-1].along_m > BUMP_M:
            out.append(h)
    return out


def calming_near(store, lat: float, lon: float, radius_m: float) -> int:
    """좌표 주변 감속 시설 점 수(calming_hits와 같은 거르기). 그 지역 레이어가 얼마나 채워졌는지 보는 데 쓴다."""
    bumps = sum(1 for r in store.layer(SPEED_BUMPS).near(lat, lon, radius_m) if _precise_bump(r))
    raised = sum(1 for r in store.layer(CROSSINGS).near(lat, lon, radius_m) if _calming_crossing(r))
    return bumps + raised


def summarize_route(path: list[list[float]], store: FacilityStore) -> dict[str, Any]:
    """코스 경로 하나의 시설 요약. 응답에 붙이기 전 단계의 값이다(연결 형식은 README 연결 제안).

    각 목록은 진행 거리순, 항목마다 lat·lon·alongM(출발점부터 m)·offsetM. counts는 목록 길이."""
    # approx(주소 대표점 좌표인 공공 과속방지턱)는 "여기 턱이 있다"고 말할 만큼 정확하지 않아 뺀다
    bumps = [h.as_dict() for h in store.layer(SPEED_BUMPS).along(path, BUMP_M) if _precise_bump(h.row)]
    crossings = [h.as_dict() for h in store.layer(CROSSINGS).along(path, CROSSING_M) if _on_course_road(h.row)]
    cameras = [h.as_dict() for h in store.layer(CAMERAS).along(path, CAMERA_M)]
    signs = [h.as_dict() for h in store.layer(SIGNS).along(path, SIGN_M)]
    unprotected = [s for s in signs if s.get("signNo") == SIGN_UNPROTECTED_LEFT]
    violations = [h.as_dict() for h in store.turns().violations(path)]
    speed_cameras = [c for c in cameras if c.get("speedLimitKmh")]
    return {
        "speedBumps": bumps,
        "crossings": crossings,
        "unsignalizedCrossings": [c for c in crossings if c.get("signals") is False],
        "cameras": cameras,
        "speedCameras": speed_cameras,
        "unprotectedLeftSigns": unprotected,
        "prohibitedTurns": violations,
        "counts": {
            "speedBumps": len(bumps), "crossings": len(crossings),
            "unsignalizedCrossings": sum(c.get("signals") is False for c in crossings),
            "cameras": len(cameras), "speedCameras": len(speed_cameras),
            "unprotectedLeftSigns": len(unprotected), "prohibitedTurns": len(violations),
        },
    }
