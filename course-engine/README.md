# 타랑 코스 엔진

초보 운전자 연습용 순환 코스를 만드는 서버. 출발지에서 GraphHopper `round_trip`으로 후보를 여러 개 만들고,
회전 안내를 운전 기술(우회전, 신호 좌회전, 신호 정보 없는 좌회전, 유턴, 회전교차로)로 분해해 단계 조건에 맞춰 고른다.

응답 형식과 API는 `../tarang-android/ARCHITECTURE.md` 4.1·4.2가 단일 출처다. 단계 정의는 `../IDEA_타랑.md` 3.2.

```
tarang_course/
  graphhopper.py  GraphHopper /route 클라이언트(타임아웃, 동시 요청 제한, 오류 2종 분류)
  analysis.py     instruction sign → 기술, 신호등 30m 조회, 경유지 3개
  levels.py       단계 1–4 조건과 위반 판정
  engine.py       후보 생성 → 채점 → 선택 → 4.1 JSON
  server.py       FastAPI: GET /v1/courses, GET /v1/route-skills, GET /v1/goal-course, GET /healthz(상태만), GET /internal/status(루프백 전용: 레이어 크기·데우기·설정), 설정(Settings)
  signal_layer.py OSM 신호 + 부산 공공 신호제어기를 도로 교차점에 붙여 합치기, 레이어 읽기
  roads.py        경로를 금정구 OSM way에 붙여 차로 수·제한속도 요약(빠른 길·큰길 구간)
  zones.py        보호구역·사고다발지역 → 요청 지역 custom_model areas, 경로의 어린이보호구역 진입 지점
  facilities.py   시설 레이어(과속방지턱·횡단보도·단속카메라 등)와 회전 규칙 조회. 엔진은 금지 회전 걸러내기(TurnRules)와 코스 facilities에 쓴다
  practice_graph.py  도로 레이어를 교차로 사이 사슬로 묶은 연습용 그래프와 단계별 연습 구역(composer가 쓴다)
  composer.py     1단계 조건 기반 구성: 연습 구역 안에서 단계 제약을 지키며 닫히는 순환을 직접 찾는다
  navnet.py       도로 레이어 위 자체 최단 경로로 내비 경로를 근사해 경유지 쌍의 내비 일치도를 GraphHopper 없이 예측
미사용(입력 데이터 대기):
  zone_boundaries.py  실제 보호구역 경계 폴리곤 조회, 경계가 없는 곳은 zones.py의 원 어림으로 대체. 경계 데이터가 아직 없어 엔진에 연결하지 않았다
scripts/
  build_demo_courses.py  앱 번들 코스 assets/courses/demo_pnu.json
  build_replays.py       시연 리플레이 assets/replay/*.json
  build_signal_layer.py  합친 신호 레이어 data/signals_busan_merged.json
  build_road_layer.py    도로 속성 레이어 data/roads_geumjeong.json(way 선형 + 차로 수·제한속도)
  build_road_layer_v2.py 표준노드링크 전국 결합 타일 data/roads_korea_v2/, --rules 3이면 의심 값을 버린 data/roads_korea_v3/(기존 roads_korea/와 같은 형식)
  build_turn_restrictions.py  회전 규칙 data/turn_restrictions_korea.json(노드링크 TURNINFO + OSM 회전 제한 관계)
  collect_osm_facilities.py · collect_facilities.py · build_facility_layers.py  시설 레이어 data/facilities_korea/(6-1장)
  measure_layer_samples.py    표본 7곳 반경 1km의 레이어별 개수·도로 타일 채움률
  compare_signal_layers.py  신호 레이어별(--before), 도로 속성 반영 전후(--roads) 조건 충족 코스 수 비교(GraphHopper 필요)
  compare_zone_layers.py    구역 반영 전후 조건 충족 코스 수·보호구역 통과 비교(GraphHopper 필요)
tests/feedback_sim.py    앱 피드백 엔진의 파이썬 이식(리플레이 검증용)
generate_course.py       CLI(신호등 추출, 코스 확인)
osm_quality.py           시연 지역 OSM 태그 채움 비율 점검
```

## 1. GraphHopper 띄우기

`data/south-korea-latest.osm.pbf`(Geofabrik 한국 추출본, 한국 전체)가 있어야 한다. 그래프는 처음부터 한국 전체다(노드 1,113,798·간선 1,467,812, bounds 경도 117.8–135.4·위도 33.1–42.2, `data/default-gh` 113MB). 처음 실행하면 그래프를 만드느라 수 분 걸린다.

```sh
cd course-engine
docker run -d --name taraang-gh -p 127.0.0.1:8989:8989 -e JAVA_OPTS="-Xmx6g -Xms1g" \
  -v "$PWD/data:/data" -v "$PWD/graphhopper/config.yml:/graphhopper/config.yml:ro" \
  israelhikingmap/graphhopper@sha256:7371676550916f6c8c1e79b8e3732c606bc945ff781effc54f6ac7aad78c7460 \
  -c /graphhopper/config.yml
curl localhost:8989/health   # OK
```

- GraphHopper는 밖에 열지 않는다. 컨테이너 안에서는 `0.0.0.0`에 묶어야 포트 연결이 되므로, 호스트 쪽 공개를 `127.0.0.1`로만 한다. GraphHopper API는 인증이 없고 요청 하나로 무거운 계산을 시킬 수 있다.
- 이미지는 digest로 고정한다(2026-10-22 받은 `latest`). 올릴 때는 새 digest로 그래프를 다시 만들어 테스트한 뒤 바꾼다.
- 그래프는 마운트한 `data/default-gh`에 있어 컨테이너를 다시 만들면 몇 초 안에 뜬다(설정의 encoded values를 바꾸면 다시 import, 수 분). `config.yml`의 `graph.location: /data/graph-cache`는 쓰이지 않는다: 이미지의 `graphhopper.sh`가 `-o`가 없으면 `-Ddw.graphhopper.graph.location=/data/default-gh`로 덮어쓴다.
- 실측(2026-11-24, Apple M5 Pro, Docker 할당 7.65GiB, `-Xmx6g`): 재시작 후 준비 1초, 메모리 610–700MiB, 서울·제주·춘천 3km round_trip 20–170ms.
- `round_trip`과 요청별 `custom_model`을 쓰므로 CH/LM 없이(flexible 모드) 돌린다(`graphhopper/config.yml`). 요청 하나가 서버를 오래 묶지 않게 `routing.max_visited_nodes: 100000`, `routing.non_ch.max_waypoint_distance: 50000`(m)으로 둔다. 실측 최대 방문 노드: 순환(부산 9곳 × 단계 1–4 × seed 24 + 10km 순환 8개, 구역 반영, 936요청) 12,772, 점 대 점(부산 북동 끝 ↔ 남서 끝, 직선 41.5km·경로 47.9km) 17,530. 한도를 낮춘 뒤에도 순환 실패 수(36, 경로 없음)가 같았다. 서버는 `/v1/route-skills`에 직선 40km 넘는 요청을 보내지 않는다.

## 2. 서버 실행

공개 HTTPS 서버로 올리는 구성(Docker Compose, 기존 Caddy에 붙이기·단독 서버)은 `deploy/README.md`.

Python 3.12, `uv` 사용.

```sh
uv sync
uv run python -m tarang_course.server     # 127.0.0.1:8000
```

Android 에뮬레이터에서는 `http://10.0.2.2:8000`으로 접속한다(에뮬레이터의 10.0.2.2가 호스트 루프백이라 127.0.0.1 바인드로 된다). 같은 망의 다른 기기에서는 닿지 않는다.

배포: 서버는 루프백에만 두고 앞에 TLS 리버스 프록시(Caddy)를 둔다. IP별 요청 제한은 프록시에서 한다(Caddy는 `caddy-ratelimit` 모듈을 넣어 빌드, 예: IP당 분당 30회 `/v1/*`). 서버 안의 제한(아래 동작 정책)은 전체 부하 상한이지 IP별 제한이 아니다.

```
taraang.example.kr {
    rate_limit {
        zone per_ip { key {remote_host}  events 30  window 1m }
    }
    reverse_proxy 127.0.0.1:8000
}
```

```sh
curl localhost:8000/healthz
# {"status":"ok","graphhopper":"ok"}
curl "localhost:8000/v1/courses?lat=35.231&lon=129.084&level=1&count=3"
curl "localhost:8000/v1/courses?lat=35.231&lon=129.084&level=3&focus=LEFT_TURN_SIGNALIZED,U_TURN"
curl "localhost:8000/v1/route-skills?fromLat=35.231&fromLon=129.084&toLat=35.158&toLon=129.059"
curl "localhost:8000/v1/goal-course?fromLat=35.231&fromLon=129.084&toLat=35.221&toLon=129.087"
```

설정은 `tarang_course/server.py`의 `Settings` 한곳에 있고 `TARAANG_<필드 대문자>` 환경변수로 바꾼다. 잘못된 값(형식, 범위, `nan`·`inf`)이면 시작할 때 바로 실패한다.

