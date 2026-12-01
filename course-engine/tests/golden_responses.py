"""선택 스위치를 모두 끈 서버 응답(고정 입력)을 만든다. test_golden_responses.py가 지금 코드의 응답을 골든 파일과 바이트 비교한다.

골든 파일(tests/fixtures/golden_switches_off.json)은 선택 레이어·스위치를 더하기 전 코드(main HEAD)로 만든다. 다시 만들기:
  git archive <커밋> course-engine | tar -x -C <빈 폴더>
  PYTHONPATH=<빈 폴더>/course-engine uv run python tests/golden_responses.py --write
(PYTHONPATH가 그 커밋의 tarang_course를 먼저 읽게 한다. 찍히는 tarang_course 경로로 확인한다.)

입력은 모두 고정이다: 가짜 GraphHopper(실제 부산대 앞 응답 픽스처 + 경유지를 잇는 꺾은선), 저장소에 있는 부산 레이어(신호
signals_busan_merged.json, 구역 busan_*.geojson, 도로 roads_geumjeong.json). 데이터 파일이 바뀌면 응답도 바뀐다(골든은 같은
데이터 파일에서만 같다). generatedAt(현재 시각)은 비교에서 뺀다.
"""

import json
import shutil
import sys
import tempfile
from pathlib import Path

import httpx
from conftest import make_gh_path
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
GOLDEN = ROOT / "tests" / "fixtures" / "golden_switches_off.json"
PNU = json.loads((ROOT / "tests" / "fixtures" / "gh_round_trip_pnu_s3.json").read_text())["paths"][0]
ORIGIN = (35.231, 129.084)
ROUTE = "fromLat=35.231&fromLon=129.084&toLat=35.221&toLon=129.087"
REQUESTS = [
    *(f"/v1/courses?lat={ORIGIN[0]}&lon={ORIGIN[1]}&level={level}&count=5" for level in (1, 2, 3)),
    f"/v1/courses?lat={ORIGIN[0]}&lon={ORIGIN[1]}&level=2&count=5&focus=RIGHT_TURN",
    f"/v1/route-skills?{ROUTE}",
    f"/v1/goal-course?{ROUTE}",
]
ZONE_FILES = ("busan_school_zones.geojson", "busan_elderly_zones.geojson", "busan_accident_hotspots.geojson")


def _shifted(path: dict, lat: float, lon: float) -> dict:
    """make_gh_path(출발 35.0, 129.0) 경로를 (lat, lon) 출발로 옮긴다."""
    coords = [[x + lon - 129.0, y + lat - 35.0] for x, y in path["points"]["coordinates"]]
    return {**path, "points": {"type": "LineString", "coordinates": coords}}


def _through(points: list[list[float]]) -> dict:
    """요청 지점((lon, lat))을 차례로 잇는 꺾은선. 중간 지점마다 우·좌회전을 번갈아 둔다(경유지 확인·구성 확정·목표 경로)."""
    if len(points) == 2:  # 목표 경로: 출발 → (출발 위도, 도착 경도) → 도착으로 한 번 꺾는다
        (x0, y0), (x1, y1) = points
        points = [[x0, y0], [x1, y0], [x1, y1]]
    coords, instructions = [], []
    for k, ((x0, y0), (x1, y1)) in enumerate(zip(points, points[1:])):
        start = len(coords)
        coords += [[x0 + (x1 - x0) * t / 4, y0 + (y1 - y0) * t / 4] for t in range(4)]
        sign = 0 if k == 0 else (2 if k % 2 else -2)
        instructions.append({"sign": sign, "street_name": f"길{k}", "interval": [start, start + 4], "distance": 100.0})
    coords.append(points[-1])
    instructions.append({"sign": 4, "street_name": "", "interval": [len(coords) - 1, len(coords) - 1], "distance": 0.0})
    return {"distance": 100.0 * (len(points) - 1), "points": {"type": "LineString", "coordinates": coords}, "instructions": instructions}


def handler(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/health":
        return httpx.Response(200, text="OK")
    body = json.loads(request.content)
    if body.get("algorithm") == "round_trip":
        seed = body["round_trip.seed"]
        lon, lat = body["points"][0]
        if seed % 3 == 0:
            path = PNU
        else:
            path = _shifted(make_gh_path([2, -2, 2, 2][: 2 + seed % 3], distance=1200 + 100 * seed), lat, lon)
        return httpx.Response(200, json={"paths": [path]})
    return httpx.Response(200, json={"paths": [_through(body["points"])]})


def settings_kwargs(zones_dir: Path) -> dict:
    """선택 스위치는 건드리지 않는다(기본값 = 모두 끔). 레이어 경로만 저장소 파일로, 마감은 넉넉히(결과가 시간에 흔들리지 않게)."""
    return {
        "seeds": 6, "deadline_s": 60.0, "nav_deadline_s": 50.0, "gh_timeout_s": 3.0,
        "signals_file": DATA / "signals_busan_merged.json", "zones_dir": zones_dir, "roads_file": DATA / "roads_geumjeong.json",
    }  # fmt: skip


def responses() -> dict[str, dict]:
    """요청 → 응답 본문(generatedAt 뺌). 스위치를 모두 끈 서버."""
    from tarang_course.graphhopper import GraphHopperClient
    from tarang_course.server import Settings, create_app

    with tempfile.TemporaryDirectory() as tmp:
        zones_dir = Path(tmp)
        for name in ZONE_FILES:  # 한국 전체 파일(git 제외)이 있는 PC에서도 부산 파일만 읽게
            shutil.copy(DATA / "public" / "zones" / name, zones_dir / name)
        gh = GraphHopperClient("http://gh.test", transport=httpx.MockTransport(handler))
        out = {}
        with TestClient(create_app(Settings(**settings_kwargs(zones_dir)), client=gh)) as client:
            for url in REQUESTS:
                resp = client.get(url)
                body = resp.json()
                body.pop("generatedAt", None)
                out[url] = {"status": resp.status_code, "body": body}
    return out


def dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False, indent=1, sort_keys=True) + "\n"


if __name__ == "__main__":
    import tarang_course

    print(f"tarang_course: {Path(tarang_course.__file__).parent}", file=sys.stderr)
    text = dumps(responses())
    if "--write" in sys.argv:
        GOLDEN.write_text(text)
        print(f"-> {GOLDEN}", file=sys.stderr)
    else:
        sys.stdout.write(text)
