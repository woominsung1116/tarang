# 타랑 코스 서버 배포

제출용 릴리스 APK는 평문 HTTP를 막는다. 서버 주소(`COURSE_SERVER_URL`)도 비어 있다. 그래서 공개 HTTPS 서버가 있어야 앱이 전국 코스와 지도 타일을 받는다. 서버가 없거나 응답하지 않으면 앱은 저장해 둔 코스와 번들 코스(부산대 앞)만 쓴다.

이 폴더의 구성은 두 가지다.

| 구성 | 파일 | 쓰는 곳 |
| --- | --- | --- |
| **A. 기존 Caddy에 붙이기(권장)** | `compose.base.yaml` + `compose.attach.yaml` + `caddy-site.snippet` | 다른 프로젝트(`<기존 프로젝트>`)의 Caddy가 이미 80/443을 쓰는 VM |
| B. 단독 서버 | `compose.base.yaml` + `compose.standalone.yaml` + `caddy/` | 빈 VM. 자체 Caddy가 인증서와 IP별 요청 한도를 맡는다 |

두 구성 모두 GraphHopper와 코스 서버를 호스트 포트 없이 Docker 내부 네트워크에만 둔다. 공개되는 것은 Caddy의 80/443뿐이다.

---

## A. 기존 Caddy가 있는 서버에 붙이기 (권장)

### A-0. 결정과 근거

- **연결 방식: 코스 서버 컨테이너 하나만 기존 Caddy의 Docker 네트워크(`<기존 프로젝트>_default`)에 별명 `tarang-course`로 들어간다**(`compose.attach.yaml`).
  - 기존 프로젝트의 compose 파일은 바꾸지 않는다. 그쪽 Caddy 서비스가 `networks:`를 따로 적지 않았다면 프로젝트 기본 네트워크(`<기존 프로젝트>_default`)에 있다(A-1에서 확인).
  - 기존 Caddy 컨테이너를 다시 만들 필요가 없다. 타랑 컨테이너가 그 네트워크에 붙은 것이라, 기존 프로젝트가 배포하면서 Caddy를 다시 만들어도 연결이 유지된다.
  - 되돌리기는 타랑 스택을 내리는 것(`down`)이다. 그러면 네트워크에서도 빠진다.
- 검토하고 쓰지 않은 방법 두 가지:
  - 타랑 전용 네트워크를 만들고 `docker network connect`로 기존 Caddy를 붙이는 방법. 재생성은 필요 없지만, 기존 프로젝트가 compose를 다시 올려 Caddy가 새로 만들어지면 연결이 풀려 타랑만 502가 된다.
  - 코스 서버를 호스트 `127.0.0.1:포트`에 묶는 방법. 컨테이너 안의 Caddy는 호스트 루프백에 닿지 않는다. 쓰려면 기존 compose에 `extra_hosts: host-gateway`를 더하거나 브리지 게이트웨이 IP에 묶어야 해서 그쪽 변경이 생기거나 깨지기 쉽다.
- **보안상 대가**: 타랑 코스 서버가 기존 프로젝트의 내부망(그쪽 API·웹 컨테이너 등)에 닿을 수 있다. 다음으로 줄인다.
  - 그 네트워크에는 코스 서버만 들어간다. GraphHopper는 타랑 내부망(`internal`, 밖으로 나가는 길 없음)에만 있다.
  - 코스 서버는 비루트, 읽기 전용 루트 파일시스템, `cap_drop: ALL`, `no-new-privileges`로 돈다. GraphHopper도 비루트(`GH_USER`), `cap_drop: ALL`, `no-new-privileges`이고 그래프 폴더만 본다.
  - 격리가 더 필요하면 기존 compose의 Caddy에 타랑 전용 네트워크를 더하는 변경이 필요하다(아래 "기존 프로젝트 쪽에 필요한 변경" 2).
- **Caddyfile**: 기존 Caddyfile이 호스트 파일(`<기존 Caddyfile 경로>`)을 읽기 전용으로 마운트한 것이어야 이 절차가 맞다(이미지에 구워져 있으면 그쪽 이미지를 다시 만들어야 한다. A-1에서 확인). 파일 끝에 `caddy-site.snippet` 블록 하나를 덧붙이고 `caddy reload`로 다시 읽는다. 재시작은 없다.
  - **파일은 제자리에서만 고친다.** `>>`로 덧붙이고, 되돌릴 때는 `cat 백업 > Caddyfile`로 덮어쓴다. 파일 하나를 마운트한 것이라 `sed -i`나 편집기의 "새 파일로 바꿔 쓰기"처럼 inode가 바뀌면 컨테이너는 옛 파일을 계속 본다.
  - 기존 Caddy 컨테이너에 `TARANG_DOMAIN` 환경변수가 들어가지 않으면 `{$TARANG_DOMAIN}`은 빈 값이 된다. 그래서 조각은 실제 주소를 글자로 넣는다(설치 명령이 바꿔 넣는다). 환경변수로 쓰려면 기존 compose를 고쳐야 한다.
