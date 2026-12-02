"""2단계 연습 구역 표 만들기(scripts/build_practice_zones.py): 칸 순서, 이어받기, 표 형식, 칸 하나 재기."""

import dataclasses
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest
from test_composer import pt, ring

from tarang_course import composer, engine, levels, practice, server
from tarang_course.geo import SignalIndex
from tarang_course.roads import RoadLayer

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build_practice_zones.py"


@pytest.fixture(scope="module")
def bz():
    spec = importlib.util.spec_from_file_location("build_practice_zones", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_priority_regions_come_first_and_the_rest_only_with_all(bz):
    seoul, busan, gangwon = "750_2539", "703_2581", "755_2565"  # 칸 중심: 서울, 부산, 강원(우선 지역 밖)
    assert bz.cells([gangwon, busan, seoul], 0.05, everywhere=False) == [seoul, busan]
    assert bz.cells([gangwon, busan, seoul], 0.05, everywhere=True) == [seoul, busan, gangwon]
    small = bz.cells([seoul], 0.05, everywhere=False, split=2)  # 비교용 작은 칸: 타일 하나가 2×2
    assert small == ["750_2539_0_0_2", "750_2539_0_1_2", "750_2539_1_0_2", "750_2539_1_1_2"]
    assert bz.center(small[0], 0.05) == (37.5125, 126.9625) and bz.center(seoul, 0.05) == (37.525, 126.975)


def test_measuring_resumes_where_it_stopped(bz, tmp_path):
    progress = tmp_path / "p.jsonl"
    calls = []

    def fake(lat, lon):
        calls.append((lat, lon))
        return [lat, lon, len(calls), 0.5, 10]

    keys = ["1_1", "1_2", "1_3"]
    progress.write_text(json.dumps({"key": "1_2", "row": [0.075, 0.125, 7, 0.1, 5]}) + "\n" + '{"key": "1_3", "ro')  # 끝이 잘린 줄
    progress.write_text(progress.read_text() + "\n")
    n, _ = bz.run(keys, 0.05, progress, fake)
    assert n == 2 and calls == [(0.075, 0.075), (0.075, 0.175)]  # 1_2는 건너뛴다
    assert bz.run(keys, 0.05, progress, fake)[0] == 0


def test_table_keeps_cells_with_loops_and_reads_back(bz, tmp_path):
    progress, out = tmp_path / "p.jsonl", tmp_path / "zones.json"
    rows = {"2_2": [0.125, 0.125, 0, 0.0, 3], "2_1": [0.125, 0.075, 4, 0.3, 50], "1_1": [0.075, 0.075, 1, 0.1, 9]}
    progress.write_text("".join(json.dumps({"key": k, "row": r}) + "\n" for k, r in rows.items()))
    stats = bz.write_table(progress, out, 0.05, {"roads": "x"})
    assert stats == {"cellsMeasured": 3, "cellsWithLoops": 2, "cellsAtLeast3": 1}
    zones = practice.PracticeZones.load(out)
    assert zones.rows == [rows["1_1"], rows["2_1"]]


def test_one_cell_counts_level2_loops_and_signal_share(bz):
    corners = [tuple(pt(*c)) for c in ((0, 0), (0, 400), (400, 400), (400, 0))]
    layers = engine.Layers(signals=SignalIndex([list(c) for c in corners]), roads=RoadLayer(ring()))
    lat, lon = pt(10, 10)
    row = bz.measure(layers, lat, lon)
    assert row[:2] == [lat, lon] and row[2] >= 1  # 신호 모서리 4곳에서 좌회전하는 반시계 한 바퀴(test_composer 신호 방식)
    assert row[4] == 16 and row[3] == pytest.approx(4 / 16)  # 둘레 교차로 8 + 막다른 가지 끝 8, 신호는 모서리 4
    empty = engine.Layers(roads=RoadLayer(ring()))
    assert bz.measure(empty, lat, lon)[2:4] == [0, 0.0]


# --- 표가 낡았는지(builtFrom: 입력 레이어 sha256 + 구성기·LEVELS[2] 상수 지문) ---

DATA = Path(__file__).resolve().parents[1] / "data"
TABLE = DATA / "practice_zones_korea.json"


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def test_built_from_records_the_input_layer_hashes_and_the_builder_fingerprint(bz, monkeypatch, tmp_path):
    monkeypatch.setattr(server, "DATA_DIR", tmp_path)
    (tmp_path / "signals.json").write_text("s")
    (tmp_path / "turns.json").write_text("t")
    (tmp_path / "roads").mkdir()
    (tmp_path / "roads" / "index.json").write_text("r")  # 도로 타일 폴더는 그 index.json
    settings = server.Settings(signals_file=tmp_path / "signals.json", roads_file=tmp_path / "roads", turns_file=str(tmp_path / "turns.json"))
    built = bz.built_from(settings, 5)
    assert built["inputs"] == {
        "signals_file": sha("s"), "extra_signals_file": None, "crossroad_signals_file": None, "turns_file": sha("t"), "roads_file": sha("r"),
    }  # fmt: skip
    assert built["builder"] == bz.builder_fingerprint() and built["level"] == 2 and built["split"] == 5


def test_the_fingerprint_moves_when_level2_or_composer_constants_move(bz, monkeypatch):
    before = bz.builder_fingerprint()
    assert bz.builder_fingerprint() == before  # 결정적
    with monkeypatch.context() as m:
        m.setitem(levels.LEVELS, 2, dataclasses.replace(levels.LEVELS[2], target_m=3100))
        assert bz.builder_fingerprint() != before
    with monkeypatch.context() as m:
        # 표를 만든 뒤 생긴 칸(min_any)은 비어 있는 동안만 지문에서 빠진다. 2단계가 쓰기 시작하면 지문이 바뀐다
        m.setitem(levels.LEVELS, 2, dataclasses.replace(levels.LEVELS[2], min_any=levels.LEVELS[3].min_any))
        assert levels.LEVELS[3].min_any and bz.builder_fingerprint() != before
    with monkeypatch.context() as m:
        m.setattr(composer, "STRAIGHT_DEG", composer.STRAIGHT_DEG + 1)
        assert bz.builder_fingerprint() != before
    with monkeypatch.context() as m:
        m.setattr(engine, "COMPOSE_WIDE_STARTS", engine.COMPOSE_WIDE_STARTS + 1)
        assert bz.builder_fingerprint() != before
    assert bz.builder_fingerprint() == before


@pytest.mark.skipif(not TABLE.exists(), reason="연습 구역 표가 없다(data/는 저장소 밖)")
def test_the_table_in_data_is_not_stale(bz):
    """구성기·2단계 상수나 입력 레이어가 바뀌면 표를 다시 만든다: uv run python scripts/build_practice_zones.py --all --fresh"""
    built = json.loads(TABLE.read_text())["taraangLayer"]["builtFrom"]
    assert built["builder"] == bz.builder_fingerprint(), "구성기·LEVELS[2] 상수가 표를 만든 때와 다르다"
    assert built["split"] == 5
    production = server.Settings(**bz.LAYER_FILES)  # 운영과 같은 레이어 조합(금지 회전·공공 신호등·신호 교차로)
    assert built["inputs"] == server.zone_inputs(production), "입력 레이어가 표를 만든 때와 다르다"
    assert all(built["inputs"][name] for name in server.ZONE_INPUTS)  # 다섯 레이어를 모두 읽고 만들었다
