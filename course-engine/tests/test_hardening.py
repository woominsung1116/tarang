"""보안·구조 점검 반영: 구성 계산이 이벤트 루프를 막지 않고 마감을 지킨다, /healthz는 상태만, 데우기 상한, 설정 검증."""

import asyncio
import json
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from test_composer import FakeGH, grid, pt
from test_server import URL, make_client, ok_handler

from tarang_course import engine
from tarang_course.geo import SignalIndex
from tarang_course.graphhopper import GraphHopperClient
from tarang_course.roads import RoadLayer
from tarang_course.server import DATA_DIR, Settings, create_app

# --- M2: 구성 계산(동기 CPU)이 이벤트 루프를 막지 않는다 ---


def test_composition_does_not_block_the_event_loop(monkeypatch):
    """순환 구성(동기 계산)이 0.3초 걸려도 그동안 이벤트 루프는 다른 일을 한다(/healthz·/tiles가 밀리지 않는다)."""
    real = engine.compose_nav_loops

    def slow(*args, **kwargs):
        time.sleep(0.3)
        return real(*args, **kwargs)

    monkeypatch.setattr(engine, "compose_nav_loops", slow)
    gaps = []

    async def go():
        lat, lon = pt(10, 10)
        done = asyncio.Event()

        async def ticker():
            last = time.perf_counter()
            while not done.is_set():
                await asyncio.sleep(0.01)
                now = time.perf_counter()
                gaps.append(now - last)
                last = now

        tick = asyncio.create_task(ticker())
        await engine.plan(FakeGH(), engine.Layers(roads=RoadLayer(grid())), lat, lon, 1, 1, seeds=4)
        done.set()
        await tick

    asyncio.run(go())
    assert max(gaps) < 0.15, max(gaps)


@pytest.mark.parametrize("which", ["goal", "skills"])
def test_goal_route_analysis_runs_off_the_event_loop(monkeypatch, which):
    """목표 경로 분석·제한속도 계산(동기 CPU, 도로 타일 잠금)이 0.3초씩 걸려도 이벤트 루프는 다른 일을 하고(/healthz가 밀리지
    않는다), 그 계산은 계산 스레드에서 돈다(TiledRoadLayer._lock을 이벤트 루프 스레드가 잡지 않는다)."""
    import threading

    from test_engine import DEST, NOW, ORIGIN, GoalClient, one_way

    threads = []

    def slowed(real):
        def run(*args, **kwargs):
            threads.append(threading.current_thread().name)
            time.sleep(0.3)
            return real(*args, **kwargs)

        return run

    monkeypatch.setattr(engine, "analyze", slowed(engine.analyze))
    monkeypatch.setattr(engine, "speed_limits", slowed(engine.speed_limits))
    gaps = []

    async def go():
        done = asyncio.Event()

        async def ticker():
            last = time.perf_counter()
            while not done.is_set():
                await asyncio.sleep(0.01)
                now = time.perf_counter()
                gaps.append(now - last)
                last = now

        tick = asyncio.create_task(ticker())
        client = GoalClient(one_way([0, -2, 0, 0, -2, 0, 0]))
        if which == "goal":
            await engine.goal_course(client, engine.Layers(), ORIGIN, DEST, now=NOW)
        else:
            await engine.route_skills(client, engine.Layers(), ORIGIN, DEST)
        done.set()
        await tick

    asyncio.run(go())
    assert threads and all(t.startswith("tarang-cpu") for t in threads), threads
    assert max(gaps) < 0.15, max(gaps)


def test_composition_is_skipped_once_the_deadline_has_passed(monkeypatch):
    """내비 확인 마감(nav_deadline)이 이미 지났으면 구성을 시작하지 않는다(마감 뒤에 계산을 붙잡지 않는다)."""
    called = []
    monkeypatch.setattr(engine, "compose_nav_loops", lambda *a, **k: called.append(1) or [])
    monkeypatch.setattr(engine, "compose_loops", lambda *a, **k: called.append(1) or [])

    async def go():
        lat, lon = pt(10, 10)
        past = asyncio.get_running_loop().time() - 1
        return await engine._composed(FakeGH(), SignalIndex([]), None, RoadLayer(grid()), engine.LEVELS[1], lat, lon, deadline=past)

    out, stats = asyncio.run(go())
    assert out == [] and not called and stats["routes"] == 0 and stats["skipped"] == 1


# --- L1: /healthz는 상태만, 레이어 크기는 루프백 전용 경로로 ---