- **요청 한도**: 표준 Caddy 이미지(예: `caddy:2-alpine`)에는 IP별 요청 한도 모듈이 없다. 그래서 조각이 접속자 IP를 `X-Real-IP`로 넘기고(클라이언트가 보낸 같은 이름 헤더는 덮인다), 코스 서버가 접속자별 한도를 건다.
  - 접속자당 동시 생성 1개: 한 사람이 서로 다른 좌표로 동시에 보내 전역 슬롯을 독점하지 못한다. 같은 키 합류는 허용한다. 넘으면 429 `RATE_LIMITED`(`Retry-After: 2`).
  - 접속자당 `/v1` 요청 분당 30개(`TARAANG_CLIENT_MAX_REQUESTS`, `TARAANG_CLIENT_WINDOW_S`). 넘으면 429와 남은 초.
  - 서버는 IP를 저장·기록하지 않는다. 프로세스마다 새로 뽑는 salt의 HMAC으로만 세고, 표는 1만 항목(`TARAANG_CLIENT_TABLE_MAX`)까지 둔다. 헤더가 없는 직접 호출(로컬 개발·테스트)은 세지 않는다.
  - 코스 서버의 전역 동시 생성 한도: `TARANG_MAX_INFLIGHT=2`. 서로 다른 출발지·단계 생성이 이미 2개 돌고 있으면 새 요청은 기다리지 않고 바로 503을 받는다.
  - 같은 키 요청 합류, 10분 캐시, 실패 기억 10초.
  - GraphHopper 동시 요청 4개, 컨테이너 CPU·메모리 한도.
  - Caddy 조각의 URI 512자(414)·본문 1KB 한도, 허용 경로 3개(`/v1/*`, `/healthz`, `/tiles/korea.pmtiles`, 나머지는 404).
  - 그래서 몰려도 타랑 요청만 429·503이 되고, 기존 서비스는 CPU·메모리 한도로 보호된다. 프록시 단계의 IP별 한도까지 필요하면 B 구성의 Caddy 이미지(rate_limit 모듈)를 기존 Caddy에 쓰는 변경이 필요하다.

### A-1. 사전 확인 (서버에서, 읽기만)

```bash
uname -m                      # aarch64면 arm64. 두 이미지 모두 arm64 지원(아래 "이미지와 아키텍처")
nproc; free -h; df -h /       # CPU, 메모리, 디스크
docker version --format '{{.Server.Version}}'; docker compose version
docker stats --no-stream      # 기존 컨테이너 실제 사용량
docker ps --format '{{.Names}}' | grep -i caddy                                     # <기존 Caddy 컨테이너> 이름
docker inspect <기존 Caddy 컨테이너> --format '{{json .NetworkSettings.Networks}}'   # <기존 프로젝트>_default가 있는지
docker inspect <기존 Caddy 컨테이너> --format '{{range .Mounts}}{{.Source}} -> {{.Destination}}{{"\n"}}{{end}}'  # <기존 Caddyfile 경로>
docker exec <기존 Caddy 컨테이너> caddy list-modules | grep -c rate_limit   # 0이면 프록시 IP별 한도 없음(위 설명대로)
id -u; id -g                  # GH_USER에 넣을 값(데이터를 올릴 사용자)
curl -fsS "<기존 서비스 확인 주소>"   # 기존 서비스 정상(그쪽 운영 문서의 헬스체크)
```

판단 기준:
- **메모리 여유(`free -h`의 available)가 4GiB 이상**이어야 붙인다. 타랑 한도 합계는 GraphHopper 2GiB + 코스 서버 768MiB이고, 실측 최대는 약 1.3GiB다. 2.5GiB 미만이면 붙이지 않는다. 2.5~4GiB면 `.env`에서 `GH_JAVA_OPTS=-Xmx1g`, `GH_MEM_LIMIT=1536m`으로 낮춘다.
  - 제한속도 전용 도로 타일(`TARANG_SPEED_ROADS_FILE=data/roads_korea_v3`)을 켜면 도로 타일 레이어가 두 개가 된다. `.env`의 `COURSE_MEM_LIMIT`를 `1g`로 함께 올리고, 메모리 여유 기준에 약 256MiB를 더한다. 이 Mac 실측(2026-11-26, 컨테이너 밖 한 프로세스, 시설·공공 신호등 레이어 포함, 21곳 × 1–3단계 + 목표 경로 4개 = 67요청 모두 200): 최대 RSS 레이어 하나 516MiB → 두 개 596MiB. 제한속도 레이어의 캐시를 타일 16·묶음 4로 줄여도 573MiB(−23MiB)라 캐시 상한은 두 레이어 같은 값으로 둔다.
- **디스크 여유가 5GB 이상**이어야 한다(제한속도 전용 타일·시설 레이어까지 올리면 약 0.4GB 더). 타랑 데이터 약 1.2GB + 이미지 약 1.3GB(코스 서버 508MB, GraphHopper 약 610MB) + 로그 상한이 든다. 기존 프로젝트가 빌드할 몫도 남겨야 한다.
- 4코어 VM이면 타랑 CPU 한도 합계 2.5(GraphHopper 1.5 + 서버 1.0)가 나머지 1.5코어를 기존 서비스에 남긴다. 코어가 2개뿐이면 `GH_CPUS=1`, `COURSE_CPUS=0.5`로 낮춘다.

### A-2. 파일 올리기 (이 Mac에서)

서버 위치는 기존 프로젝트 폴더와 따로 둔 `/opt/tarang`이다. 서버에서는 무거운 빌드(그래프·레이어)를 돌리지 않고, 이 Mac에서 만든 것을 올린다. 대상 VM이 이 Mac과 같은 arm64라 이 Mac의 그래프를 같은 이미지로 띄운 확인이 그대로 유효하다. amd64 서버로 옮겨 쓰는 것은 확인하지 않았다(둘 다 리틀 엔디언이라 될 것으로 보지만 미검증).

