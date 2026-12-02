"""1단계 연습 장소 레이어(tarang_course/places.py): 읽기·검증, 운영 중 판단, 추천 순서, 코스가 쓸 장소 고르기(course_places).

장소 목록 엔드포인트는 없다(2026-12-02 사용자 결정: 주차장은 1단계 코스 생성 안에서만 쓴다). 레이어 파일은 tmp 데이터 폴더에 손으로 쓴다.
"""

import asyncio
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest
from conftest import make_gh_path
from fastapi.testclient import TestClient

from tarang_course import engine, levels, places, server
from tarang_course.engine import Features, Layers
from tarang_course.facilities import PathHit
from tarang_course.geo import SignalIndex
from tarang_course.graphhopper import (
    GraphHopperClient,
    RouteNotFound,
    UpstreamUnavailable,
)
from tarang_course.server import Settings, create_app

KST = ZoneInfo("Asia/Seoul")
TUESDAY_2PM = datetime(2026, 12, 1, 14, 0, tzinfo=KST)
SATURDAY_2PM = datetime(2026, 12, 5, 14, 0, tzinfo=KST)
SUNDAY_2PM = datetime(2026, 12, 6, 14, 0, tzinfo=KST)
DAY = [["00:00", "24:00"]] * 3
ORIGIN = (35.0, 129.0)
DEG_M = 1 / 111_194.93  # 위도 1m(geo.haversine의 지구 반지름)
FIELDS = ["id", "name", "kind", "lat", "lon", "entranceLat", "entranceLon", "capacity", "free", "schedule", "hours", "areaM2", "sources"]


def row(pid, north_m=500, name=None, kind="surface_lot", entrance=None, capacity=150, free=True, schedule=DAY, hours="24시간", sources=("std",)):
    lat = round(35.0 + north_m * DEG_M, 6)
    e = entrance or (None, None)
    return [pid, name or f"{pid} 공영주차장", kind, lat, 129.0, e[0], e[1], capacity, free, schedule, hours, None, list(sources)]


def doc(*rows, version=1, name="practice_places") -> dict:
    return {"taraangLayer": {"name": name, "version": version}, "attribution": [], "stats": {}, "fields": FIELDS, "rows": list(rows)}


def store(*rows) -> places.PracticePlaces:
    return places.from_document(doc(*rows))


def lat_of(north_m: float) -> float:
    return round(35.0 + north_m * DEG_M, 6)


# --- 레이어 읽기 ---


def test_reads_the_layer_and_rejects_unknown_versions_and_broken_rows(tmp_path):
    path = tmp_path / "pp.json"
    path.write_text(json.dumps(doc(row("pp-a"), row("pp-b", 900))))
    assert len(places.read_places(path)) == 2
    for bad, why in [
        (doc(row("pp-a"), version=2), "v2"),
        (doc(row("pp-a"), name="zone_boundaries"), "연습 장소"),
        ({k: v for k, v in doc(row("pp-a")).items() if k != "taraangLayer"}, "taraangLayer"),
        (doc(row("pp-a", kind="rooftop")), "kind"),
        (doc([*row("pp-a")[:3], 10.0, *row("pp-a")[4:]]), "한국"),
        (doc(row("pp-a", schedule=[["09:00", "18:00"]])), "schedule"),
        (doc(row("pp-a", name="가" * 61)), "name"),
        (doc(row("pp-a", hours="가" * 61)), "hours"),
        (doc(row("pp-a", hours=24)), "hours"),
        (doc(row("pp-a", free="무료")), "free"),
        (doc(row("pp-a", free=1)), "free"),
        (doc(row("pp-a", entrance=(35.0, None))), "입구"),
        (doc(row("pp-a", entrance=(10.0, 129.0))), "입구"),
        (doc(row("pp-a", name="\u200b\u0007")), "name"),  # 거르고 나면 빈 이름
    ]:
        path.write_text(json.dumps(bad))
        with pytest.raises(ValueError, match=why):
            places.read_places(path)
    with pytest.raises(FileNotFoundError):
        places.read_places(tmp_path / "none.json")