def test_healthz_tells_only_status_and_internal_status_is_loopback_only():
    client, _ = make_client(ok_handler)
    with client:
        assert client.get("/healthz").json() == {"status": "ok", "graphhopper": "ok"}
        assert client.get("/internal/status").status_code == 404  # 시험 클라이언트는 루프백이 아니다
    gh = GraphHopperClient("http://gh.test", transport=httpx.MockTransport(ok_handler))
    app = create_app(Settings(seeds=4, signals_file=Path("/nonexistent/signals.json")), client=gh)
    with TestClient(app, client=("127.0.0.1", 50000)) as local:
        body = local.get("/internal/status").json()
        assert set(body) == {"layers", "files", "warm", "settings"} and body["warm"] is True
        assert set(body["layers"]) == {
            "signals", "zones", "road_ways", "turn_rules", "facilities", "speed_road_ways", "zone_boundaries", "practice_places",
            "practice_zone_cells",
        }  # fmt: skip
        assert body["layers"]["zone_boundaries"] == 0  # 기본은 꺼짐
        assert all(isinstance(v, int) for v in body["layers"].values())
        # 프록시를 거쳐 온 요청(접속자 IP 헤더가 있다)은 루프백에서 왔어도 내부 요청이 아니다
        assert local.get("/internal/status", headers={"X-Real-IP": "203.0.113.9"}).status_code == 404


# --- L2: 데우기 지점 수 상한 ---


def test_warmup_points_are_capped():
    Settings(warmup=";".join(["35.231,129.084"] * 8))
    with pytest.raises(ValueError):
        Settings(warmup=";".join(["35.231,129.084"] * 9))


# --- L3: 설정 검증 ---


@pytest.mark.parametrize(
    "bad",
    [
        {"compose_levels": "1,9"}, {"compose_levels": "x"}, {"left_penalty_s": -1.0}, {"left_penalty_s": float("inf")},
        {"left_penalty_s": 601.0}, {"turns_file": "/etc/passwd"}, {"extra_signals_file": "../outside.json"},
        {"facilities_dir": "/tmp"}, {"crossroad_signals_file": "../outside.json"}, {"zone_boundaries_file": "/etc/passwd"},
    ],
)  # fmt: skip
def test_bad_settings_fail_at_startup(bad):
    with pytest.raises(ValueError):
        Settings(**bad)


def test_engine_settings_come_from_settings_not_module_environment():
    s = Settings.from_env({"TARAANG_COMPOSE_LEVELS": "1", "TARAANG_LEFT_PENALTY_S": "20", "TARAANG_NARROW_ROAD_RULES": "1"})
    assert s.compose_levels == "1" and s.left_penalty_s == 20.0 and s.narrow_road_rules is True
    assert Settings().compose_levels == "1,2,3" and Settings().left_penalty_s == 0.0 and Settings().narrow_road_rules is False
    assert Settings.from_env({"TARAANG_COMPOSE_LEVELS": ""}).compose_levels == ""  # 빈 값: 구성 끔


@pytest.mark.parametrize(
    "name",
    ["turns_file", "extra_signals_file", "crossroad_signals_file", "facilities_dir", "speed_roads_file", "zone_boundaries_file",
     "practice_places_file"],  # fmt: skip
)
def test_a_layer_that_was_asked_for_but_is_missing_stops_the_server(name):
    """지정한 레이어 파일이 없으면 조용히 끄지 않고 기동에 실패한다(운영에서 꺼진 채 도는 것을 놓치지 않게)."""
    gh = GraphHopperClient("http://gh.test", transport=httpx.MockTransport(ok_handler))
    settings = Settings(seeds=4, signals_file=Path("/nonexistent/signals.json"), **{name: str(DATA_DIR / "no-such-layer-here")})
    with pytest.raises(FileNotFoundError):
        with TestClient(create_app(settings, client=gh)):
            pass


BOUNDARY_FEATURE = {
    "type": "Feature",
    "properties": {"zoneKind": "child", "speedLimitKmh": None, "zoneId": "z1", "source": "fixture"},
    "geometry": {"type": "Polygon", "coordinates": [[[129.083, 35.230], [129.085, 35.230], [129.085, 35.232], [129.083, 35.232], [129.083, 35.230]]]},
}


def boundary_app(monkeypatch, tmp_path, text: str):
    """데이터 폴더를 tmp_path로 바꿔(실제 data/는 건드리지 않는다) 그 안의 경계 파일을 켠 앱."""
    from tarang_course import server

    monkeypatch.setattr(server, "DATA_DIR", tmp_path)
    (tmp_path / "zone_boundaries.geojson").write_text(text)
    gh = GraphHopperClient("http://gh.test", transport=httpx.MockTransport(ok_handler))
    settings = Settings(seeds=4, signals_file=Path("/nonexistent/signals.json"), zone_boundaries_file=str(tmp_path / "zone_boundaries.geojson"))
    return create_app(settings, client=gh)