| 올릴 것 | 크기 | 이 Mac 위치 |
| --- | --- | --- |
| 코드(`course-engine/`에서 데이터·가상환경 제외) | 약 5MB | `course-engine/` |
| GraphHopper 그래프 `default-gh/` | 113MB | `course-engine/data/default-gh` |
| 신호 `signals_korea.json` | 1.6MB | `course-engine/data/` |
| 구역 `public/zones/korea_*.geojson` | 55MB | `course-engine/data/public/zones/` |
| 도로 `roads_korea/` | 322MB | `course-engine/data/roads_korea` |
| 지도 타일 `tiles/korea.pmtiles` | 692MB | 아래 "지도 타일 만들기"로 `course-engine/data/tiles/`에 둔다 |
| (선택) 제한속도 전용 도로 `roads_korea_v3/` | 344MB | `course-engine/data/roads_korea_v3`. `TARANG_SPEED_ROADS_FILE`을 켤 때만(그때 `COURSE_MEM_LIMIT=1g`) |
| (선택) 시설 `facilities_korea/`의 필요한 파일만 | 약 26MB | `course-engine/data/facilities_korea/`: `TARANG_FACILITIES_DIR`이면 `speed_bumps.json`·`cameras.json`·`crossings.json`(시설 순위 보탬 `TARANG_FACILITY_RANKING=1`도 이 세 파일만 쓴다), `TARANG_EXTRA_SIGNALS_FILE`이면 `public_signals.json`, `TARANG_ROUNDABOUT_PRACTICE=1`이면 `roundabouts.json`(없거나 0행이면 코스 서버가 뜨지 않는다). 폴더 전체(36MB)는 필요 없다 |
| (선택) 신호 교차로 `signals_crossroads.json` | 0.4MB | `course-engine/data/`. `TARANG_CROSSROAD_SIGNALS_FILE`을 켤 때만 |
| (선택) 보호구역 경계 `public/zones/korea_zone_boundaries_v2.geojson` | 17MB | `course-engine/data/public/zones/`. `TARANG_ZONE_BOUNDARIES_FILE`을 켤 때만. 형식 버전이 이름에 든다: 올리는 순서는 아래 A-9 |
| (선택) 연습 장소 `practice_places_korea.json` | 0.4MB | `course-engine/data/`(git에 있다). `TARANG_PRACTICE_PLACES_FILE`을 켤 때만(1단계 장소 시작 코스 `TARANG_PRACTICE_PLACE_COURSES`가 쓴다. 장소 목록 엔드포인트는 없다) |

```bash
KEY=~/.ssh/<키 파일>; HOST=<사용자>@<공인IP>
SSH="ssh -i $KEY -o IdentitiesOnly=yes"
cd course-engine
$SSH $HOST 'sudo mkdir -p /opt/tarang && sudo chown $USER /opt/tarang'
# 코드(저장소에 커밋·푸시하기 전까지는 rsync로. 커밋 뒤에는 git clone도 된다)
#   .env.example은 올린다(--include가 --exclude '.env.*'보다 앞에 있어야 한다)
rsync -az --delete -e "$SSH" --exclude data/ --exclude .venv/ --exclude out/ --exclude '__pycache__/' --exclude .pytest_cache/ \
  --include '.env.example' --exclude '.env' --exclude '.env.*' ./ $HOST:/opt/tarang/course-engine/
# 데이터(필요한 것만). data/ 안에서 실행한다: macOS 기본 rsync는 --relative의 `/./` 표시를 지원하지 않아
# `data/./…`로 쓰면 서버에 data/data/…로 들어간다(2026-11-24 실제 배포에서 확인)
(cd data && rsync -az --partial --progress -e "$SSH" --relative \
  default-gh signals_korea.json public/zones/korea_school_zones.geojson \
  public/zones/korea_elderly_zones.geojson public/zones/korea_accident_hotspots.geojson \
  roads_korea tiles/korea.pmtiles \
  $HOST:/opt/tarang/course-engine/data/)
```

### A-3. 타랑 스택 띄우기 (서버에서)

```bash
cd /opt/tarang/course-engine/deploy
cp .env.example .env
# .env에서: EDGE_NETWORK=<기존 프로젝트>_default (A-1의 docker inspect 결과)
#           GH_USER=<id -u>:<id -g> (그래프 폴더 주인. GraphHopper가 읽을 때도 그 폴더에 gh.lock을 쓴다)
docker compose -f compose.base.yaml -f compose.attach.yaml up -d --build
docker compose -f compose.base.yaml -f compose.attach.yaml ps     # graphhopper·course가 healthy
docker stats --no-stream
curl -fsS "<기존 서비스 확인 주소>"                                 # 기존 서비스 영향 없음 확인
```

첫 빌드는 베이스 이미지를 받고 의존성을 설치하는 데 1~2분(이 Mac 실측 17초, 베이스 이미지 캐시 있음) 걸리고, GraphHopper가 그래프를 읽고 healthy가 되기까지 수 초 걸린다.

### A-4. Caddy 조각 추가와 reload (서버에서)

```bash
CF=<기존 Caddyfile 경로>                     # A-1 마운트 확인으로 나온 호스트 경로
CADDY=<기존 Caddy 컨테이너>
TARANG_DOMAIN=tarang.<공인IP>.sslip.io      # 아래 "도메인" 참고. 대시(-) 표기도 된다: tarang.<a-b-c-d>.sslip.io
cp -p "$CF" "$CF.before-tarang"              # 되돌리기용 백업
{ echo; sed "s/^TARANG_DOMAIN_HERE {/$TARANG_DOMAIN {/" /opt/tarang/course-engine/deploy/caddy-site.snippet; } >> "$CF"
docker exec $CADDY caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile \
  && docker exec $CADDY caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile \
  || { cat "$CF.before-tarang" > "$CF"; echo "검증 실패: 원래대로 되돌림"; }
```

`validate`가 실패하면 reload하지 않고 파일을 되돌린다. reload는 실패해도 이전 설정으로 계속 돈다(Caddy 동작). 인증서는 첫 요청 전후로 Caddy가 자동으로 받는다(`docker logs $CADDY | grep -i tarang`).

**이미 타랑 블록이 있는 Caddyfile을 새 조각으로 바꿀 때**: 블록은 첫 줄 `# ---- 타랑 코스 서버`부터 파일 끝까지다. 백업 → 그 줄 앞까지 남기고 새 조각을 붙여 제자리에 쓴다 → validate → reload.

```bash
cp -p "$CF" "$CF.before-tarang-update"
{ sed '/^# ---- 타랑 코스 서버/,$d' "$CF.before-tarang-update" | sed -e :a -e '/^\n*$/{$d;N;ba' -e '}'; echo; \
  sed "s/^TARANG_DOMAIN_HERE {/$TARANG_DOMAIN {/" /opt/tarang/course-engine/deploy/caddy-site.snippet; } > "$CF.new"
cat "$CF.new" > "$CF"                       # 제자리 덮어쓰기(파일 하나 마운트라 inode를 바꾸지 않는다)
docker exec $CADDY caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile \
  && docker exec $CADDY caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile \
  || { cat "$CF.before-tarang-update" > "$CF"; echo "검증 실패: 원래대로 되돌림"; }
```

