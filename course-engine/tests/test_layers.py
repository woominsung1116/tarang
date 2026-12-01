"""선택 레이어·스위치의 단일 출처(server.LAYERS 표, engine.Layers·Features).

표 하나에서 설정 검증·읽기·크기·기동 로그·/internal/status를 만든다. 배포 설정(compose·.env.example)이 표와 맞는지, 호스트
환경변수(TARANG_*)와 컨테이너 환경변수(TARAANG_*)의 대응도 여기서 고정한다. 목표 코스·경로 분해도 순환 코스와 같은 묶음을 받는다.
"""

import asyncio
import json
import logging
import re
from dataclasses import fields
from pathlib import Path

import httpx
import pytest
from conftest import make_gh_path
from fastapi.testclient import TestClient

from tarang_course import engine, server
from tarang_course.engine import Features, Layers
from tarang_course.facilities import PathHit, PointLayer
from tarang_course.geo import SignalIndex
from tarang_course.graphhopper import GraphHopperClient
from tarang_course.server import LAYERS, SWITCHES, ServerLayers, Settings, create_app

DEPLOY = Path(__file__).resolve().parents[1] / "deploy"
COMPOSE_LINE = re.compile(r"^\s+(TARAANG_[A-Z0-9_]+):\s*(.*?)\s*$")