| 환경변수 | 기본값 | 뜻 |
| --- | --- | --- |
| `TARAANG_HOST` / `TARAANG_PORT` | `127.0.0.1` / `8000` | 바인드 주소. 외부 공개는 리버스 프록시로 |
| `TARAANG_NEGATIVE_TTL_S` | `10` | GraphHopper 탓 503을 키별로 기억하는 시간 |
| `TARAANG_MAX_INFLIGHT` | `4` | 동시에 만드는 서로 다른 (출발지, 단계) 수. 넘으면 바로 503 |
| `TARAANG_LIMIT_CONCURRENCY` / `TARAANG_KEEP_ALIVE_S` | `64` / `5` | uvicorn 동시 연결 상한(넘으면 503), keep-alive 유휴 시간 |
| `TARAANG_GH_URL` | `http://localhost:8989` | GraphHopper 주소(http/https만, `user:pass@` 거부). 로그에는 host:port만 남긴다 |
| `TARAANG_GH_TIMEOUT_S` | `3` | GraphHopper 요청 1개 타임아웃. 전체 상한보다 짧아야 한다 |
| `TARAANG_GH_MAX_CONCURRENCY` | `8` | GraphHopper 동시 요청 수 |
| `TARAANG_DEADLINE_S` | `6` | 코스 요청 전체 상한. 앱 타임아웃(8초)보다 짧게 |
| `TARAANG_NAV_DEADLINE_S` | `4` | 생성 시작부터 이 시간이 지나면 내비 경유지 확인을 멈춘다(3장 `waypoints`). 전체 상한보다 짧아야 한다 |
| `TARAANG_SEEDS` | `24` | 요청당 후보 수(round_trip seed 0..N-1, 1–64) |
| `TARAANG_CACHE_TTL_S` / `TARAANG_CACHE_MAX_ENTRIES` | `600` / `256` | 응답 캐시 유지 시간·최대 개수(LRU) |
| `TARAANG_SIGNALS_FILE` | `data/signals_korea.json`(없으면 `data/signals_busan_merged.json` → `data/signals_busan.json`) | 신호 교차로 좌표(한국 전체). 파일이 없으면 모든 회전이 "신호 정보 없음" |
| `TARAANG_ROADS_FILE` | `data/roads_korea/`(타일 폴더, 없으면 `data/roads_geumjeong.json`) | 차로 수·제한속도. 폴더면 경로 근처 타일만 읽는다. 없으면 도로 조건을 보지 않고 경고 로그만 남긴다 |
| `TARAANG_ZONES_DIR` | `data/public/zones` | 보호구역·사고다발지역 GeoJSON 폴더. `korea_*.geojson`(한국 전체)이 있으면 그것, 없으면 `busan_*.geojson`. 둘 다 없으면 구역을 반영하지 않고 경고 로그만 남긴다 |
| `TARAANG_TILES_FILE` | `data/tiles/korea.pmtiles` | 앱 벡터 지도용 한국 전체 PMTiles(`HEAD`, 그리고 단일 Range 1MiB까지의 `GET /tiles/korea.pmtiles` → 206. Range 없음·여러 구간·큰 구간은 416, `Cache-Control: public, max-age=86400`). 없으면 404. 만들기는 `deploy/README.md` |
| `TARAANG_CLIENT_IP_HEADER` / `TARAANG_CLIENT_MAX_REQUESTS` / `TARAANG_CLIENT_WINDOW_S` / `TARAANG_CLIENT_TABLE_MAX` | `X-Real-IP` / `30` / `60` / `10000` | 접속자별 한도. 프록시가 덮어쓴 이 헤더(접속자 IP)로 동시 생성 1개, 창마다 `/v1` 요청 수를 센다. 넘으면 429 `RATE_LIMITED` + `Retry-After`. IP는 저장·기록하지 않고 프로세스마다 바뀌는 salt의 HMAC으로만 센다. 헤더가 없으면(직접 호출) 세지 않는다 |
| `TARAANG_SCHOOL_ZONE_BUFFER_M` | `150` | 어린이·노인보호구역 시설 중심 원 반경(30–500). 300이면 부산대 앞 순환 코스가 막힌다 |
| `TARAANG_WARMUP` | (빈 값: 끔) | 기동 직후 데우기 지점 `위도,경도;위도,경도`(8곳까지). 서버가 뜬 뒤 뒤에서 그 지점의 1·2·3단계 코스를 한 번씩 만들어 버린다(캐시에 넣지 않는다). 건마다 실제 요청과 같은 엔진 인자(`server.plan_kwargs`: 시설·제한속도 레이어 포함)와 마감을 건다. 양보는 계획 사이에서만 한다: 다음 계획을 시작하기 전에 실제 코스 요청이 만들어지는 중이면 끝날 때까지 기다리고, 이미 시작한 계획은 끝까지 돈다(최대 전체 상한만큼 실제 요청과 계산 스레드를 나눠 쓴다). 끝나면 `/internal/status`의 `warm`이 true, 로그 `warmup_done`. 왜: 갓 뜬 경로 엔진(JVM)은 처음 수십 요청이 몇 배 느리다(아래 동작 정책 "기동 직후") |
| `TARAANG_EXTRA_SIGNALS_FILE` | (빈 값: 끔) | 공공 신호등 레이어(`data/facilities_korea/public_signals.json`). 차량 신호등 점(등화 순서를 아는 3색·4색등, 보행등·경보등 제외)을 신호 레이어에 더해 "신호 있는 좌회전" 판정에 쓴다(3장 실측: 2단계 미충족 13 → 8칸) |
| `TARAANG_FACILITIES_DIR` | (빈 값: 끔) | 시설 레이어 폴더(`data/facilities_korea`). 주면 코스에 선택 필드 `facilities`(과속방지턱·속도 단속 카메라·신호 없는 횡단보도, 3장)를 싣는다. 코스당 0.5–4ms |
| `TARAANG_SPEED_LIMITS` | `1` | 코스에 선택 필드 `speedLimits`(구간별 제한속도, 3장)를 싣는다. `/v1/courses`와 `/v1/goal-course` 모두. 도로·구역 레이어가 아는 구간이 있을 때만 값이 생긴다. 코스당 0.3–1.2ms, 응답 크기 약 +11% |
| `TARAANG_SPEED_ROADS_FILE` | (빈 값) | 제한속도에만 쓰는 도로 타일 폴더(예: `data/roads_korea_v3`). 비우면 코스 선택에 쓰는 도로 레이어로 만든다. 코스 선택에는 영향이 없다. `data/` 아래 경로만, 지정했는데 없으면 기동 실패 |
| `TARAANG_NAV_FOLLOW` | `required` | **실험용.** 운영·compose·번들은 `required`만 쓴다: 앱 기본은 코스를 차량 내비에 보내지 않지만(설정 "차량 내비에도 코스 보내기", 기본 끔, `../tarang-android/ARCHITECTURE.md`), 켰을 때 내비가 같은 길로 가야 하므로 서버가 고르는 코스는 늘 내비 일치 코스다(사용자 결정 2026-11-26 "내비와 같은 길"). `off`는 내비 일치도를 재지 않고(확인 요청 0) 고르는 데도 쓰지 않으며, 내비 경고를 내지 않고 `debug.navMatch`가 null인 응답을 낸다(3장 실측 기록용) |
| `TARAANG_TURNS_FILE` | (빈 값: 끔) | 금지 회전 레이어(`data/turn_restrictions_korea.json`). 주면 확인된(OSM 회전 제한) 금지 회전을 하는 코스를 내지 않고, 구성 단계에서도 그런 회전을 피한다. 표준노드링크 출처(코드 뜻 추정)는 쓰지 않는다. 이 값과 `TARAANG_EXTRA_SIGNALS_FILE`·`TARAANG_FACILITIES_DIR`는 데이터 폴더(`data/`) 아래 경로만 받고(밖이면 시작할 때 실패), 지정한 파일·폴더가 없거나 깨졌으면 서버가 뜨지 않는다(조용히 꺼진 채 돌지 않게) |
| `TARAANG_NARROW_ROAD_RULES` | `0` | `1`(true)이면 좁은 길 규칙(`roads.py`): 편도 1차로 이면도로의 표준노드링크 제한속도를 믿지 않고, 차로·속도를 아는 편도 1차로·50 이하 tertiary를 한적한 길로, 이면도로 등급 편도 2차로·50 이하를 1단계 순환이 달려도 되는 길로 본다. 차로·속도가 채워진 타일(`roads_korea_v2`)용이고 아직 채택하지 않았다(3장) |
| `TARAANG_LEFT_PENALTY_S` | `0` | 1단계 round_trip의 좌회전 벌점(초, 0–600). 회전 비용을 아는 GraphHopper 그래프(`config.turncosts.yml`)에서만. 다른 그래프에 보내면 요청이 거부된다 |
| `TARAANG_COMPOSE_LEVELS` | `1,2,3` | 조건 기반 구성을 쓰는 단계(1–3, 빈 값이면 끔). 3장 |

동작 정책
- 입력: 위도 33–39, 경도 124–132, level 1–4, count 1–5(기본 3). 어긋나거나, 모르는·중복 인자, 쿼리 200자 초과, 본문 1KB 초과면 400 `INVALID_ARGUMENT`. 없는 경로(404/405)도 같은 오류 형식이다.
- 출발지는 소수점 3자리(약 100m, 앱이 보내는 자리수와 같음)로 반올림한 뒤 생성·캐시·로그에 쓴다. 캐시 키는 출발지 + level이다. count와 상관없이 5개를 한 번 만들어 두고 count만큼 잘라 준다(대체 안내·출처는 잘라낸 코스 기준으로 다시 쓴다). 메모리 캐시, TTL·LRU. 오류는 캐시하지 않는다.
- 같은 키의 동시 요청은 생성 작업 하나를 함께 기다린다. 앱 재시도가 GraphHopper 요청을 불리지 않는다.
- GraphHopper 연결 실패·타임아웃으로 503을 준 키는 10초(`TARAANG_NEGATIVE_TTL_S`) 동안 기억해 바로 503으로 답한다. 앱 재시도·여러 사용자가 죽은 경로 엔진에 요청을 쌓지 않게. 성공만 길게(10분) 캐시한다. 우리 전체 상한(`TARAANG_DEADLINE_S`)을 넘긴 503은 붐빈 것이지 경로 엔진 고장이 아니라 기억하지 않는다.
- 분석 중 예외(GraphHopper 응답은 `graphhopper.valid_path` 형식 검사를 이미 통과)는 우리 버그다. 나머지 seed로 응답하되 기록하고, 후보가 하나도 없으면 500 `INTERNAL`. 앱은 503만 다시 시도하므로 버그가 재시도로 불어나지 않는다.
- 부하 상한: 생성 1건이 GraphHopper 요청 28–113개(21곳 실측, 2026-11-26. 내비 경유지 확인을 자체 최단 경로로 먼저 가리기 전에는 44–336개, 3장 `waypoints`)이고 모든 생성이 GraphHopper 동시 요청 `TARAANG_GH_MAX_CONCURRENCY`(8)개를 나눠 쓴다. 서로 다른 키의 생성이 이미 `TARAANG_MAX_INFLIGHT`(4)개 돌고 있으면 새 키는 기다리지 않고 503 `UPSTREAM_UNAVAILABLE` "잠시 후 다시 시도해 주세요"(앱은 저장·번들 코스로 대체). 캐시 히트와 이미 도는 키에 합류하는 요청은 막지 않는다. uvicorn 동시 연결 64, keep-alive 5초.
  - 왜 4: 모의 GraphHopper(요청당 30ms, 동시 8, 내비 일치도가 늘 미달이라 확인 240개를 다 쓰는 최악, 2026-11-04) 실측. 마감이 없던 때는 상한 16에서 서로 다른 키 4개는 4.2초에 모두 200, 6개는 2개만 200, 16개는 16개 모두 503(전체 상한에 걸려 GraphHopper 요청 1,764개를 버림). 내비 확인 마감을 둔 뒤 상한 16이면 16개 모두 200이지만 round_trip이 GraphHopper를 나눠 써 내비 확인을 거의 못 하고(코스 80개 모두 `navMatch` null), 요청당 100ms면 round_trip만 5초라 전체 상한 직전이다. 상한 4면 16개 중 4개 200(4.0초, 요청당 100ms에도 4.0초)·12개 즉시 503이고 전체 상한에 걸려 버리는 생성이 없다. 계산상 요청당 100ms에서 구역 재생성까지 해도 round_trip은 4×48개 ÷ 초당 80개 = 2.4초다.
- 내비 확인 마감: 생성 시작부터 `TARAANG_NAV_DEADLINE_S`(4초)가 지나면 내비 경유지 확인을 멈추고, 일치도를 하나도 재지 못한 코스는 `navMatch` null(통과로 본다, 3장)로 준다(잰 값이 있으면 그 값으로 판정). 이미 만든 round_trip 후보를 전체 상한(503)으로 버리지 않게. 로그 `courses_generated`의 `nav_cut`, 확인 없이 나간 코스 `nav_unverified_seeds`, 잰 일치도가 모자라 빠진 코스 수 `nav_dropped_low`.
- GraphHopper 연결 실패·타임아웃·5xx·깨진 응답으로 후보가 하나도 없으면 503 `UPSTREAM_UNAVAILABLE` "경로 엔진에 연결할 수 없습니다". 전체 상한을 넘기면 503 `UPSTREAM_UNAVAILABLE` "잠시 후 다시 시도해 주세요". seed 일부만 실패하면 나머지로 응답한다.
- 경로가 없거나(바다 위 등, GraphHopper 4xx) 거리 이상치만 남으면 404 `NO_COURSE`.
- 그 밖의 예외는 500 `INTERNAL`, 응답에 내부 정보(스택트레이스)를 넣지 않는다. 미들웨어 안에서 잡아 보안 헤더를 붙이고 `unhandled` JSON 로그 한 줄(스택트레이스는 `exc` 필드)로 남긴다.
- 서버는 재시도하지 않는다. 요청 하나가 seed 24개를 병렬로 보내 일부 실패를 흡수하고, 재시도는 앱(GET 2회, 지수 백오프)이 한다.
- API 문서 화면(/docs, /openapi.json)은 열지 않고 CORS를 허용하지 않는다. 응답에 `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`.
- 로그: 한 줄 JSON. 위치는 반올림한 값만 남기고 쿼리스트링은 남기지 않는다(uvicorn 접근 로그는 끔).
- 응답 시간(로컬 GraphHopper, 부산 9개 지점 × 단계 1–4, count 5, seed 24, 구역·도로 속성 반영, 2026-10-22): 캐시 미스 p50 158ms·p95 331ms·최대 380ms, 캐시 히트 p50 3.0ms·p95 16ms. 목표는 3초·100ms.
- 기동 직후(2026-11-26 운영 실측: 재시작 뒤 첫 요청이 강남역 1단계 44.8초·3단계 13.2초): 원인은 갓 뜬 경로 엔진(JVM)이다. 로컬 재현(같은 그래프의 별도 컨테이너, CPU 1.5·메모리 2GiB·`-Xmx1500m`, 동시 8): 재시작 직후 강남역 1단계 5.96초(round_trip 구간 4.5초, 가장 느린 요청 3.0초 = 요청 타임아웃), 다시 부르면 1.2초. `TARAANG_WARMUP=35.231,129.084`로 부산대 1·2·3단계를 한 번씩 데운 뒤(10초)에는 강남역 첫 요청 2.30초·3단계 0.50초·양재 1.40초. 파이썬 쪽 지연 적재(도로 타일 등)는 첫 요청 0.1–0.3초라 주원인이 아니다. 로그 `courses_generated`의 `ms`(net·round_trip·compose·extra·choose 구간별 ms)로 운영에서 어디가 느린지 볼 수 있다. 공개 `/healthz`는 `{"status","graphhopper"}`만 준다. 읽어 둔 레이어 크기(`layers`)·데우기(`warm`)·켜진 설정은 루프백에서만 답하는 `/internal/status`와 기동 로그 `startup`에 있다.
- 동기 계산은 계산 스레드 하나에서(`engine._cpu`): 도로 그래프·순환 구성·내비 경로 예측·경로 분석을 async 함수 안에서 바로 돌리면 그동안 이벤트 루프가 멈춰 `/healthz`·`/tiles`까지 밀렸다. 실측(로컬, 코스 10건을 차례로 만드는 동안 25ms마다 `/healthz`): 최대 917 → 116ms, p95 294 → 54ms, 100ms 넘은 횟수 27 → 1. 내비 확인 마감(`TARAANG_NAV_DEADLINE_S`)이 지났으면 구성·늦은 구성을 시작하지 않고(`composed.skipped`), 순환 구성 루프도 남은 시간을 넘기면 그때까지 찾은 것으로 끝낸다. 내비 확인 상한(3×count)은 늦은 구성 뒤 다시 고를 때도 이어서 센다(새 순환 몫 count개는 남긴다).