### A-5. 확인

```bash
D=https://tarang.<공인IP>.sslip.io
curl -fsS $D/healthz                                    # {"status":"ok","graphhopper":"ok"}
curl -fsS -o /dev/null -w '%{http_code} %{time_total}s\n' "$D/v1/courses?lat=37.498&lon=127.028&level=3&count=3"
curl -fsS -o /dev/null -w '%{http_code}\n' "$D/v1/goal-course?fromLat=37.498&fromLon=127.028&toLat=37.505&toLon=127.049"
curl -fsS -D - -o /dev/null -H 'Range: bytes=0-126' $D/tiles/korea.pmtiles | grep -iE '^HTTP|content-range|cache-control'   # 206
curl -s -o /dev/null -w '%{http_code}\n' $D/tiles/korea.pmtiles   # 416(Range 없는 GET은 받지 않는다)
curl -s -o /dev/null -w '%{http_code}\n' $D/docs       # 404
curl -fsS "<기존 서비스 확인 주소>"                       # 기존 서비스 정상
```

### A-6. 되돌리기

```bash
cat "$CF.before-tarang" > "$CF"             # 제자리 덮어쓰기
docker exec $CADDY caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile \
  && docker exec $CADDY caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile
cd /opt/tarang/course-engine/deploy && docker compose -f compose.base.yaml -f compose.attach.yaml down
curl -fsS "<기존 서비스 확인 주소>"
```

### A-7. 기존 프로젝트 쪽에 필요한 변경 (이 묶음은 그쪽 파일을 고치지 않는다)

1. **Caddyfile 조각이 다음 배포에서 사라지지 않게 하기.** 덧붙인 블록은 서버 작업 트리의 "커밋 안 된 변경"이다.
   - 기존 프로젝트가 서버에서 `git pull` 뒤 배포하는 방식이면, 원격에서 Caddyfile이 바뀌지 않았을 때 그대로 남는다.
   - 원격에서 Caddyfile이 바뀌었다면 `git pull`이 "local changes would be overwritten"으로 멈춘다. 조용히 사라지지는 않고 배포가 멈춘다.
   - `git checkout <해시>` 롤백도 같은 이유로 멈출 수 있다.
   - 오래 쓸 거라면 기존 프로젝트 저장소에 이 블록을 커밋하는 것이 맞다(주소는 `{$TARANG_DOMAIN}`으로, 그쪽 compose의 Caddy `environment`에 `TARANG_DOMAIN` 추가, 그쪽 환경 파일에 값).
2. (선택) 격리를 늘리려면 기존 compose의 Caddy에 외부 네트워크 `tarang-edge`를 더하고, `compose.attach.yaml`의 `EDGE_NETWORK`를 그 이름으로 바꾼다. 그러면 타랑 코스 서버가 기존 내부망에 들어가지 않는다.
3. (선택) 프록시 단계의 IP별 요청 한도가 필요하면 기존 Caddy 이미지를 `caddy/Dockerfile`처럼 rate_limit 모듈을 넣어 빌드한다.


### A-8. 회전 제한 그래프로 바꾸기 (+ 금지 회전 걸러내기)

회전 제한(OSM 회전 제한 관계)을 지키는 그래프와, 확인된 금지 회전을 하는 코스를 내지 않는 레이어를 켠다. 근거와 효과는 상위 `README.md`의 `TARAANG_TURNS_FILE` 설명과 측정 절에 있다.
- 설정과 그래프 폴더는 짝이다. `config.turncosts.yml`(car 프로필 `turn_costs` + `orientation`)은 `gh-turncosts`로만 읽을 수 있다. 둘 중 하나만 바꾸면 GraphHopper가 뜨지 않는다.
- 기존 그래프(`default-gh`)는 지우지 않고 그대로 둔다. 되돌리기용이다.

| 올릴 것 | 크기 | 이 Mac 위치 |
| --- | --- | --- |
| 회전 제한 그래프 `gh-turncosts/` | 120MB | `course-engine/data/gh-turncosts` |
| 금지 회전 레이어 `turn_restrictions_korea.json` | 9.5MB | `course-engine/data/` |
| 설정 `graphhopper/config.turncosts.yml` | 1KB대 | 코드 rsync(A-2)에 들어 있다 |

```bash
# 1) 이 Mac(course-engine/에서): 코드 rsync는 A-2 그대로, 데이터는 두 개만
KEY=~/.ssh/<키 파일>; HOST=<사용자>@<공인IP>; SSH="ssh -i $KEY -o IdentitiesOnly=yes"
(cd data && rsync -az --partial --progress -e "$SSH" --relative --exclude gh.lock \
  gh-turncosts turn_restrictions_korea.json \
  $HOST:/opt/tarang/course-engine/data/)

# 2) 서버: .env에 세 줄(파일을 열어 편집하거나 아래처럼 덧붙인다. 같은 이름 줄이 이미 있으면 그 줄을 고친다)
cd /opt/tarang/course-engine/deploy
cp -p .env .env.before-turncosts
cat >> .env <<'ENV'
GH_CONFIG=config.turncosts.yml
GH_GRAPH_DIR=gh-turncosts
TARANG_TURNS_FILE=data/turn_restrictions_korea.json
ENV
stat -c '%u:%g' ../data/gh-turncosts     # .env의 GH_USER와 같아야 한다(gh.lock을 쓴다)

# 3) 다시 띄우기: GraphHopper(마운트가 바뀜)와 코스 서버(환경변수가 바뀜)가 새로 만들어진다. 그동안 수 초~수십 초 타랑만 503
F="-f compose.base.yaml -f compose.attach.yaml"
docker compose $F up -d
docker compose $F ps                       # graphhopper·course가 healthy
```