def test_names_and_hours_lose_format_and_control_characters():
    # 방향 제어(U+202E)·폭 없는 문자(U+200B)·BOM(U+FEFF)은 화면에서 글자 순서를 뒤집거나 숨긴다(Unicode Cf), 줄바꿈·벨은 제어문자(Cc)
    (p,) = store(row("pp-a", name="연산\u202e공영\u200b주차장\n", hours="\ufeff평일\u0007 09:00-18:00")).items
    assert (p.name, p.hours) == ("연산공영주차장", "평일 09:00-18:00")
    (blank,) = store(row("pp-a", hours="\u200b")).items
    assert blank.hours is None
    (edge,) = store(row("pp-a", name="가" * 60, hours="나" * 60)).items  # 60자까지는 받는다
    assert len(edge.name) == len(edge.hours) == 60


# --- 지금 운영 중(KST, 공휴일은 모름) ---


@pytest.mark.parametrize(
    "sched, now, expect",
    [
        (DAY, TUESDAY_2PM, True),
        ([["09:00", "13:00"], ["09:00", "18:00"], "closed"], TUESDAY_2PM, False),  # 평일 13시에 닫는다
        ([["09:00", "13:00"], ["09:00", "18:00"], "closed"], SATURDAY_2PM, True),
        ([["22:00", "06:00"], None, None], datetime(2026, 12, 1, 23, 0, tzinfo=KST), True),  # 자정을 넘긴다
        ([["22:00", "06:00"], None, None], TUESDAY_2PM, False),
        ([["22:00", "06:00"], None, None], datetime(2026, 12, 2, 1, 0, tzinfo=KST), True),  # 수 01시는 화요일 밤 구간이다
        ([["22:00", "06:00"], "closed", None], datetime(2026, 12, 5, 1, 0, tzinfo=KST), True),  # 토 01시: 금요일 밤 구간(토요일은 휴무)
        ([["22:00", "06:00"], "closed", None], datetime(2026, 12, 5, 23, 0, tzinfo=KST), False),
        ([["09:00", "18:00"], ["22:00", "06:00"], None], datetime(2026, 12, 1, 1, 0, tzinfo=KST), False),  # 화 01시: 월요일은 18시에 닫았다
        ([["09:00", "18:00"], ["22:00", "06:00"], None], SUNDAY_2PM.replace(hour=1), True),  # 일 01시: 토요일 밤 구간
        (["closed", DAY[0], DAY[0]], TUESDAY_2PM, False),
        ([None, DAY[0], DAY[0]], TUESDAY_2PM, None),
        (DAY, SUNDAY_2PM, None),  # 일요일은 공휴일 운영이다: 서버는 공휴일을 모름으로 둔다
        (DAY, datetime(2026, 12, 1, 5, 0, tzinfo=ZoneInfo("UTC")), True),  # UTC 05시 = KST 14시
    ],
)
def test_open_now(sched, now, expect):
    assert places.open_now(sched, now) is expect


# --- 고르는 순서(추천 순서 ranked, 코스가 쓸 장소 course_places) ---


def ids(pairs) -> list[str]:
    return [p.id for _, p in pairs]


def test_places_within_3km_are_ordered_by_band_then_open_free_and_large_first():
    st = store(
        row("pp-far", north_m=3100),
        row("pp-closed", north_m=200, schedule=[["01:00", "02:00"]] * 3, capacity=900),
        row("pp-unknown", north_m=300, schedule=[None, None, None], hours=None, capacity=800),
        row("pp-paid", north_m=400, free=False, capacity=700),
        row("pp-free-small", north_m=2900, capacity=120),
        row("pp-free-big", north_m=2800, capacity=600),
        row("pp-free-nocap", north_m=100, capacity=None),
        row("pp-under", north_m=50, kind="underground_lot", entrance=(lat_of(60), 129.0), capacity=999),
    )
    # 평면 먼저 → 1km 안 구간(운영 중 → 무료 → 면수 순) → 3km 안 구간 → 지하. 3km 밖은 없다
    assert ids(st.ranked(*ORIGIN, TUESDAY_2PM)) == [
        "pp-free-nocap", "pp-paid", "pp-unknown", "pp-closed", "pp-free-big", "pp-free-small", "pp-under",
    ]  # fmt: skip


