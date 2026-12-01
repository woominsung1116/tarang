"""데이터와 번들 자산을 한 번에 다시 만든다: (수집) → 레이어 → 번들 코스 → 리플레이 → 테스트 → data/MANIFEST.json.

GraphHopper가 떠 있어야 한다(번들 코스·리플레이·경유지 확인). 단계 하나가 실패하면 거기서 멈춘다.
수집(--collect)은 인터넷이 필요하고, 신호 OpenAPI 단계는 서비스키가 필요하다(data/public/signals/PROVENANCE.md).

사용
  uv run python scripts/build_all.py              # 이미 받은 원문으로 레이어부터
  uv run python scripts/build_all.py --collect    # 공공데이터 다시 받기부터
  uv run python scripts/build_all.py --manifest   # MANIFEST.json만 다시 쓰기
"""

import argparse
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx

from tarang_course.provenance import files_digest, git_commit, sha256_file as sha256
from tarang_course.zone_boundaries import BOUNDARY_FILE

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
MANIFEST = DATA / "MANIFEST.json"
PBF = DATA / "south-korea-latest.osm.pbf"
GH_CONTAINER = "taraang-gh"

COLLECT = [
    ["uv", "run", "--python", "3.12", "scripts/collect_zones.py", "download"],
    ["uv", "run", "--no-project", "--python", "3.12", "--with", "pyshp", "--with", "shapely", "--with", "osmium",
     "python", "-I", "scripts/collect_signals.py", "all"],
]
BUILD = [
    # 부산(번들·시연 기준, 지금까지와 같은 출력)
    ["uv", "run", "--python", "3.12", "scripts/collect_zones.py", "build", "--region", "busan"],
    ["uv", "run", "--no-project", "--with", "osmium", "python", "generate_course.py", "signals", str(PBF), "--region", "busan"],
    ["uv", "run", "--with", "osmium", "python", "scripts/build_signal_layer.py", "--region", "busan"],
    ["uv", "run", "--with", "osmium", "python", "scripts/build_road_layer.py", "--region", "geumjeong"],
    # 한국 전체(서버 기본값). 부산 레이어를 입력으로 쓰므로 그다음에
    ["uv", "run", "--python", "3.12", "scripts/collect_zones.py", "build", "--region", "korea"],
    ["uv", "run", "--with", "osmium", "python", "scripts/build_signal_layer.py", "--region", "korea"],
    ["uv", "run", "--with", "osmium", "python", "scripts/build_road_layer.py", "--region", "korea"],
    # 시설 레이어(OSM 추출 + 받아 둔 공공데이터·경찰청 원문)와 실제 보호구역 경계(경찰청 원문 + 한국 전체 구역 대조). 원문 받기
    # (collect_facilities.py)는 서비스키·호출 한도가 있어 여기 넣지 않는다(README 6장)
    ["uv", "run", "--with", "osmium", "python", "scripts/collect_osm_facilities.py"],
    ["uv", "run", "--with", "pyproj", "python", "scripts/build_facility_layers.py"],
    ["uv", "run", "--with", "pyproj", "python", "scripts/build_zone_boundaries.py"],
    # 2단계 연습 구역 표(도로 타일·신호·구역·회전 규칙을 읽는다. 전국 처음부터, README 3장 "연습 길 유형" D에 걸린 시간)
    ["uv", "run", "python", "scripts/build_practice_zones.py", "--all", "--fresh"],
    # 1단계 연습 장소(표준데이터 주차장 원문 + OSM 주차장 추출 + pbf 학교·상점·군사 영역, 약 40초)
    ["uv", "run", "--with", "osmium", "python", "scripts/build_practice_places.py"],
    ["uv", "run", "python", "scripts/build_demo_courses.py"],
    ["uv", "run", "python", "scripts/build_replays.py"],
    ["uv", "run", "python", "scripts/check_waypoints.py"],
    ["uv", "run", "pytest", "-q"],
]