확인:

```bash
docker compose $F exec graphhopper grep -c turn_costs /graphhopper/config.yml     # 1 이상: 회전 제한 설정이 붙었다
docker compose $F logs graphhopper | grep -E 'loaded graph|Unrecognized|ERROR' | tail -3   # loaded graph만
docker compose $F logs course | grep -E '"startup"|_missing'     # startup의 road_ways·turn_rules가 0이 아니고, roads_missing이 없어야 한다
docker compose $F exec course python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/internal/status').read().decode())"   # layers의 road_ways·turn_rules·signals가 0이 아니고, 데우기를 켰으면 warm이 true가 될 때까지 기다린다
docker compose $F exec course python -c "from pathlib import Path; from tarang_course.facilities import TurnRules; print(len(TurnRules.load(Path('data/turn_restrictions_korea.json'))))"   # 0이 아닌 행 수(로컬 68,118)
D=https://<공개 주소>
curl -fsS $D/healthz
curl -s -o /dev/null -w '%{http_code} %{time_total}s\n' "$D/v1/courses?lat=35.231&lon=129.084&level=1&count=3"
curl -s -o /dev/null -w '%{http_code}\n' -H 'Range: bytes=0-6' $D/tiles/korea.pmtiles     # 206
docker stats --no-stream
curl -fsS "<기존 서비스 확인 주소>"
```

- 공개 `/healthz`는 `{"status","graphhopper"}`만 알려 준다. 레이어가 실제로 실렸는지(`layers`: 크기), 어떤 파일을 읽었는지(`files`: 레이어 설정마다 `data/` 기준 경로, 빈 값은 끔), 데우기가 끝났는지(`warm`), 켜진 설정(`settings`)은 컨테이너 안에서만 답하는 `/internal/status`(루프백 전용: 프록시를 거친 요청과 다른 호스트에는 404)와 기동 로그 `startup`으로 확인한다.
- 선택 레이어(`TARANG_TURNS_FILE`·`TARANG_EXTRA_SIGNALS_FILE`·`TARANG_CROSSROAD_SIGNALS_FILE`·`TARANG_ZONE_BOUNDARIES_FILE`·`TARANG_FACILITIES_DIR`·`TARANG_PRACTICE_PLACES_FILE`)는 경로가 틀리거나 파일이 깨졌으면 코스 서버가 **뜨지 않는다**(로그에 예외). 데이터 폴더(`data/`) 밖 경로도 기동 실패다. 도로 타일(`roads_missing`)·신호(`signals_missing`)·구역 레이어는 전처럼 경고만 남기고 그 기능 없이 뜨므로 `layers`의 숫자를 꼭 본다(보호구역 경계를 켰으면 `zone_boundaries`, 연습 장소를 켰으면 `practice_places`가 0보다 크다).

되돌리기(그래프·레이어 파일은 남겨 둔다):

```bash
cd /opt/tarang/course-engine/deploy
cat .env.before-turncosts > .env          # 또는 위 세 줄을 지운다
docker compose -f compose.base.yaml -f compose.attach.yaml up -d
docker compose -f compose.base.yaml -f compose.attach.yaml ps
```

이 Mac에서 확인한 것(2026-11-26, A 구성, 가짜 기존 Caddy, 기본 한도 `-Xmx1500m`·GraphHopper 2GiB·코스 서버 768MiB):
- 기동 후 `/healthz` 200. 금지 회전 레이어 68,118행이 실렸고 `turns_missing`은 없었다. `road_ways` 763,273.
- 프록시를 거쳐 부산대·강남역 1단계 200(첫 요청 3.4초·2.6초), 타일 `bytes=0-6` 206.
- 전국 13곳 × 1~3단계 39요청(동시 2, 컨테이너 안에서 직접 호출): 모두 200, p50 1.6초, 최대 4.1초.

| 컨테이너 | 메모리 최대 | CPU 최대 | 기동 직후 메모리 |
| --- | --- | --- | --- |
| GraphHopper | 1.29GiB / 2GiB | 151% | 765MiB |
| 코스 서버 | 507MiB / 768MiB | 83% | 225MiB |

- 메모리 부족 종료와 재시작은 0회였다. 이전 측정(기존 그래프, `-Xmx1g`, 금지 회전 레이어 없음, 2026-11-24)의 GraphHopper 980MiB, 코스 서버 313MiB보다 늘었다. 코스 서버 여유가 약 260MiB라 메모리가 넉넉한 서버면 `.env`에 `COURSE_MEM_LIMIT=1g`을 권한다.

### A-9. 보호구역 경계 형식 v2로 올리기 (코드 먼저, 데이터 다음, 롤백은 설정 경로)

경계 파일은 형식이 바뀔 때마다 이름이 바뀐다(`korea_zone_boundaries.geojson` = v1 폴리곤만, `korea_zone_boundaries_v2.geojson` = v2: 최상위 `taraangLayer` 머리 + 경계 없는 경찰청 구역 점). 서버는 읽을 수 있는 형식 버전 범위(`zone_boundaries.SUPPORTED_VERSIONS`, 지금 v1–v2)를 갖고, 범위 밖이면 까닭을 남기고 뜨지 않는다. 옛 코드(v1만 읽는다)는 옛 이름의 파일만 가리키므로, 새 파일을 깔아도 롤백이 막히지 않는다. 옛 파일은 지우지 않는다.