def test_places_within_1km_come_before_larger_ones_farther_away():
    """처음 운전하는 사람을 먼 큰 곳으로 보내지 않는다: 1km 안 → 3km 안 구간이 운영 중·무료·면수보다 먼저다(README 3-3)."""
    st = store(
        row("pp-big-far", north_m=2500, capacity=900),
        row("pp-small-near", north_m=900, capacity=120),
        row("pp-paid-near", north_m=300, capacity=500, free=False),
        row("pp-1000", north_m=1000, capacity=110),  # 1km 정각은 가까운 구간
    )
    assert ids(st.ranked(*ORIGIN, TUESDAY_2PM)) == ["pp-small-near", "pp-1000", "pp-paid-near", "pp-big-far"]


def test_course_places_are_open_surface_lots_with_an_entry_nearest_first():
    st = store(
        row("pp-under", north_m=100, kind="underground_lot", entrance=(lat_of(110), 129.0)),
        row("pp-closed", north_m=200, schedule=[["01:00", "02:00"]] * 3, entrance=(lat_of(210), 129.0)),
        row("pp-noentry", north_m=300),  # 입구도 들어가는 자리도 없다
        row("pp-b", north_m=900, entrance=(lat_of(910), 129.0)),
        row("pp-a", north_m=600, entrance=(lat_of(610), 129.0), capacity=50),
    )
    assert [p.id for p in st.course_places(*ORIGIN, 2, TUESDAY_2PM, nearest=True)] == ["pp-a", "pp-b"]
    assert [p.id for p in st.course_places(*ORIGIN, 2, TUESDAY_2PM)] == ["pp-b", "pp-a"]  # 추천 순(면수 큰 순)
    twin = store(row("pp-a", north_m=600, entrance=(lat_of(610), 129.0)), row("pp-a2", north_m=630, entrance=(lat_of(640), 129.0)),
                 row("pp-b", north_m=900, entrance=(lat_of(910), 129.0)))  # fmt: skip
    assert [p.id for p in twin.course_places(*ORIGIN, 2, TUESDAY_2PM, nearest=True)] == ["pp-a", "pp-b"]  # 들어가는 자리 30m: 같은 곳


# --- 서버: 레이어만 읽는다(장소 목록 엔드포인트는 없다) ---


def gh_ok(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/health":
        return httpx.Response(200, text="OK")
    return httpx.Response(200, json={"paths": [make_gh_path([2, 2], distance=1200)]})


def app_with(monkeypatch, tmp_path, layer: dict | str | None, handler=gh_ok):
    monkeypatch.setattr(server, "DATA_DIR", tmp_path)
    overrides = {}
    if layer is not None:
        (tmp_path / "pp.json").write_text(layer if isinstance(layer, str) else json.dumps(layer))
        overrides["practice_places_file"] = str(tmp_path / "pp.json")
    gh = GraphHopperClient("http://gh.test", transport=httpx.MockTransport(handler))
    return create_app(Settings(seeds=2, signals_file=Path("/nonexistent/signals.json"), **overrides), client=gh)


def test_layer_shows_in_internal_status(monkeypatch, tmp_path):
    with TestClient(app_with(monkeypatch, tmp_path, doc(row("pp-a"), row("pp-b"))), client=("127.0.0.1", 50000)) as local:
        body = local.get("/internal/status").json()
    assert body["layers"]["practice_places"] == 2 and body["files"]["practice_places_file"] == "pp.json"


@pytest.mark.parametrize("text", ['{"rows": [', json.dumps(doc(row("pp-a"), version=9))])
def test_a_broken_layer_file_stops_the_server(monkeypatch, tmp_path, text):
    with pytest.raises(ValueError):
        with TestClient(app_with(monkeypatch, tmp_path, text)):
            pass


def test_there_is_no_practice_places_endpoint(monkeypatch, tmp_path):
    with TestClient(app_with(monkeypatch, tmp_path, doc(row("pp-a")))) as client:
        resp = client.get("/v1/practice-places?lat=35.0&lon=129.0")
    assert resp.status_code == 404 and resp.json()["error"]["code"] != "NO_PLACE"