## 3. 코스 선택 규칙

| 단계 | 목표 거리 | 도로 | 보호구역·사고다발지역 | 조건 |
| --- | --- | --- | --- | --- |
| 1 출발·정지 | 2km | 고속도로·자동차전용도로·연결로 차단, 간선 0.2배, 제한속도 60 초과 0.1배 | 어린이·노인보호구역 0.05배, 사고다발지역 차단 | 한적한 길의 좌회전 ≤2(그 밖의 신호 정보 없는 좌회전 0), 신호 좌회전 ≤2, 유턴 0, 회전교차로 0, 제한속도 50 초과 구간 0, 편도 3차로 이상 구간 0(금정구만), 제한속도 모르는 간선 구간 0. 딱 맞는 코스가 없으면 1000·1500m 순환을 더 본다 |
| 2 기술 하나 | 3km | 고속도로·자동차전용도로·연결로 차단, 제한속도 60 초과 0.3배 | 1단계와 같음 | 신호 좌회전 ≥2, 한적한 길의 좌회전 ≤3(그 밖의 신호 정보 없는 좌회전 0), 유턴 0, 회전교차로 0 |
| 3 기술 조합 | 4.5km | 고속도로 차단, 자동차전용도로 0.2배, 간선 허용, 제한속도 70 초과 0.3배 | 셋 다 0.5배 | 기술 2종 이상, 한적한 길의 좌회전 ≤4(그 밖의 신호 정보 없는 좌회전 0), 유턴 ≤1 |
| 4 목표 경로 | 6km | 고속도로 차단, 자동차전용도로 0.5배 | 반영 안 함 | 기술 2종 이상, 유턴 ≤2, 신호 정보 없는 좌회전 허용 |