```bash
cd /opt/tarang/course-engine/deploy; F="-f compose.base.yaml -f compose.attach.yaml"   # B 구성이면 compose.standalone.yaml
# 0) 새 코드를 띄우기 전에 새 이미지로 운영 경계 파일을 읽기만 해 본다(한국 범위·NaN 검사를 통과하는지. 실패하면 여기서 멈춘다)
docker compose $F build course && docker compose $F run --rm --no-deps course python -c "from pathlib import Path; from tarang_course.zone_boundaries import read_boundaries; print(len(read_boundaries(Path('data/public/zones/korea_zone_boundaries.geojson'))))"
# 1) 코드 먼저(A-2 rsync 그대로) → 다시 띄우기. 이때 .env는 아직 옛 파일을 가리킨다. 경계 수는 전과 같지만, 새 코드는 이름 대조로
#    "경계로 덮인 시설"을 다시 정하므로 어린이보호구역 진입·구역 구간 판정이 일부 바뀐다(한국 전체 약 400곳)
docker compose $F up -d course && docker compose $F logs course | grep '"startup"'      # zone_boundaries가 전과 같은 수
# 2) 데이터 다음(이 Mac, course-engine/data에서). 옛 파일은 그대로 둔다
(cd data && rsync -az -e "$SSH" --relative public/zones/korea_zone_boundaries_v2.geojson $HOST:/opt/tarang/course-engine/data/)
# 3) 서버 .env의 한 줄만 바꾸고 다시 띄운다
cp .env .env.before-boundaries-v2
sed -i 's#^TARANG_ZONE_BOUNDARIES_FILE=.*#TARANG_ZONE_BOUNDARIES_FILE=data/public/zones/korea_zone_boundaries_v2.geojson#' .env
docker compose $F up -d course && docker compose $F logs course | grep -E '"startup"|ValueError'   # zone_boundaries > 0, ValueError 없음
```

- 롤백(코드를 옛 커밋으로 되돌릴 때 포함): `.env`의 그 줄을 옛 파일(`data/public/zones/korea_zone_boundaries.geojson`)로 되돌린다(`cat .env.before-boundaries-v2 > .env`). 옛 코드에 v2 파일을 주면 점 Feature 때문에 기동 실패다.
- 옛 이름의 파일에 새 형식을 덮어쓰지 않는다. 이 Mac의 `data/public/zones/korea_zone_boundaries.geojson`은 형식 버전을 넣기 전(2026-12-01 오후)에 만든 점 Feature 섞인 파일이라 옛 코드가 읽지 못한다: 서버에 올리지 않는다(서버에서 옛 코드가 경계를 켜고 떠 있다면 그 파일은 폴리곤만인 v1이다. 옛 코드는 점 Feature가 있으면 뜨지 않는다).

---

## B. 단독 서버 (자체 Caddy)

```bash
cd course-engine/deploy && cp .env.example .env
# .env: SITE_ADDRESS=도메인, TLS_MODE=ACME 이메일, TARANG_DATA=../data
docker compose -f compose.base.yaml -f compose.standalone.yaml up -d --build
```

- Caddy 이미지(`caddy/Dockerfile`)는 표준 Caddy 2.11.4(digest 고정)에 `github.com/mholt/caddy-ratelimit@v0.1.0`을 넣어 빌드한다. 서버의 접속자별 한도도 함께 걸린다(Caddy가 `X-Real-IP`를 넘긴다).
- IP별 한도 기본값: `/v1/*` 분당 30, 타일 분당 1,200. 한도를 넘으면 429와 `Retry-After`를 돌려준다.
- 그 밖에: HTTP→HTTPS 308, HSTS·nosniff·X-Frame-Options DENY·Referrer-Policy, 본문 1KB(413), URI 512자(414), 헤더 16KB, 허용 경로 3개.
- 접근 로그는 JSON으로 남기되 출발·도착 좌표 쿼리와 요청 헤더를 지운다.
- 포트는 클라우드 방화벽(보안 목록·NSG)과 OS 방화벽 둘 다에서 80/443을 연다.
  - Ubuntu 계열: `sudo ufw allow 80,443/tcp`
  - Oracle Linux 계열: `sudo firewall-cmd --permanent --add-service=http --add-service=https && sudo firewall-cmd --reload`
- Docker 설치는 [공식 문서](https://docs.docker.com/engine/install/)의 배포판별 저장소 방식을 따른다.

---

## 공통

### 도메인과 인증서

릴리스 앱은 평문 HTTP를 거부하므로, IP로 여는 평문 구성은 선택지가 아니다.

| 방법 | 인증서 발급 조건 | 위험 |
| --- | --- | --- |
| 자기 도메인(A 레코드 → 공인 IP) | 80/443이 열려 있고 DNS가 공인 IP를 가리키면 Caddy가 HTTP-01/TLS-ALPN-01로 자동 발급 | 도메인 비용·갱신 관리 |
| `이름.<공인IP>.sslip.io`(또는 nip.io) | 별도 가입 없이 이름이 IP로 풀린다. 이 방식으로 실제 발급된 것을 확인했다(타랑 공개 서버) | sslip.io·nip.io는 공개 접미사 목록(PSL)에 없어(2026-11-24 목록 확인) Let's Encrypt의 "등록 도메인당 발급 한도"를 전 세계 사용자가 나눠 쓴다. 한도에 걸리면 새 발급이 실패할 수 있다(한도 수치는 Let's Encrypt 문서 확인 필요). 서비스가 멈추면 이름 풀이가 안 된다 |
| DuckDNS(`이름.duckdns.org`) | 계정을 만들고 이름을 공인 IP에 연결 | `duckdns.org`는 PSL에 있어 이름마다 한도가 따로다. 서비스 의존 |

- 이미 발급된 인증서는 Caddy가 볼륨에 저장하고 만료 전에 갱신한다. 그래서 sslip.io 위험은 주로 처음 발급할 때와 갱신할 때 생긴다.
- 발표 전에는 인증서가 이미 발급된 상태를 확인해 둔다: `curl -v https://주소/healthz 2>&1 | grep -i 'expire\|issuer'`.

### 인증과 남용 방지