def test_zone_boundary_layer_loads_and_shows_in_internal_status(monkeypatch, tmp_path):
    from tarang_course.zone_boundaries import BoundedZoneLayer

    app = boundary_app(monkeypatch, tmp_path, json.dumps({"type": "FeatureCollection", "features": [BOUNDARY_FEATURE]}))
    with TestClient(app, client=("127.0.0.1", 50000)) as local:
        assert local.get("/internal/status").json()["layers"]["zone_boundaries"] == 1
        assert isinstance(app.state.layers.zones, BoundedZoneLayer)


def test_a_broken_zone_boundary_file_stops_the_server(monkeypatch, tmp_path):
    app = boundary_app(monkeypatch, tmp_path, '{"type": "FeatureCollection", "features": [')
    with pytest.raises(ValueError):
        with TestClient(app):
            pass


def test_courses_still_work_with_default_settings():
    client, _ = make_client(ok_handler)
    with client:
        assert client.get(URL).status_code == 200


def test_warmup_waits_while_a_real_request_is_being_built():
    """데우기는 실제 코스 요청이 만들어지는 동안 기다린다(양보)."""
    from tarang_course import server

    client, calls = make_client(ok_handler, warmup="35.231,129.084")
    with client:
        client.app.state.inflight["someone"] = object()  # 실제 요청이 도는 중
        time.sleep(3 * server.WARMUP_YIELD_S)
        client.get("/healthz")
        busy = calls["route"]
        client.app.state.inflight.clear()
        deadline = time.monotonic() + 5
        while not client.app.state.warm and time.monotonic() < deadline:
            client.get("/healthz")
            time.sleep(0.02)
        assert client.app.state.warm is True and calls["route"] > busy
        assert busy <= 4  # 기다리는 동안에는 많아야 이미 시작한 한 건(seed 4)뿐


def test_warmup_builds_plans_with_the_same_engine_arguments_as_real_requests(monkeypatch):
    """데우기는 실제 요청과 같은 인자(시설·제한속도 레이어 포함)로 만든다. 다르면 데우기가 실제 요청이 읽을 타일을 데우지 못한다."""
    real = engine.plan
    seen = []

    async def recording(client, layers, *args, **kwargs):
        seen.append((layers, kwargs["features"]))
        return await real(client, layers, *args, **kwargs)

    monkeypatch.setattr(engine, "plan", recording)
    client, _ = make_client(ok_handler, warmup="35.231,129.084", speed_limits=False)
    with client:
        deadline = time.monotonic() + 5
        while not client.app.state.warm and time.monotonic() < deadline:
            time.sleep(0.02)
        warm = list(seen)
        assert warm and client.get(URL).status_code == 200
    request = seen[len(warm)]
    # 같은 레이어 묶음(같은 객체)과 같은 스위치
    assert all(w[0] is request[0] and w[1] == request[1] for w in warm), (warm[0], request)
    assert request[0] is client.app.state.layers and request[1].speed_limits is False


def test_nav_prediction_of_a_path_without_waypoint_candidates_is_none():
    """경유지 후보를 만들 수 없는 경로(길이 0)는 예측 없음(None)이다. 빈 목록의 max로 죽지 않는다."""
    from conftest import make_gh_path

    a = engine.analyze(make_gh_path([2, 2], distance=1500), SignalIndex([]))
    import dataclasses

    flat = dataclasses.replace(a, path=[a.path[0], a.path[0]], maneuvers=[])
    net = engine.nav_net(RoadLayer(grid()), *pt(10, 10), 1500)
    assert engine.nav_prediction(net, tuple(pt(10, 10)), flat) is None


def test_late_composition_keeps_one_check_budget_for_the_whole_request(monkeypatch):
    """늦은 구성 뒤 다시 고를 때 확인 상한(check_factor × count)이 새로 시작하지 않는다: 앞에서 쓴 만큼 뺀다."""
    from test_nav_choice import SPEC, cand

    seen = []

    async def fake_nav(client, lat, lon, a, deadline=None, destination=None, predicted=None, via=None):
        seen.append(a.distance_m)
        return [[lat, lon], [lat, lon]], 0.5

    monkeypatch.setattr(engine, "nav_waypoints", fake_nav)
    cands = [cand(i, [2] * (i % 4 + 1) + [-98], 1500 + 10 * i) for i in range(8)]  # 모두 위반 + 내비 미달
    asyncio.run(engine.choose_navigable(None, SPEC, cands, 1, 35.0, 129.0, frozenset(), check_factor=3, spent=2))
    assert len(seen) == 1  # 상한 3 가운데 2를 이미 썼다