- **조건 기반 구성(1단계, `practice_graph.py` + `composer.py`, `engine._composed`)**: round_trip 24개에 조건에 딱 맞는 코스가 없을 때 쓴다(`TARAANG_COMPOSE_LEVELS`, 기본 `1,2,3`, 빈 값이면 끔. 아래는 1단계 설명이고 2·3단계는 이 묶음 끝의 "2·3단계 구성").
  - 왜: 진단(21곳, 요청 좌표 반경 1km 도로 레이어)에서 한적한 길(`roads._quiet_way`) 덩어리는 거의 어디에나 있다. 강남역 최대 덩어리 25.7km·독립 순환 75개·요청 좌표에서 55m, 잠실 28.9km·130개·34m, 제주 43.4km·144개·25m. 드문 곳은 판교(1.4km, 순환 0)뿐이고 목동·주엽·정자·상무·영통은 큰 덩어리가 400–700m 떨어져 있다. round_trip은 요청 좌표에서 무작위 방향으로 돌아 이 망을 쓰지 못했다.
  - 그래프: 도로 레이어 way 좌표(OSM 노드)로 교차로(이웃 ≠ 2) 사이를 사슬로 잇고, 일방통행 방향을 지킨다. 사슬마다 한적한 길 여부. 연습 구역 = 한적한 사슬의 연결 성분.
  - 순환: 요청 좌표 1000m 안의 교차로에서 시작하는 깊이 우선 탐색. 교차로마다 오른쪽을 먼저 펼쳐 가장 작은 블록(시계 방향 = 전부 우회전)을 먼저 닫고, 직진을 섞으면 이웃 블록을 합친 순환이 된다. 좌회전은 한적한 교차로에서 1단계 상한(2)까지, 되돌아가기·같은 사슬 두 번 금지, 길이 700–2400m(블록 한 바퀴부터. round_trip 코스의 하한 1000m보다 짧은 순환은 같은 조건의 보통 길이 코스 다음 순위다). 시작 교차로당 1,500 상태, 최대 36개. 무작위 없음(같은 입력 → 같은 결과).
  - **내비가 따라가는 순환을 직접 만들기(`composer.compose_nav_loops`)**: 시작 교차로 S(가까운 12곳)와 두 교차로 W1·W2를 골라 S → W1 → W2 → S를 각각 내비 비용 최단 경로(모든 길을 쓰는 그래프, `Chain.cost`)로 잇고, 세 구간이 모두 한적한 길·막힌 구역 밖이며 같은 교차로를 두 번 지나지 않고 좌회전 제약을 지키는 것만 남긴다. 차량 내비는 경유지 2개 사이를 최단 경로로 잇기 때문에 경유지를 W1·W2에 두면 순환 그대로 안내한다(생성 단계의 내비 추종 제약). 경유지 후보(W1·W2를 30m 지난 점, 30m 앞 점, 그 자리)를 `Loop.via`로 넘겨 내비 확인에서 먼저 시험한다. 깊이 우선 탐색 순환보다 먼저 확정한다. 왜: 깊이 우선 탐색은 시작 교차로 한 곳 주변의 순환만 내서, 순환을 60개로 늘려도 예측 내비 일치 0.95 이상이 양재·제주·삼산·정자·잠실 모두 0개였다.
  - 확정: 순환 위 점을 100m 간격 경유지로 GraphHopper `route`(`pass_through`, 큰길 강한 감점 맞춤 모델)에 보내고, 확정 경로를 기존 분석으로 다시 채점한다. 확정 경로 길이가 순환과 25% 넘게 다르거나 겹침(`route_match`)이 0.8 미만이면 버린다. 버려졌거나 위반이 생긴 순환만 200m 간격으로 한 번 더 보낸다(강남역: 같은 순환이 200m에서는 한적한 좌회전 4곳, 100m에서는 위반 없음).
    - 순서와 멈춤(요청 줄이기): 순환마다 자체 최단 경로(아래 `waypoints`의 예측)로 내비 일치도를 먼저 예측해, 따라갈 만한 순환(예측 ≥ 0.80)부터 6개씩 확정하고 조건에 맞는 후보가 고를 개수만큼 모이면 멈춘다. 따라가지 못할 순환은 조건에 맞는 후보가 하나도 없을 때만, 하나 나올 때까지 확정한다(대체 코스용). 최대 24요청·1.5초는 그대로, 21곳 실측 0–24요청(전에는 순환 수 × 2).
    - 막힌 구역: 확정 모델이 막는 사고다발지역에 걸친 사슬은 구성 단계에서 뺀다. GraphHopper가 그 길을 쓰지 않아 확정 경로가 돌아가 버려지기 때문이다(노원 확정 23개 중 22개, 둔산 24개 모두 버려지던 원인. 도로 레이어와 GraphHopper 그래프의 불일치가 아니었다).
    - 같은 순환의 100m·200m 확정을 둘 다 후보로 내던 것을 그만뒀다(거의 같은 코스가 2개씩 나왔다: 강남역 3개 중 2개).
  - 코스: 순환 시작 교차로에서 시작·끝난다. 4.1 선택 필드 `destination`(내비 목적지)에 그 점을 넣고, 요청 좌표에서 100m보다 멀면 경고 `코스는 지금 위치에서 약 Nm 떨어진 곳에서 시작해요`(누가 그곳까지 안내하는지는 말하지 않는다: 앱의 기본 시작 방식은 차량 내비에 코스를 보내지 않는다). 응답 `origin`은 요청 좌표 그대로다. 내비 확인은 시작점에서 출발해 시작점으로 돌아오는 경로로 잰다. id seed는 1000 + 순환 번호 × 2 + 간격 번호(100m 0, 200m 1).
  - 그 뒤에도 round_trip에 딱 맞는 코스가 없으면 1000·1500m round_trip을 더 본다(구성한 순환은 내비 확인에서 빠질 수 있어 대체 후보를 남긴다). 구성한 후보(순위 앞 2 × count개만: 위반 0이라 내비 확인을 다 쓰면 round_trip을 재지 못한다)와 round_trip 후보를 한 줄로 세워 같은 규칙(`select`, `choose_navigable`)으로 고른다.
  - 순위: 같은 위반이면 지름길(`Loop.chords`: 순환에 없는 길로 순환 위 두 교차로를 바로 잇는 사슬) 적은 순환이 먼저다. 실측 구성 순환 46개에서 지름길 0개는 내비 일치 평균 0.80(0.80 이상 8/17), 2개 이상은 0.72(6/28).
  - 내비 확인 뒤 고르는 순서(`engine._choice_tier`, `choose_navigable`): 조건 충족 + 내비 일치 ≥ 0.95 → 조건 충족 + 일치 ≥ `NAV_FOLLOW_MIN`(0.80, 경고 `내비 안내가 코스와 다를 수 있어요 — 화면의 코스 선을 따라가 주세요`) → 조건 충족이지만 일치가 더 낮은 코스 중 가장 잘 맞는 1개(같은 경고) → 위반이 있어도 내비가 따라가는 코스 → 가중 위반(`fallback_cost`)이 가장 적은 1개. **조건에 딱 맞는 코스가 하나라도 있으면 위반 있는 코스로 채우지 않는다**(count보다 적게 나온다). "조건은 맞지만 내비가 다르게 안내할 수 있음"이 "조건 미충족"보다 낫다는 사용자 판단(2026-11-26)이다. 0.80 근거: 구성 순환 37개에서 일치 ≥ 0.80이면 내비가 덮지 못한 코스 258–438m(블록 변 1–2개), 0.76–0.79는 428–857m.
  - 경유지 2개 배치는 지금 방식(회전 기준 + 비율 격자 16쌍)을 그대로 쓴다. 모서리 직후 두 점을 고르게 나누는 12쌍을 더 재 봐도 엄격 순환 37개 평균 일치 0.763 → 0.771, 0.95 이상 6 → 6개라 넣지 않았다.
  - 실측(21곳, 로컬, count 3): 1단계 조건 충족 출발지 3 → 11곳(그중 내비 일치 ≥ 0.95 5곳, 0.80–0.95 경고 4곳), 나빠진 곳 0. 2·3단계 나빠진 곳 0. 응답 1단계 p50 0.60 → 0.48초, 최대 1.56 → 0.91초. GraphHopper 요청(내비 확인 포함) 최대 216 → 240. 한계: 차량 내비 경유지가 2개뿐이라 작은 블록 순환은 내비가 그대로 따라가지 않는 경우가 많다. 도로 레이어에 아파트 단지 안 길(`service`)은 없다.
  - 실측(21곳, 로컬, count 5 = 서버 조건, 2026-11-26. 전 = 위 판, 후 = 내비 추종 순환 + 범위 1000m·700m + 고르는 순서 변경): 위반 있는 코스가 하나라도 나가는 칸(앱 기본 count 3) 1단계 14 → 3(주엽·해운대·둔산), 2단계 19 → 16, 3단계 15 → 10. 1단계 1위가 조건 충족 + 내비 일치 ≥ 0.95인 곳 5 → 12곳. 남는 3곳: 해운대는 한적한 길 덩어리(4.9km)에 조건에 맞는 순환이 없고, 주엽은 806m 떨어진 순환 36개가 모두 확정에서 버려지며, 둔산은 사고다발지역(반경 100–300m 원 15개, 2020–2024년 보행자·자전거 사고)이 한적한 길 덩어리를 5.7 → 0.7km로 끊는다(차단은 그대로 뒀다).
  - 같은 코스 한 번만(`composer.distinct_loops`, `engine._distinct_courses`): 순환끼리 점의 80% 이상을 함께 지나거나 고른 코스끼리 경로 겹침(`route_match`)이 0.8 이상이면 같은 코스로 보고 앞 순위 하나만 낸다(강남역 1단계가 같은 순환의 변형 3개를 냈다). 1단계 순위는 위반 → 한적한 좌회전이 적은 순 → 1.0–1.7km(`EASY_RANGE_M`) → 보호구역 진입 → 지름길·시작 거리·길이 순.
  - 시작 교차로 고르기: 허용 사슬로 이어진 덩어리 길이가 순환 하나(700m)도 안 되는 교차로는 건너뛴다(자투리 길이 시작점 12자리를 다 차지해 조금 먼 쓸 만한 덩어리에 닿지 못했다: 주엽 미충족 → 충족, 정자 내비 0.69 → 1.0). 1단계 순위 맨 앞에 "어린이보호구역을 지나지 않는 코스"를 뒀다(강남역 1위만 바뀜).
  - 순위 보탬(2026-11-26): 1단계는 보호구역 없는 코스 → 좌회전(한적·신호 합계) 적은 순 → 회전 4곳 이하(`EASY_TURNS`, 우회전만으로 도는 블록 한 바퀴) → 1.0–1.7km → 회전 적은 순. 3단계는 조건 충족 코스끼리 신호 좌회전이 든 코스 → 큰길 구간(편도 3차로 이상·제한속도 모르는 간선)이 든 코스 → 우회전 + 한적한 좌회전뿐인 코스 순이다(기술 조합 단계답게).
  - **내비 일치 끄기(`TARAANG_NAV_FOLLOW=off`, `engine.choose_plain`)** 실측(채택안 구성, 21곳, required → off): 미충족 칸은 같다(1·2·3단계 2 · 13 · 2). 1위가 내비 경고 없이 조건 충족인 곳 1단계 13 → 19, 2단계 4 → 8, 3단계 13 → 19곳(required에서는 조건은 맞지만 내비 일치가 낮아 경고가 붙던 코스들). GraphHopper 호출 p50 1단계 84 → 77, 2·3단계 33·35 → 24. CPU p50 2단계 0.35 → 0.19초, 3단계 0.52 → 0.24초(예측망을 만들지 않는다). 구성은 같은 방식(세 구간 최단 경로 순환이 먼저)이다: 깊이 우선 탐색 순환만 쓰면 확정에서 유턴·좌회전이 생겨 1단계 미충족이 5칸으로 늘었다.
  - 공공 신호등 더하기(`TARAANG_EXTRA_SIGNALS_FILE`, `server.vehicle_signal_points`) 실측(채택안 구성, 21곳): 미충족 칸 2단계 13 → 8(강남역은 내비 경고가 사라지고, 양재·잠실·목동·상계·노원이 충족으로: 모두 서울), 3단계 2 → 1(영통), 1단계 그대로 2. 1위가 조건 충족 + 내비 일치 ≥ 0.95인 곳 2단계 4 → 8, 3단계 13 → 17곳. 나빠진 칸 없음. 신호 점 18,662 → 107,517(차량 신호등만). 남은 2단계 8칸(판교·송도·둔산·세종·수성·영통·청주·제주)은 대부분 이 레이어가 비어 있는 시도다.
  - 늦은 구성(`engine.plan`): 내비 확인을 해 보니 1위가 "조건 충족 + 내비가 따라감"이 아니면 한 번 더 구성한다. 2·3단계는 round_trip에 조건 충족 코스가 있어 구성을 건너뛴 경우에(그 코스의 내비 일치가 낮을 때), 1단계는 앞서 구성했더라도 설계 순환을 더 넓게(시작 교차로 24곳 × W1 60개, `COMPOSE_WIDE_NAV`) 찾는다. 앞서 잰 코스는 다시 재지 않는다. 실측(채택안 + 공공 신호등, 21곳): 1위가 조건 충족 + 내비 일치 ≥ 0.95인 곳 1단계 13 → 16(잠실·삼산·영통), 2단계 8 → 11(양재·상계·상무), 3단계 17 → 20(주엽·송도·부산대: 조건 충족인 20곳 모두). 미충족 칸은 그대로(2 · 8 · 1), 나빠진 칸 없음. 남은 "충족 + 내비 경고" 1위: 1단계 목동 0.90·판교 0.82·상무 0.84(셋 다 조건에 맞는 순환이 하나뿐), 2단계 주엽·해운대.
  - 2단계 남은 8칸의 사유(신호 좌회전 2회를 넣지 못한다): 신호 점이 없거나 드문 곳 5(청주: 반경 1.5km 그래프 교차로 1,052개 중 신호 교차로 0, 세종 6/330, 수성 9/897, 제주 17/1,666, 송도 20/345: 공공 신호등 레이어에 이 시도가 없다), 신호 교차로는 있는데 조건에 맞는 순환이 없는 곳 3(판교 41/293: 세 구간 최단 경로 순환이 하나도 없다, 영통 34/404·둔산 44/1,010: 순환은 있지만 신호 교차로에서 좌회전하는 것이 없다. 둔산은 사고다발지역 차단도 겹친다).
  - 코스 선택 필드 `facilities`(`engine.course_facilities`, `TARAANG_FACILITIES_DIR`): `{"speedBumps":[{lat,lon,alongM}], "speedCameras":[{lat,lon,alongM,speedLimitKmh}], "unsignalizedCrossings":[{lat,lon,alongM}]}`. 진행 거리순, 종류마다 40개까지, 없는 종류는 키를 빼고 하나도 없으면 필드를 싣지 않는다. 좌표가 주소 대표점인 과속방지턱(approx)·옆길 위의 점·제한속도 모르는 카메라는 뺀다. 레이어에 없다고 시설이 없는 것은 아니다. 순위에는 쓰지 않는다.
  - 코스 선택 필드 `speedLimits`(`engine.speed_limits`, 2026-11-26): `[{"fromM","toM","kmh","source"}]`, 진행 거리 오름차순·겹침 없음, 최대 60구간, 모르는 구간은 뺀다. 왜: 차량 내비에 코스를 넘기지 않으면 내비가 제한속도를 주지 않아(에뮬레이터는 0) 과속·보호구역 속도 코칭이 돌지 않는다. 만드는 법: 분석의 큰길·빠른 길 판정과 같은 매칭(`roads.match`: 경로를 10m 간격으로 짚어 15m 안·진행 방향 ±30° 안의 way)으로 표본마다 way의 제한속도와 출처를 읽고(`roads.speed_samples`), 어린이보호구역 원 안의 표본은 구역 제한속도로 바꾼다(관측값이 더 낮지 않을 때, `zones.school_limits`). 같은 값이 이어지면 합치고 30m 미만 조각은 이웃에 붙인다. `source`: `observed`(OSM maxspeed·표준노드링크) / `estimated`(5030 어림값) / `zone_estimated`(보호구역 원 어림). 20km/h 미만 관측값(표준노드링크에 10km/h인 이면도로가 섞여 있다)은 모름으로 둔다. 60km/h를 넘는 값은 그럴 만한 길에서만 믿는다(`roads.doubtful_fast_limit`): 이면도로 등급은 출처와 상관없이, 표준노드링크 값은 간선(motorway·trunk·primary와 연결로)이 아니면 모름. OSM이 직접 단 secondary·tertiary의 70은 둔다.
    - 관측값이 덮는 비율(길이 가중, 번들 9개 + 표본 5곳 × 1–3단계 1위 = 24코스): 지금 타일 관측 20%·어림 69%·보호구역 11%·모름 0%, v3 타일(`TARAANG_SPEED_ROADS_FILE=data/roads_korea_v3`) 관측 61%·어림 29%·보호구역 10%. 지금 타일의 관측값은 금정구(표준노드링크)에 몰려 있다(부산대 번들 9개 0–60%, 서울 3곳은 0–11%). v3는 서울·해운대 2·3단계가 55–100%가 되고 1단계(이면도로 순환)는 대부분 어림값 그대로다(강남역 10%, 양재 0%, 잠실 33%, 해운대 100%).
  - 좁은 길 규칙에 "residential·30km/h 이하·편도 2차로도 한적"을 더하는 안(송도·세종)은 타일 v3에서 재 봐도 미충족 칸이 그대로(1단계 6)라 넣지 않았다. 지금 타일(`roads_korea`)에서는 그 길들의 차로를 몰라 이미 한적한 길이다.
  - **2·3단계 구성**(`compose_nav_loops(signal=)`, `engine._composed`): round_trip에 딱 맞는 코스가 없을 때, 반경 1.5km 그래프에서 고속도로·연결로·막힌 구역만 빼고 내비 추종 순환(S·W1·W2 최단 경로)을 만든다. 좌회전은 신호 교차로(신호 좌회전, 30m 안 신호 점)나 한적한 교차로(단계 상한까지)에서만 허용하고, 2단계는 신호 좌회전 2회 이상, 3단계는 좌회전 1회 이상(기술 2종)인 순환만 남긴다. 큰 교차로는 30m 미만 사슬로 나뉘어 있어 그 조각을 건너뛰고 앞뒤 긴 사슬의 방위 차로 회전을 센다. W1 후보는 S에서 목표 길이의 1/3쯤 떨어진 교차로와 먼 교차로를 번갈아 24개, 시작 교차로는 600m 안 4곳. 확정 경유지 간격은 순환 길이 / 22 이상으로 늘린다(경유지 24개가 한 바퀴를 덮게).
    - 실측(채택안 구성 = 금지 회전 걸러내기 + 회전 제한 그래프, 21곳): 미충족 칸 2단계 15 → 13(부산대·삼산), 3단계 9 → 2(판교·영통만 남음), 1위가 조건 충족 + 내비 일치 ≥ 0.95인 곳 3단계 6 → 13곳. 나빠진 칸 없음. 2단계가 덜 줄어든 이유: 신호 좌회전 2회를 넣은 순환이 21곳 중 6곳에서만 나온다(부산 밖은 신호 점이 OSM뿐이다).
  - 공공데이터 추가분 평가(21곳 × 1–3단계, 로컬, 2026-11-26. 미충족 칸 = 위반 있는 코스가 나가는 칸, 1·2·3단계 순):
    - 지금 구성(기존 타일, 8989 그래프): 2 · 16 · 10. 고른 코스(앞 3개) 127개 중 확인된(OSM) 금지 회전이 든 코스 13개(1위 7곳).
    - + 금지 회전 걸러내기(`TARAANG_TURNS_FILE`) + 회전 제한 그래프(8990): 2 · 15 · 9. 금지 회전 코스 0개. 그래프가 회전 제한을 지켜 걸러낼 후보가 61 → 9개(1단계)로 줄고, 주엽 2·3단계가 충족으로 바뀐다. 응답 p50 0.35 → 0.39초(그래프 응답이 3–4ms → 7–15ms). 내비 예측은 새 그래프에서도 맞는다(198코스 3,168쌍: 차이 평균 0.017, 따라가는 코스 65개 중 63개를 예측 1위 쌍으로 잡음). **채택안.**
    - 타일 v2(`roads_korea_v2`)만 바꾸면 4 · 17 · 11, 좁은 길 규칙까지 켜도 1단계 6칸이라 **채택하지 않았다.** 원인: 표준노드링크 값이 붙어 이면도로가 한적하지 않게 된 곳(송도: 이면도로 76개 중 48개가 왕복 4차로, 삼산: 왕복 2차로 26개가 60km/h), 판교·세종·제주는 조금 떨어진 순환(687–718m)이나 155m 한 구간(제주, 왕복 4차로)이 빠진다. 값이 맞다면 지금 타일의 "충족"이 차로를 몰라서 통과한 것이므로, 표본 확인 뒤 다시 정한다.
    - 좌회전 벌점 20초(새 그래프, 1단계): 주엽 1칸만 달라져 기본으로 켜지 않는다.
  - 계산 줄이기(파이썬 CPU, 첫 요청 로컬 3회 중 최소: 강남역 0.69 → 0.43초, 상계 0.92 → 0.43초, 부산대 0.34 → 0.08초): 거리 이상치 round_trip은 분석하지 않는다(멀리 나간 경로 하나가 도로 타일 9장을 새로 읽게 했다), 도로 레이어는 이미 만든 더 큰 타일 묶음을 다시 쓴다(`TiledRoadLayer.layer_for`), 깊이 우선 탐색 순환은 설계한 순환으로 조건 충족 후보가 3개(`COMPOSE_ENOUGH`) 모이지 않을 때만 찾는다, 설계한 순환은 가까운 시작점에서 서로 다른 12개를 찾으면 멈춘다.
