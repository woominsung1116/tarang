"""1단계 연습 장소 추천(tarang_course/places.py, GET /v1/practice-places). 계약: tarang-android/ARCHITECTURE.md 4.4.

레이어 파일은 tmp 데이터 폴더에 손으로 쓰고, GraphHopper는 가짜(경로 sign 목록)로 둔다.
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


class FakeGH:
    """목적지 위도마다 정한 sign 목록으로 경로를 준다. 기본은 우회전 두 번(1단계 조건 충족)."""

    def __init__(self, signs_by_lat=None, fail=None):
        self.signs_by_lat, self.fail, self.calls = signs_by_lat or {}, fail or {}, []

    async def route(self, points, custom_model=None, pass_through=False):
        target = round(points[-1][0], 6)
        self.calls.append((target, custom_model))
        if target in self.fail:
            raise self.fail[target]
        return make_gh_path(self.signs_by_lat.get(target, [2, 2]), distance=1200)


def recommend(st, client=None, limit=3, now=TUESDAY_2PM, layers=None, **kw) -> dict:
    return asyncio.run(places.recommend(client or FakeGH(), layers or Layers(SignalIndex([])), st, *ORIGIN, now=now, **kw)).body(limit)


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


# --- 고르는 순서 ---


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
    body = recommend(st, limit=5)
    # 1km 안 구간(운영 중 → 무료 → 면수 순: 면수 모름·무료, 유료, 운영 모름, 닫힘) → 3km 안 구간
    assert [p["id"] for p in body["places"]] == ["pp-free-nocap", "pp-paid", "pp-unknown", "pp-closed", "pp-free-big"]
    every = recommend(st, client=FakeGH(), limit=5, now=TUESDAY_2PM)
    assert "pp-far" not in [p["id"] for p in every["places"]]


def test_places_within_1km_come_before_larger_ones_farther_away():
    """처음 운전하는 사람을 먼 큰 곳으로 보내지 않는다: 1km 안 → 3km 안 구간이 운영 중·무료·면수보다 먼저다(README 3-3)."""
    st = store(
        row("pp-big-far", north_m=2500, capacity=900),
        row("pp-small-near", north_m=900, capacity=120),
        row("pp-paid-near", north_m=300, capacity=500, free=False),
        row("pp-1000", north_m=1000, capacity=110),  # 1km 정각은 가까운 구간
    )
    assert [p["id"] for p in recommend(st, limit=5)["places"]] == ["pp-small-near", "pp-1000", "pp-paid-near", "pp-big-far"]


def test_underground_lots_come_after_surface_lots_and_are_reached_at_their_entrance():
    gh = FakeGH()
    st = store(row("pp-under", north_m=50, kind="underground_lot", entrance=(lat_of(80), 129.0)), row("pp-flat", north_m=900))
    body = recommend(st, client=gh)
    assert [p["kind"] for p in body["places"]] == ["surface_lot", "underground_lot"]
    under = body["places"][1]
    assert under["entrance"] == {"lat": lat_of(80), "lon": 129.0}
    assert lat_of(80) in [target for target, _ in gh.calls]  # 접근 경로는 입구까지


def test_response_shape_matches_the_contract():
    body = recommend(store(row("pp-a", north_m=850, name="연산공영주차장", hours="평일 09:00-18:00", schedule=[["09:00", "18:00"], "closed", "closed"])))
    assert body["origin"] == {"lat": 35.0, "lon": 129.0}
    (p,) = body["places"]
    assert list(p) == ["id", "name", "kind", "lat", "lon", "entrance", "capacity", "free", "openNow", "hours", "distanceM", "approach"]
    assert p["entrance"] is None and p["openNow"] is True and p["hours"] == "평일 09:00-18:00"
    assert p["distanceM"] == 850
    assert p["approach"] == {"distanceM": 1200, "levelOk": True, "warnings": []}
    assert body["attributions"] == ["공공데이터포털(data.go.kr) 전국주차장정보표준데이터", "© OpenStreetMap contributors (ODbL)"]


def test_osm_only_places_carry_only_the_osm_attribution():
    body = recommend(store(row("pp-a", sources=("osm",))))
    assert body["attributions"] == ["© OpenStreetMap contributors (ODbL)"]


def test_no_place_within_3km_is_no_place():
    with pytest.raises(places.NoPlace):
        recommend(store(row("pp-far", north_m=3500)))


# --- 접근 경로 검사(1단계 조건) ---


def test_approaches_with_level_1_violations_go_to_the_back_with_user_warnings():
    # 첫 후보로 가는 길에 신호 정보 없는 좌회전(1단계 0회)과 유턴이 있다
    gh = FakeGH({lat_of(100): [-2, -98]})
    st = store(row("pp-a", north_m=100, capacity=900), row("pp-b", north_m=200, capacity=500))
    body = recommend(st, client=gh)
    assert [p["id"] for p in body["places"]] == ["pp-b", "pp-a"]
    bad = body["places"][1]["approach"]
    assert bad["levelOk"] is False
    assert bad["warnings"] == [places.APPROACH_WARNING]  # 위반이 몇 가지든 한 줄
    assert body["places"][0]["approach"]["warnings"] == []
    assert gh.calls[0][1]["priority"][0]["multiply_by"] == "0"  # 1단계 맞춤 모델(고속도로·자동차전용도로 차단)


def test_the_approach_warning_follows_the_user_sentence_rules():
    w = places.APPROACH_WARNING
    assert w.endswith("요") and len(w) <= 40 and "1단계" not in w and "조건" not in w  # 쉬운 말 한 문장, 엔진 사정은 쓰지 않는다


def test_violations_the_driver_does_not_need_to_hear_leave_no_warning():
    """신호 좌회전이 1단계 상한(2곳)보다 많은 것은 엔진 사정이라 levelOk만 false다(4.1 warnings 규칙과 같다)."""

    class Signals(FakeGH):
        async def route(self, points, custom_model=None, pass_through=False):
            self.calls.append((round(points[-1][0], 6), custom_model))
            return make_gh_path([-2, -2, -2], distance=1200)

    path = make_gh_path([-2, -2, -2], distance=1200)
    lights = SignalIndex([[lat, lon] for lon, lat in path["points"]["coordinates"]])
    body = recommend(store(row("pp-a")), client=Signals(), layers=Layers(lights))
    assert body["places"][0]["approach"]["levelOk"] is False and body["places"][0]["approach"]["warnings"] == []


def test_no_route_or_a_prohibited_turn_is_a_violation_not_a_pass():
    """접근 상태는 통과·위반·검사 불가 셋이다. 경로 없음·확인된 금지 회전은 1단계로 갈 길이 없다는 뜻이라 위반(levelOk false, 경고 한 줄,
    거리 null)이고 통과한 곳보다 뒤로 간다. 결정적인 결과라 캐시한다(complete)."""
    gh = FakeGH(fail={lat_of(100): RouteNotFound("none")})
    st = store(row("pp-a", north_m=100, capacity=900), row("pp-b", north_m=200, capacity=800))
    result = asyncio.run(places.recommend(gh, Layers(SignalIndex([])), st, *ORIGIN, now=TUESDAY_2PM))
    body = result.body(3)
    assert [p["id"] for p in body["places"]] == ["pp-b", "pp-a"]
    assert body["places"][1]["approach"] == {"distanceM": None, "levelOk": False, "warnings": [places.APPROACH_UNKNOWN_WARNING]}
    assert result.complete is True

    class Rules:
        def violations(self, path):
            return [PathHit({"confidence": "VERIFIED"}, 200.0, 0.0)]

    banned = recommend(store(row("pp-a")), layers=Layers(SignalIndex([]), turn_rules=Rules()))
    assert banned["places"][0]["approach"] == {"distanceM": None, "levelOk": False, "warnings": [places.APPROACH_UNKNOWN_WARNING]}


def test_a_temporary_failure_ranks_after_a_pass():
    """경로 엔진 마감·무응답(일시 실패)은 null(검사 불가)이고 통과한 곳보다 뒤로 간다. 그 결과는 캐시하지 않는다."""
    gh = FakeGH(fail={lat_of(100): UpstreamUnavailable("down")})
    st = store(row("pp-a", north_m=100, capacity=900), row("pp-b", north_m=200, capacity=800))
    result = asyncio.run(places.recommend(gh, Layers(SignalIndex([])), st, *ORIGIN, now=TUESDAY_2PM))
    assert [(p["id"], p["approach"] is None) for p in result.body(3)["places"]] == [("pp-b", False), ("pp-a", True)]
    assert result.complete is False


def test_approach_shares_the_course_route_model_left_penalty_and_prohibited_turns():
    gh = FakeGH()
    recommend(store(row("pp-a")), client=gh, features=Features(left_penalty_s=30.0))
    assert gh.calls[0][1] == engine.level_route_model(levels.LEVELS[1], Layers(), Features(left_penalty_s=30.0)).custom_model
    assert gh.calls[0][1]["turn_penalty"] == [{"if": "change_angle < -25", "add": "30.0"}]

    class Rules:
        def violations(self, path):
            return [PathHit({"confidence": "VERIFIED"}, 200.0, 0.0)]

    banned = recommend(store(row("pp-a")), layers=Layers(SignalIndex([]), turn_rules=Rules()))
    assert banned["places"][0]["approach"]["levelOk"] is False  # 확인된 금지 회전을 하는 경로는 통과가 아니다


def test_only_the_first_two_candidates_are_checked():
    """가는 길은 내비로, 도착 후 연습(README 3-3): 접근 검사는 앞 2곳만(응답당 GraphHopper 요청 2개)."""
    gh = FakeGH()
    st = store(*(row(f"pp-{i}", north_m=100 * (i + 1), capacity=1000 - i) for i in range(7)))
    body = recommend(st, client=gh, limit=5)
    assert places.APPROACH_CHECKS == 2 and len(gh.calls) == 2
    assert [p["approach"] is not None for p in body["places"]] == [True, True, False, False, False]


def test_unchecked_places_do_not_jump_ahead_of_checked_ones():
    """검사한 앞 2곳의 접근이 모두 위반이어도 검사하지 않은 3위 이하를 앞세우지 않는다(모르는 접근이 아는 접근보다 낫다는 근거가 없다)."""
    gh = FakeGH({lat_of(100 * (i + 1)): [-98] for i in range(2)})
    st = store(*(row(f"pp-{i}", north_m=100 * (i + 1), capacity=1000 - i) for i in range(7)))
    body = recommend(st, client=gh, limit=5)
    assert [p["id"] for p in body["places"]] == [f"pp-{i}" for i in range(5)]
    assert [p["approach"] and p["approach"]["levelOk"] for p in body["places"]] == [False, False, None, None, None]


def test_an_unchecked_approach_is_null_and_such_a_result_is_not_cached():
    gh = FakeGH(fail={lat_of(100): UpstreamUnavailable("down")})
    st = store(row("pp-a", north_m=100, capacity=900), row("pp-b", north_m=200, capacity=800), row("pp-c", north_m=300, capacity=700))
    result = asyncio.run(places.recommend(gh, Layers(SignalIndex([])), st, *ORIGIN, now=TUESDAY_2PM))
    assert [p["approach"] is None for p in result.body(3)["places"]] == [False, True, True]  # 통과 → 검사 불가 → 검사 안 함
    assert result.complete is False  # 경로 엔진이 답하지 않은 결과는 캐시하지 않는다


def test_when_every_checked_approach_finds_the_route_engine_down_the_request_fails():
    """검사한 접근이 모두 UpstreamUnavailable이면 예외를 다시 던진다: 서버가 503을 내고 실패를 기억한다(_serve)."""
    gh = FakeGH(fail={lat_of(100): UpstreamUnavailable("down"), lat_of(200): UpstreamUnavailable("down")})
    st = store(row("pp-a", north_m=100, capacity=900), row("pp-b", north_m=200, capacity=800), row("pp-c", north_m=300, capacity=700))
    with pytest.raises(UpstreamUnavailable):
        asyncio.run(places.recommend(gh, Layers(SignalIndex([])), st, *ORIGIN, now=TUESDAY_2PM))


def test_approach_checks_stop_at_the_deadline():
    class Slow(FakeGH):
        async def route(self, points, custom_model=None, pass_through=False):
            await asyncio.sleep(5)

    result = asyncio.run(places.recommend(Slow(), Layers(SignalIndex([])), store(row("pp-a")), *ORIGIN, now=TUESDAY_2PM, approach_timeout_s=0.05))
    assert result.body(3)["places"][0]["approach"] is None and result.complete is False


# --- 서버 ---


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


URL = "/v1/practice-places?lat=35.0001&lon=129.0001"


def test_endpoint_caches_the_top_five_by_rounded_origin_and_cuts_to_limit(monkeypatch, tmp_path):
    calls = []

    def counting(request):
        calls.append(request.url.path)
        return gh_ok(request)

    app = app_with(monkeypatch, tmp_path, doc(row("pp-a"), row("pp-b", 900, sources=("osm",))), counting)
    with TestClient(app) as client:
        resp = client.get(URL)
        assert resp.status_code == 200 and resp.headers["cache-control"] == "no-store"
        body = resp.json()
        assert body["origin"] == {"lat": 35.0, "lon": 129.0} and [p["id"] for p in body["places"]] == ["pp-a", "pp-b"]
        n = len(calls)
        assert client.get("/v1/practice-places?lat=35.00004&lon=129.00004").json() == body and len(calls) == n  # 캐시
        one = client.get(URL + "&limit=1").json()
        assert [p["id"] for p in one["places"]] == ["pp-a"] and len(calls) == n  # limit은 키에 들지 않는다: 같은 결과를 잘라 준다
        assert one["attributions"] == body["attributions"]
        assert client.get("/v1/practice-places?lat=35.001&lon=129.0&limit=5").json()["places"][1]["id"] == "pp-b"


def test_endpoint_keeps_place_answers_at_most_a_minute(monkeypatch, tmp_path):
    """openNow는 시각에 따라 바뀐다: 장소 응답은 코스 캐시 TTL(기본 600초)과 상관없이 60초까지만 캐시한다."""
    import time

    app = app_with(monkeypatch, tmp_path, doc(row("pp-a")))
    with TestClient(app) as client:
        client.get(URL)
        ((expires, _),) = app.state.cache._data.values()
    assert expires - time.monotonic() <= places.CACHE_TTL_S == 60


def test_endpoint_is_503_and_remembers_when_the_route_engine_is_down(monkeypatch, tmp_path):
    calls = []

    def down(request):
        calls.append(request.url.path)
        return httpx.Response(503, text="down")

    with TestClient(app_with(monkeypatch, tmp_path, doc(row("pp-a"), row("pp-b", 900)), down)) as client:
        first = client.get(URL)
        n = len(calls)
        again = client.get(URL)
    assert first.status_code == again.status_code == 503 and first.json()["error"]["code"] == "UPSTREAM_UNAVAILABLE"
    assert n > 0 and len(calls) == n  # 실패를 기억해 다시 두드리지 않는다


@pytest.mark.parametrize(
    "query",
    ["lat=35.0&lon=129.0&limit=0", "lat=35.0&lon=129.0&limit=6", "lat=40.0&lon=129.0", "lat=35.0", "lat=35.0&lon=129.0&level=1",
     "lat=35.0&lon=129.0&lat=35.1", "lat=nan&lon=129.0"],
)  # fmt: skip
def test_bad_input_is_400(monkeypatch, tmp_path, query):
    with TestClient(app_with(monkeypatch, tmp_path, doc(row("pp-a")))) as client:
        resp = client.get(f"/v1/practice-places?{query}")
    assert resp.status_code == 400 and resp.json()["error"]["code"] == "INVALID_ARGUMENT"


def test_no_place_and_layer_off_are_404_no_place(monkeypatch, tmp_path):
    with TestClient(app_with(monkeypatch, tmp_path, doc(row("pp-far", north_m=5000)))) as client:
        resp = client.get(URL)
    assert resp.status_code == 404 and resp.json()["error"]["code"] == "NO_PLACE"
    with TestClient(app_with(monkeypatch, tmp_path, None)) as client:
        resp = client.get(URL)
    assert resp.status_code == 404 and resp.json()["error"]["code"] == "NO_PLACE"


def test_layer_shows_in_internal_status(monkeypatch, tmp_path):
    with TestClient(app_with(monkeypatch, tmp_path, doc(row("pp-a"), row("pp-b"))), client=("127.0.0.1", 50000)) as local:
        body = local.get("/internal/status").json()
    assert body["layers"]["practice_places"] == 2 and body["files"]["practice_places_file"] == "pp.json"


@pytest.mark.parametrize("text", ['{"rows": [', json.dumps(doc(row("pp-a"), version=9))])
def test_a_broken_layer_file_stops_the_server(monkeypatch, tmp_path, text):
    with pytest.raises(ValueError):
        with TestClient(app_with(monkeypatch, tmp_path, text)):
            pass


def test_a_place_request_does_not_take_the_clients_course_slot(monkeypatch, tmp_path):
    """접속자당 동시 생성은 종류별로 센다: 코스 생성이 돌고 있어도 장소 요청은 429가 아니고(앱은 429면 10초 동안 서버를 부르지
    않는다), 장소는 접속자당 1개다(ARCHITECTURE.md 4.2·4.4)."""
    app = app_with(monkeypatch, tmp_path, doc(row("pp-a")))
    with TestClient(app) as client:
        limiter = app.state.limiter
        cid = limiter.client_id("203.0.113.7")
        limiter.active[(cid, "courses")] = 1  # 같은 접속자의 코스 생성이 돌고 있다
        resp = client.get(URL, headers={"X-Real-IP": "203.0.113.7"})
        assert resp.status_code == 200
        limiter.active[(cid, "places")] = 1  # 같은 접속자의 다른 장소 요청이 돌고 있다
        busy = client.get("/v1/practice-places?lat=35.1&lon=129.0", headers={"X-Real-IP": "203.0.113.7"})
        assert busy.status_code == 429
