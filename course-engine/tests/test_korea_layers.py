"""한국 전체 레이어: 도로 타일 지연 로딩, 지역별 출처, 자료 없는 지역 안내, 제한속도 모르는 간선, 전국 구역 조회."""

import asyncio
import json
import random

import pytest
from conftest import make_gh_path

from tarang_course import engine, roads, zones
from tarang_course.geo import SignalIndex
from tarang_course.graphhopper import RouteNotFound
from tarang_course.levels import LEVELS, user_message, violations
from tarang_course.regions import BUSAN_BBOX, KOREA_BBOX, in_bbox
from tarang_course.roads import FAST_ROAD, MAJOR_ROAD, MULTI_LANE_ROAD, WIDE_ROAD, RoadLayer, TiledRoadLayer
from tarang_course.signal_layer import load_signal_index
from tarang_course.zones import Facility, ZoneLayer

M = 111_195
KX = M * 0.8192


def north(m: float, east_m: float = 0.0) -> list[float]:
    return [35.0 + m / M, 129.0 + east_m / KX]


def way(wid, coords, lanes=None, speed=30, source="default_5030", oneway=0, highway="residential"):
    return {"id": wid, "coords": coords, "oneway": oneway, "lanes": lanes, "maxSpeedKmh": speed,
            "speedSource": source, "lanesSource": None, "highway": highway}