- 회전 판정(GraphHopper instruction sign): -2/-3 좌회전, 2/3 우회전, -98/-8/8 유턴, 6 회전교차로. 약간 꺾기(±1), 차로 유지(±7)는 기술로 세지 않는다.
  - round_trip 경유지(sign 5) 바로 뒤 instruction은 꺾임과 상관없이 sign 0으로 온다. 그 자리만 경로 기하로 다시 본다: 지점 앞뒤 20m(옆 instruction 시작점까지)의 방위 차가 45° 이상이면 좌·우회전, 150° 이상이면 유턴(`analysis.via_turn_sign`). 신호 유무 규칙은 같다. 도로만 휜 곳을 회전으로 세지 않게, 도로 레이어(`roads.junction_arms`)가 그 점을 알면 길 팔 3개 이상(교차로)일 때만 좌·우회전으로 센다. 레이어가 모르면(금정구 밖 등) 세되 신호 근거 `VERIFIED`를 `ESTIMATED`로 낮춘다(`UNKNOWN`은 그대로). 유턴은 팔 수를 보지 않는다.
- 신호 유무: 회전 지점 30m 안에 신호 레이어(아래 6장) 점이 있으면 `VERIFIED`, 없으면 `UNKNOWN`. 좌회전이 `UNKNOWN`이면 `LEFT_TURN_UNKNOWN`(비보호 간주)이다.
  - **한적한 길의 좌회전**(내부 분류, 응답 skill은 그대로 `LEFT_TURN_UNKNOWN`): 그 교차로(3m 안)에 모인 도로 레이어 길이 **모두** `residential`·`living_street`·`unclassified`이고, 차로를 알면 편도 1차로 이하, 제한속도를 알면 50km/h 이하(5030 어림값 포함)인 곳(`roads.junction_quiet`). 도로 레이어가 모르는 교차로는 한적하다고 보지 않는다. `tertiary`는 차로를 모르면(한국 전체 레이어 way의 87%가 차로 모름) 왕복 4·5차로인 경우가 흔해 넣지 않는다(보수 판정). 큰길(간선·secondary)이나 넓은·빠른 길과 만나는 비보호 좌회전은 단계 1–3에서 계속 0이다.
  - 1단계 상한 2는 실측(13곳 × 1단계, 상한 1·2·3): 조건에 딱 맞는 코스가 있는 출발지 1·2·2곳이라 2에서 멈췄다(3은 늘지 않고 초보 2km 코스에 마주 오는 차를 보고 도는 좌회전만 늘린다). 2·3단계는 1단계보다 적게 허용하지 않는다(3·4).
- 거리 이상치(목표의 0.5배 미만, 1.5배 초과)와 같은 경로(seed만 다른 것)는 뺀다.
- 도로 속성(`roads.py`, 한국 전체 OSM + 금정구는 표준노드링크): GraphHopper 경로에는 OSM way id가 없어(넣으려면 그래프를 다시 만들어야 한다) 경로를 10m 간격으로 짚어 15m 안·진행 방향 ±30° 안의 가장 가까운 way에 붙인다. 방향 조건 때문에 큰길을 가로지르는 것은 그 큰길로 세지 않는다.
  - 1단계 조건: 관측 제한속도(OSM·표준노드링크) 50km/h 초과 구간, 왕복 기준 6차로 이상(편도 3차로, 일방통행은 차로 수 ×2) 구간이 없어야 한다. 30m 미만으로 스치는 곳과 출발·도착 150m(사용자가 고른 출발 도로)는 세지 않는다. 문장: `제한속도 50km/h보다 빠른 길이 1구간 있어요`, `편도 3차로 이상 큰길이 1구간 있어요`.
  - 편도 2차로(왕복 4차로 상당)는 보통 시내 주행이라 조건·경고 없이 `debug.road.stretches.MULTI_LANE_ROAD`에만 센다.
  - `source: default_5030`(이면도로 30·간선 50 어림값)은 ESTIMATED다. 빠른 길 판정에 쓰지 않고, `debug.road.speedEstimatedShare`로 따로 센다.
  - 도로 데이터가 없는 곳(타일 없음)은 "모름"이라 위반으로 세지 않는다.
  - 제한속도 관측값이 없는 간선(motorway·trunk·primary와 그 _link, 금정구 밖은 대부분, `source: class_unverified`)은 `MAJOR_ROAD`로 따로 세고 1단계에서 피한다(`큰길이 1구간 있어요`). 금정구 밖은 OSM `maxspeed`가 길이 기준 약 9%만 있어, "모름"을 위반 아님으로 두면 1단계 코스에 빠른 큰길이 경고 없이 들어가기 때문이다. 구간이 있을 때만 `debug.road.stretches.MAJOR_ROAD`가 생긴다.
- 자료가 모자란 지역 기록(`engine.region_notes`, 코스 `debug.notes`. 사용자 문장이 아니다, 아래 "사용자 문장"): 신호 레이어에 출발지 1.5km 안 점이 하나도 없으면 `이 지역은 신호등 정보가 없어 좌회전을 모두 신호 정보 없는 쪽으로 봤어요`, 고른 코스 중 하나라도 관측 제한속도가 있는 길이 30% 미만이면 `이 지역은 도로 제한속도 정보가 부족해요`. 레이어 파일 자체가 없으면(배포 문제) 말하지 않는다. 출처 문구는 범위가 출발지를 덮을 때만 붙는다(부산 공공 신호, 금정구 노드링크).
  - 코스 `debug.road`: `{"maxSpeedKmh":50,"maxSpeedConfidence":"VERIFIED","matchedShare":1.0,"speedVerifiedShare":0.76,"speedEstimatedShare":0.24,"stretches":{"FAST_ROAD":0,"WIDE_ROAD":1,"MULTI_LANE_ROAD":1}}`. 비율은 경로 길이 기준.
- 정렬: 조건 위반 합계가 적은 순, 같으면(1–3단계) 어린이보호구역 진입이 적은 순, 그다음 짧은 순. 조건을 모두 만족하는 코스가 count개보다 적으면 위반이 적은 코스로 채운다.
- 보호구역·사고다발지역(`zones.py`, `levels.zone_factors`)
  - 요청마다 출발지에서 목표 거리 0.75배 안의 구역을 모아 종류별로 합치고 10m로 단순화해 GraphHopper `custom_model.areas`로 보낸다(부산대 앞 1–3단계 8–24KB). 어린이·노인보호구역은 시설 좌표 중심 150m 원(16각형), 사고다발지역은 원문 폴리곤 중 2020년 이후.
  - 짝수 seed는 감점·차단 모두, 홀수 seed는 차단(사고다발지역)만 쓴다. 감점을 모든 seed에 걸면 후보가 한쪽으로 몰려 조건에 딱 맞는 코스가 23 → 12개로 준다(아래 6장 측정). 보호구역 회피는 위 정렬의 두 번째 기준으로 다시 반영된다.
  - 차단 구역 중 출발지 100m 안의 것은 뺀다(출발 도로를 못 찾는다). 그래도 구역 때문에 고를 코스가 없으면 구역 없이 한 번 더 만든다(`zones_relaxed` 로그). seed 일부가 GraphHopper 오류여도 다시 만들고, 모두 오류(경로 엔진 고장)면 다시 만들지 않는다.
  - 경로가 어린이보호구역 원에 들어가는 지점마다 `SCHOOL_ZONE` maneuver(`confidence: "ESTIMATED"`)를 넣고 `skillCounts`에 센다. 원을 나와 50m 안에 다시 들어가면 한 구역으로 본다. 단계의 "기술 2종 이상"에는 세지 않는다.
  - 경고 문장: `어린이보호구역을 지나요 — 시속 30 이하로 천천히`(여러 곳이면 `어린이보호구역 2곳을 지나요 — …`), 코스 `debug.notes`에 `어린이보호구역은 학교·유치원 등 시설 주변 150m로 어림한 범위예요`.
- 사용자 문장과 기계용 값을 나눈다(2026-11-26: 사용자에게 보일 필요 없는 문장은 모두 뺐다). `warnings`는 운전에 필요한 것만 쉬운 말로, `dataNotes`는 `[]`다(ARCHITECTURE.md 4.1). 엔진 사정 설명(`신호등 정보가 없는 좌회전은 어려운 쪽으로 보고 골랐어요`, 대체 선택 `N단계 조건에 딱 맞는 코스가 없어…`, 보호구역 어림, 지역 자료 부족, 목표 경로의 `이 길의 신호 정보 없는 좌회전은…`)은 코스 `debug.notes`에만 남긴다(측정용, 앱은 `debug`를 무시한다). `/v1/route-skills`의 `dataNotes`도 `[]`다.
  - 데이터 출처 표기(신호·구역·도로 레이어 출처, 맨 끝 OSM)는 `dataNotes`에 섞지 않고 응답 최상위 `attributions`(문자열 목록)에 둔다. `/v1/courses`·`/v1/route-skills`·`/v1/goal-course` 모두 같다.
  - 신호등 정보 없는 좌회전은 단계가 허용해도 항상 맨 앞에: `신호등 정보가 없는 좌회전 1곳 — 출발 전에 지도에서 확인해 주세요`(한적한 길의 좌회전은 빼고 센다), 한적한 길의 좌회전은 `한적한 길의 신호 없는 좌회전 1곳 — 마주 오는 차를 보고 천천히 도세요`. 그다음 어린이보호구역 경고.
  - 그 밖의 `warnings`(`levels.user_message`): `유턴이 1곳 있어요`, `회전교차로가 1곳 있어요`, `제한속도 50km/h보다 빠른 길이 1구간 있어요`, `편도 3차로 이상 큰길이 1구간 있어요`, `큰길이 1구간 있어요`(제한속도를 모르는 간선). 단계 조건을 못 채웠다는 엔진 사정(신호 좌회전 부족, 기술 종류 부족, 우회전·신호 좌회전이 많음)은 문장으로 내지 않고 `debug.violations`에만 남는다.
  - 대체 선택이면 코스 `debug.notes`에 `1단계 조건에 딱 맞는 코스가 없어 가장 가까운 코스를 골랐어요`(조건 충족 코스가 있으면 위반 코스를 내지 않으므로 `…N개뿐이라…` 꼴은 이제 나오지 않는다)
  - 대체 코스 순서(`engine.fallback_cost`): 위반 양 × 가중치의 합이 작은 순. 유턴·큰길과 만나는 비보호 좌회전·회전교차로 4, 큰길 구간(제한속도 50 초과·편도 3차로 이상·제한속도 모르는 간선) 2, 신호 좌회전 초과·한적한 좌회전 초과·기술 종류 부족 1. 근거: 광주 상무 1단계에서 유턴 등을 무조건 먼저 피하는 이전 순서는 유턴 1 + 넓은 길 1구간(가중 6) 대신 신호 좌회전 5곳 + 넓은 길 2구간(가중 7)을 골랐다.
  - 1단계 2단계 탐색(`LevelSpec.extra_targets_m`): 목표 2000m 순환 24개에 딱 맞는 코스가 없을 때만 1000·1500m 순환을 24개씩 더 만든다(seed 24–71, 코스 id가 겹치지 않는다). 짧은 순환이 블록 한두 개만 돌아 좌회전 없이 닫히는 일이 많다. round_trip 요청은 최악 3배(24 → 72), 내비 확인 요청은 그대로다. 13곳 실측 응답 시간 0.1–0.65초(전 0.1–0.53초). 로그 `extra_searched`
  - 단계·기준 값은 코스의 선택 필드 `debug`에만 둔다: `{"seed":3,"penalty":1,"violations":[{"kind":"max","skill":"LEFT_TURN_UNKNOWN","count":1,"limit":0}]}`. 4.1 계약에 필드를 더한 것이고 앱은 무시한다.
