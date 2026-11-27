"""시설·회전 규칙 레이어 조회(facilities.py). 좌표는 부산대 앞 근처의 작은 가짜 격자다."""

import json
import math

import pytest

from tarang_course.facilities import (
    CAMERAS, CROSSINGS, PARKING, SIGNS, SPEED_BUMPS, FacilityStore, PointLayer, TurnRule, TurnRules, summarize_route,
)

LAT0, LON0 = 35.2300, 129.0800
M_LAT = 1 / 111_320.0
M_LON = 1 / (111_320.0 * math.cos(math.radians(LAT0)))


def at(north_m: float, east_m: float) -> list[float]:
    """기준점에서 북쪽·동쪽으로 몇 m 떨어진 [lat, lon]."""
    return [LAT0 + north_m * M_LAT, LON0 + east_m * M_LON]


def row(north_m: float, east_m: float, **extra) -> dict:
    lat, lon = at(north_m, east_m)
    return {"lat": lat, "lon": lon, **extra}


# 북쪽으로 400m 올라가 (400, 0)에서 우회전해 동쪽으로 300m
PATH = [at(0, 0), at(200, 0), at(400, 0), at(400, 300)]


def test_near_returns_points_within_radius_sorted_by_distance():
    layer = PointLayer([row(0, 30, name="b"), row(0, 10, name="a"), row(0, 80, name="far")])
    got = layer.near(LAT0, LON0, 50)
    assert [r["name"] for r in got] == ["a", "b"]
    assert got[0]["distanceM"] == pytest.approx(10, abs=0.5)


def test_near_on_empty_layer_is_empty():
    assert PointLayer([]).near(LAT0, LON0, 100) == []
    assert PointLayer([]).along(PATH, 20) == []


def test_along_reports_progress_distance_and_side_offset_in_route_order():
    layer = PointLayer([row(400, 150, name="after_turn"), row(100, 8, name="first"), row(250, 40, name="off_route")])
    hits = layer.along(PATH, 15)
    assert [h.row["name"] for h in hits] == ["first", "after_turn"]
    assert hits[0].along_m == pytest.approx(100, abs=1)
    assert hits[0].offset_m == pytest.approx(8, abs=0.5)
    assert hits[1].along_m == pytest.approx(550, abs=1)


def test_along_counts_a_point_passed_twice_on_an_out_and_back_route():
    out_and_back = [at(0, 0), at(300, 0), at(0, 0)]
    hits = PointLayer([row(100, 0)]).along(out_and_back, 15)
    assert [round(h.along_m) for h in hits] == [100, 500]


def test_along_merges_one_pass_that_touches_several_segments():
    dense = [at(n, 0) for n in range(0, 301, 5)]  # 5m 간격 꼭짓점: 한 번 지나는 동안 여러 선분이 반경 안에 든다
    hits = PointLayer([row(150, 5)]).along(dense, 15)
    assert len(hits) == 1
    assert hits[0].along_m == pytest.approx(150, abs=1)


def test_point_layer_loads_fields_rows_file(tmp_path):
    f = tmp_path / "speed_bumps.json"
    lat, lon = at(100, 0)
    f.write_text(json.dumps({"attribution": ["출처"], "stats": {"rows": 1}, "fields": ["lat", "lon", "kind"], "rows": [[lat, lon, "hump"]]}))
    layer = PointLayer.load(f)
    assert len(layer) == 1 and layer.attribution == ["출처"]
    assert layer.near(lat, lon, 5)[0]["kind"] == "hump"


def rule(kind: str, in_bearing: float, out_bearing: float, prohibited: bool | None = None, **extra) -> TurnRule:
    lat, lon = at(400, 0)
    return TurnRule(lat, lon, kind, kind.startswith("no_") if prohibited is None else prohibited, in_bearing, out_bearing,
                    extra.get("source", "osm"), extra.get("estimated", False), extra.get("ref", kind))


def test_no_left_turn_blocks_only_that_approach_and_exit():
    rules = TurnRules([rule("no_left_turn", 0, 270)])  # 북쪽으로 올라와 서쪽으로 좌회전 금지
    lat, lon = at(400, 0)
    assert rules.prohibited(lat, lon, 0, 270).kind == "no_left_turn"
    assert rules.prohibited(lat, lon, 5, 262) is not None  # 방위 오차 허용
    assert rules.prohibited(lat, lon, 0, 90) is None  # 우회전은 금지가 아니다
    assert rules.prohibited(lat, lon, 180, 270) is None  # 다른 방향에서 들어오면 해당 없음
    assert rules.prohibited(*at(400, 200), 0, 270) is None  # 다른 교차로


def test_only_straight_on_blocks_every_other_exit_from_that_approach():
    rules = TurnRules([rule("only_straight_on", 0, 0)])
    lat, lon = at(400, 0)
    assert rules.prohibited(lat, lon, 0, 0) is None
    assert rules.prohibited(lat, lon, 0, 90).kind == "only_straight_on"
    assert rules.prohibited(lat, lon, 90, 180) is None


def test_u_turn_points_are_information_not_prohibition():
    rules = TurnRules([rule("u_turn_allowed", 0, 180, prohibited=False, source="nodelink", estimated=True)])
    lat, lon = at(400, 0)
    assert rules.prohibited(lat, lon, 0, 180) is None
    assert [r.kind for r in rules.u_turn_points(lat, lon, 50)] == ["u_turn_allowed"]
    assert rules.near(lat, lon)[0].as_dict()["confidence"] == "ESTIMATED"