def ok_handler(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/health":
        return httpx.Response(200, text="OK")
    return httpx.Response(200, json={"paths": [make_gh_path([0, -2, 0, 0, -2, 0, 0], distance=900)]})


def local_app(**overrides):
    gh = GraphHopperClient("http://gh.test", transport=httpx.MockTransport(ok_handler))
    return create_app(Settings(seeds=2, signals_file=Path("/nonexistent/signals.json"), **overrides), client=gh)


# --- 표 하나가 검증·상태 화면·기동 로그를 만든다 ---


def test_every_layer_setting_is_in_the_table_once():
    settings = [spec.setting for spec in LAYERS]
    assert len(settings) == len(set(settings))
    path_fields = {f.name for f in fields(Settings) if f.name.endswith(("_file", "_dir")) and f.name != "tiles_file"}
    assert set(settings) == path_fields  # 경로 설정은 모두 표에 있다(지도 타일은 레이어가 아니라 파일 전달)
    # 표가 엔진 묶음(Layers)과 서버 전용 묶음(ServerLayers)의 모든 칸을 채우고, 두 묶음의 칸 이름은 겹치지 않는다
    engine_slots, server_slots = {f.name for f in fields(Layers)}, {f.name for f in fields(ServerLayers)}
    assert not engine_slots & server_slots
    assert {spec.into for spec in LAYERS} == engine_slots | server_slots


@pytest.mark.parametrize("spec", [s for s in LAYERS if s.optional], ids=lambda s: s.setting)
def test_optional_layers_outside_the_data_folder_fail_at_startup(spec):
    with pytest.raises(ValueError, match=f"TARAANG_{spec.setting.upper()}"):
        Settings(**{spec.setting: "/etc/passwd"})


def test_switch_table_is_the_single_source_of_switches():
    """SWITCHES 표(Settings 이름, Features 칸, 기본값, 필요한 레이어)가 features_of·LayerSpec.required_by·상태 화면을 만든다."""
    from tarang_course.server import features_of, switch_values

    names = [s.setting for s in SWITCHES]
    assert len(names) == len(set(names))
    defaults = {f.name: f.default for f in fields(Settings)}
    assert {s.setting: s.default for s in SWITCHES} == {n: defaults[n] for n in names}  # 표의 기본값 = Settings 기본값
    assert {s.feature for s in SWITCHES if s.feature} == {f.name for f in fields(Features)}  # 엔진 스위치는 모두 표에 있다
    layers = {spec.setting for spec in LAYERS}
    assert all(s.layer in layers for s in SWITCHES if s.layer)
    for spec in LAYERS:
        assert spec.required_by == tuple(s.setting for s in SWITCHES if s.layer == spec.setting)
    assert set(switch_values(Settings())) == set(names)
    # 켠 값이 같은 이름의 Features 칸으로 간다
    on = Settings(nav_follow="off", compose_levels="1", left_penalty_s=30.0, speed_limits=False, multi_lane_practice=True)
    assert features_of(on) == Features(nav_follow=False, compose_levels=frozenset({1}), left_penalty_s=30.0, speed_limits=False,
                                       multi_lane_practice=True)  # fmt: skip


def test_switches_that_need_a_layer_fail_without_it():
    needs = {switch: spec.setting for spec in LAYERS for switch in spec.required_by}
    assert needs == {"facility_ranking": "facilities_dir", "roundabout_practice": "facilities_dir", "practice_zones": "practice_zones_file"}
    for switch, setting in needs.items():
        with pytest.raises(ValueError, match=f"TARAANG_{setting.upper()}"):
            Settings(**{switch: True})


def test_internal_status_shows_every_layer_file_and_every_switch(caplog):
    with caplog.at_level(logging.INFO, logger="tarang_course"):
        with TestClient(local_app(), client=("127.0.0.1", 50000)) as local:
            body = local.get("/internal/status").json()
    assert set(body) == {"layers", "files", "settings", "warm"}
    assert set(body["files"]) == {spec.setting for spec in LAYERS}
    for name in ("speed_roads_file", "zone_boundaries_file", "facilities_dir", "turns_file", "practice_places_file"):
        assert body["files"][name] == ""  # 기본은 끔
    assert set(body["layers"]) == {spec.size_key for spec in LAYERS if spec.size_key}
    assert {"facility_ranking", "speed_limits", "nav_follow", "compose_levels", "left_penalty_s", "narrow_road_rules"} <= set(body["settings"])
    # 기동 로그는 같은 표에서 같은 값을 남긴다(둘이 어긋나지 않게)
    (startup,) = [r for r in caplog.records if r.getMessage() == "startup"]
    logged = startup.fields
    assert {k: logged[k] for k in body["layers"]} == body["layers"]
    assert {k: logged[k] for k in body["settings"]} == body["settings"]
    assert {k: logged[k] for k in body["files"]} == body["files"]


def test_status_reports_the_file_names_it_was_given(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "DATA_DIR", tmp_path)
    (tmp_path / "facilities").mkdir()
    for name in ("speed_bumps", "cameras", "crossings"):
        (tmp_path / "facilities" / f"{name}.json").write_text(json.dumps({"fields": ["lat", "lon"], "rows": [[35.0, 129.0]]}))
    app = local_app(facilities_dir=str(tmp_path / "facilities"), facility_ranking=True)
    with TestClient(app, client=("127.0.0.1", 50000)) as local:
        body = local.get("/internal/status").json()
    assert body["files"]["facilities_dir"] == "facilities" and body["layers"]["facilities"] == 3
    assert body["settings"]["facility_ranking"] is True


# --- 배포 설정이 표와 맞는다 ---


def compose_environment() -> dict[str, str]:
    """compose.base.yaml의 코스 서버 environment: TARAANG_* → 값(그대로의 문자열)."""
    out = {}
    for line in (DEPLOY / "compose.base.yaml").read_text().splitlines():
        m = COMPOSE_LINE.match(line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


def test_compose_maps_each_host_variable_to_the_container_variable_of_the_same_name():
    """호스트 .env는 TARANG_*, 컨테이너(서버 Settings)는 TARAANG_*. 이름 뒤쪽은 같아야 한다(TARANG_X → TARAANG_X)."""
    env = compose_environment()
    settings = {f"TARAANG_{f.name.upper()}" for f in fields(Settings)}
    assert env and set(env) <= settings  # 서버가 모르는 이름을 넘기지 않는다
    for name, value in env.items():
        m = re.fullmatch(r"\$\{(TARANG_[A-Z0-9_]+):-(.*)\}", value)
        if m is None:
            assert name == "TARAANG_GH_URL"  # compose 안에서 고정한 값(내부망 주소)
            continue
        assert m.group(1) == "TARANG_" + name.removeprefix("TARAANG_")


def test_every_optional_layer_and_switch_is_passed_through_compose_and_documented():
    env = compose_environment()
    example = (DEPLOY / ".env.example").read_text()
    switches = [s.setting for s in SWITCHES if s.deploy]
    assert {s.setting for s in SWITCHES if s.layer} <= set(switches)  # 레이어가 있어야 하는 스위치는 모두 배포로 넘긴다
    assert "multi_lane_practice" in switches
    for name in [spec.setting for spec in LAYERS if spec.optional] + switches:
        key = name.upper()
        assert f"TARAANG_{key}" in env, key
        default = re.fullmatch(r"\$\{TARANG_[A-Z0-9_]+:-(.*)\}", env[f"TARAANG_{key}"]).group(1)
        assert default in ("", "0"), key  # 기본은 끔
        assert re.search(rf"^# TARANG_{key}=", example, re.M), key  # .env.example에 켜는 예가 있다


# --- 목표 코스·경로 분해도 같은 묶음(Layers·Features)을 받는다 ---


class GoalClient:
    def __init__(self, path):
        self.path = path

    async def route(self, points, custom_model=None, pass_through=False):
        return self.path


GOAL = make_gh_path([0, -2, 0, 0, -2, 0, 0], distance=900)
ORIGIN, DEST = (35.0, 129.0), (35.0072, 129.0)


class Store:
    def __init__(self, **layers):
        self.layers = {name: PointLayer(rows) for name, rows in layers.items()}

    def layer(self, name):
        return self.layers.get(name, PointLayer([]))


def goal(layers: Layers, features: Features = Features()) -> dict:
    return asyncio.run(engine.goal_course(GoalClient(GOAL), layers, ORIGIN, DEST, features=features))


def test_goal_course_carries_facilities_when_the_layer_is_on():
    store = Store(speed_bumps=[{"lat": 35.0009, "lon": 129.0}])
    (c,) = goal(Layers(SignalIndex([]), facilities=store))["courses"]
    along = [x["alongM"] for x in c["facilities"]["speedBumps"]]
    assert along[0] == 100 and len(along) == 2  # 가짜 경로는 같은 길로 돌아와 두 번 지난다(진행 거리는 줄이기 전 경로 기준)
    (off,) = goal(Layers(SignalIndex([])))["courses"]
    assert "facilities" not in off


def test_goal_course_is_given_even_with_a_verified_prohibited_turn():
    """목표 경로는 사용자가 고른 실제 길 하나라 다른 경로가 없다. 금지 회전으로 거절(404)하면 앱은 "조건에 맞는 연습 코스를 찾지
    못했어요"라는 맞지 않는 문장을 보이므로, 운영 코드(b6f0b00)처럼 거절하지 않는다. 목표 전용 안내는 앱 계약과 함께 따로 정한다."""

    class Rules:
        def violations(self, path):
            return [PathHit({"confidence": "VERIFIED"}, 200.0, 0.0)]

    assert goal(Layers(SignalIndex([]), turn_rules=Rules()))["courses"]


def test_goal_course_and_route_skills_get_the_same_layers_as_courses_in_the_server(monkeypatch):
    seen = {}

    async def fake_goal(client, layers, origin, destination, nav_deadline=None, now=None, features=Features()):
        seen["goal"] = (layers, features)
        raise engine.NoCourse("stop")

    async def fake_skills(client, layers, origin, destination):
        seen["skills"] = layers
        raise engine.NoCourse("stop")

    async def fake_plan(client, layers, lat, lon, level, count, seeds, **kw):
        seen["plan"] = (layers, kw["features"])
        raise engine.NoCourse("stop")

    monkeypatch.setattr(engine, "goal_course", fake_goal)
    monkeypatch.setattr(engine, "route_skills", fake_skills)
    monkeypatch.setattr(engine, "plan", fake_plan)
    with TestClient(local_app()) as client:
        client.get("/v1/goal-course?fromLat=35.231&fromLon=129.084&toLat=35.221&toLon=129.087")
        client.get("/v1/route-skills?fromLat=35.231&fromLon=129.084&toLat=35.221&toLon=129.087")
        client.get("/v1/courses?lat=35.231&lon=129.084&level=1")
    assert seen["goal"][0] is seen["skills"] is seen["plan"][0]
    assert seen["goal"][1] == seen["plan"][1]


def test_every_engine_switch_is_a_setting_of_the_same_name():
    """engine.Features의 칸마다 같은 이름의 Settings 필드가 있다(server.features_of·상태 화면이 이름으로 잇는다)."""
    from tarang_course.server import features_of

    names = {f.name for f in fields(Settings)}
    assert all(f.name in names for f in fields(Features))
    assert features_of(Settings()) == Features()  # 서버 기본값 = 엔진 기본값


def test_a_switch_that_needs_a_layer_file_fails_without_rows(monkeypatch, tmp_path):
    """소형 회전교차로 스위치는 시설 폴더의 roundabouts.json을 쓴다. 폴더만 있고 그 파일이 없거나 0행이면 조용히 아무 일도 하지 않으므로
    기동에 실패한다(Switch.files)."""
    monkeypatch.setattr(server, "DATA_DIR", tmp_path)
    (tmp_path / "fac").mkdir()
    assert dict((s.setting, s.files) for s in SWITCHES)["roundabout_practice"] == ("roundabouts.json",)
    with pytest.raises(ValueError, match="roundabouts.json"):
        with TestClient(local_app(facilities_dir=str(tmp_path / "fac"), roundabout_practice=True)):
            pass
    (tmp_path / "fac" / "roundabouts.json").write_text(json.dumps({"fields": ["lat", "lon", "kind", "radiusM"], "rows": []}))
    with pytest.raises(ValueError, match="roundabouts.json"):
        with TestClient(local_app(facilities_dir=str(tmp_path / "fac"), roundabout_practice=True)):
            pass
    (tmp_path / "fac" / "roundabouts.json").write_text(json.dumps({"fields": ["lat", "lon", "kind", "radiusM"], "rows": [[35.0, 129.0, "roundabout", 15]]}))
    with TestClient(local_app(facilities_dir=str(tmp_path / "fac"), roundabout_practice=True)):
        pass