- `id`: `L{단계}-{위도}-{경도}-s{seed}-{경로 해시 8자리}`. 경로 해시는 소수 5자리로 반올림한 path의 sha1 앞 8자리라, 데이터·엔진이 바뀌어 같은 seed의 경로가 달라지면 id도 바뀐다(ARCHITECTURE.md 4.1).
- `waypoints`: 정확히 2개(NaviHelper `WaypointIndex`가 FIRST/SECOND뿐). 내비가 출발지 → 출발지를 제자리·지름길로 끝내지 않고 이 순환대로 돌게 고른다.
  - 왜: 코드 리뷰 실측에서 경유지 3개 중 가운데를 빼면 순환의 40–45%(L1-s3 1,356→795m), 고르게 1/3·2/3에 두어도 12–28%를 지름길로 건너뛰었다.
  - 후보(시험 순서): 연습 회전(좌회전·유턴·회전교차로, 모자라면 우회전) 중 순환을 가장 고르게 나누는 두 개의 30m 뒤 지점 → 잘 맞던 경로 거리 비율 쌍 8개(`analysis.FRACTION_PAIRS`) → 0.1 간격 격자. 코스당 16쌍까지.
  - 각 후보로 출발지 → 경유지1 → 경유지2 → 출발지를 GraphHopper 기본 차량 경로(내비 경로 탐색의 근사)로 이어 보고 일치도(`geo.route_match`)를 잰다: 코스를 25m 안에서 덮는 비율, 내비 경로가 코스 밖으로 새지 않는 비율, 길이 비 중 가장 작은 값. 0.95 이상이 나오면 멈춘다. `debug.navMatch`.
  - 자체 최단 경로로 먼저 가리기(`navnet.py`, `engine.nav_prediction`): 도로 레이어로 만든 방향 그래프에서 GraphHopper 기본 차량 프로필과 같은 비용(등급별 속도, OSM maxspeed × 0.9, 거리 가중 1km 90초, 회전 비용 없음)의 다익스트라로 후보 16쌍의 내비 경로를 요청 없이 내고 일치도를 예측한다. GraphHopper에는 예측 1위만 보내 확인하고, 미달이면 예측 ≥ 0.9인 다음 4쌍까지만 더 잰다. 예측 1위의 실측이 예측과 0.1 넘게 다르면(그래프가 어긋난 곳) 예측을 버리고 나머지를 예전 순서대로 잰다. 예측 최고값이 0.7 미만인 코스는 재지 않고 예측값을 `navMatch`로 쓰며 확인 수 상한에 세지 않는다(예측까지 보는 코스는 8×count개). 도로 레이어가 없으면 예전 방식 그대로다.
    - 근거(21곳 × 1–3단계 후보 986코스, 15,776쌍을 전부 GraphHopper로 잰 값과 비교, 2026-11-26): 예측과 실측의 차이 평균 0.011(0.05 안 96%). 16쌍을 다 재면 내비가 따라가는 코스 335개, 이 방식은 334개, 코스당 요청 12.3 → 1.1개. 예측 최고값 < 0.7인 191코스 가운데 실측으로 고를 수 있는 코스는 0개.
    - 효과(21곳, count 5 = 서버 조건, 로컬): 고른 코스는 63칸 모두 1위가 같고(같은 순환의 쌍둥이 후보가 빠진 5칸, 대체 코스가 늘어난 4칸 말고는 목록도 같다) 요청당 GraphHopper 호출 1단계 p50 220 → 84·최대 336 → 113, 2단계 176 → 34·264 → 58, 3단계 168 → 35·264 → 52. GraphHopper 직렬 처리 시간(동시 1로 잰 합) 1단계 최대 2.43 → 0.77초. 1단계에 남는 호출의 대부분은 round_trip 72개(딱 맞는 코스가 없을 때 2000·1000·1500m × seed 24)다. 추가 탐색 seed를 12개로 줄이면 호출은 최대 90이 되지만 상계 코스 3 → 1개, 전주 조건 충족 2 → 1개로 줄어 그대로 뒀다.
  - **위반이 있는 코스는 0.95 미만이면 뺀다**(조건 충족 코스는 위 "내비 확인 뒤 고르는 순서"). 순위대로 count개씩 확인하고 3×count개까지만 본다(부하 상한). 하나도 통과하지 못하면 조건 위반 합계가 가장 적은 코스 중 가장 잘 맞는 1개를 `내비 안내가 코스와 다를 수 있어요 — 화면의 코스 선을 따라가 주세요` 경고와 함께 준다(빈 응답보다 낫다). 그래서 count보다 적게 나올 수 있다. GraphHopper가 답하지 않거나 내비 확인 마감(2장 `TARAANG_NAV_DEADLINE_S`)까지 확인을 끝내지 못하면 그때까지 가장 잘 맞은 후보와 그 일치도를 쓴다(0.95 미만이면 위와 같이 뺀다). 하나도 재지 못했을 때만 회전 기준 후보에 `navMatch` null(통과로 본다).
  - 실측(부산 9곳 × 단계 1–3, count 5, 2026-10-23): 27칸 중 5개를 다 채운 칸 4, 통과 코스가 없어 경고 1개를 준 칸 6(남포 1·2단계 0.86, 부산대 정문 3단계 0.93 등), 나머지는 1–4개. 경유지 확인 GraphHopper 요청은 생성 1건당 16–240개, 생성 시간 0.17–1.3초. 격자를 37쌍 전부 시험해도 일치도가 올라가지 않아 16쌍으로 묶었다.
  - 번들(`demo_pnu.json`)은 seed 96·확인 32×count로 만들어 통과한 코스만 넣는다(단계마다 3개, 모두 0.96–1.0. seed 48·확인 16×count일 때는 2·3·1개였다). `scripts/check_waypoints.py`와 `tests/test_waypoints_live.py`(GraphHopper가 떠 있을 때)가 다시 확인한다.
- `focus`(`/v1/courses?focus=LEFT_TURN_SIGNALIZED,U_TURN`): 목표 경로에서 뽑은 기술. 정렬에서 단계 조건 위반 다음 기준으로 "빠진 focus 기술 수"가 적은 코스를 앞에 둔다. 단계 조건은 바꾸지 않는다(1단계에 유턴을 focus로 줘도 유턴 코스는 위반 코스다). 모르는 기술 이름은 400. 캐시 키에 들어간다.

## 3-1. 목표 경로 분해 `GET /v1/route-skills`

`fromLat, fromLon, toLat, toLon`(한국 범위, 소수 3자리로 반올림). 응답 `{"schemaVersion":1,"distanceM","skillCounts","maneuvers","warnings","dataNotes","attributions"}`(maneuvers는 4.1 형식).
- 경로는 GraphHopper 기본 차량 경로(단계 조건·구역 감점 없음)다. 사용자가 실제로 갈 길에 가깝게 본다. 분석(회전·신호·보호구역·도로 속성)은 코스와 같다.
- 두 점 직선 200m 미만이나 40km 초과는 400 `INVALID_ARGUMENT`. 경로가 없으면 404 `NO_COURSE`("두 지점 사이 경로를 찾을 수 없습니다"). 캐시·같은 키 합류·동시 생성 상한은 코스와 같다(우리 데이터라 캐시해도 된다).
- 앱은 결과의 `skillCounts`를 `/v1/courses`의 `focus`로 넘긴다.

## 3-1-1. 목표 경로 → 4단계 코스 `GET /v1/goal-course`

인자·검증·오류(400·404·503·500)·캐시·같은 키 합류·동시 생성 상한·실패 기억은 `/v1/route-skills`와 같다. 캐시 키는 `("goal", 출발, 도착)`. 응답은 4.1 코스 형식에 코스 1개(`engine.goal_course`).
- 경로는 `/v1/route-skills`와 같은 기본 차량 경로 1회이고 단계 조건을 세지 않는다(`debug`에 `penalty`·`violations`·`seed`가 없다).
- `level` 4, `id` `L4-G-{출발 위도}-{출발 경도}-{도착 위도}-{도착 경도}-{경로 해시 8자리}`(좌표 소수 3자리), 제목 `{주 도로 1–2개} 경유 목표 경로`. 코스에만 `destination`(`{"lat","lon"}`, 경로 끝점)이 더 있다. 순환 코스 응답은 그대로다.
- `waypoints`: 편도로 출발 → 경유지1 → 경유지2 → 도착을 이어 일치도를 잰다(`nav_waypoints(..., destination=)`, 후보 순서·16쌍·0.95는 순환과 같다). 분석 경로가 곧 GraphHopper 기본 경로라 경유지 없이 확인하면 늘 일치해 검증이 안 되므로 항상 2개를 시도한다. 잰 값이 모두 0.95 미만이면 `waypoints: []`와 `내비 안내가 코스와 다를 수 있어요 — 화면의 코스 선을 따라가 주세요`. 하나도 재지 못하면(GraphHopper 무응답, 내비 확인 마감) 회전 기준 경유지에 `navMatch` null.
- 경로가 4,000점을 넘으면 Douglas-Peucker로 줄인다(`engine.cap_path`, 앱은 5,000점을 넘는 코스를 버린다). 회전 지점 `distanceFromStartM`은 원래 경로 기준 값 그대로다. 번들 코스 9개 실측 km당 8.8–12.3점이라 직선 40km 상한 안의 경로(도로 거리 60km를 잡아도 약 740점)는 이 상한에 닿지 않는다(안전 장치, 긴 경로 점 수는 실측 전).
- GraphHopper 요청: 경로 1 + 내비 확인 최대 16.

## 3-2. 상용 API 확인은 따로(설계 메모)

나중에 상용 지도·교통 API(실시간 통제, 상용 신호 정보 등)로 코스를 확인하게 되면 `GET /v1/courses/{id}/live-check` 같은 별도 엔드포인트로 둔다. 응답은 `Cache-Control: no-store`이고 서버 캐시에도 넣지 않으며, 코스 JSON·번들·`debug`에 섞지 않는다. 상용 약관상 저장·재배포가 막힌 값이 우리 캐시·앱 번들로 새지 않게 하려는 것이다. 지금 코스 데이터는 모두 공개 데이터(OSM ODbL, 공공데이터포털)라 캐시한다.
- 거리와 횟수는 가설이다. 시험 주행으로 조정한다.

## 4. 테스트

```sh
uv run pytest -q
```

GraphHopper는 모킹한다(`httpx.MockTransport`, `tests/fixtures/gh_round_trip_pnu_s3.json`은 실제 응답에서 필요한 필드만 남긴 것). 실패 경로(GraphHopper 다운·타임아웃·5xx·깨진 응답, 잘못된 인자, 전체 상한 초과, 잘못된 설정)를 포함한다.

`tests/test_replays.py`는 번들 리플레이를 앱 피드백 엔진에 넣었을 때 의도한 문장·기록만 나오는지 확인한다. 엔진은 `tests/feedback_sim.py`에 앱 Kotlin 코드(`tarang-android/.../feedback/`)를 그대로 옮겨 두었다(ARCHITECTURE.md 5장: 급제동 1초 14/15km/h·끝 속도 6km/h 이상, 깜빡이 판정 40m·앞 회전 40m 미만 제외, 보호구역 속도는 지점 제한속도 없으면 30). 앱 규칙이 바뀌면 같이 바꾼다. 급제동 기준값 경계 사례도 이 시뮬레이터로 확인한다.

`tests/test_zones.py`는 보호구역 진입 지점, custom_model 구성(종류별 규칙·출발지 차단 구역 제외·4단계 미반영), seed별 모델 분배, 구역 없이 다시 만들기, 실제 부산 데이터 크기를 확인한다.

## 5. 앱 번들 자산 다시 만들기

GraphHopper가 떠 있어야 한다. 코스를 다시 만들면 리플레이도 다시 만든다(리플레이는 번들 코스의 `path`를 따라간다).

