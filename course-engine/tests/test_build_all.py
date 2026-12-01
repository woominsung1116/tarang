"""데이터 다시 만들기(scripts/build_all.py): 서버가 읽는 레이어가 모두 BUILD·DERIVED에 있고, MANIFEST가 원문 해시를 남긴다."""

import importlib.util
from pathlib import Path

import pytest

from tarang_course.zone_boundaries import BOUNDARY_FILE

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build_all.py"


@pytest.fixture(scope="module")
def ba():
    spec = importlib.util.spec_from_file_location("build_all", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def step(ba, script: str) -> int:
    (i,) = [k for k, cmd in enumerate(ba.BUILD) if f"scripts/{script}" in cmd]
    return i


def test_facility_and_boundary_layers_are_rebuilt_in_order(ba):
    korea_zones = next(k for k, cmd in enumerate(ba.BUILD) if "collect_zones.py" in " ".join(cmd) and "korea" in cmd)
    osm, facilities, boundaries = step(ba, "collect_osm_facilities.py"), step(ba, "build_facility_layers.py"), step(ba, "build_zone_boundaries.py")
    tests = next(k for k, cmd in enumerate(ba.BUILD) if "pytest" in cmd)
    # 시설 레이어는 OSM 시설 추출 다음, 경계는 한국 전체 구역(표준데이터 대조) 다음, 모두 테스트 앞
    assert osm < facilities < tests and korea_zones < boundaries < tests
    assert all("pyproj" in ba.BUILD[k] for k in (facilities, boundaries))  # TM 좌표 변환


def test_derived_lists_every_layer_the_server_can_read(ba):
    assert f"data/public/zones/{BOUNDARY_FILE}" in ba.DERIVED
    assert "data/public/zones/korea_zone_boundaries.geojson" not in ba.DERIVED  # 옛 형식 이름은 만들지 않는다
    for name in ("speed_bumps", "crossings", "cameras", "public_signals"):
        assert f"data/facilities_korea/{name}.json" in ba.DERIVED


def test_raw_sources_hash_the_latest_retrieval_without_its_timestamped_manifest(ba, tmp_path):
    zone_list = tmp_path / "data" / "public" / "zones" / "raw" / "police_zone_list"
    for day in ("20261101", "20261201"):
        (zone_list / day).mkdir(parents=True)
        (zone_list / day / "11110_p001.json.gz").write_bytes(day.encode())
        (zone_list / day / "manifest.json").write_text(f'{{"retrievedAt": "{day}"}}')
    raw = ba.raw_sources(tmp_path)
    entry = raw["data/public/zones/raw/police_zone_list/20261201"]
    assert entry["files"] == 1 and len(entry["sha256"]) == 64
    assert not any("20261101" in k for k in raw)  # 날짜 폴더는 가장 최근 것만
    (zone_list / "20261201" / "manifest.json").write_text('{"retrievedAt": "later"}')
    assert ba.raw_sources(tmp_path)["data/public/zones/raw/police_zone_list/20261201"] == entry  # 받은 시각만 바뀌면 같다


def test_raw_hash_of_the_zone_list_matches_the_boundary_layers_built_from(ba, tmp_path):
    """MANIFEST의 원문 해시와 경계 레이어 머리(builtFrom.rawSha256)가 같은 값이라 서로 대조할 수 있다."""
    spec = importlib.util.spec_from_file_location("build_zone_boundaries", SCRIPT.parent / "build_zone_boundaries.py")
    bz = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bz)
    day = tmp_path / "data" / "public" / "zones" / "raw" / "police_zone_list" / "20261201"
    day.mkdir(parents=True)
    for name in ("11110_p001.json.gz", "11140_p001.json.gz"):
        (day / name).write_bytes(name.encode())
    (day / "manifest.json").write_text("{}")
    assert ba.raw_sources(tmp_path)["data/public/zones/raw/police_zone_list/20261201"]["sha256"] == bz.built_from(day)["rawSha256"]


def test_practice_places_are_rebuilt_after_the_osm_facilities_and_listed_as_derived(ba):
    """연습 장소는 OSM 주차장 추출(collect_osm_facilities) 다음, 테스트 앞. pbf 학교·상점 영역을 읽어 osmium이 필요하다."""
    osm, places = step(ba, "collect_osm_facilities.py"), step(ba, "build_practice_places.py")
    tests = next(k for k, cmd in enumerate(ba.BUILD) if "pytest" in cmd)
    assert osm < places < tests and "osmium" in ba.BUILD[places]
    assert "data/practice_places_korea.json" in ba.DERIVED


def test_practice_zones_are_rebuilt_from_scratch_after_the_layers_they_read(ba):
    """연습 구역 표는 한국 전체 도로 타일·신호·구역 다음, 테스트 앞. 데이터가 바뀌었으니 진행 파일을 버리고 전국을 다시 잰다."""
    roads = next(k for k, cmd in enumerate(ba.BUILD) if "build_road_layer.py" in " ".join(cmd) and "korea" in cmd)
    signals = next(k for k, cmd in enumerate(ba.BUILD) if "build_signal_layer.py" in " ".join(cmd) and "korea" in cmd)
    zones = step(ba, "build_practice_zones.py")
    tests = next(k for k, cmd in enumerate(ba.BUILD) if "pytest" in cmd)
    assert max(roads, signals) < zones < tests
    assert {"--all", "--fresh"} <= set(ba.BUILD[zones])
    assert "data/practice_zones_korea.json" in ba.DERIVED
