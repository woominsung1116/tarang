"""2단계 연습 구역 표 data/practice_zones_korea.json(README 3장 "연습 길 유형" D, 연구 문서 5.4).

도로 타일 격자 칸(0.05°, data/roads_korea/index.json의 타일)마다 칸 중심에서 지금 2단계 구성기(engine.design_loops: 신호 좌회전
2회 이상인 내비 추종 순환)를 돌려 조건 충족 순환 수와 그래프 교차로 중 신호 교차로 비율을 잰다. GraphHopper 확정은 하지 않는다
(확정은 요청 때 engine.plan이 한다). 레이어는 서버와 같은 읽기(server.load_layers)로, 21곳 실측 구성(금지 회전 + 공공 신호등 + 신호
교차로)을 기본값으로 쓴다. 머리 builtFrom에 입력 레이어 sha256(inputs)과 구성기·LEVELS[2] 상수 지문(builder)을 적는다: 서버는
practice_zones를 켜면 inputs를 지금 설정의 파일과 비교해 다르면 뜨지 않고, 시험(tests/test_build_practice_zones.py)이 builder를 지금
상수와 비교한다. 둘 중 하나가 바뀌면 --all --fresh로 다시 만든다.

오래 걸리므로(칸당 약 0.1–0.5초) 이어받는다: 잰 칸은 진행 파일(data/practice_zones_korea.progress.jsonl)에 한 줄씩 남고 다시 돌리면
건너뛴다. 기본은 우선 지역(수도권·부산·광역시·세종) 칸만, --all이면 전국. 표는 진행 파일에서 순환이 1개 이상인 칸만 쓴다.

사용
  uv run python scripts/build_practice_zones.py            # 우선 지역
  uv run python scripts/build_practice_zones.py --all      # 전국(이어받기)
  uv run python scripts/build_practice_zones.py --write    # 지금까지 잰 칸으로 표만 다시 쓴다
  uv run python scripts/build_practice_zones.py --fresh    # 진행 파일을 지우고 처음부터
"""

import argparse
import dataclasses
import hashlib
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tarang_course import engine  # noqa: E402
from tarang_course.analysis import SIGNAL_RADIUS_M  # noqa: E402
from tarang_course.levels import LEVELS, PRACTICE_ZONE_LEVEL  # noqa: E402
from tarang_course.practice import ZONES_FIELDS, ZONES_LAYER, ZONES_VERSION  # noqa: E402

DATA = ROOT / "data"
OUT = DATA / "practice_zones_korea.json"
PROGRESS = DATA / "practice_zones_korea.progress.jsonl"
ROADS = DATA / "roads_korea"
# 우선 지역(위도 하한, 경도 하한, 위도 상한, 경도 상한): 칸 중심이 이 안이면 먼저 잰다
PRIORITY = {
    "수도권": (36.89, 126.35, 38.30, 127.86),
    "부산": (34.88, 128.76, 35.40, 129.32),
    "대구": (35.60, 128.35, 36.02, 128.78),
    "광주": (35.05, 126.64, 35.26, 127.02),
    "대전": (36.18, 127.24, 36.50, 127.56),
    "울산": (35.32, 128.95, 35.75, 129.47),
    "세종": (36.40, 127.13, 36.74, 127.40),
}
LAYER_FILES = {
    "turns_file": "data/turn_restrictions_korea.json",
    "extra_signals_file": "data/facilities_korea/public_signals.json",
    "crossroad_signals_file": "data/signals_crossroads.json",
}
# design_loops가 2단계(신호 좌회전 내비 추종 순환)에 쓰는 engine 상수(builder_fingerprint)
ENGINE_CONSTANTS = ("COMPOSE_WIDE_RADIUS_M", "COMPOSE_WIDE_START_MAX_M", "COMPOSE_WAVE", "COMPOSE_WIDE_STARTS", "COMPOSE_WIDE_FIRSTS")