```sh
uv run python scripts/build_demo_courses.py   # assets/courses/demo_pnu.json
uv run python scripts/build_replays.py        # assets/replay/*.json + *.expected.json
uv run python scripts/check_waypoints.py      # 경유지 2개로 내비가 코스를 따라 도는지(≥80%)
uv run pytest -q tests/test_replays.py
```

데이터 수집부터 전부는 한 명령: `uv run python scripts/build_all.py [--collect]`(수집 → 레이어 → 번들 코스 → 리플레이 → 경유지 확인 → 테스트 → `data/MANIFEST.json`). `MANIFEST.json`에 OSM pbf의 sha256·데이터 시각, GraphHopper 이미지 digest·설정 해시, 서버가 읽는 파생 파일의 sha256이 남는다. 같은 pbf와 이미지로 다시 만들면 같은 결과가 나와야 한다.

`demo_pnu.json`: 부산대 정문 앞(35.2310, 129.0840)에서 1·2·3단계 코스 최대 3개씩. `build_demo_courses.py`는 서버와 같은 레이어로 구성기를 늘 돌리고(탐색 범위는 서버보다 넓다) 조건에 딱 맞고 내비 일치 0.95 이상인 서로 다른 코스만 넣는다(모자라면 그만큼만). 형식은 `dataNotes: []` + `attributions`. `--turns`(금지 회전 레이어), `--gh`, `--out`(후보를 다른 곳에 써서 확인)을 받는다. 제목은 엔진 제목 앞에 "부산대 앞", 뒤에 거리를 붙인다. (지금 앱에 든 번들은 2026-10 생성본이다.)

리플레이마다 `<이름>.expected.json`(말하는 문장 타입 순서 + 기록 이벤트 7종 수)을 함께 쓴다. **앱 Kotlin 리플레이 테스트가 이 파일로 판정한다(단일 판정 기준).** 빌더는 시나리오가 약속한 결과(`Scenario.expect_*`)를 `tests/feedback_sim.py`(앱 엔진의 파이썬 이식, 튜닝 보조)로 확인하고, 약속이 깨지면 파일을 쓰지 않고 멈춘다. `tests/test_replays.py`는 기대 파일·리플레이·번들 코스 id가 서로 맞는지 확인한다.

리플레이(0.5초 간격, 속도는 넣지 않고 위치 간격으로 표현, 앱이 위치 변화로 추정). 앱은 발화 사이 20초를 두므로 사건을 직선 구간마다 하나씩 떨어뜨렸다. 실제 어린이보호구역(`SCHOOL_ZONE`)이 없는 코스를 먼저 고른다(리플레이 보호구역은 합성이라 코스 안내와 어긋나지 않게).

| 파일 | 코스 | 앱에서 나오는 것 |
| --- | --- | --- |
| `demo_l1_signal_miss.json` | 보호구역용 직선(≥380m) 뒤에 과속용 직선(≥340m)이 오는 가장 짧은 1단계 코스(현재 s11) | 말함(기본 설정): 연습 기술 예고 → 보호구역 속도 → 깜빡이 → 제한속도 초과(보호구역 진입 예고는 기본 꺼짐이라 켜면 맨 앞에 나온다). 기록: 깜빡이 누락 1, 깜빡이 OK 2(15m 붙은 회전 1곳은 판정 안 함), 보호구역 과속 1, 과속 1, 급제동 0 |
| `demo_l2_warning_brake.json` | 가장 짧은 2단계 코스(현재 s78) | 말함: 기술 예고 → 새 경고(엔진 = 실차 동력 저하 경고, 주행 55% 시점) → 급제동 반복. 기록: 급제동 3(45→20km/h, 6m/s² = 1초 21.6km/h, 끝 속도 20), 깜빡이 OK 5. 정확한 값은 `demo_l2_warning_brake.expected.json`. 정지는 급제동으로 세지 않는다 |
| `demo_l4_goal_run1.json` | 4단계 시연 목표 코스(`demo_goal.json`, `scripts/build_goal_demo_course.py`) | 말함: 찍은 지점(겁나는 좌회전) 예고 → 연습 기술 예고 → 깜빡이 → 찍은 지점(지하주차장 입구) 예고. 기록: 깜빡이 누락 1(두 번째 신호 좌회전), OK 5. 목표의 어려운 지점을 넣고 판정한다(앱은 4단계 코스만) |
| `demo_l4_goal_run2.json` | 같은 코스 | 1회차 기록을 지난 주행으로 넣고 판정(기대 파일 `historyFrom`). 말함: 찍은 지점 예고 → 지난번 깜빡이를 놓친 좌회전 예고 → 찍은 지점 예고. 기록: 누락 0, OK 6. 2회차만 재생하면 지난번 지점 예고는 없다 |

공통: 순항 40–45km/h(4단계는 발표 시연 3분 안팎에 맞춰 48·45km/h, 중간 정지는 깜빡이 놓칠 회전 앞 1회), 회전 지점 ±12m 15km/h, 회전 전 감속 1.6m/s², 정지 직전 감속 0.9m/s², 출발 전·도착 정차와 중간 정지 2회(4초), `nextTurn`은 다음 maneuver까지 path 거리, 마지막 회전 뒤 `ARRIVE`.
- 1단계: 보호구역 직선 앞 신호 대기로 연습 기술 예고 구간이 보호구역 예고 뒤 20초 안에 지나가게 하고, 누락 회전 25m 앞(회전 ±20m 침묵 밖)에서 신호 대기해 깜빡이 안내가 나오게 한다.
- 보호구역은 합성 구간이다. 접근 중 `remainM`이 500부터 줄고(올림, 구역 앞에서 0이 되지 않게), 구역 안은 `remainM` 0 + 제한속도 30. 앱은 `remainM` 0인 동안만 구역 안으로 본다.

## 6. 데이터 출처와 라이선스

저장소에는 서버가 읽는 정규화·파생 파일(각 5MB 이하)과 출처 문서만 넣는다(`.gitignore`). 원본 다운로드(`raw/`), OSM pbf, GraphHopper 그래프는 넣지 않으며 아래 명령으로 다시 만든다.

| 서버가 읽는 파일 | 크기 | 다시 만들기 |
| --- | --- | --- |
| `data/signals_busan.json` | 18KB | `uv run --no-project --with osmium python generate_course.py signals data/south-korea-latest.osm.pbf` |
| `data/signals_busan_merged.json` | 214KB | `uv run --no-project --python 3.12 --with pyshp --with shapely --with osmium python -I scripts/collect_signals.py all`(API 단계는 서비스키 필요, `data/public/signals/PROVENANCE.md`) 뒤 `uv run --with osmium python scripts/build_signal_layer.py` |
| `data/public/zones/busan_{school_zones,elderly_zones,accident_hotspots}.geojson` | 2.0MB / 147KB / 4.2MB | `uv run --python 3.12 scripts/collect_zones.py all` |
| `data/roads_geumjeong.json` | 490KB | `data/public/roadnet/README.md`의 세 명령 뒤 `uv run --with osmium python scripts/build_road_layer.py --region geumjeong` |
| `data/signals_korea.json`(서버 기본) | 1.6MB | 부산 합친 레이어 뒤 `uv run --with osmium python scripts/build_signal_layer.py --region korea`(6초) |
| `data/public/zones/korea_*.geojson`(서버 기본, git 제외) | 20MB / 5.7MB / 29MB | `uv run --python 3.12 scripts/collect_zones.py build --region korea`(이미 받은 전국 원문, 3초) |
| `data/roads_korea/`(서버 기본, git 제외) | 322MB, 타일 4,588개 | `roads_geumjeong.json` 뒤 `uv run --with osmium python scripts/build_road_layer.py --region korea`(25초, 최대 메모리 2.1GB) |

OSM pbf는 Geofabrik 한국 추출본(`data/south-korea-latest.osm.pbf`)을 받아 둔다. 위 전부를 차례로 다시 만들고 `data/MANIFEST.json`(pbf sha256, GraphHopper 이미지 digest, 파생 파일 sha256)을 쓰는 한 명령: `uv run python scripts/build_all.py [--collect]`.

