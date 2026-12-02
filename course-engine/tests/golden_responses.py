"""선택 스위치를 모두 끈 서버 응답(고정 입력)을 만든다. test_golden_responses.py가 지금 코드의 응답을 골든 파일과 바이트 비교한다.

입력은 모두 고정이다.
- 경로 엔진: 실제 로컬 GraphHopper 응답을 녹화한 파일(tests/fixtures/golden_gh_recording.json.gz)을 재생한다(Replay). 요청 본문
  (정렬한 JSON)의 sha256 → 응답. 녹화에 없는 요청은 503으로 답하고 misses에 남긴다: 코드가 다른 요청을 보내면 응답이 골든과
  달라져 시험이 깨진다(스위치를 켜거나 모델을 바꾸면 여기서 잡힌다).
- 레이어: 저장소에 있는 부산 레이어(신호 signals_busan_merged.json, 구역 busan_*.geojson, 도로 roads_geumjeong.json). 데이터 파일이
  바뀌면 응답도 바뀐다. generatedAt(현재 시각)은 비교에서 뺀다.
- 출발지 ORIGINS 4곳(금정구 도로 레이어 안) × 1–3단계 count 5, 부산대 focus·목표 경로 분해·목표 코스. 골든에 코스 3개 이상인 칸,
  구성 순환(destination)이 뽑힌 칸, 3단계 200 칸이 든다(test_golden_responses.py가 본다).

골든 파일(tests/fixtures/golden_switches_off.json)은 선택 레이어·스위치를 더하기 전 운영 코드로 만든다(단계 조건을 일부러 바꾼
커밋은 그 코드로 다시 만들고, 바뀐 칸이 그 단계뿐인지 본다: test_golden_responses.py 머리말). 다시 만들기:
  git archive <커밋> course-engine | tar -x -C <빈 폴더>
  PYTHONPATH=<빈 폴더>/course-engine uv run python tests/golden_responses.py --write
(PYTHONPATH가 그 커밋의 tarang_course를 먼저 읽게 한다. 찍히는 tarang_course 경로로 확인한다.) 녹화를 늘리려면(로컬 GraphHopper만,
운영 서버 금지) 그 커밋과 지금 코드에서 각각 --record http://127.0.0.1:8990 을 돌린다(없는 요청만 보내고 녹화에 더한다).
"""

import gzip
import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
GOLDEN = ROOT / "tests" / "fixtures" / "golden_switches_off.json"
RECORDING = ROOT / "tests" / "fixtures" / "golden_gh_recording.json.gz"
# 부산대 앞, 장전동 주택가, 구서동, 부곡동(금정구 도로 레이어 roads_geumjeong.json 안)
ORIGINS = [(35.231, 129.084), (35.239, 129.089), (35.251, 129.092), (35.222, 129.093), (35.244, 129.084), (35.258, 129.088), (35.228, 129.098), (35.272, 129.091)]
ROUTE = "fromLat=35.231&fromLon=129.084&toLat=35.221&toLon=129.087"
REQUESTS = [
    *(f"/v1/courses?lat={lat}&lon={lon}&level={level}&count=5" for lat, lon in ORIGINS for level in (1, 2, 3)),
    f"/v1/courses?lat={ORIGINS[0][0]}&lon={ORIGINS[0][1]}&level=2&count=5&focus=RIGHT_TURN",
    f"/v1/route-skills?{ROUTE}",
    f"/v1/goal-course?{ROUTE}",
]
ZONE_FILES = ("busan_school_zones.geojson", "busan_elderly_zones.geojson", "busan_accident_hotspots.geojson")
PATH_KEYS = ("distance", "time", "points", "instructions")  # 녹화에 남기는 path 필드(분석·검증이 읽는 것)


def request_key(request: httpx.Request) -> str:
    body = json.loads(request.content)
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def read_recording() -> dict:
    return json.loads(gzip.decompress(RECORDING.read_bytes())) if RECORDING.exists() else {}


class Replay(httpx.AsyncBaseTransport):
    """녹화 재생. 없는 요청은 503(misses에 키를 남긴다)."""

    def __init__(self, recording: dict):
        self.recording, self.misses = recording, []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200, text="OK")
        key = request_key(request)
        hit = self.recording.get(key) or await self.miss(key, request)
        return httpx.Response(hit["status"], json=hit["body"])

    async def miss(self, key: str, request: httpx.Request) -> dict:
        self.misses.append(key)
        return {"status": 503, "body": {"message": "not recorded"}}


class Record(Replay):
    """없는 요청만 실제 GraphHopper(로컬)로 보내 녹화에 더한다."""

    def __init__(self, recording: dict, gh_url: str):
        super().__init__(recording)
        self.upstream = httpx.AsyncClient(base_url=gh_url, timeout=60)

    async def miss(self, key: str, request: httpx.Request) -> dict:
        resp = await self.upstream.post("/route", content=request.content, headers={"content-type": "application/json"})
        body = resp.json()
        if resp.status_code == 200:
            body = {"paths": [{k: body["paths"][0][k] for k in PATH_KEYS if k in body["paths"][0]}]}
        else:
            body = {"message": body.get("message", "")}
        self.recording[key] = {"status": resp.status_code, "body": body}
        return self.recording[key]


def settings_kwargs(zones_dir: Path) -> dict:
    """선택 스위치는 건드리지 않는다(기본값 = 모두 끔). 레이어 경로만 저장소 파일로, 마감은 넉넉히(결과가 시간에 흔들리지 않게)."""
    return {
        "seeds": 24, "deadline_s": 60.0, "nav_deadline_s": 50.0, "gh_timeout_s": 3.0,
        "signals_file": DATA / "signals_busan_merged.json", "zones_dir": zones_dir, "roads_file": DATA / "roads_geumjeong.json",
    }  # fmt: skip


def responses(transport: httpx.AsyncBaseTransport | None = None, **overrides) -> dict[str, dict]:
    """요청 → 응답 본문(generatedAt 뺌). 스위치를 모두 끈 서버(overrides로 설정을 바꿀 수 있다: 변이 시험)."""
    from tarang_course.graphhopper import GraphHopperClient
    from tarang_course.server import Settings, create_app

    transport = transport or Replay(read_recording())
    with tempfile.TemporaryDirectory() as tmp:
        zones_dir = Path(tmp)
        for name in ZONE_FILES:  # 한국 전체 파일(git 제외)이 있는 PC에서도 부산 파일만 읽게
            shutil.copy(DATA / "public" / "zones" / name, zones_dir / name)
        gh = GraphHopperClient("http://gh.test", transport=transport)
        out = {}
        with TestClient(create_app(Settings(**settings_kwargs(zones_dir), **overrides), client=gh)) as client:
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
    if "--record" in sys.argv:
        recording = read_recording()
        before = len(recording)
        dumps(responses(Record(recording, sys.argv[sys.argv.index("--record") + 1])))
        RECORDING.write_bytes(gzip.compress(json.dumps(recording, sort_keys=True, separators=(",", ":")).encode(), mtime=0))
        print(f"-> {RECORDING} {before} → {len(recording)} 요청", file=sys.stderr)
        sys.exit(0)
    replay = Replay(read_recording())
    text = dumps(responses(replay))
    if replay.misses:
        sys.exit(f"녹화에 없는 요청 {len(replay.misses)}개: --record로 먼저 녹화한다")
    if "--write" in sys.argv:
        GOLDEN.write_text(text)
        print(f"-> {GOLDEN}", file=sys.stderr)
    else:
        sys.stdout.write(text)