def center(key: str, tile_deg: float) -> tuple[float, float]:
    """칸 중심. 칸 이름은 타일 이름 "i_j", 타일을 n×n으로 나눈 작은 칸은 "i_j_a_b_n"."""
    i, j, *sub = map(int, key.split("_"))
    a, b, n = sub or (0, 0, 1)
    return round((i + (a + 0.5) / n) * tile_deg, 6), round((j + (b + 0.5) / n) * tile_deg, 6)


def cells(tiles: list[str], tile_deg: float, everywhere: bool, split: int = 1) -> list[str]:
    """잴 칸: 우선 지역 칸이 먼저(지역 순서대로), everywhere면 나머지를 뒤에. 같은 무리 안은 타일 이름순(결정적).
    split > 1이면 타일마다 split × split 작은 칸(기본 1: 타일 칸 중심 하나, 연구 문서 5.4)."""
    keys = tiles if split == 1 else [f"{t}_{a}_{b}_{split}" for t in tiles for a in range(split) for b in range(split)]

    def region(key: str) -> int:
        lat, lon = center(key, tile_deg)
        return next((n for n, (a, b, c, d) in enumerate(PRIORITY.values()) if a <= lat <= c and b <= lon <= d), len(PRIORITY))

    ranked = sorted(keys, key=lambda k: (region(k), k))
    return ranked if everywhere else [k for k in ranked if region(k) < len(PRIORITY)]


def measure(layers, lat: float, lon: float) -> list:
    """칸 중심 하나: [위도, 경도, 2단계 구성 순환 수, 신호 교차로 비율, 그래프 교차로 수]. 도로가 없으면 순환 0."""
    d = engine.design_loops(LEVELS[PRACTICE_ZONE_LEVEL], layers.signals, layers.zones, layers.roads, layers.turn_rules, lat, lon)
    if d is None:
        return [lat, lon, 0, 0.0, 0]
    junctions = list(d.chains)
    signal = sum(1 for p in junctions if layers.signals.near(p[0], p[1], SIGNAL_RADIUS_M))
    return [lat, lon, len(d.loops), round(signal / len(junctions), 3) if junctions else 0.0, len(junctions)]


def done_keys(progress: Path) -> dict[str, list]:
    """진행 파일의 잰 칸(이름 → 행). 끝이 잘린 줄(중단)은 버린다."""
    out = {}
    if progress.exists():
        for line in progress.read_text().splitlines():
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            out[rec["key"]] = rec["row"]
    return out


def run(keys: list[str], tile_deg: float, progress: Path, measure_at) -> tuple[int, float]:
    """아직 안 잰 칸을 재며 진행 파일에 한 줄씩 붙인다. 반환: (이번에 잰 칸 수, 걸린 초)."""
    done = done_keys(progress)
    todo = [k for k in keys if k not in done]
    t0 = time.monotonic()
    with progress.open("a") as f:
        for n, key in enumerate(todo, 1):
            f.write(json.dumps({"key": key, "row": measure_at(*center(key, tile_deg))}) + "\n")
            f.flush()
            if n % 100 == 0:
                print(f"{n}/{len(todo)} {time.monotonic() - t0:.0f}s", file=sys.stderr, flush=True)
    return len(todo), time.monotonic() - t0