def test_violations_finds_the_prohibited_turn_the_route_makes():
    right = rule("no_right_turn", 0, 90)  # PATH는 (400, 0)에서 북→동 우회전한다
    left = rule("no_left_turn", 0, 270)
    hits = TurnRules([left, right]).violations(PATH)
    assert [h.row["kind"] for h in hits] == ["no_right_turn"]
    assert hits[0].along_m == pytest.approx(400, abs=2)


def test_violations_ignores_rule_for_the_opposite_approach():
    assert TurnRules([rule("no_right_turn", 180, 270)]).violations(PATH) == []


def test_violations_applies_only_rule_when_route_leaves_another_way():
    assert [h.row["kind"] for h in TurnRules([rule("only_straight_on", 0, 0)]).violations(PATH)] == ["only_straight_on"]
    assert TurnRules([rule("only_right_turn", 0, 90)]).violations(PATH) == []


def test_turn_rules_load_layer_file(tmp_path):
    lat, lon = at(400, 0)
    f = tmp_path / "turns.json"
    f.write_text(json.dumps({
        "attribution": ["a"],
        "fields": ["lat", "lon", "kind", "prohibited", "inBearing", "outBearing", "source", "codeEstimated", "fromWays", "toWays", "exitLat", "exitLon", "ref"],
        "rows": [[lat, lon, "no_left_turn", True, 0.0, 270.0, "nodelink", True, [1], [2], None, None, "n:1>2:101"]],
    }))
    rules = TurnRules.load(f)
    got = rules.prohibited(lat, lon, 0, 270)
    assert got.source == "nodelink" and got.estimated and got.ref == "n:1>2:101"


@pytest.fixture
def store(tmp_path) -> FacilityStore:
    def write(name: str, fields: list[str], rows: list[dict]):
        (tmp_path / f"{name}.json").write_text(json.dumps({"fields": fields, "rows": [[r.get(f) for f in fields] for r in rows]}))

    write(SPEED_BUMPS, ["lat", "lon", "sources", "kind", "carRoad", "approx"], [
        row(120, 0, sources=["osm"], kind="hump", carRoad=True),
        row(300, 6, sources=["mois"], kind="원호형", carRoad=None),
        row(200, 5, sources=["osm"], kind="hump", carRoad=False),  # 옆 보행로·service 길 위: 코스 요약에서 뺀다
        row(250, 3, sources=["mois"], kind="원호형", carRoad=None, approx=True),  # 주소 대표점 좌표: 코스 요약에서 뺀다
    ])
    write(CROSSINGS, ["lat", "lon", "sources", "signals", "carRoad"], [
        row(50, 0, sources=["osm"], signals=False, carRoad=True),
        row(390, 0, sources=["osm"], signals=True, carRoad=True),
    ])
    write(CAMERAS, ["lat", "lon", "sources", "kind", "speedLimitKmh"], [
        row(400, 100, sources=["std"], kind="2", speedLimitKmh=30),
        row(180, 20, sources=["std"], kind="4", speedLimitKmh=None),  # 주정차 단속
    ])
    write(SIGNS, ["lat", "lon", "signNo", "speedLimitKmh"], [row(395, 10, signNo=329), row(100, 10, signNo=224, speedLimitKmh=30)])
    write(PARKING, ["lat", "lon", "sources", "kind", "name", "public"], [
        row(20, 40, sources=["std"], kind="노외", name="공영주차장", public=True),
        row(10, 10, sources=["osm"], kind="surface", name=None, public=None),
    ])
    lat, lon = at(400, 0)
    turns = tmp_path / "turns.json"
    turns.write_text(json.dumps({
        "fields": ["lat", "lon", "kind", "prohibited", "inBearing", "outBearing", "source", "codeEstimated", "ref"],
        "rows": [[lat, lon, "no_right_turn", True, 0.0, 90.0, "osm", False, "relation/1"]],
    }))
    return FacilityStore(tmp_path, turns)


def test_summarize_route_counts_facilities_on_the_course(store):
    s = summarize_route(PATH, store)
    assert s["counts"] == {
        "speedBumps": 2, "crossings": 2, "unsignalizedCrossings": 1, "cameras": 2, "speedCameras": 1,
        "unprotectedLeftSigns": 1, "prohibitedTurns": 1,
    }
    assert [b["alongM"] for b in s["speedBumps"]] == [120, 300]
    assert s["speedCameras"][0]["speedLimitKmh"] == 30 and s["speedCameras"][0]["alongM"] == 500
    assert s["prohibitedTurns"][0]["ref"] == "relation/1"


def test_store_lookups_around_a_point(store):
    assert [p["name"] for p in store.parking_near(LAT0, LON0, 100)] == ["공영주차장"]
    assert len(store.parking_near(LAT0, LON0, 100, public_only=False)) == 2
    assert len(store.unprotected_left_signs_near(*at(400, 0))) == 1
    assert store.prohibited_turns_near(*at(400, 0))[0]["kind"] == "no_right_turn"
    assert store.turn_prohibited(*at(400, 0), 0, 90)["ref"] == "relation/1"
    assert store.turn_prohibited(*at(400, 0), 0, 270) is None
    assert len(store.speed_bumps_near(*at(120, 0), 20)) == 1
    assert len(store.crossings_near(*at(50, 0), 20)) == 1
    assert len(store.cameras_near(*at(400, 100), 20)) == 1


def test_missing_layer_files_mean_no_information(tmp_path):
    s = summarize_route(PATH, FacilityStore(tmp_path, tmp_path / "none.json"))
    assert all(v == 0 for v in s["counts"].values())