# 서버·번들이 읽는 파생 파일(.gitignore 허용 목록과 같다)
DERIVED = [
    "data/signals_busan.json",
    "data/signals_busan_merged.json",
    "data/roads_geumjeong.json",
    "data/public/zones/busan_school_zones.geojson",
    "data/public/zones/busan_elderly_zones.geojson",
    "data/public/zones/busan_accident_hotspots.geojson",
    # 한국 전체: 크기 때문에 git에 넣지 않는다(.gitignore). 위 명령으로 다시 만든다
    "data/signals_korea.json",
    "data/public/zones/korea_school_zones.geojson",
    "data/public/zones/korea_elderly_zones.geojson",
    "data/public/zones/korea_accident_hotspots.geojson",
    "data/roads_korea/index.json",
    f"data/public/zones/{BOUNDARY_FILE}",  # 실제 보호구역 경계(형식 버전이 이름에 든다, zone_boundaries.FORMAT_VERSION)
    # 시설 레이어(위 BUILD)와 표준노드링크 전국 결합 타일·회전 규칙(git 제외, README 6장 "추가 레이어". 타일·회전 규칙은 BUILD에 아직 없다)
    "data/roads_korea_v2/index.json",
    "data/roads_korea_v3/index.json",
    "data/turn_restrictions_korea.json",
    "data/practice_zones_korea.json",  # 2단계 연습 구역 표(선택 레이어, git에 있다. 진행 파일 .progress.jsonl은 넣지 않는다)
    "data/practice_places_korea.json",  # 연습 장소(선택 레이어 TARAANG_PRACTICE_PLACES_FILE, git에 있다)
    "data/signals_crossroads.json",  # git에 있다. 원문 수집에 서비스키가 필요해 BUILD에 넣지 않는다(README 6장)
    *(f"data/facilities_korea/{name}.json" for name in (
        "speed_bumps", "crossings", "cameras", "parking", "signs", "public_signals", "oneway_roads",
        "stop_give_way", "roundabouts", "schools", "barriers",
    )),
]
# 폴더 파생물: 파일 이름순 (이름, sha256)을 이어 붙인 해시
DERIVED_DIRS = ["data/roads_korea/tiles", "data/roads_korea_v2/tiles", "data/roads_korea_v3/tiles", "data/public/facilities/osm"]
# 받아 둔 공공데이터 원문: <부모>/<데이터셋>/<받은 날짜>/. 데이터셋마다 가장 최근 날짜 폴더를 해시한다
RAW_PARENTS = ["data/public/zones/raw", "data/public/facilities/raw"]


def run(cmd: list[str]) -> None:
    print("$", " ".join(cmd), flush=True)
    if subprocess.run(cmd, cwd=ROOT).returncode != 0:
        raise SystemExit(f"실패: {' '.join(cmd)}")


def gh_image() -> str | None:
    """실행 중인 GraphHopper 컨테이너의 이미지(digest 고정). docker가 없으면 None."""
    try:
        out = subprocess.run(
            ["docker", "inspect", "--format", "{{.Config.Image}}", GH_CONTAINER], capture_output=True, text=True, timeout=10
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip() or None


def dir_digest(path: Path) -> dict:
    return files_digest([p for p in path.iterdir() if p.is_file()])


def raw_sources(root: Path = ROOT) -> dict:
    """원문 폴더(데이터셋마다 가장 최근 날짜) → 파일 해시. 받은 시각이 적힌 manifest.json은 빼서 같은 원문이면 같은 해시다
    (경찰청 보호구역 현황은 경계 레이어 머리 builtFrom.rawSha256과 같은 값)."""
    out = {}
    for parent in RAW_PARENTS:
        for dataset in sorted(p for p in (root / parent).glob("*") if p.is_dir()):
            days = sorted(p for p in dataset.iterdir() if p.is_dir())
            if days:
                files = [p for p in days[-1].iterdir() if p.is_file() and p.name != "manifest.json"]
                out[days[-1].relative_to(root).as_posix()] = files_digest(files)
    return out


def gh_road_data_timestamp() -> str | None:
    """GraphHopper가 읽은 OSM 추출본의 데이터 시각(/info)."""
    try:
        return httpx.get("http://localhost:8989/info", timeout=5).json().get("data_date")
    except (httpx.HTTPError, ValueError):
        return None


def write_manifest() -> None:
    previous = json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {}
    manifest = {
        "generated": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "gitCommit": git_commit(ROOT),  # 이 MANIFEST를 쓴 코드(커밋하지 않은 변경이 있으면 +dirty)
        "osm": {
            "file": PBF.relative_to(ROOT).as_posix(),
            "source": "Geofabrik south-korea-latest.osm.pbf",
            "bytes": PBF.stat().st_size,
            "sha256": sha256(PBF),
            "roadDataTimestamp": gh_road_data_timestamp() or previous.get("osm", {}).get("roadDataTimestamp"),
        },
        "graphhopper": {
            "image": gh_image() or previous.get("graphhopper", {}).get("image"),
            "configSha256": sha256(ROOT / "graphhopper" / "config.yml"),
        },
        "derived": {
            rel: {"bytes": (ROOT / rel).stat().st_size, "sha256": sha256(ROOT / rel)}
            for rel in DERIVED
            if (ROOT / rel).exists()
        },
        "derivedDirs": {rel: dir_digest(ROOT / rel) for rel in DERIVED_DIRS if (ROOT / rel).is_dir()},
        "raw": raw_sources(),
        "rebuild": "uv run python scripts/build_all.py [--collect]",
    }
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n")
    print(f"-> {MANIFEST}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--collect", action="store_true", help="공공데이터를 다시 받는다(인터넷, 신호 API 키 필요)")
    ap.add_argument("--manifest", action="store_true", help="MANIFEST.json만 다시 쓴다")
    args = ap.parse_args()
    if not args.manifest:
        if not PBF.exists():
            raise SystemExit(f"{PBF}가 없습니다. Geofabrik 한국 추출본을 받아 두세요")
        for cmd in (COLLECT if args.collect else []) + BUILD:
            run(cmd)
    write_manifest()


if __name__ == "__main__":
    sys.exit(main())