def write_tiles(directory, ways, areas=()):
    """build_road_layer.build_korea와 같은 형식: way는 bbox가 걸치는 모든 타일에."""
    d = roads.TILE_DEG
    tiles = {}
    for w in ways:
        lats, lons = [c[0] for c in w["coords"]], [c[1] for c in w["coords"]]
        for i in range(int(min(lats) // d), int(max(lats) // d) + 1):
            for j in range(int(min(lons) // d), int(max(lons) // d) + 1):
                tiles.setdefault(f"{i}_{j}", []).append(w)
    (directory / "tiles").mkdir()
    for k, ws in tiles.items():
        (directory / "tiles" / f"{k}.json").write_text(json.dumps({"ways": ws}))
    (directory / "index.json").write_text(json.dumps({
        "tileDeg": d, "tiles": sorted(tiles), "attribution": [],
        "attributionAreas": [{"text": t, "bbox": b} for t, b in areas], "stats": {"ways": len(ways)}}))


# --- 도로 타일 ---


def test_tiled_layer_matches_the_single_layer_and_reads_only_nearby_tiles(tmp_path):
    ways = [
        way(1, [north(0), north(1000)], lanes=6, speed=60, source="osm"),
        way(2, [north(1000), north(1000, 300)], speed=50, source="nodelink"),
        way(3, [[37.5, 127.0], [37.51, 127.0]]),  # 서울: 이 경로와 상관없는 먼 타일
    ]
    write_tiles(tmp_path, ways)
    tiled = TiledRoadLayer(tmp_path)
    path = [north(0), north(1000), north(1000, 300)]
    assert tiled.summarize(path) == RoadLayer(ways).summarize(path)
    assert len(tiled) == 3 and tiled._tiles and not any(k.startswith("750_") for k in tiled._tiles)  # 서울(37.5°/0.05) 타일은 읽지 않는다
    assert tiled.junction_arms(*north(1000)) == RoadLayer(ways).junction_arms(*north(1000))
    assert roads.load_road_layer(tmp_path).__class__ is TiledRoadLayer


def test_tiled_layer_way_crossing_a_tile_edge_is_found_from_either_side(tmp_path):
    edge = 35.05  # 타일 경계
    w = way(1, [[edge - 0.002, 129.0], [edge + 0.002, 129.0]], lanes=6)
    write_tiles(tmp_path, [w])
    tiled = TiledRoadLayer(tmp_path)
    for lo, hi in ((edge - 0.0019, edge - 0.0001), (edge + 0.0001, edge + 0.0019)):
        s = tiled.summarize([[lo, 129.0], [hi, 129.0]])
        assert s.matched_share == 1.0


def test_tiled_layer_without_tiles_nearby_is_unknown(tmp_path):
    write_tiles(tmp_path, [way(1, [north(0), north(500)])])
    tiled = TiledRoadLayer(tmp_path)
    s = tiled.summarize([[33.5, 126.5], [33.51, 126.5]])
    assert (s.matched_share, s.max_speed_kmh) == (0.0, None) and tiled.junction_arms(33.5, 126.5) is None


def test_tile_cache_is_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(roads, "TILE_CACHE", 2)
    ways = [way(i, [[35.0 + 0.05 * i + 0.01, 129.01], [35.0 + 0.05 * i + 0.02, 129.01]]) for i in range(5)]
    write_tiles(tmp_path, ways)
    tiled = TiledRoadLayer(tmp_path)
    for w in ways:
        tiled.summarize(w["coords"])
    assert len(tiled._tiles) == 2


def test_road_attribution_only_inside_its_area(tmp_path):
    write_tiles(tmp_path, [way(1, [north(0), north(500)])], areas=[("노드링크", [128.9, 34.9, 129.1, 35.1])])
    tiled = TiledRoadLayer(tmp_path)
    assert tiled.attribution_at(35.0, 129.0) == ["노드링크"] and tiled.attribution_at(37.5, 127.0) == []


# --- 제한속도 모르는 간선(1단계 안전 공백) ---


def test_major_road_without_observed_speed_is_avoided_at_level1():
    major = RoadLayer([way(1, [north(0), north(1000)], speed=50, source="class_unverified", highway="primary")])
    s = major.summarize([north(0), north(1000)])
    assert s.stretches == {FAST_ROAD: 0, WIDE_ROAD: 0, MULTI_LANE_ROAD: 0, MAJOR_ROAD: 1}
    (v,) = violations(LEVELS[1], {}, s.stretches)
    assert v.skill == MAJOR_ROAD and user_message(v) == "큰길이 1구간 있어요"
    assert violations(LEVELS[2], {"LEFT_TURN_SIGNALIZED": 2}, s.stretches) == []  # 2단계부터는 허용
    # 금정구처럼 관측 제한속도가 있으면 MAJOR_ROAD는 없다(stretches 키도 그대로)
    known = RoadLayer([way(1, [north(0), north(1000)], speed=50, source="nodelink", highway="primary")])
    assert MAJOR_ROAD not in known.summarize([north(0), north(1000)]).stretches


# --- 신호 출처·자료 없는 지역 ---


def test_signal_attribution_is_regional(tmp_path):
    f = tmp_path / "signals.json"
    f.write_text(json.dumps({"attribution": [], "attributionAreas": [{"text": "부산 신호", "bbox": list(BUSAN_BBOX)}],
                             "points": [{"lat": 35.2, "lon": 129.0}]}))
    s = load_signal_index(f)
    assert s.attribution_at(35.231, 129.084) == ["부산 신호"] and s.attribution_at(37.5, 127.0) == []
    assert SignalIndex([[35.0, 129.0]], ["어디서나"]).attribution_at(37.5, 127.0) == ["어디서나"]


class Client:
    def __init__(self, gh):
        self.gh = gh

    async def round_trip(self, lat, lon, distance_m, seed, custom_model):
        return self.gh

    async def route(self, points, custom_model=None):
        raise RouteNotFound("no nav")


def test_region_without_signals_or_speed_data_is_told():
    gh = make_gh_path([2, 2], distance=2000)
    far_signals = SignalIndex([[37.5, 127.0]])  # 레이어는 있는데 출발지(35.0, 129.0) 근처에는 없다
    sparse = RoadLayer([way(1, [north(0), north(400)], source="default_5030")])
    body = asyncio.run(engine.generate(Client(gh), engine.Layers(far_signals, roads=sparse), 35.0, 129.0, 1, 1, seeds=1))
    notes = body["courses"][0]["debug"]["notes"]  # 지역 자료 부족은 엔진 사정이라 사용자 문장(dataNotes)이 아니라 debug에 남긴다
    assert engine.NOTE_NO_SIGNALS in notes and engine.NOTE_ROAD_SPEED_SPARSE in notes
    assert body["attributions"][-1] == engine.NOTE_OSM and body["dataNotes"] == []
    near = SignalIndex([[35.001, 129.0]])
    observed = RoadLayer([way(1, [north(0), north(400)], source="osm")])
    body = asyncio.run(engine.generate(Client(gh), engine.Layers(near, roads=observed), 35.0, 129.0, 1, 1, seeds=1))
    notes = body["courses"][0]["debug"]["notes"]
    assert engine.NOTE_NO_SIGNALS not in notes and engine.NOTE_ROAD_SPEED_SPARSE not in notes
    # 레이어가 아예 없으면(배포 문제) 지역 안내를 하지 않는다
    body = asyncio.run(engine.generate(Client(gh), engine.Layers(), 35.0, 129.0, 1, 1, seeds=1))
    notes = body["courses"][0]["debug"]["notes"]
    assert engine.NOTE_NO_SIGNALS not in notes and engine.NOTE_ROAD_SPEED_SPARSE not in notes


# --- 전국 구역 ---


def test_zone_prefilter_gives_the_same_areas_as_a_full_scan():
    rnd = random.Random(1)
    school = [Facility(35.0 + rnd.uniform(-0.5, 0.5), 129.0 + rnd.uniform(-0.5, 0.5), 30) for _ in range(3000)]
    z = ZoneLayer(school, school[:500], [])
    frame = zones.LocalFrame(35.0, 129.0)
    reach = 2000 + z.buffer_m
    idx = set(z._near(z._school_lat, z._school_lon, frame, reach).tolist())
    from tarang_course.geo import haversine

    brute = {i for i, f in enumerate(school) if haversine(35.0, 129.0, f.lat, f.lon) <= reach}
    assert brute <= idx  # 사각형은 원을 다 덮는다
    spec = LEVELS[1]
    assert z.custom_model(spec.custom_model, spec.zone_factors, 35.0, 129.0, 2000)["areas"]["features"]


def test_zone_region_names(tmp_path):
    with pytest.raises(ValueError):
        zones.load_zone_layer(tmp_path, region="seoul")
    with pytest.raises(FileNotFoundError):
        zones.load_zone_layer(tmp_path, region="korea")


def test_regions():
    assert in_bbox(KOREA_BBOX, 33.5, 126.5) and in_bbox(KOREA_BBOX, 37.5, 131.8)  # 제주, 독도 근처
    assert in_bbox(BUSAN_BBOX, 35.231, 129.084) and not in_bbox(BUSAN_BBOX, 37.5, 127.0)


@pytest.mark.skipif(not (roads.ROADS_DIR / "index.json").exists(), reason="한국 전체 도로 타일이 없음(scripts/build_road_layer.py)")
def test_real_korea_tiles_agree_with_geumjeong_at_the_demo_origin():
    """금정구 way는 금정구 레이어 값을 그대로 쓴다. 부산대 앞 번들 코스 경로의 요약이 두 레이어에서 같은 범위 안이다."""
    tiled = roads.load_road_layer(roads.ROADS_DIR)
    g = roads.load_road_layer()
    path = [[35.230986, 129.084092], [35.233345, 129.084741], [35.235615, 129.085507]]
    assert tiled.junction_arms(35.235615, 129.085507) >= 3 and g.junction_arms(35.235615, 129.085507) >= 3
    assert tiled.summarize(path).max_speed_kmh == g.summarize(path).max_speed_kmh