- 서버에는 인증이 없다. 앱에 고정 키를 넣는 방식은 APK에서 꺼낼 수 있어 보안 수단으로 보지 않는다.
- 막는 수단:
  - (B 구성) 프록시의 IP별 한도
  - 서버의 접속자별 한도(프록시가 넘긴 `X-Real-IP` 기준): 동시 생성 1개, 분당 `/v1` 30개, 넘으면 429 `RATE_LIMITED` + `Retry-After`
  - 서버의 전역 동시 생성 한도(`TARANG_MAX_INFLIGHT`). 넘치면 바로 503이고, 앱은 저장·번들 코스로 대체한다.
  - 같은 키 합류, 10분 캐시, 실패 기억
  - GraphHopper 요청 수 상한(`routing.max_visited_nodes`, 직선 40km)
  - 컨테이너 CPU·메모리 한도
- IP별 한도의 한계: 이동통신망은 여러 사용자가 한 공인 IP를 나눠 쓰는 경우가 있어 한도를 너무 낮추면 정상 사용자가 429를 받는다. 기본 분당 30은 코스 화면 한 번(1~3요청)의 10배 이상이다.

### 지도 타일 만들기 (`data/tiles/korea.pmtiles`, git 제외)

```bash
# pmtiles CLI(go-pmtiles 1.31.2, https://github.com/protomaps/go-pmtiles/releases)
pmtiles extract https://build.protomaps.com/20261123.pmtiles data/tiles/korea.pmtiles \
  --bbox=124.5,33.0,131.0,38.7 --maxzoom=15
pmtiles show data/tiles/korea.pmtiles      # bounds 124.5,33.0–131.0,38.7, max zoom 15
```