def builder_fingerprint() -> str:
    """칸마다 잰 순환 수를 바꾸는 상수의 지문(sha256 앞 16자): LEVELS[2] 전체, 구성기(composer)·사슬(practice_graph) 대문자 상수,
    design_loops가 2단계에 쓰는 engine 상수, 칸 재기(measure)의 신호 반경. 표의 builtFrom.builder와 다르면 표가 낡은 것이다
    (tests/test_build_practice_zones.py)."""
    from tarang_course import composer, practice_graph

    def upper(module) -> dict:
        return {k: v for k, v in vars(module).items() if k.isupper()}

    level = dataclasses.asdict(LEVELS[PRACTICE_ZONE_LEVEL])
    # 표를 만든 뒤 LevelSpec에 생긴 칸(min_any, 3단계 조건)은 이 단계에서 비어 있는 동안 지문에 넣지 않는다: 순환 수를 바꾸지 않는
    # 칸이 생겼다고 표가 낡은 것이 되지 않게. 이 단계가 그 칸을 쓰기 시작하면 지문이 바뀐다
    if not level["min_any"]:
        del level["min_any"]
    consts = {
        "level": level,
        "composer": upper(composer),
        "practiceGraph": upper(practice_graph),
        "engine": {k: getattr(engine, k) for k in ENGINE_CONSTANTS},
        "signalRadiusM": SIGNAL_RADIUS_M,
    }
    text = json.dumps(consts, sort_keys=True, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else repr(o))
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def built_from(settings, split: int) -> dict:
    """표 머리 builtFrom: 입력 레이어(server.ZONE_INPUTS) sha256과 파일, 구성기 지문, 단계, 칸 나누기. 서버는 practice_zones를 켜면
    inputs를 기동 때 지금 설정의 파일과 비교한다(server.load_practice_zones)."""
    from tarang_course.server import ZONE_INPUTS, layer_files, zone_inputs

    files = layer_files(settings)
    return {
        "inputs": zone_inputs(settings), "files": {name: files[name] for name in ZONE_INPUTS}, "builder": builder_fingerprint(),
        "level": PRACTICE_ZONE_LEVEL, "split": split,
    }  # fmt: skip


def write_table(progress: Path, out: Path, tile_deg: float, built_from: dict) -> dict:
    """진행 파일 → 표(순환이 1개 이상인 칸만, 타일 이름순)."""
    done = done_keys(progress)
    rows = [done[k] for k in sorted(done) if done[k][2] > 0]
    doc = {
        "taraangLayer": {"name": ZONES_LAYER, "version": ZONES_VERSION, "builtFrom": built_from},
        "generated": datetime.now(UTC).strftime("%Y-%m-%d"),
        "description": "2단계 연습 구역: 도로 타일 칸 중심에서 2단계 구성기(GraphHopper 확정 없음)의 조건 충족 순환 수와 신호 교차로 비율",
        "tileDeg": tile_deg / built_from.get("split", 1),
        "stats": {"cellsMeasured": len(done), "cellsWithLoops": len(rows), "cellsAtLeast3": sum(1 for r in rows if r[2] >= 3)},
        "fields": ZONES_FIELDS,
        "rows": rows,
    }
    out.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n")
    return doc["stats"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="전국 칸(우선 지역 다음 나머지)")
    ap.add_argument("--write", action="store_true", help="재지 않고 지금까지 잰 칸으로 표만 다시 쓴다")
    ap.add_argument("--fresh", action="store_true", help="진행 파일을 지우고 처음부터")
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--progress", type=Path, default=PROGRESS)
    ap.add_argument("--split", type=int, default=5, help="타일을 n×n 작은 칸으로 나눠 잰다(기본 5: 21곳 실측 2단계 미충족 8→4. 1은 타일 칸 중심, 8→7)")
    args = ap.parse_args()
    index = json.loads((ROADS / "index.json").read_text())
    tile_deg = float(index["tileDeg"])
    from tarang_course.server import Settings, load_layers

    settings = Settings(**LAYER_FILES)
    if args.fresh and args.progress.exists():
        args.progress.unlink()
    if not args.write:
        layers = load_layers(settings)
        keys = cells(sorted(index["tiles"]), tile_deg, args.all, args.split)
        n, secs = run(keys, tile_deg, args.progress, lambda lat, lon: measure(layers, lat, lon))
        print(f"measured {n} cells in {secs:.0f}s ({secs / max(n, 1):.2f}s/cell), {len(keys)} cells in scope", file=sys.stderr)
    stats = write_table(args.progress, args.out, tile_deg, built_from(settings, args.split))
    print(f"-> {args.out} {stats}", file=sys.stderr)


if __name__ == "__main__":
    main()