- 도로망·신호등: © OpenStreetMap contributors, [ODbL 1.0](https://opendatacommons.org/licenses/odbl/). 코스 응답 `attributions`와 앱 화면에 출처를 표기해야 한다. Geofabrik 한국 추출본(2026-10-20).
- `data/signals_busan.json`: 위 추출본에서 부산 범위 `highway=traffic_signals` 노드 684개를 뽑은 파생 데이터(ODbL 동일 적용).
  다시 뽑기: `uv run --no-project --with osmium python generate_course.py signals data/south-korea-latest.osm.pbf`
- 신호 공공데이터: 부산광역시 교통정보서비스센터, 공공데이터포털(data.go.kr), 이용허락범위 제한 없음. 원문·필드·한계는 `data/public/signals/PROVENANCE.md`.
- `data/signals_busan_merged.json`(서버 기본 신호 레이어, 2026-10-22, 부산 신호등 OpenAPI 반영): OSM 신호 노드 + 공공 차량 신호제어기를 합친 2,029점. 숫자의 기준은 파일의 `stats`.
  - 공공 6,592행(OpenAPI 2,670 + 2020 SHP에만 있는 110 + 신호 횡단보도 3,812) 중 차량 신호(`intersection` 2,144 + `reversible_lane` 15)만 쓴다. 보행 신호(횡단보도 3,812, 단일로 617)와 `unknown` 4는 "신호 있는 좌회전" 근거가 아니라 뺀다.
  - 제어기 좌표는 교차로 중심이 아니라 보도 모서리 제어기함(일부는 주소 지오코딩)이다. 60m 안 가장 가까운 자동차 도로 교차점(선분 3개 이상, 부산 33,180개)에 붙였다: 1,532개 붙음(중앙 거리 27.9m), 627개는 60m 안에 교차점이 없어 버렸다. 같은 교차점에 붙은 제어기는 한 점(1,454점)이다.
  - OSM 점과 30m 안에 겹치면 한 점으로 합친다: OSM만 575, 둘 다 109, 공공만 1,345.
  - 효과(부산대 정문 + 부산 7곳 × 단계 1–3, count 5, seed 24, `scripts/compare_signal_layers.py`):
    - OSM 신호만 → 이 레이어(구역 미반영): 조건에 딱 맞는 코스 15 → 27개 / 112개, 신호 확인 좌회전 32% → 54%.
    - API 반영 전 합친 레이어(1,794점) → 이 레이어(서버와 같이 구역 반영, `--zones --before`): 조건에 딱 맞는 코스 18 → 21개 / 110개, 신호 확인 좌회전 39% → 43%. 부산대 정문은 1·2·3단계 0·0·1개로 그대로.
    - (이전 판 기록: 2020 SHP만 쓴 레이어는 seed 16에서 OSM만 대비 8 → 11개 / 112개, 27% → 44%.)
  - 다시 만들기: `uv run --with osmium python scripts/build_signal_layer.py`. 응답 `attributions`에 `신호 데이터: 부산광역시, 공공데이터포털(data.go.kr)`이 붙는다(출발지가 부산일 때).
- 보호구역·사고다발지역: 공공데이터포털(data.go.kr) 전국어린이보호구역·노인장애인보호구역·교통사고다발지역 표준데이터, 이용허락범위 제한 없음. 원문·필드·한계는 `data/public/zones/PROVENANCE.md`. 응답 `attributions`에 출처 한 줄이 붙는다.
  - 부산: 어린이보호구역 793곳(제한속도 원문 없음 → 30 가정), 노인·장애인보호구역 58곳(원문 제한속도), 사고다발지역 950곳 중 2020년 이후 294곳(보행자·자전거 사고 다발지만 있다).
  - 효과(부산대 정문 + 부산 8곳 × 단계 1–3, count 5, seed 24, `scripts/compare_zone_layers.py`, 전은 구역 없이 같은 신호 레이어, API 반영 전 신호 레이어로 측정): 조건에 딱 맞는 코스 23 → 18개 / 125개(딱 맞는 코스가 있는 출발지·단계 9 → 10칸), 어린이보호구역을 지나는 코스 99 → 71개(1단계 30 → 19, 2단계 30 → 19, 3단계 39 → 33), 진입 지점 232 → 170곳. 응답 시간 차이는 수십 ms.
- 차로 수·제한속도: 국토교통부 국가교통정보센터 표준노드링크(2026-10-14), 공공데이터포털 [15025526](https://www.data.go.kr/data/15025526/fileData.do), 이용허락범위 제한 없음 + OSM(ODbL). 원문·매칭 방법·한계는 `data/public/roadnet/PROVENANCE.md`. 응답 `attributions`에 출처 한 줄(출발지가 금정구 노드링크 범위이고 코스가 도로 레이어에 붙을 때)이 붙는다.
  - `data/roads_geumjeong.json`: 금정구 OSM 자동차 도로 way 1,611개의 선형 + `osm_way_attributes_geumjeong.json` 속성(제한속도 출처 nodelink 516·osm 87·default_5030 979·none 29). 다시 만들기: `uv run --with osmium python scripts/build_road_layer.py`.
  - 효과(위 8곳 × 단계 1–3, 구역·새 신호 레이어 반영, `compare_signal_layers.py --zones --roads`): 조건에 딱 맞는 코스 21 → 17개 / 110개. 줄어든 4개는 모두 금정구 출발지 1단계(부산대 북쪽 2 → 0: 제한속도 80 구간·편도 3차로 이상, 온천장 2 → 0: 편도 3차로 이상·제한속도 60). 부산대 정문은 0·0·1개로 그대로이고 경로도 같다(1단계 코스의 금강로는 일방통행 2차로라 debug에만 남는다). 금정구 밖 출발지는 데이터가 없어 그대로.
- 한국 전체 레이어(2026-11-24, 같은 pbf·같은 원문):
  - 신호 `data/signals_korea.json` 18,662점: OSM `highway=traffic_signals` 17,999 중 17,317(자동차 도로 위에 없는 522, 교차점이 아닌 횡단보도 신호 160 제외) + 부산 공공 1,454점(부산만, OSM과 30m 안 겹침 109). 부산 밖 공공 신호 데이터는 아직 없다(전국신호등표준데이터 15028198은 붙이지 않았다, `data/public/signals/PROVENANCE.md`).
  - 구역 `korea_*.geojson`: 어린이보호구역 14,611곳, 노인·장애인보호구역 4,179곳, 사고다발지역 12,780곳(2020년 이후 3,406곳만 쓴다). 부산 파일과 같은 규칙에서 주소 필터만 없앴다. 부산대 정문의 custom_model은 부산 파일과 바이트까지 같다.
  - 도로 `data/roads_korea/`: OSM 자동차 도로 way 763,273개(제한속도 출처 default_5030 593,856·class_unverified 73,273·osm 66,046·none 29,582·nodelink 516). 금정구 way 1,611개는 `roads_geumjeong.json` 값을 그대로 쓴다. 0.05° 격자 타일(way는 bbox가 걸치는 모든 타일)이고 서버는 경로 근처 타일만 읽어 캐시한다(타일 64개, 타일 묶음별 공간 인덱스 16개).
  - 서버(한국 전체 레이어) 기동 직후 메모리 약 370MB, 전국 13곳 × 단계 1–3 측정 뒤 약 345MB.
- 경로 엔진: [GraphHopper](https://github.com/graphhopper/graphhopper) (Apache 2.0).

## 6-1. 추가 레이어 (2026-11-26, 서버에는 아직 연결하지 않음)

코스 선택과 코칭에 쓰려고 만든 전국 레이어다. 서버 기본값은 그대로이고, 아래는 설정을 바꾸거나 `tarang_course/facilities.py`로 읽을 때만 쓰인다. 모두 git에 넣지 않는다. 원문·방법·한계: `data/public/roadnet/PROVENANCE.md`(도로·회전), `data/public/facilities/PROVENANCE.md`(시설), `data/public/zones/PROVENANCE.md`(실제 보호구역 경계).

| 파일 | 크기 | 내용 | 다시 만들기 |
| --- | --- | --- | --- |
| `data/roads_korea_v2/` | 334MB, 타일 4,588개 | `roads_korea/`와 같은 형식 + way마다 `roadRank`. 표준노드링크 전국 결합: 차로 채움 16.5 → 55.8%, 관측 제한속도 12.6 → 55.0%(길이 기준). 금정구 way는 기존 값 그대로 | `uv run --with osmium --with pyproj --with pyshp python scripts/build_road_layer_v2.py`(약 3분) |
| `data/roads_korea_v3/` | 334MB | v2에서 믿기 어려운 노드링크 값을 버린 것: 제한속도 10, 주거지 길(residential·living_street)의 50 초과, 이면도로 등급에 붙은 국도·지방도 링크와 점 일치 0.9 미만 매칭. 차로 채움 53.7%, 관측 제한속도 51.0% | 같은 명령에 `--rules 3` |
| `data/turn_restrictions_korea.json` | 9.7MB, 68,118행 | 교차로별 회전 규칙(진입 방위 → 진출 방위): OSM 회전 제한 관계 24,065 + 노드링크 TURNINFO 44,053(**코드 뜻 추정**) | `uv run --with osmium python scripts/collect_osm_facilities.py` 뒤 `uv run --with pyproj --with pyshp python scripts/build_turn_restrictions.py` |
| `data/facilities_korea/*.json` | 35MB | 과속방지턱·횡단보도·무인단속카메라·주차장·안전표지·신호등·일방통행 구간·정지/양보·회전교차로·학교·차단기 | `data/public/facilities/PROVENANCE.md`의 명령 |
| `data/gh-turncosts/` | 120MB | OSM 회전 제한을 지키는 GraphHopper 그래프(`graphhopper/config.turncosts.yml`) | 아래 |

- 도로 타일 바꿔 끼우기: `TARAANG_ROADS_FILE=data/roads_korea_v3`(또는 `_v2`). 노드링크 출처 표기가 전국 어디서나 붙는다.
- 회전 제한 그래프(기존 `taraang-gh`·`data/default-gh`와 나란히, 포트 8990):

  ```sh
  docker run -d --name taraang-gh-tc -m 4g -p 127.0.0.1:8990:8989 -e JAVA_OPTS="-Xmx3g -Xms1g" \
    -v "$PWD/data/south-korea-latest.osm.pbf:/data/south-korea-latest.osm.pbf:ro" -v "$PWD/data/gh-turncosts:/data/gh-turncosts" \
    -v "$PWD/graphhopper/config.turncosts.yml:/graphhopper/config.yml:ro" \
    israelhikingmap/graphhopper@sha256:7371676550916f6c8c1e79b8e3732c606bc945ff781effc54f6ac7aad78c7460 \
    -c /graphhopper/config.yml -o /data/gh-turncosts
  ```

  서버는 `TARAANG_GH_URL=http://127.0.0.1:8990`로 가리킨다. 요청 형식은 그대로다. import부터 준비까지 31초(힙 최대 약 1.1GB), 실행 중 1.3–1.6GiB. round_trip 3km 응답 중앙값 3–4ms → 7–15ms. 표본 7곳 × seed 8에서 경로가 달라진 것은 잠실 2·판교 1·일산 4개. 이 그래프에서만 custom_model `turn_penalty`(`change_angle`)를 쓸 수 있다. **노드링크의 금지 회전은 그래프에 없다**(OSM 관계가 아니다): `facilities.TurnRules.violations(path)`로 걸러야 한다.
- 읽기(`tarang_course/facilities.py`): `FacilityStore().layer("speed_bumps").near(lat, lon, 반경)` / `.along(path, 반경)`, `store.turns().prohibited(lat, lon, 진입 방위, 진출 방위)`, `summarize_route(path, store)` → 과속방지턱·횡단보도·카메라·비보호 좌회전 표지·금지 회전의 위치와 진행 거리. 레이어는 처음 쓸 때 읽는다. 메모리(읽어 둔 뒤): 회전 규칙 40MB, 횡단보도 30MB, 카메라 23MB, 과속방지턱 22MB, 주차장 28MB, 신호등 35MB, 안전표지 12MB.
- 서비스키가 필요한 데이터 중 과속방지턱만 받았다(141,883행 중 104,300행: API가 느려져 중단, 이어받기는 facilities PROVENANCE). 표준데이터 OpenAPI 3종과 경찰청 보호구역 2종은 2026-11-26에 403(등록되지 않은 서비스키)이었다.

## 7. 알려진 한계

- **신호 데이터가 아직 부족하다.** 공공 신호제어기를 합쳐도 좌회전의 절반 가까이가 "신호 정보 없음"이다. OpenAPI 좌표 중 373개는 2020 좌표와 15m 넘게(93개는 1km 넘게) 다르고, 77개 좌표에는 제어기 2–9대가 겹쳐 있다(주소 지오코딩으로 보인다). 그래서 1–3단계는 조건을 모두 만족하는 코스가 적고, 대체 선택 + 경고로 응답한다(IDEA 4.4). 이 경고는 정상 동작이다.
- 제어기를 교차점에 붙이는 단계는 "가장 가까운 교차점"이라 큰 교차로나 교차점이 촘촘한 곳에서 이웃 교차점에 붙을 수 있다. 비보호 좌회전 표지는 전국도로안전표지표준데이터(종별 329)에 일부 지자체분만 있다(`data/facilities_korea/signs.json` 1,040곳, 25개 기관. 엔진 미연결).
- 우회전·유턴·회전교차로도 근처 신호등 노드가 없으면 `confidence`가 `UNKNOWN`이다(신호 정보 유무 기준). 기술 분류 자체는 경로 기하에서 나온다.
- GraphHopper 안의 차로 수·제한속도 태그 채움 비율이 9–13%라 경로 탐색의 도로 선호(`max_speed`)는 일부 도로에만 작동한다. 표준노드링크 값은 코스 선택 단계(1단계 조건)에서만 쓰고, 금정구만 있다. 전국 매칭은 `data/roads_korea_v2/`로 만들어 두었지만(6-1장) 서버 기본값은 아직 `roads_korea/`다. 기본 타일에서는 금정구 밖 제한속도 대부분이 5030 어림값이거나 `class_unverified`(1단계에서 피함)다.
- 부산 밖은 신호 정보가 OSM뿐이라 신호 확인 좌회전 비율이 지역마다 크게 다르다. 전국 13곳 × 단계 1–3(count 5, seed 24, 2026-11-24, 한국 전체 레이어): 모든 칸 200, 응답 163–871ms, 고른 코스의 신호 확인 좌회전 강남 65–83%·광주 80–92%·수원 0%·군 지역(청양·영양) 0%. 조건에 딱 맞는 코스는 대부분 0–1개라 대체 선택 + 경고로 응답한다(가장 큰 원인은 신호 정보 없는 좌회전). 부산대 정문은 부산 레이어와 결과가 같다(3단계 한 코스의 `debug.road.stretches`에 `MAJOR_ROAD`가 더해진 것만 다르다).
- 이면도로 제한속도 30은 5030 정책 어림값이고, way 하나에 링크 하나의 값을 붙여 way 안에서 바뀌는 차로 수·속도는 뭉개진다(roadnet PROVENANCE).
- 보호구역 범위는 시설 중심 원으로 어림한 것이라 실제 구역(시설 주변 도로 구간)과 다르다. 실제 경계는 경찰청 전국 보호구역 시설물 현황(15142023)에 있지만 아직 받지 못했다(`data/public/zones/PROVENANCE.md`). 운영 시간·구간별 제한속도(20km/h 등) 데이터가 없어 어린이보호구역은 모두 30으로 안내한다.
- 사고다발지역 표준데이터는 보행자·자전거 사고 다발지뿐이다. 차대차·법규위반 다발지역(TAAS 오픈API)은 서비스키가 필요해 아직 없다.
- 감점 배수(0.05, 0.5)와 seed 분배는 가설값이다. 시험 주행과 위 측정으로 조정한다.
- 합류(MERGE)는 아직 반영하지 않는다.
- 캐시는 프로세스 메모리라 서버를 재시작하면 비워지고, 여러 프로세스 간에 공유되지 않는다.
- 내비 경고 "내비 안내가 코스와 다를 수 있어요"(`WARN_NAV_DIFFERS`)는 앱 기본 사용자(차량 내비에 코스를 보내지 않음)에게도 보인다. 그 사용자에게는 해당하지 않는 경고다. 경고를 내비 보내기를 켠 사용자에게만 보이게 하는 것은 응답 계약(4.1 warnings) 변경이라 아직 하지 않았다(남은 과제).