- 결과는 692MB(2026-11-23 빌드, OSM 복제 시각 2026-11-23T04:00Z, Protomaps Basemap 4.15.2)다.
- 일일 빌드 파일 이름(날짜)은 바뀐다. 오래된 날짜는 지워질 수 있어 `https://build.protomaps.com/`에서 있는 날짜를 확인한다.
- 내려받는 데 걸리는 시간은 회선에 따라 다르다(미측정).
- 출처·라이선스: 지도 데이터 © OpenStreetMap contributors([ODbL 1.0](https://opendatacommons.org/licenses/odbl/)), 타일 스키마·빌드는 [Protomaps Basemap](https://github.com/protomaps/basemaps)(코드 라이선스와 표기 문구는 그 저장소에서 확인 필요, 데이터는 OSM ODbL을 따른다). 앱 지도 화면에 OSM 표기를 해야 한다.
- 서버는 이 파일 하나만 `GET`/`HEAD /tiles/korea.pmtiles`로 준다. 경로는 고정이라 경로 조작 여지가 없다. 위치는 `TARAANG_TILES_FILE`(기본 `data/tiles/korea.pmtiles`)이고, 없으면 404다.
  - GET은 단일 `Range: bytes=a-b`(또는 `a-`)만 받는다. 구간은 1MiB까지이고, 응답은 206 + `Content-Range`다.
  - Range 없는 GET(파일 전체), 여러 구간, 1MiB를 넘는 구간은 416(`Content-Range: bytes */크기`)이다. HEAD는 받는다.
  - 1MiB 근거(이 파일 실측): 헤더+루트 디렉터리 424B(클라이언트는 첫 요청에 16KB를 읽는다), leaf 디렉터리 최대 10,696B, 타일 최대 304,285B(상위 0.1% 77KB). 클라이언트가 이웃 구간을 합쳐 읽어도 되게 3배 여유를 뒀다.
  - 앱의 확인 요청(`bytes=0-6`)은 그대로 206이다.
  - 캐시 헤더는 `Cache-Control: public, max-age=86400`이다. 타일 요청은 1분마다 `tiles` 집계 한 줄(요청 수·바이트)만 로그에 남고, 실패(416 등)는 줄마다 남는다.

### 데이터를 서버에서 새로 만들 때 (기본은 이 Mac에서 올리기)

| 데이터 | 명령(`course-engine/`에서) | 필요한 것 |
| --- | --- | --- |
| GraphHopper 그래프 | compose는 그래프 폴더만 붙이므로 일회성으로 만든다: `docker run --rm -u "$(id -u):$(id -g)" -e JAVA_OPTS=-Xmx4g -v "$PWD/data:/data" -v "$PWD/graphhopper/config.yml:/graphhopper/config.yml:ro" israelhikingmap/graphhopper@sha256:7371676550916f6c8c1e79b8e3732c606bc945ff781effc54f6ac7aad78c7460 -c /graphhopper/config.yml --import`(`data/default-gh`가 없고 `data/south-korea-latest.osm.pbf`(약 290MB, [Geofabrik](https://download.geofabrik.de/asia/south-korea.html))가 있을 때. `--import`는 이미지의 `graphhopper.sh`가 받는 옵션이다: 그래프만 만들고 끝난다) | 수 분, 메모리 4GB 이상(미측정 추정) |
| 신호 | `uv run --with osmium python scripts/build_signal_layer.py --region korea` | pbf, `signals_busan_merged.json`(git에 있음) |
| 구역 | `uv run --python 3.12 scripts/collect_zones.py download` 뒤 `build --region korea` | 인터넷(공공데이터포털) |
| 도로 | `uv run --with osmium python scripts/build_road_layer.py --region korea` | pbf, `roads_geumjeong.json`(git에 있음), 최대 메모리 2.1GB, 25초(이 Mac) |

전국 레이어 쪽은 상위 `README.md` 6장과 각 `PROVENANCE.md`가 단일 출처다.

### 갱신·중지·로그

```bash
cd /opt/tarang/course-engine/deploy
F="-f compose.base.yaml -f compose.attach.yaml"      # B 구성이면 compose.standalone.yaml
docker compose $F logs --tail=100 course              # 서버 로그(한 줄 JSON, 위치는 반올림값만)
docker compose $F up -d --build                       # 코드 갱신 뒤
docker compose $F restart course                      # 데이터 파일만 바꿨을 때
docker compose $F down                                # 중지(데이터는 남는다)
```

로그는 컨테이너마다 10MB × 3개로 회전한다. 재시작 정책은 `unless-stopped`다.

### 이미지와 아키텍처

- GraphHopper `israelhikingmap/graphhopper@sha256:7371676…`: 인덱스에 `linux/amd64`, `linux/arm64`가 있다(`docker manifest inspect`). 그래서 JRE 기반 대안 이미지는 만들지 않았다.
- GraphHopper 컨테이너는 비루트(`GH_USER`, 그래프 폴더 주인과 같은 uid:gid), `cap_drop: ALL`, `no-new-privileges`이고 그래프 폴더(`default-gh`)만 붙인다. 읽기 전용은 안 된다: 읽을 때도 그 폴더에 `gh.lock`을 만든다(로컬 확인. ro면 "To avoid reading partial data we need to obtain the read lock" 오류로 기동 실패).
- 코스 서버: `python:3.12-slim` + `ghcr.io/astral-sh/uv:0.10.11`. 둘 다 다중 아키텍처 인덱스 digest로 고정했다(`deploy/Dockerfile`, 2026-11-24 `docker buildx imagetools inspect`, amd64·arm64 포함). 서버에서 빌드하므로 그 서버의 아키텍처로 만들어진다. `uv sync --frozen --no-dev`로 `uv.lock` 그대로 설치하고, 비루트(uid 10001)로 돈다.
- 데이터 레이어는 이미지에 넣지 않고 `/app/data`에 읽기 전용 볼륨으로 붙인다. 이미지를 다시 만들지 않고 데이터를 바꿀 수 있고, 이미지가 1GB 이상 커지지 않는다.

### 앱에 넣을 값 (앱 담당, 이 묶음은 앱을 고치지 않는다)

- `tarang-android/app/build.gradle.kts`의 `COURSE_SERVER_URL`에 공개 주소(끝에 `/` 없이)를 넣는다.
- 지도는 `pmtiles://{서버}/tiles/korea.pmtiles`를 읽는다.
- 넣은 뒤 확인할 것:
  - 릴리스 APK에서 서울 출발 코스 목록이 뜨는지(서버 코스 id가 `L1-37.498-…` 형태)
  - 부산 밖 지도 타일이 보이는지
  - 서버를 내렸을 때 번들 코스로 대체되는지
  - 비행기 모드에서 저장 코스가 열리는지

### 이 Mac에서 검증한 것 (2026-11-24, arm64, Docker Desktop)

- **A 구성**: 표준 `caddy:2-alpine`으로 "기존 Caddy"(사이트 하나 + `local_certs`)를 따로 띄웠다. 타랑 스택을 그 네트워크에 붙이고 조각을 덧붙인 뒤 `validate` → `reload`로 확인했다.
  - `/healthz` 200, 서울 강남 1~3단계 200(첫 요청 0.4~2.7초), `/v1/goal-course` 200.
  - 타일 `Range: bytes=0-126`에 206, `Content-Range: bytes 0-126/692518223`, `Cache-Control: public, max-age=86400`.
  - 보안 헤더 붙음. 다른 경로 404, 긴 URI 414. 기존 사이트는 내내 정상.
  - 조각을 빼고 reload하자 파일이 원본과 바이트까지 같았고, 기존 사이트는 정상, 타랑 주소는 연결 실패였다.
  - Docker Desktop의 파일 공유는 덧붙이는 도중의 파일을 컨테이너가 읽는 일이 한 번 있었다. 그때는 `validate`가 실패해 reload하지 않았다. 그래서 위 절차는 항상 `validate` 뒤 reload다.
- **B 구성**: 자체 Caddy(rate_limit 모듈, `tls internal`, localhost 다른 포트)로 확인했다.
  - HTTP→HTTPS 308, 본문 2KB 413, 긴 URI 414.
  - `/v1/*` 분당 5로 낮춘 한도에서 6번째부터 429(`Retry-After: 60`). 그동안 타일은 206.
  - 접근 로그의 `/v1` URI에서 좌표 쿼리가 지워졌다.
- **자원**(GraphHopper `-Xmx1g`, 동시 생성 2, 전국 13곳 × 1~3단계 39요청):

| 컨테이너 | 메모리 최대 | CPU 최대 | 기동 직후 메모리 |
| --- | --- | --- | --- |
| GraphHopper | 980MiB | 149%(한도 1.5) | 340MiB |
| 코스 서버 | 313MiB | 76% | 200MiB |
| Caddy | | | 19MiB |

  - 39요청 모두 200 또는 404(바다 쪽으로 옮긴 출발점), p50 0.8초. 동시 4개로 보내면 한도를 넘는 요청은 즉시 503이다(의도대로).
  - 기본값은 여유를 두어 `-Xmx1500m`, 컨테이너 2GiB로 했다.

#### 보안 점검 반영 뒤 다시 확인 (2026-11-24, A 구성, 새 조각)

- 같은 접속자가 서로 다른 좌표 2개를 동시에 보내면 두 번째가 429(`Retry-After: 2`)였다. 클라이언트가 `X-Real-IP: 1.2.3.4`를 보내도 Caddy가 덮어써서 같은 접속자로 셌다.
- 같은 요청 35번에서 27번째부터 429였다. 앞선 요청까지 합쳐 분당 30개다.
- 서버 로그에 접속자 IP는 없었고(`client_limited` 줄에 이유만 남음), 좌표는 소수 2자리였다.
- 타일:

| 요청 | 결과 |
| --- | --- |
| `bytes=0-6`(앱 확인 요청) | 206 |
| `bytes=0-16383` | 206, 16,384B |
| Range 없음 | 416(106B) |
| 2MiB 구간 | 416 |
| 여러 구간 | 416 |
| HEAD | 200 |

- GraphHopper는 uid 501·권한 0개(`CapEff 0`)로 그래프를 읽고 떴다.
- 조각 교체 명령(위 A-4)의 결과가 "원본 + 새 조각"과 바이트까지 같았다. 조각을 빼고 reload하자 기존 사이트는 정상이었다.
