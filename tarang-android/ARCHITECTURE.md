# 타랑 Android 앱 — 아키텍처와 계약

기획: `../IDEA_타랑.md`. 이 문서는 코드 구조, 레이어 간 계약, 데이터 형식, 오류 처리 정책의 단일 출처다.

## 1. 환경

| 항목 | 값 | 근거 |
| --- | --- | --- |
| JDK | 17 | Pleos Vehicle SDK Sample App 기준 |
| Gradle / AGP / Kotlin | 8.10.2 / 8.8.2 / 2.1.21 (KSP 2.1.21-2.0.2, `ksp.useKSP2=false`) | 같은 기준 |
| compileSdk / targetSdk / minSdk | 35 / 35 / 28 | 공모전 요건 minSdk 28 이상 |
| 실행 대상 | Pleos Connect AVD (Android 14, API 34, Automotive) | Pleos 에뮬레이터 가이드 |
| Pleos SDK | `ai.pleos.playground:Vehicle:2.3.2`, `ai.pleos.playground:NaviHelper:3.0.5`, `ai.pleos.playground:TextToSpeech:3.3.1`, `ai.pleos.playground:FusedLocation:1.1.3`(문서는 1.1.2, 저장소에는 1.0.4·1.1.3만 있다). 저장소 필터는 하위 그룹까지(`ai.pleos.playground.security:universal-access`가 TTS의 전이 의존성) | 공개 Maven `https://nexus-playground.pleos.ai/repository/maven-releases/` |
| SDK 소스 | `../docs/pleos-sdk/src/` | 시그니처는 여기서 확인한다. 추측하지 않는다 |

UI는 Jetpack Compose + Material3, 상태는 ViewModel + StateFlow, 저장은 Room + DataStore, DI는 수동 `AppContainer`.

## 2. 패키지와 소유

```
com.taraang.app
├── core/            AppResult, AppError, Logger, Clock, Geo 유틸        (계약 — 수정 시 전 레이어 합의)
├── domain/model/    도메인 모델                                        (계약)
├── domain/repository/ 저장소 인터페이스                                (계약)
├── domain/signal/   차량·내비 신호 소스 인터페이스와 스냅샷              (계약)
├── feedback/        FeedbackEngine(순수 Kotlin), 규칙, 속도 추정, 판정     (core 담당)
├── data/            Room, DataStore, 코스 API 클라이언트, 저장소 구현       (core 담당)
├── vehicle/         Pleos Vehicle/NaviHelper 어댑터, 리플레이 신호 소스      (core 담당)
├── audio/           음성 피드백 재생(TTS + 알림음)                        (core 담당)
├── di/              AppContainer                                          (core 담당)
├── ui/              테마, 스플래시, 내비게이션, 화면, ViewModel            (ui 담당)
├── gleo/            Gleo Interface 진입점·규격 문자열·인자 검증·응답(9장)   (core 담당)
├── TaraangApp.kt    Application — AppContainer 생성                      (core 담당)
└── MainActivity.kt  단일 Activity, Compose 진입                          (ui 담당)
res/drawable 로고·아이콘, res/mipmap 런처 아이콘                           (brand 담당)
assets/courses, assets/replay                                              (server 담당)
assets/schema.json Gleo App Schema(9장)                                    (core 담당)
assets/map 내장 지도·스타일·글리프(8.1), tools/map 스타일 생성                (ui 담당)
```

규칙
- `ui`는 `domain`과 `di`만 안다. `data`·`vehicle`·`feedback` 구현을 직접 참조하지 않는다.
- `feedback`은 Android 의존성이 없다(JVM 단위 테스트 대상).
- Pleos SDK 타입은 `vehicle/` 밖으로 나가지 않는다. 어댑터가 도메인 타입으로 바꾼다.

## 3. 오류 처리 정책

- 레이어 경계는 예외 대신 `AppResult<T>`(Ok/Err)로 넘긴다. 예외는 경계에서 `AppError`로 변환한다.
- `CancellationException`은 삼키지 않는다(`runCatchingApp`가 다시 던진다).
- 차량 신호(주차 연습의 기어·조향 포함, 5장): 시작 시 capability를 확인해 신호별 `SignalStatus`(AVAILABLE / UNSUPPORTED / PERMISSION_DENIED / ERROR)를 만든다. 입력 신호가 없는 규칙은 끄고, UI에 "이 차에서는 확인 불가"를 보여준다. 신호 하나의 실패가 주행 세션 전체를 멈추지 않는다. 조향·기어·차속은 주차 연습 세션일 때만 구독한다(신호 소스 팩토리가 주차 여부를 받는다, 아니면 UNSUPPORTED). 그 셋업이 던져도 그 키만 ERROR다. 시작 실패 판정은 원래 키(차량 방향지시등·브레이크·경고·하향등 + 내비 넷, `PleosSignalSource.START_KEYS`) 중 하나도 안 될 때뿐이다. `Car.createCar`는 메인 스레드 밖에서 부른다.
- 코스 API: 타임아웃 8초(연결 2초), GET 재시도 최대 2회(지수 백오프), 실패 시 마지막 성공 캐시 → 앱 번들 코스(assets) 순으로 대체하고 `Course.source`로 출처를 표시한다. 재시도는 서버에 연결된 뒤의 시간 초과·끊김·5xx만이다. 연결 거부·이름 확인 실패(DNS)·연결 단계 시간 초과는 다시 보내도 같아 바로 대체로 간다(서버가 꺼졌거나 망이 막혀도 첫 목록이 약 2초 안).
- 서버 실패 기억(`CourseRepositoryImpl`, 서버 주소별): 서버에 닿지 못함(Network·Timeout)은 60초(`SERVER_FAILURE_MEMORY_MS`), 붐빔(5xx·429)은 10초(`SERVER_BUSY_MEMORY_MS`) 동안 `recommend`가 서버를 부르지 않고 바로 대체한다. 404·400은 기억하지 않는다. "다시 시도"(`forgetServerFailure`)·주소 변경·성공이면 지운다. 4단계 목표 분석(`goalCourse`)은 사용자가 누른 동작이라 기억과 무관하게 바로 시도하고 결과만 기억에 반영한다.
- 설정의 서버 주소(`SettingsRepositoryImpl`): 실제로 바뀔 때만 저장하고, 기본 주소(`BuildConfig.COURSE_SERVER_URL`)와 같으면 키를 지운다(토글만 바꾼 저장이 그때의 기본 주소를 박지 않게). 한 번 도는 이전: 저장값이 예전 debug 기본값 `http://10.0.2.2:8000`이면 지운다(노트북 서버를 쓰려면 다시 입력한다).
- 코스 추천 출발지(`OriginResolver`, 단일 출처): 차 현재 위치(`CurrentLocationSource`, 한국 범위·(0,0) 아님, 1분 재사용, 못 받으면 10초 동안 다시 묻지 않음: 위치 권한을 막 허용하면 지운다) → 목표 출발지 → 시연 출발지(번들, 부산대). 결과에 출처(`OriginSource` CURRENT/GOAL/DEMO)를 함께 준다. 현재 위치는 위치 SDK(FusedLocation, `vehicle/FusedCurrentLocationSource`: 미지원·권한 없음·예외·1.5초 초과·한국 밖이면 모름, 마지막 위치 우선) → 내비 SDK(`PleosCurrentLocationSource`: 연결 3초·응답 1.5초 제한) 순으로 묻는다(`FirstLocationSource`). 위치 권한(`pleos.car.permission.FUSED_LOCATION`, dangerous)은 홈의 `LocationPermissionGate`가 안내 창 뒤에 프로세스당 한 번 묻고, 거절해도 내비 위치 → 목표 → 시연 순으로 동작한다. 위치 SDK는 1초 고정 주기에 속도 필드가 없어(방위는 에뮬레이터에서 0) 주행 중 위치는 내비 SDK 콜백이 1순위이고, 내비 위치가 3초 넘게 오지 않을 때만(경로 없는 내비는 위치를 스스로 보내지 않는다: 에뮬레이터 실측) 위치 SDK 위치를 쓴다(`PositionMerger`, 방위는 앞 위치와의 방향).
- 대체의 지역 안전장치: 캐시는 본문 `origin`이 요청 출발지에서 `NEARBY_COURSE_M`(5km) 안일 때만 쓴다(캐시 파일 형식은 그대로). 번들 출발지가 5km보다 멀면 번들을 주되 `CourseSource.DEMO_FAR`("근처 코스를 못 받아 시연 코스를 보여 준다")로 표시한다. 시연 출발지로 고르면 지금과 같이 `BUNDLED`다. id로 찾기(`get`)는 거리를 보지 않는다.
- 시연 코스 보기: 서버가 살아 있고 위치가 부산이 아니면 위 대체가 일어나지 않아 1–3단계 시연 기록이 맞는 코스가 홈에 없다. 홈 코스 목록 아래 "부산대 시연 코스 보기" 행(`HomeUiState.showDemoToggle`)이 `CourseRepository.demoCourses(level)`(번들만, 서버를 부르지 않음, 출처 `DEMO_FAR`라 코스 상세는 내비 대신 시연 모드)로 바꾸고, "현재 위치 코스로 돌아가기"로 출발지를 다시 정한다. 상태(`demoView`)는 단계 탭을 바꿔도 유지하고 저장하지 않는다. 출처로 추정하지 않고 보이는 것으로 판단한다: 재생 기록이 있는 코스(`demoCourseIds`)가 목록에 이미 있을 때만 행을 숨긴다(출발지가 DEMO여도 서버가 만든 코스·오프라인 캐시는 재생 기록과 id가 달라 행을 띄운다). 오류·빈 목록에서도 띄우고, 받는 중에는 숨기며, 4단계에는 없다. Gleo `START_DRIVING_PRACTICE`는 이 상태를 쓰지 않는다(새 홈은 현재 위치 기준).
- 응답 `dataNotes`·`attributions`(4.1)는 그 응답의 모든 코스에 붙고, 세션·목표 스냅샷에도 남는다.
- 연습 장소(4.4, `CourseRepository.practicePlaces`): 서버 → 마지막 성공 캐시(`course_cache/places.json` 하나, 본문 `origin`이 요청 출발지에서 `NEARBY_COURSE_M`(5km) 안이고 `CACHE_MAX_AGE_MS`(7일) 안일 때만) 순이고 번들은 없다. 서버 실패 기억: 서버에 닿지 못함(Network·Timeout)은 코스와 같은 공용 기억에, 장소 엔드포인트의 붐빔(5xx·429)은 장소 기억(`placeFailure`)에만 남긴다(장소 503으로 코스 추천이 서버를 건너뛰지 않게). 장소는 두 기억 중 하나라도 기억 중이면 서버를 부르지 않고 캐시로, 404(`NO_PLACE`: 장소 없음·기능 꺼짐)·400은 기억하지 않고 캐시로 덮지도 않는다. 캐시에서 꺼낸 장소는 `openNow`를 지우고(받은 시각의 사실이라) 거리를 지금 출발지에서 다시 잰다. 홈은 코스 목록을 그린 뒤 같은 출발지로 받고, 실패·404면 그 묶음만 숨긴다(코스 목록은 그대로). "다시 시도"(`forgetServerFailure`)가 두 기억을 함께 지운다.
- 주행 이벤트는 발생 즉시 Room에 쓴다. 프로세스가 죽어도 진행 중 세션을 복구하거나 "중단됨"으로 닫는다.
- 실차 주행 시작 순서: (1) 앱이 앞에 있을 때 주행 유지 포그라운드 서비스(`specialUse`)를 먼저 켠다(`DriveController.prepareLiveStart`). 내비가 앞에 오면 앱은 배경이라 Android 12+가 서비스 시작을 막는다(`ForegroundServiceStartNotAllowedException`). (2) 내비에 경로를 보낸다. (3) 신호 소스·세션을 시작한다. 주행이 이어지지 않으면 `cancelPreparedStart`로 서비스를 내린다.
- 출발 안내(주행 화면 메시지 자리, 토스트 아님 — 내비가 앞에 있는 동안 토스트는 안 보인다): 코스에 오르기 전까지, 출발점(코스 선의 첫 점 `Course.startPoint`, 요청 좌표 `origin`이 아니다: 구성 코스는 요청 좌표에서 최대 1km 떨어진 곳에서 시작한다)에서 1km(`FAR_FROM_START_M`, 내비 없이 코스 선으로 안내할 때는 50m)보다 멀면 "출발점에서 X 떨어져 있어요", 아니면 내비가 경로 요청에 답하지 않았을 때 "내비 화면을 확인해 주세요". 거리는 주행이 받은 위치로 매 틱 다시 재고(`TickResult.farFromStartM`), 첫 위치가 오기 전에는 경로 요청 직전 내비 위치(`LiveStart.positionHint`, 최대 1.5초 대기)로 잰다. 내비 결과와 상관없이 잰다. 주행은 막지 않는다.
- 내비 경로 종료: 주행 중 내비에서 경로를 닫거나(`onRouteCancelled`) 목적지에 도착하면(`onDestinationArrived`) 주행을 정상 종료로 닫고 복기로 간다. 그 틱부터는 판정하지 않는다(경로를 닫은 뒤 위치로 코스 이탈을 기록하지 않는다). 앱이 붙기 전 경로 상태는 모르므로(`RouteStatus.UNKNOWN`) 주행 중 받은 콜백으로만 닫는다.
- 내비 경로 요청: 연결 10초, 결과 8초. 결과가 안 오면 `AppError.Navigation(NO_RESPONSE)`(치명적 아님): 주행은 시작하고 "내비 화면을 확인하라"는 문구만 띄운다. 그 밖의 내비 오류는 주행을 시작하지 않고 시연 모드를 권한다.
- 사용자에게 보이는 오류 문구는 `AppError.userMessage()` 한 곳에서 만든다. 스택트레이스·내부 코드를 화면에 노출하지 않는다.
- 로그: `Logger`만 사용. 위치는 소수점 3자리(약 100m)로 줄여 기록하고 토큰·개인정보를 남기지 않는다.

## 4. 데이터 형식

### 4.1 코스 JSON (서버 응답, `assets/courses/*.json` 동일)

```json
{
  "schemaVersion": 1,
  "origin": {"lat": 35.2310, "lon": 129.0840},
  "generatedAt": "2026-10-22T08:00:00Z",
  "dataNotes": ["신호 정보가 없는 좌회전은 비보호로 간주했습니다"],
  "attributions": ["신호 데이터: 부산광역시, 공공데이터포털(data.go.kr)", "도로 데이터 © OpenStreetMap contributors (ODbL)"],
  "courses": [
    {
      "id": "L1-35.2310-129.0840-s3",
      "level": 1,
      "title": "부산대 앞 우회전 순환",
      "distanceM": 1356,
      "path": [[35.2310, 129.0840], [35.2312, 129.0843]],
      "waypoints": [[35.2321, 129.0851]],
      "maneuvers": [
        {"index": 0, "skill": "RIGHT_TURN", "street": "금정로", "lat": 35.23, "lon": 129.08,
         "distanceFromStartM": 120.5, "confidence": "VERIFIED"}
      ],
      "skillCounts": {"RIGHT_TURN": 3, "LEFT_TURN_UNKNOWN": 1},
      "warnings": ["신호 정보 없는 좌회전 1곳 — 출발 전 확인"]
    }
  ]
}
```

- `path`, `waypoints`는 `[lat, lon]` 배열.
- `dataNotes`는 운전자에게 필요한 코스 안내만이고 보통 `[]`다(엔진 사정 설명은 넣지 않는다: 8장 보이는 문장 규칙). 앱은 코스 상세 회전 지점 아래, 안전 고지 바로 위에 작은 글씨로 서버 문구 그대로 그린다. `attributions`(선택)는 그 지역에 해당하는 레이어 출처 표기이고 맨 끝은 늘 OSM 표기다. 둘 다 서버 문구 그대로이고 앱은 200자 이하·앞 10개만 받아 그 응답의 모든 코스(`Course.dataNotes`, `Course.attributions`)와 세션·목표 스냅샷에 붙인다. `attributions`가 없는 옛 응답(옛 캐시, `demo_pnu.json`)은 출처가 `dataNotes`에 섞여 있고, 앱은 문구로 추측해 가르지 않는다(번들은 재생성으로 새 형식이 된다). 화면은 `attributions`를 그리지 않는다.
- 코스의 선택 필드 `facilities`(서버가 시설 레이어를 켰고 코스가 지나는 시설이 있을 때만): `{"speedBumps":[{"lat","lon","alongM"}], "speedCameras":[{"lat","lon","alongM","speedLimitKmh"}], "unsignalizedCrossings":[{"lat","lon","alongM"}]}`. `alongM`은 코스 출발점부터의 진행 거리(m, 정수)이고 목록은 `alongM` 오름차순, 종류마다 최대 40개다(같은 시설을 두 번 지나면 두 항목). 없는 종류는 키가 없고 셋 다 없으면 필드 자체가 없다. `speedCameras`는 제한속도(km/h)를 아는 단속 카메라만. 레이어에 있는 것만 안다: 목록에 없다고 그 시설이 없는 것은 아니므로 앱은 "없음"을 단정하는 문장을 만들지 않는다.
  - 앱이 읽는 것(`CourseJson.facilities`, 복기 "시설 앞 감속" 5장): `speedBumps`와 `unsignalizedCrossings`만. `speedCameras`·모르는 키·항목의 모르는 필드는 무시한다. `unsignalizedCrossings` 항목의 선택 필드 `"raised": true`(불리언만, 고원식 횡단보도)를 받으면 고원식으로 본다. 지금 서버는 보내지 않는다(서버가 더할 때 이 형식을 쓴다). 검증: 종류마다 ≤40개, 좌표 한국 범위, 0 ≤ `alongM` ≤ 코스 거리+100m, `alongM` 오름차순, 숫자는 문자열 아님. 어기면 그 종류만 버린다(코스와 다른 종류는 그대로). `Course.facilities`(진행 거리순)는 세션·목표 스냅샷(`CourseSnapshot`)에도 남는다(4단계 목표 코스는 스냅샷으로 주행한다). 번들 `demo_pnu.json`은 일부 코스에 신호 없는 횡단보도·단속 카메라가 있지만, 시연 재생 코스(s1002, s1006, 4단계 목표)에는 과속방지턱·신호 없는 횡단보도가 없다.
- 코스의 선택 필드 `speedLimits`(구간별 제한속도, 순환 코스와 `/v1/goal-course` 모두. 서버가 아는 구간이 있을 때만): `[{"fromM": 0, "toM": 412, "kmh": 30, "source": "observed"}]`. `fromM`·`toM`은 코스 출발점부터의 진행 거리(m, 정수, `maneuvers[].distanceFromStartM`과 같은 기준)이고 오름차순·겹침 없음, 최대 60구간이다. 모르는 구간은 빠져 있어 코스 전체를 덮지 않는다. `source`: `observed`(도로 데이터의 관측값: OSM maxspeed·표준노드링크) / `estimated`(이면도로 30·간선 50 같은 어림값) / `zone_estimated`(어린이보호구역을 시설 주변 원으로 어림한 구간의 구역 제한속도. 실제 구역 경계 자료가 생기면 `zone`이 추가된다). 앱은 모르는 `source` 값을 `estimated`처럼 다룬다.
- `skill` 값: `RIGHT_TURN, LEFT_TURN_SIGNALIZED, LEFT_TURN_UNKNOWN, U_TURN, ROUNDABOUT, MERGE, SCHOOL_ZONE, UNDERGROUND_PARKING`.
- `confidence`: 그 지점의 **신호등 데이터** 근거. `VERIFIED`(30m 안에 신호 노드 있음) / `ESTIMATED`(추정) / `UNKNOWN`(정보 없음). 난이도에서 UNKNOWN을 어려운 쪽으로 간주하는 것은 **좌회전·유턴에만** 적용한다(우회전은 신호 유무와 무관하게 기술 자체로 본다).
- `waypoints`는 NaviHelper `requestRouteWithWaypoints`에 넘길 **최대 2개** 지점(NaviHelper 3.0.5의 `WaypointIndex`가 FIRST/SECOND뿐). 서버가 코스를 내비가 그대로 따르도록 고른다(연습 회전 지점 사이를 강제하는 위치). 마지막 목적지는 `destination`.
- `destination`(선택, `{"lat","lon"}`): 내비 목적지. 없으면 `origin`으로 본다(순환 코스, 옛 응답·번들·세션 스냅샷). 4단계 목표 코스(편도)는 도착지를 준다. 앱 `Course.destination`의 기본값이 `origin`이라 순환 코스의 내비 요청은 바뀌지 않는다.
- `id`는 같은 출발지·단계·seed라도 경로가 다르면 달라야 한다(경로 해시 포함). 앱은 주행 시작 시 코스 전체를 세션에 함께 저장하므로 나중에 같은 id가 다른 경로로 바뀌어도 기록은 원래 코스를 보여준다.
- id는 `L{level}-`로 시작한다(앱이 세션 단계를 id에서 읽는다, `DriveRepositoryImpl.levelFromId`). 4단계 목표 코스는 `L4-G-{fromLat}-{fromLon}-{toLat}-{toLon}-{경로 해시}`(좌표는 요청과 같은 소수점 3자리). `L4-G-` 접두어로 순환 연습 코스(`/v1/courses?level=4`)와 구분한다.
- 시연 목표 번들 `assets/courses/demo_goal.json`: 이 형식에 코스 **1개**(level 4, id `L4-G-…`, `destination` 있음) + 최상위 `"demoGoal": {"name": "...", "destination": {"lat","lon"}, "hardSpots": [{"label": "...", "lat": .., "lon": ..}]}`. 이름 1~40자, 지점 이름 1~30자, 지점 ≤10개, 좌표 한국 범위(목표 화면 입력 한도와 같다). 지점 id는 앱이 순서로 만든다(`demo-0`, …). 코스와 `demoGoal` 중 계약에 안 맞는 쪽만 무시한다. 1~3단계 번들(`demo_pnu.json`)과 따로 둔다.

### 4.2 서버 API

- 주소: 공개 HTTPS 서버 `https://tarang.168.138.36.235.sslip.io`(Let's Encrypt). 앱 안에서 주소가 나오는 곳은 `BuildConfig.COURSE_SERVER_URL` 하나(`app/build.gradle.kts`, debug·release 같음). debug만 설정 화면에서 바꿀 수 있고 "기본값"은 이 주소로 돌아간다. 노트북 개발 서버는 debug에서 `http://10.0.2.2:8000`으로 적어 쓴다(평문은 10.0.2.2·localhost만).
- `GET /tiles/korea.pmtiles` → 한국 전체 지도(PMTiles, HTTP 범위 요청 206, `Cache-Control: public, max-age=86400`). 앱 지도가 내장 지도 밖 코스에 쓴다(8.1).
- `GET /v1/courses?lat={lat}&lon={lon}&level={1..4}&count={1..5}` → 4.1 형식. 입력 검증: 한국 범위(위도 33–39, 경도 124–132), level 1–4, count 1–5(선택, 기본 3). 알 수 없는 경로(404/405)도 같은 오류 형식에 `INVALID_ARGUMENT`.
- `GET /v1/courses`의 선택 파라미터 `focus=LEFT_TURN_SIGNALIZED,U_TURN,...`: 목표 경로에서 뽑은 기술을 우선 포함하는 코스를 고른다(추가 파라미터, 하위 호환).
- `GET /v1/route-skills?fromLat&fromLon&toLat&toLon` → `{"schemaVersion":1,"distanceM":..., "skillCounts":{"LEFT_TURN_SIGNALIZED":2,...}, "maneuvers":[...4.1과 같은 형식], "warnings":[...], "dataNotes":[...], "attributions":[...]}`. 목표 경로 분해(IDEA 3.1). 같은 입력 검증·오류 형식. 하위 호환으로 남기며, 앱은 `/v1/goal-course`로 옮긴다.
- `GET /v1/goal-course?fromLat&fromLon&toLat&toLon` → 4.1 형식(schemaVersion 1)에 코스 **정확히 1개**: `level` 4, id `L4-G-…`, `destination` 있음, 편도 경로·회전 지점·`skillCounts`, `waypoints` 0~2개(연습 회전 뒤에 두어 차량 내비를 코칭 경로에 묶는다. 내비 확인 일치도가 기준 미만이면 `[]` + 경고). 목표 경로를 4단계 코스로 만든다(목표 화면의 "분석"은 이 한 번의 호출로 끝난다, 기술 수는 `skillCounts`). `dataNotes`는 경로에 신호 정보 없는 좌회전이 있을 때만 그 안내가 붙고 `[]`일 수 있다(순환 코스의 첫 줄은 쓰지 않는다).
  - 요청·검증은 `route-skills`와 같다: 좌표는 소수점 3자리로 반올림해 보내고, 한국 범위, 출발·도착 직선거리 200m 미만이거나 40km 초과면 400 `INVALID_ARGUMENT`, 모르는 인자·중복 인자도 400.
  - 오류도 같다: 경로 없음 404 `NO_COURSE`, GraphHopper 장애 503 `UPSTREAM_UNAVAILABLE`, 그 밖 500 `INTERNAL`. 캐시 키는 `("goal", 출발, 도착)`이고 TTL·개수 상한·실패 기억은 `/v1/courses`와 같다.
  - 앱 검증: 코스가 1개가 아니거나 level이 4가 아니거나 id가 `L4-G-`로 시작하지 않으면 `BAD_RESPONSE`. 4단계 코스는 회전 지점 한도를 목표 경로 한도(500개)로 본다. 저장할 때 `title`은 목표 이름, `destination`은 반올림 전 도착 좌표(기기 안에만 있음)로 덮어쓴다.
  - 서버가 없을 때(`CourseRepository.goalCourse`): 출발·도착이 번들 시연 목표(`assets/courses/demo_goal.json`)와 200m 안이면 번들을 먼저 쓴다(시연 중 서버가 켜져 있어도 id가 바뀌지 않아 재생 로그와 짝이 맞는다) → 그 밖은 서버 → 실패하면 Err(화면은 직접 적기로, 4단계 탭은 "코스 필요").
- `GET /healthz` → `{"status":"ok","graphhopper":"ok|down"}`
- 오류 응답: `{"error":{"code":"INVALID_ARGUMENT|NO_COURSE|UPSTREAM_UNAVAILABLE|INTERNAL|RATE_LIMITED","message":"..."}}`, HTTP 400/404/503/500/429.
- 요청 한도: 접속자당 동시 코스 생성 1개, `/v1/` 요청 분당 30개. 넘으면 429 `RATE_LIMITED`. 앱은 붐빔으로 보고 10초만 기억한 뒤(3장 서버 실패 기억) 그동안 캐시·번들로 대체한다.
- 지도 범위 요청: `/tiles/korea.pmtiles`는 단일 Range만 받고, 한 구간이 1MiB를 넘으면 416.

### 4.3 리플레이 주행 로그 (`assets/replay/*.json`)

에뮬레이터 시연용. 실제 주행 신호 대신 이 로그를 재생한다.

```json
{
  "schemaVersion": 1,
  "courseId": "L1-35.2310-129.0840-s3",
  "title": "시연: 깜빡이 1회 누락 + 어린이보호구역",
  "tickMs": 500,
  "frames": [
    {"t": 0, "lat": 35.2310, "lon": 129.0840, "heading": 90.0, "speedLimitKmh": 50,
     "turnSignal": "OFF", "brake": false, "warnings": [],
     "nextTurn": {"type": "RIGHT", "distanceM": 120.0},
     "caution": [{"type": "SCHOOL_ZONE", "remainM": 300}]}
  ]
}
```

- `t`는 시작 기준 ms. `turnSignal`: OFF/LEFT/RIGHT. `warnings`: `WarningType` 이름 배열. `nextTurn.type`: LEFT/RIGHT/UTURN/STRAIGHT/ROUNDABOUT/ARRIVE. `caution.type`: SCHOOL_ZONE/ACCIDENT_PRONE_AREA/SPEED_BUMP/OTHER. `caution.id`(선택, 문자열): 내비 주의 지점 id(NaviHelper `CautionPoint.id`, 같은 지점의 콜백을 잇는다). 없으면 빈 값.
- 속도는 넣지 않는다. 앱이 위치 변화로 추정한다(실차와 같은 경로를 탄다).
- 앱은 로그를 한 번만 읽어 코스 id → 로그 목록을 캐시한다. 홈의 코스 목록은 각 단계 안에서 시연 로그가 있는 코스를 앞에 두고(나머지는 추천 순서 유지, `demoReplayFirst`) "시연 주행 가능" 표시를 붙인다. 서버 없는 배포판에서 첫 코스를 눌렀는데 시연 기록이 없는 일을 막는다.
- 번들 로그(`course-engine/scripts/build_replays.py`가 만들고, 로그마다 `<이름>.expected.json` 기대 결과): `demo_l1_signal_miss`(1단계), `demo_l2_warning_brake`(2단계), `demo_l4_goal_run1`·`run2`(4단계 내 길), `demo_pt_highlight`(발표 5분용, 1단계 시연과 같은 코스: 기술 예고 → 보호구역 속도 → 깜빡이 누락 → 엔진 경고 약 20초 → 급제동 반복, 약 2분 55초, 중간 정지 없음). 하이라이트는 재생 기록 고르기 창 맨 위에 오고(`UiConfig.PT_HIGHLIGHT_REPLAY`), 홈 "발표용 5분 시연" 행이 그 코스를 시연 코스(`demoCourses`, 출처 DEMO_FAR)로 기억시킨 뒤 상세를 연다. 진행표는 `docs/PT_DEMO_5MIN.md`.
- 선택 필드(주차 연습): 프레임 `gear`("P"/"R"/"N"/"D", 모르는 값은 모름), `steeringDeg`(앞바퀴 조향각 도, 왼쪽 음수, |값| > 90이면 모름), `speedMps`(차속 m/s, 뒤로 음수, |값| > 60이면 모름), 최상위 `steeringMaxDeg`(조향 한계, 10–60° 밖이거나 없으면 엔진 기본값 34°). 어느 프레임에라도 있으면 재생이 그 신호(`SignalKey.GEAR`·`STEERING`·`SPEED`)를 "있음"으로, 없으면 "미지원"으로 둔다. 있음인데 한 프레임에 값이 없으면 그 순간은 모름이다(주차 연습은 신호 끊김으로 기록). 번들 시연 로그 5개에는 없어 그대로 읽히고 주차 안내는 돌지 않는다(`ParkingWiringTest`).
- 어린이보호구역 **안**은 `caution`에 `{"type":"SCHOOL_ZONE","remainM":0}`이 있는 프레임이다(`remainM > 0`은 접근 중). 실차 NaviHelper도 같은 규칙으로 해석한다.

### 4.4 연습 장소

1단계 "연습 장소"(공영 주차장). 코스 응답(4.1)을 건드리지 않는 별도 엔드포인트다.

`GET /v1/practice-places?lat=<위도>&lon=<경도>&limit=<1-5, 기본 3>`

200 응답:
```json
{"origin": {"lat": 35.231, "lon": 129.084},
 "places": [
   {"id": "pp-<안정적 해시>", "name": "OO공영주차장", "kind": "surface_lot" | "underground_lot",
    "lat": 35.0, "lon": 129.0,
    "entrance": {"lat": 35.0, "lon": 129.0} | null,
    "capacity": 120 | null, "free": true | false | null,
    "openNow": true | false | null, "hours": "평일 09:00-18:00" | null,
    "distanceM": 850,
    "approach": {"distanceM": 1020, "levelOk": true, "warnings": ["…"]} | null}
 ],
 "attributions": ["…"]}
```
- 장소가 없으면 404 NO_PLACE(기존 오류 형식). 서버가 이 기능을 끈 경우에도 404다.
- 앱 요청: 좌표는 소수점 3자리로 반올림, `limit`은 3(`CourseRepositoryImpl.PLACE_LIMIT`). 타임아웃·재시도·실패 기억·캐시는 3장.
- 앱 검증(`PracticePlaceJson`): 응답 전체를 거부: JSON 아님, `origin`이 한국 범위 밖이거나 숫자 아님, `places`가 배열 아님 또는 5개 초과. 그 장소만 버림: `id`가 `pp-` + 영숫자·`-`·`_`(64자 이하)가 아님, 이름 1~60자(제어 문자 없음)가 아님, 모르는 `kind`, 좌표·입구가 한국 범위 밖, 숫자 자리에 문자열, 소수 면수, 면수 1~100,000 밖, `distanceM` 0~50,000 밖, 불리언 자리에 문자열, `hours` 60자 초과, `approach` 모양이 틀림. 선택 필드는 없거나 null이면 모름이다. `attributions`·`approach.warnings`는 200자 넘는 것을 빼고 앞 10개만. 모르는 필드는 무시한다.
- 화면(8장): 이름·거리·지금 운영 중 여부·무료 여부·지하 여부를 아는 값만 보인다. `hours`와 `approach.warnings`(서버 문구 그대로)는 장소 상세에만, `capacity`·`approach.distanceM`·`levelOk`는 그리지 않는다. `attributions`는 받아 세션 스냅샷에 남기고 화면에는 그리지 않는다(8.1).

## 5. 피드백 규칙 (IDEA 3.4, 3.6)

| 타입 | 우선순위 | 판정 | 입력 |
| --- | --- | --- | --- |
| NEW_WARNING | 1 | 출발 시점 대비 새로 켜진 경고 | Safety CAR_SAFETY 리스너: 운전석 안전벨트 미착용, 엔진 오일·브레이크액 수위(LOW 이하), 동력 저하 경고(→ENGINE), 워셔액 부족. 입력마다 capability 확인, 하나라도 붙으면 WARNINGS 사용 가능. 통합 경고등(telltales)·타이어 공기압은 PRIVATE_CAR_SAFETY(signature\|privileged)라 쓰지 않는다(`TIRE_PRESSURE` 등은 리플레이 호환용) |
| SCHOOL_ZONE_AHEAD | 2 | 어린이보호구역 300m 이내 진입 예고(1회). **기본 꺼짐**: 차량 내비가 보호구역 진입을 이미 안내해 겹치지 않게 한다. 설정에서 켤 수 있다 | NaviHelper caution SCHOOL_ZONE |
| SCHOOL_ZONE_SPEED | 2 | 보호구역 안에서 추정속도 > 그 지점 제한속도(onCurrentRoadSpeedLimit, 없으면 30km/h)가 3초 지속. 음성도 판정에 쓴 제한속도를 말한다("시속 20 이하로") | caution + 제한속도 + 속도 추정. 내비 값이 없으면 코스 `speedLimits`의 `zone_estimated` 구간을 구역 안으로 본다(안내만, 기록 없음) |
| SPEED_LIMIT_SUSTAINED | 3 | 추정속도 > 제한속도+10이 5초 지속 | onCurrentRoadSpeedLimit(없으면 코스 `speedLimits`의 `observed` 구간) + 속도 추정 |
| TURN_SIGNAL_MISSING | 4 | 다음 회전 50m 이내인데 방향지시등 OFF 또는 반대 방향(회전교차로 진출 제외) | TBT + TurnSignal |
| KNOWN_SPOT_PREVIEW | 5 | 내 길 지점 예고: 사용자가 찍은 지점과 지난 실수 지점 150~50m 전, 지점당 1회. 4단계 코스만 | `CourseMemory`(목표의 어려운 지점 + 직전 주행 실수) + 코스 진행 거리 |
| SKILL_PREVIEW | 5 | 오늘 연습할 기술 지점 150m 전 | 코스 maneuver + 위치 |
| HARD_BRAKE_REPEAT | 6 | 급제동이 한 주행에 3회째 | Brake + 속도 추정 |

- **급제동(HARD_BRAKE) 정의**: 브레이크 중 1초 감속이 시작 속도 30km/h 이하면 ≥14km/h, 초과면 ≥15km/h이고, 감속 후 속도가 6km/h 이상일 때 1건(5km/h 이하로 서면 정상 정지로 보고 세지 않는다). 한국교통안전공단 eTAS 위험운전행동 기준의 택시 값을 승용차에 준용(승용차 공식 기준 없음). 급제동 판정에는 평활화하지 않은 0.5초 창 속도를 쓴다(평활 속도는 1초 감속을 30–40% 깎아 기준에 닿지 못함). 실차에서는 위치 갱신 주기·잡음에 따라 오탐 가능성이 있어 시험 주행으로 확인한다.
- **SKILL_PREVIEW 대상**: 다음 maneuver가 아니라 **다음 "연습 기술" maneuver**를 예고한다(연습 대상이 아닌 회전에 가려 놓치지 않게). 연습 기술 = 좌회전·유턴·회전교차로·합류·지하주차장. 우회전은 코스의 기술이 우회전뿐일 때만 포함(우회전 예고가 20초 간격 규칙으로 바로 뒤 좌회전 예고를 막지 않게). 어린이보호구역은 차량 내비가 진입을 안내하고 SCHOOL_ZONE_AHEAD(기본 꺼짐)도 있어 제외. 단일 출처: `SkillPreviewRule.practiceSkills()`.
- **KNOWN_SPOT_PREVIEW(내 길 지점 예고)**: 4단계 코스(`Course.usesCourseMemory()`)에서만 켠다. 1~3단계 연습 코스와 리허설한 시연은 바뀌지 않는다. 구현: `KnownSpots.build`(지점 만들기·합치기) → `KnownSpotTracker`(`TickContext.nextKnownSpot`) → `KnownSpotPreviewRule`, 문장은 `FeedbackMessages.knownSpot`(템플릿, 사용자 지점 이름은 제어문자를 빼고 30자로 자른다). 시뮬레이터 `feedback_sim.run(..., hard_spots=, last_mistakes=)`가 같은 규칙이다.
  - 입력 `CourseMemory`: 주행 시작 때 한 번 만들어 `FeedbackEngine(..., memory)`에 넣는다(기본 `CourseMemory.EMPTY`). `hardSpots` = 목표(1개)의 어려운 지점, `lastMistakes` = `DriveRepository.lastDriveMistakes(courseId, mode)`(같은 코스·같은 방식의 직전 정상 종료 주행 1회, 6장). 어느 쪽이든 읽기에 실패하면 빈 값으로 두고 로그 한 번 남긴 뒤 주행을 시작한다.
  - 지난 실수 변환(`PastMistake.from`, 저장소와 시연 테스트·시뮬레이터가 같은 규칙): 기록 `TURN_SIGNAL_MISSED` → 깜빡이 놓침, `HARD_BRAKE` → 급제동, 그 밖의 기록은 대상 아님. 느낌 `MISTAKE` → 실수함, `TENSE` → 긴장됨, `OK`는 대상 아님. 위치도 회전 지점 번호(0 이상)도 없는 기록은 버린다. 느낌은 위치가 없어 회전 지점 번호로 찾는다(같은 id는 같은 경로).
  - 지점 위치: 회전 지점 번호가 있으면 그 지점, 없으면 위치를 코스 선에 투영해 선까지 `KNOWN_SPOT_ON_PATH_M`(40m) 안일 때만 쓴다. 선을 따라 30m 안의 지점은 하나로 합치고 우선 종류(찍은 지점 → 깜빡이 놓침 → 실수함 → 급제동 → 긴장됨) 하나만 남긴다. 지점이 가져간 회전은 SKILL_PREVIEW에서 빼 같은 교차로에서 두 문장이 나오지 않게 한다.
  - 거리 창 150~50m(SKILL_PREVIEW와 같은 값, 이름은 따로), 지점당 1회. 50m 안까지 다른 발화에 밀리면 그 지점은 포기한다(회전 직전 침묵과 겹치지 않게).
  - 중재: 같은 우선순위 5에서는 후보 목록 앞쪽이 이기므로 규칙 목록에서 SKILL_PREVIEW 바로 앞에 둔다. 지점당 1회라 같은 타입 60초 쿨다운에서 이 타입만 빼고, 대신 한 주행 최대 6회(`maxKnownSpotPreviewsPerDrive`) 전용 상한을 둔다. 최소 간격 20초(깜빡이보다 낮은 우선순위라 깜빡이 안내를 포함한 마지막 발화 기준)·주행당 12회·깜빡이 직후 3초·말하는 중 대기·회전 중 침묵은 다른 타입과 똑같이 받는다. 깜빡이 안내와 달리 최소 간격은 면제하지 않는다(예고는 150~50m 창이 넓다).
  - 기록하지 않는다(이벤트 없음). SKILL_PREVIEW와 같다. `DriveEventType`을 늘리면 지난 주행 집계와 복기에 섞인다.
- **시설 앞 감속(복기 코칭, 말하지 않음)**: 과속방지턱·고원식 횡단보도·신호 없는 횡단보도 앞에서 속도를 줄였는지를 복기에서 짚는다. 실시간 안내는 하지 않는다(차량 내비가 한다). 구현 `FacilityPassJudge`(엔진 틱, `TickResult.facilityPasses`) → `DriveRepository.appendFacilityPass`(Room `facility_passes`, 6장) → 복기 `ReviewSummary.facilityLines`.
  - 지나는 속도: 시설 지점 앞 10m(`facilityPassBeforeM`)부터 뒤 5m(`facilityPassAfterM`)까지 받은 추정 속도(다른 규칙과 같은 평활 속도)의 최고값. 위치가 드물게 와(1초 주기면 54km/h부터 한 걸음이 15m를 넘는다) 한 걸음에 이 구간을 통째로 건너뛰면 건너뛴 앞뒤 두 틱의 속도 최고값으로 판정한다. 한 걸음이 50m(`facilityMaxStepM`)를 넘으면 위치가 끊긴 것으로 보고 판정하지 않는다. 그 밖에 구간에서 속도를 하나도 못 받으면(코스 이탈 등) 판정하지 않는다. 평활 속도는 감속을 늦게 따라가므로 시설 바로 앞에서 급히 줄이면 "줄이지 않음"으로 볼 수 있다(초보 코칭에는 보수적인 쪽).
  - 기준(`FeedbackConfig`): 과속방지턱 ≤30km/h(`facilityBumpSlowKmh`), 신호 없는·고원식 횡단보도 ≤20km/h(`facilityCrossingSlowKmh`, 코칭 가설값). 근거는 아래 "근거와 성격".
  - 시설 위치 출처 둘: (1) 내비 주의 지점 `SPEED_BUMP`(1순위). 위치 없이 남은 거리만 오므로 마지막 알림의 남은 거리에서 그 뒤 움직인 거리를 빼 어림한다. 움직인 거리는 평활 속도가 정지 기준(`stationaryBelowKmh`, 3km/h) 아래면 쌓지 않는다(정차 중 위치 떨림으로 "지나지" 않게, 속도를 모르면 위치로 쌓는다). 코스 항목과 짝지은 지점은 코스 위에 있는 동안 틱마다 움직인 거리를 코스 진행 거리로 친다. 주의 지점 목록은 콜백이 와야 바뀌므로 목록이 바뀐 틱만 새 알림으로 본다. 같은 지점은 `id`로 잇고, id가 없으면 남은 거리 25m(`facilityNaviMatchM`) 안을 같은 지점으로 본다. 목록에서 빠졌는데 50m(`facilityNaviLostM`)보다 멀리 남았으면 경로가 바뀐 것으로 버린다. 내비 주의 지점 종류에 횡단보도는 없다. 코스 선 입력(내비에 코스를 보내지 않음)이면 다른 주의 지점과 같이 남은 거리 0 이하만 쓴다. (2) 코스 `facilities`(4.1): 코스 위 진행 거리로, 코스 위에 있을 때만(구간 제한속도와 같은 조건).
  - 같은 시설 판단은 출처가 다를 때(내비 ↔ 코스)만, 일대일로 한다. 코스 항목끼리는 늘 다른 시설이다(가까이 붙은 과속방지턱 둘, 과속방지턱 바로 뒤 고원식도 각각 센다).
    - 짝: 코스 위에 있을 때 내비 지점의 어림 거리와 코스 과속방지턱·고원식 횡단보도의 남은 진행 거리 차가 15m(`facilityPairM`) 안이면 가장 가까운 하나와 짝짓는다. 내비 지점 하나는 코스 항목 하나만 가진다.
    - 짝지은 코스 항목이 먼저 끝나면 그 결과를 보류한다. 짝 내비가 판정을 내면 그것이 대신하고, 종류·기준은 코스 항목의 것을 쓴다(내비는 고원식도 과속방지턱으로 알린다). 내비 지점이 사라지거나 판정 없이(속도 없이) 끝나면 보류한 코스 결과를 기록한다. 내비가 먼저 판정하면 코스 항목은 판정하지 않는다. 보류는 오래 가지 않는다: 보류한 뒤 15m(`facilityPairM`)보다 더 갔는데 짝 내비가 판정하지 않으면 코스 결과를 기록하고 그 내비 지점의 뒤늦은 판정은 버린다. 주행이 끝나면(코스 끝·사용자 종료·내비 도착/취소·재생 끝·루프 오류, 모두 `DriveControllerImpl.finishActive`) 세션을 닫기 전에 `FeedbackEngine.finishFacilities`로 남은 보류 결과를 기록한다(목적지에 서서 내비가 판정하지 못한 턱). 시뮬레이터 `run`도 마지막 프레임 뒤에 같은 정리를 한다.
    - 짝을 못 지은 판정끼리(코스 이탈 중 알린 내비 등)는 출처가 다르고 위치 15m·시간 15초(`facilityDedupMs`) 안일 때만 먼저 판정한 것 하나를 남긴다(역시 일대일). 같은 시설을 다시 지나는 순환 코스는 시간으로 가른다.
  - 복기 문장(템플릿, strings.xml `review_facility_*`): 종류마다 한 줄, 잰 사실(기준 속도 이하로 지난 곳 수)만 말한다. 기준은 판정 때 기록한 값(`FacilityPass.limitKmh`). "과속방지턱 3곳 모두 시속 30 이하로 지났어요." / "과속방지턱 3곳 중 2곳을 시속 30 이하로 지났어요. 다음엔 조금 더 일찍 줄여 보세요." / "신호 없는 횡단보도 2곳 모두 시속 20보다 빠르게 지났어요. 다음엔 조금 더 일찍 줄여 보세요." 1곳이면 "과속방지턱 1곳을 시속 30 이하로 지났어요." / "…1곳을 시속 30보다 빠르게 지났어요. 다음엔 조금 더 일찍 줄여 보세요."를 따로 쓴다. "충분히" 같은 평가 낱말은 쓰지 않는다(평활한 추정 속도이고 횡단보도 기준은 가설값). 지난번과 견줄 때(`ReviewSummary.compares`)만, 지난번에도 그 종류를 지났으면 아래 작게 이번 줄과 같은 꼴로 "지난번에는 N곳 중 M곳을 시속 X 이하로 지났어요."(X는 지난번 판정 때 기록한 기준). 보행자 유무는 모르므로 "보행자 보호 위반"처럼 단정하지 않고 감속 여부만 말한다. 지난 시설이 없으면 줄이 없다("시설이 없다"고 말하지 않는다). 지표 칸·결론 줄(`metrics`·`headline`)에는 넣지 않는다(시연 복기 그대로).
  - 두 구현: 시뮬레이터 `feedback_sim.FacilityPassJudge`·`facilities`(`Result.facility_passes`)가 같은 규칙이다. 상수는 `test_replays.py` CONFIG_PAIRS가 맞추고, 시험 전용 자산 `app/src/test/resources/facility/`(`course-engine/scripts/build_facility_fixture.py`가 하이라이트 로그·코스에 시설 4곳과 내비 과속방지턱 2곳을 넣어 만든다)의 기대 파일을 앱 `FacilityFixtureTest`와 `tests/test_facility_fixture.py`가 함께 본다(시각 한 프레임·속도 2km/h 허용). 자산에는 짝(내비+코스 한 번), 25m 붙은 코스 과속방지턱 둘, 코스 과속방지턱과 20m 뒤 다른 내비 과속방지턱, 고원식과 짝지은 내비가 들어 있다. 판정기 장면 시험은 앱 `FacilityPassJudgeTest`와 `tests/test_facility_judge.py`가 같은 장면(1초 위치 60km/h, 턱 30m 앞 정차 중 ±1m 위치 떨림 포함)으로 본다. 번들 시연 재생 5개는 시설 판정 0건을 두 쪽 시험이 고정한다.
- **장소 연습 세션(연습 장소·내 단지)**: 코스(경로) 없이 장소 안에서 자유롭게 저속 연습하는 주행이다. 같은 주행 화면·`DriveController`·`FeedbackEngine`을 쓰고, 코스에 장소(`Course.area`: 중심·반경·종류)를 붙여 구분한다. 코스는 `Places.kt`의 `toPracticeCourse`가 만든다: id `P-<장소 id>`(연습 장소) / `P-home`(내 단지), level 1, 거리 0, 경로·회전 없음, 내비 목적지는 입구(없으면 대표점).
  - 꺼지는 것: 경로가 없어 회전 판정(깜빡이 기록·안내)·코스 이탈·출발점·코스 끝·구간 제한속도가 저절로 없다. 길 안내는 설정과 무관하게 끈다(`guideOn`). 시작은 내비 경로 요청 없이 코스 선 입력(`GuidanceInput.COURSE_LINE`)이라 차량 내비의 다른 경로 TBT·도착·취소를 쓰지 않는다.
  - 속도: 장소 안은 도로가 아닐 수 있어(조사 문서 1.3) 내비 도로 제한속도를 쓰지 않고, 장소 권장 상한 + 3km/h(`placeSpeedSlackKmh`, 1초 위치로 잰 속도의 흔들림 여유)를 넘는 것이 5초(`speedSustainMs`) 이어지면 PLACE_SPEEDING("권장 속도 초과", 법정 제한속도 초과인 SPEEDING과 나눈다)을 기록하고(구간마다) SPEED_LIMIT_SUSTAINED 타입으로 "시속 N 이하로 천천히 다니는 걸 권해요."를 세션당 한 번만 한다(설정·발화 제한은 같은 타입 그대로). 상한(`FeedbackConfig`): 주차장 `placeLotSpeedCapKmh` 10, 단지 `placeComplexSpeedCapKmh` 20. 화면 표지는 이 값을 옅게 그린다(법정 제한속도가 아니다). 근거는 아래 "근거와 성격".
  - 급제동·새 경고·보호구역(지금 구역 안)·시설 앞 감속은 보통 주행과 같다. 방향지시등은 해당 없음.
  - 장소 밖: 중심에서 반경(연습 장소 `PRACTICE_PLACE_RADIUS_M` 150m: 서버 좌표는 대표점이라 넉넉히, 내 단지는 등록 반경)을 벗어나 `placeLeaveSustainMs`(5초) 머물면 `TickResult.outsideArea`가 켜지고, 길 안내 계열(ROUTE_GUIDANCE)로 "장소 밖으로 나온 것 같아요."를 말한다. 나갈 때마다 한 번이되 세션당 2번(`placeLeaveVoiceMax`)까지, 60초(`placeLeaveVoiceCooldownMs`) 간격이고, 지하 주차장(`PracticeArea.underground`, 서버 `kind` underground_lot)은 위치가 튀어 음성을 끈다. 주행 화면은 벗어나 있는 동안 "장소 밖으로 나온 것 같아요. 연습을 마치려면 주행 종료를 눌러 주세요."를 메시지 자리(다른 출발 안내보다 먼저)에 둔다(종료 안내는 화면에만). 종료는 자동으로 하지 않는다. 주행 화면은 장소 세션(코스 id `P-`)이면 회전 안내 칸 없이 권장 상한 표지만 두고, 지도는 없다(코스 저장소에 없는 코스).
  - 기록: 종료 때 최고 추정 속도(평활)를 세션에 적는다(`sessions.maxSpeedKmh`, 6장). 단계 진행에 세지 않는다(거리 0, 6장).
  - 두 구현: 시뮬레이터 `feedback_sim.run(area=...)`가 같은 규칙이다. 시험 전용 자산 `app/src/test/resources/place`(`course-engine/scripts/build_place_fixture.py`가 만든다: 주차장 안 시속 18·25 주행, 급제동 1회, 장소 밖 왕복, 내비 도로 제한속도 50)의 기대 파일(기록·발화·장소 밖 바뀜 시각)을 앱 `PlaceSessionFixtureTest`와 `tests/test_place_session.py`가 함께 본다(시각 한 프레임 허용). 상수는 `test_place_session.py`가 `FeedbackConfig.kt`에서 읽어 맞춘다. `area`가 없는 코스는 이 분기를 지나지 않아 시연 재생 5개와 시설 공용 자산의 결과는 그대로다.
- **주차 연습**(장소 연습 세션 위, `Course.parking`: 종류·방향. 근거 조사 문서 `hyundai/docs/research/PARKING_PRACTICE_20261201.md`): **개발 스위치 뒤에 있다**(`BuildConfig.PARKING_PRACTICE`, 기본 꺼짐, 켜려면 `-Ptarang.parkingPractice=true`). 실차에서 기어·차속·음성 덕킹을 확인하기 전까지 화면에 버튼이 없다. 스위치를 켜는 조건: 실차에서 아래 "한계"(RSPA·근접 경고와 겹침)를 확인하기 전까지 R단 교정은 두 번째 스위치(`BuildConfig.PARKING_REVERSE_CORRECTIONS` → `FeedbackConfig.parkingReverseCorrections`, 기본 꺼짐, `-Ptarang.parkingReverseCorrections=true`)로 끈 채 둔다. 켜면 장소 상세의 "주차 연습"에서 종류(후진 직각주차·전면주차·평행주차·출차 셋)와 방향(칸·연석·나갈 쪽)을 골라 시작한다. 코스 id는 장소 id + `~park-<종류>-<방향>`, 이름에 종류를 붙인다(`withParking`). 판정은 `feedback/ParkingCoach`(순수 Kotlin)이고 엔진이 틱마다 부른다(쓸 수 없는 신호는 모름으로 넘긴다).
  - 입력(3장 신호): 변속 레버 `GEAR_SELECTION`(권한 `android.car.permission.CAR_POWERTRAIN`, normal)과 차속 `PERF_VEHICLE_SPEED`(m/s, 권한 `android.car.permission.CAR_SPEED`, dangerous: 주차 연습을 시작할 때 묻는다)를 안드로이드 표준 `CarPropertyManager`로 받는다(`vehicle/CarPropertySignals`). Pleos 기어 API는 `@hide`·`@Deprecated`라 쓰지 않고, Pleos Vehicle SDK에는 차속이 없다. 값 상태가 AVAILABLE이 아니면 모름, 오류 알림이 오면 세 번까지 다시 구독한다. 매니페스트는 `<uses-library android:name="android.car" android:required="false"/>`. 앞바퀴 조향각은 Pleos `SteeringWheel.registerSteeringWheelAngle`(`CAR_DRIVE`, 도, 왼쪽 음수, 핸들 회전각이 아니다), |값| > 90°는 모름. 한계는 capability의 min·max 절댓값 중 큰 것이고 10–60° 밖이거나 없으면 34°(앱·시뮬레이터·리플레이 같다).
  - 멈춤·움직임: 차속을 받으면 |v| < 0.3m/s가 0.8초면 멈춤(단계 경계도 이것), 넘는 것이 0.5초면 움직임(나눠 밟기·원페달·크리프 끔·오토홀드·경사에서도 맞다). 차속이 없으면(권한 거절·미지원) 기어·브레이크로 어림한다: R·D에서 브레이크를 0.5초 떼면 움직임, 0.8초 밟거나 P·N이면 멈춰 있음(말해도 되는 상태), 단계 경계는 브레이크를 1.5초 밟고 그 사이 핸들이 5°보다 덜 움직였을 때(나눠 밟기 1초를 멈춤으로 보지 않게). 이 어림은 원페달·크리프 끔(브레이크 없이 섬, P·N에서만 멈춤을 안다)·오토홀드(서 있는데 움직임)·경사에서 틀린다. 차속이 있으면 N단도 차속으로 본다(N에서 굴러가는 것은 멈춤이 아니다, P만 늘 멈춤). 차속은 10Hz로 오는 값이라 받은 지 1초(`parkingSpeedStaleMs`, `VehicleSnapshot.speedAtMs`)가 지나면 모름이다(기어·브레이크·조향은 바뀔 때만 오므로 나이를 보지 않는다). 위치를 쓰지 않아 지하에서도 같다.
  - 단계 경계는 "운전자가 멈춘 순간"이다(기준점에 왔는지는 운전자가 판단한다). 멈출 때 그 단계의 끝 조건(기어·바퀴 방향)을 보고 맞으면 다음 단계 문장을 한 번, 틀리면 같은 문장을 되풀이한다(단계마다 3번까지). 되풀이는 그 단계에서 움직이는 동안 끝 조건을 한 번도 채우지 못했을 때만이다. 멈추지 않고 이어서 해도 된다: 후진 회전 단계(후진 직각 회전, 평행 진입·반대 회전)에서 목표 쪽으로 한계의 50% 넘게 돌린 채 움직였다가 가운데로 풀며(가운데를 지나도) 움직이면 그 단계는 한 것으로 넘어간다(후진 직각 회전 → 곧게 후진, 평행 진입 → 곧게 → 반대쪽으로 50% 넘게 돌리면 반대 회전 → 풀면 마무리). 기어를 바꾸는 순간에도 단계가 바뀐다(준비 → 출발, 진입 중 반대 기어 = 재조정). 단계 문장은 멈춰 있을 때만 말하고(움직이기 시작하면 버린다), 차마다 다른 눈 기준(어깨·미러·거리)은 단정하지 않고 결과("칸을 조금 지나서", "칸과 나란하면")로 말한다(조사 문서 1.7). P가 되면 끝: 마지막 단계까지 왔으면 "끝까지 왔어요.", 바퀴가 돌아가 있으면 "핸들 가운데로 두세요."(출차는 마지막 단계에서 끝나 말하지 않는다). 단계 표는 아래.
  - 후진 핸들 방향 도움(조사 문서 5.4): 처음 R에 넣을 때 한 번 "뒤가 갈 쪽으로 핸들을 돌려요.". 목표 쪽이 있는 후진 단계에서, 그 단계에서 목표 쪽으로 돌린 채 움직인 적이 아직 없는데 반대(3° 넘게)로 돌린 채 0.7초 움직이면 "반대예요, 오른쪽." 한 번, 말한 뒤로 그 단계에서는 더 말하지 않는다(돌렸다 푸는 중 가운데를 지나는 것은 반대가 아니다. 서서 돌렸다가 반대로 움직이는 것은 반대다). 곧게 가야 하는 단계에서 4° 넘게 1초 움직이면 "핸들 가운데로." 한 번. 돌렸던 바퀴(10° 넘게)가 가운데(±1.5°)로 들어오면 "바퀴 정렬." 한 번. 처음 3번의 주차 연습(끝까지 마치고 신호가 끊기지 않은 `parking_results` 행 수)만 소개·"핸들 가운데로."를 말한다. 멈춘 채 핸들 조작은 말하지 않고 복기에서만 센다.
  - 출차의 방향은 "나갈 쪽"(차가 향할 쪽)이다. 앞으로·평행 자리 출차는 그쪽으로 핸들을 돌리라고, 뒤로 출차는 차 뒤를 반대로 보내야 앞이 그쪽을 향하므로 핸들을 반대쪽으로 말한다(조사 문서 1.6 "뒤를 보내고 싶은 쪽으로").
  - 말하기: 타입 `PARKING_GUIDANCE`(길 안내 계열: 주행당 상한·간격·쿨다운 밖, 말하는 중이면 기다림, 알림음 없음). 교정 문장은 1.5초 안에 못 말하면 버리고, 버린 교정은 조건이 이어지는 동안 한 번 다시 건다("말했다" 표시는 실제로 말한 뒤 `onSpoken`에서 한다). 맨 앞 단계 문장이 아직 기다리는 중이면 그 뒤의 교정을 먼저 준다. R단 교정(반대예요·핸들 가운데로·바퀴 정렬)은 `parkingReverseCorrections`일 때만 말하고, 꺼져 있어도 세기(복기)는 한다. 오디오 포커스를 잃으면 대기열을 비우므로(5장 대기열) 밀린 교정을 늦게 하지 않는다.
  - 한계: RSPA(원격 스마트 주차 보조)·서라운드 뷰가 켜졌는지, 차의 근접 경고음이 울리는지는 Connect SDK로 알 수 없다(조사 문서 4.3). 그래서 실차 확인 전에는 R단 교정을 끄고(위 스위치) 단계 문장(멈춰 있을 때)만 말한다. 켜도 교정은 보수적이다("반대예요" 한 번만, "멈추세요"는 하지 않는다). 현대 "Parking Safety Priority"(주차 중 오디오 자동 감소)가 코칭 음성을 줄이는지도 모른다. 둘 다 실차 확인 목록에 있다.
  - 복기 숫자(`ParkingResult`, Room `parking_results`, 세션당 한 줄): 다시 넣은 전후진(R↔D 전환에서 이 연습에 필요한 전환을 뺀 것: 후진 직각·평행은 D로 시작했으면 1, 뒤로·평행 자리 출차는 1), 걸린 시간(첫 R·D부터 P 또는 출차 끝), 후진 중 정지(R에서 브레이크를 다시 밟은 수: 나눠 밟기는 권하는 동작이라 좋고 나쁨이 없는 지표), 멈춘 채 핸들 조작(멈춤 한 번에 0.5초 안 5° 넘게 돌리면 1), 반대 방향 조향 수, 마칠 때 바퀴 가운데 여부, 신호 끊김(시작한 뒤 기어·조향·브레이크가 모름이 된 적 있음, 또는 처음부터 셋이 다 오지 않아 시작하지 못함: 이때는 잰 것이 없다 `ParkingResult.noSignal`). 주행이 끝날 때(세션을 닫기 전) 저장한다.
  - 두 구현: 시뮬레이터 `feedback_sim.ParkingCoach`, `run(parking=, steering_max=)`가 같은 규칙이고(프레임마다 부르고 없는 값은 None), 말한 것을 열쇠(`("step", 단계)`, `("wrong", 쪽)` …)로 낸다. 공용 자산 `app/src/test/resources/place/`의 `place_parking_replay.json`(후진 직각 전체)과 `place_parking_scenes.expected.json`(나눠 밟기 차속 유무, 원페달, 오토홀드, 신호 끊김·잘못된 각도, 뒤로 출차, 범위 밖 한계, 종류 6개의 멈추지 않는 연속 조작, 말하는 중 버려진 교정, R단 교정 끔, N단 굴러감. 장면마다 R단 교정 설정을, 프레임에 시험 전용 "말하는 중"을 담는다)을 앱 `ParkingFixtureTest`와 `tests/test_place_session.py`가 함께 본다. 두 쪽은 기대 값 맞춤과 별개로 손으로 쓴 불변식(올바른 연속 조작에는 반대 교정이 없고 끝까지 가며 단계 문장을 되풀이하지 않는다, 단계 문장은 차가 서 있을 때만, 버린 교정은 한 번 다시, R단 교정 끔)을 본다. 상수는 `test_place_session.py`가 `FeedbackConfig.kt`에서 읽어 맞춘다. 주차 설정이 없는 코스는 코치가 없어 시연 재생 5개·시설 공용 자산은 그대로다.

  | 종류 | 단계 | 들어가기 | 끝(멈춤에서 확인) → 다음 | 문장(멈춰 있을 때 한 번) | 근거(조사 문서) |
  | --- | --- | --- | --- | --- | --- |
  | 후진 직각 | 준비 | 시작(P) | D → 접근, R → 후진 회전 | 칸 옆으로 천천히 가세요. | 1.2① |
  | | 접근 | D | D·바퀴 가운데 → 앞으로 빼기 | 칸을 조금 지나서 멈춰요. | 1.2① |
  | | 앞으로 빼기 | 접근 끝 | D·반대쪽 한계 50% 이상 → 후진 회전 | {반대} 끝까지, 조금 앞으로. | 1.2② |
  | | 후진 회전 | 앞으로 빼기 끝 또는 R | R·칸 쪽 → 정렬 (D면 재조정 "괜찮아요, 앞으로 조금." → 앞으로 빼기) | 후진, {칸} 끝까지. | 1.2③, 1.6 |
  | | 정렬 | 후진 회전 끝 | 바퀴 가운데 → 곧게 후진(움직이며 가운데면 "바퀴 정렬.") | 차가 칸과 나란하면 핸들 풀어요. | 1.2④ |
  | | 곧게 후진 | 정렬 끝 | P → 끝 | 곧게 천천히, 끝에서 P단. | 1.2⑤ |
  | 전면 | 준비 | 시작(P) | D → 접근 | 칸에서 넓게, 천천히 가세요. | 1.3① |
  | | 접근 | D | D·가운데 → 진입(움직이며 칸 쪽 끝까지면 말없이) | 칸 앞 모서리 지나서 꺾어요. | 1.3①, 2장 일찍 꺾음 |
  | | 진입 | 접근 끝 | 칸 쪽 50% 넘게 돌린 뒤 → 마무리(R이면 "괜찮아요, 빼서 다시." → 접근) | {칸} 끝까지, 들어가며 풀어요. | 1.3②③ |
  | | 마무리 | 진입 끝 | P → 끝 | 곧게, 끝에서 멈춰요. | 1.3④ |
  | 평행 | 준비 | 시작(P) | D → 정렬, R → 진입 | 앞차와 나란히, 조금 띄워요. | 1.4① |
  | | 정렬 | D | R → 진입 | 앞차와 나란히 멈추고 후진. | 1.4① |
  | | 진입 | R | R·연석 쪽 → 곧게(D면 "괜찮아요, 앞으로 빼서 다시." → 정렬) | {연석} 끝까지 후진. | 1.4② |
  | | 곧게 | 진입 끝 | R → 반대 회전 | 핸들 풀고 조금 뒤로. | 1.4②③ |
  | | 반대 회전 | 곧게 끝 | R·반대쪽 → 마무리 | {반대} 끝까지 후진. | 1.4④ |
  | | 마무리 | 반대 회전 끝 | P → 끝(앞뒤 조정 허용) | 핸들 풀고 앞뒤 맞춰요. | 1.4⑤ |
  | 앞으로 출차 | 준비 → 곧게 | 시작 → D | 가운데로 멈춤 → 회전(움직이며 꺾으면 말없이) | 곧게 나가요, 아직 꺾지 마요. | 1.5 내륜차 |
  | | 회전 | 곧게 끝 | 꺾었다가 가운데로 움직이면 끝 | 옆 차를 지나면 {나갈 쪽}. | 1.5 |
  | 뒤로 출차 | 준비 → 곧게 | 시작 → R | 가운데로 멈춤 → 회전 | 곧게 뒤로, 앞이 쓸릴 수 있어요. | 1.5, Highway Code 202 |
  | | 회전 | 곧게 끝 | D → 끝 | {나갈 쪽의 반대} 끝까지, 천천히. | 1.5 Georgia DDS, 1.6 |
  | 평행 자리 출차 | 준비 → 곧게 | 시작 → R | R로 멈춤 → 회전 | 곧게 조금 뒤로 가요. | 1.5 NY DMV |
  | | 회전 | 곧게 끝 | D로 나갈 쪽 꺾었다가 가운데면 끝 | {나갈 쪽} 끝까지, 어깨 확인. | 1.5 NY DMV |

  - 문장이 조사 문서와 다른 점: 눈 기준("어깨가 칸 선에", "1미터", "한 뼘", "뒷범퍼 맞으면")은 차마다 달라 결과 기준으로 바꿨고, 끝 문장은 평가("잘했어요") 대신 사실("끝까지 왔어요"), 출차 경고는 단정 대신 가능성("앞이 쓸릴 수 있어요")으로 썼다.
  - 근거와 성격: 숫자(가운데 ±1.5°, 끝까지 85%, 반대 3°, 움직임 0.5초, 멈춤 0.8초·어림 1.5초, 정지 차속 0.3m/s, 교정 0.7초, 가운데 교정 4°·1초, 바퀴 정렬 10°, 처음 3번, 되풀이 3번, 한계 10–60°)는 모두 실차 보정 전 시작값(코칭 가설값, `FeedbackConfig` parking*). 되풀이 3번은 NHTSA DOT HS 812 360 "repeated no more than three times".
- **기록용 판정**: 회전 지점 **40m** 앞에서 방향지시등이 맞는 방향이면 TURN_SIGNAL_OK, 아니면 TURN_SIGNAL_MISSED. 법 기준은 교차로 **가장자리** 30m 전이고, 코스의 회전 지점은 교차로 중심 노드이므로 교차로 반폭(약 10m)을 더한다. 앞 회전과 40m 미만으로 붙은 회전과 회전교차로 진출은 판정하지 않는다.
- 화면 표시(주행 화면 메시지 자리 하나): 주행 중 새로 켜진 경고가 하나라도 켜져 있으면 그 경고 문장(빨강 + 경고 아이콘), 아니면 최근 피드백(일정 시간), 아니면 코스에 오르기 전 출발 안내(3장), 모두 없으면 기본 문장. 경고가 켜진 동안 다른 코칭은 음성으로만 나간다. 경고 표시는 새로 켜진 경고가 모두 꺼지면(또는 경고 신호가 끊기면) 내린다. "새로 켜진 경고"는 NEW_WARNING과 같은 기준(직전 틱 대비 켜진 것, 꺼지면 빠짐)이며 `TickResult.newWarnings`가 단일 출처다.
- 설정 기본값(`FeedbackType.defaultEnabled`): SCHOOL_ZONE_AHEAD만 꺼짐, 나머지는 켜짐(NEW_WARNING은 끌 수 없다). 꺼진 타입도 판정·기록은 그대로 하고 말하지만 않는다. 저장: 끈 타입(`disabled_feedback`)과 기본 꺼짐 타입 중 켠 것(`enabled_feedback`). 옛 버전은 끈 목록만 저장했으므로 그 선택은 유지되고, 보호구역 예고는 켠 기록이 없으면 새 기본값(꺼짐)을 따른다.
- 리플레이 기대 결과(`assets/replay/*.expected.json`)는 **기본 설정** 기준이다. 기본 설정은 길 안내 켬이라 연습 기술 예고는 회전 임박 길 안내 문장에 합쳐진다(1단계 시연 코스 s1002: 과속 → 첫 회전 안내 듣고 켬 → 보호구역 → 마지막 회전 끝까지 안 켜서 재안내). 예고를 켠 경우는 앱 `DemoReplayAssetsTest`와 `course-engine/tests/test_replays.py`가 따로 고정한다(`feedback_sim.run(enabled=...)`).
- 발화 제한: 한 번에 하나, 최소 간격 20초(우선순위 1 제외), 한 주행 최대 12회, 같은 타입은 60초 쿨다운. 회전 중(회전 지점 ±20m)에는 말하지 않는다. TURN_SIGNAL_MISSING은 회전 50~20m 사이에서만 나오고 회전당 한 번이라 최소 간격·같은 타입 쿨다운 대신 회전 단위로 판단한다(150m 예고 뒤나 앞 회전 안내 뒤 20초 안이라도 그 회전 안내를 말한다). 대신:
  - 깜빡이 안내는 한 주행 최대 6회(`maxTurnSignalNagsPerDrive`). 주행당 12회 중 나머지는 다른 타입 몫으로 남는다.
  - 회전당 한 번은 회전 id(`TrackedTurn.id`)로 지킨다. TBT 종류가 흔들리거나 거리가 25m 넘게 튀면 같은 회전에 새 id가 붙으므로, 안내한 회전을 **아직 지나지 않았는데** 새 id가 생긴 경우만 다시 말하지 않는다(`TurnTracker.lastPassedId`가 안내한 id보다 작을 때). 안내한 회전을 지난 뒤의 다음 회전은 곧바로 안내한다(40~80km/h × 간격 70~150m 연속 회전 모두 두 번째 안내가 말할 수 있게 된 첫 틱 근처에서 나온다: `FeedbackEngineTest`, `test_replays.py`). 회전을 못 지난 채 경로가 바뀐 경우를 위해 이 막음은 8초(`turnSignalRenagMs`)가 지나면 풀린다. 간격 50m 이하 연속 회전은 앞 회전 뒤 20m 침묵이 끝나면 다음 회전까지 25m 이하라 안내할 자리가 5m 이하(틱 한두 번)뿐이고 40m 기록 판정도 지난 뒤다.
  - 최소 간격 20초는 깜빡이보다 낮은 우선순위(예고·급제동)만 깜빡이 안내를 포함한 마지막 발화 기준으로 잰다. 높은 우선순위(보호구역·과속)는 깜빡이 안내를 뺀 마지막 발화 기준이라 이어지는 깜빡이 안내에 밀리지 않고, 같은 틱이면 우선순위가 높은 쪽을 먼저 말한다.
  - 깜빡이 안내 바로 뒤 3초(`afterNagBreathMs`)는 다른 안내(새 경고 제외)를 붙이지 않는다. 의도된 동작이다: 이 3초 때문에 보호구역·과속 안내가 회전 침묵 구간으로 밀릴 수 있지만, 두 규칙은 과속이 이어지는 동안 후보를 계속 내므로 침묵이 끝나면 말한다(사라지지 않고 늦어진다). 과속이 그 사이 끝났으면 말할 필요도 없다.
  - 주행당 12회 상한과 회전 중 침묵, 새 경고 최우선은 그대로다. 새 경고(우선순위 1)는 상한을 건너뛰지만 12회 횟수에는 들어간다(경고가 많았던 주행은 다른 코칭이 그만큼 적다).
- 말하는 중 대기: 스피커가 말하는 중(`FeedbackSpeaker.isSpeaking`)이면 새 경고만 고른다. 다른 후보는 고르지 않으므로 "말했다"로 남지 않고 다음 틱에 다시 판단한다. 알림음이 앞 문장 위에 겹치거나, 대기열 뒤로 밀린 문장이 몇 초 늦게 회전 직전 침묵 구간 안에서 들리는 일을 막는다. 깜빡이 안내·지점 예고를 포함한 모든 타입에 똑같다. 판정 엔진(`FeedbackEngine.tick(..., speaking)`)과 시뮬레이터(`Arbiter.select(..., speaking)`)는 스피커가 없으면 `false`로 돌아 리플레이 기대 결과는 그대로다.
- 길 안내(설정 "길 안내 음성" `FeedbackSettings.guidanceVoice`, 기본 켬 `GUIDANCE_VOICE_DEFAULT`. 시연 재생 로그·기대 파일도 켠 상태로 만든다): 시작 방식은 설정 "차량 내비에도 코스 보내기"(`FeedbackSettings.sendCourseToNavi`, 기본 끔)가 정한다. 코스 상세(`CourseDetailViewModel.startWithNavigation`)가 이 설정을 한 번 읽어 `LiveStart.guidanceInput`(`GuidanceInput.COURSE_LINE`/`NAVI`)과 `naviStarted`(내비가 경로 요청에 시작으로 답함)를 정하고, `DriveControllerImpl` → `FeedbackEngine(guidanceInput=)`으로 넘긴다(재생은 늘 `NAVI`). `COURSE_LINE`이면 차량 내비에 다른 경로가 살아 있어도 그 TBT·경로 상태를 길 안내·판정 입력으로 쓰지 않고, 그 경로의 도착·취소로 주행을 끝내지 않으며(코스 끝에서 끝난다) 화면에도 그 다음 회전을 넘기지 않는다. 내비 제한속도(`onCurrentRoadSpeedLimit`)는 지금 도로의 값이라 경로와 무관하게 쓰고, 주의 지점은 지금 구역 안(남은 거리 0 이하, 위치 사실)만 쓴다(앞쪽 거리는 다른 경로를 따라 잰 값일 수 있다). `naviStarted`면 시작 콜백을 런처가 받아 신호 소스가 모르므로, 경로 상태가 UNKNOWN인 동안 주행 루프가 ACTIVE로 본다. 끄면 "코스 시작"이 내비 경로 요청 없이 바로 주행을 시작하고(`CourseDetailViewModel.startWithNavigation`, 4단계 내 길도 같다), 타랑이 코스 선 위 회전 지점으로 길 안내와 코칭을 한 목소리로 말한다(겹칠 내비 음성이 없다). 위치는 위치 SDK(1초 주기, `PositionMerger`), 출발점·코스 이탈 문장과 코스 끝 주행 종료는 코스 선 입력의 기존 규칙으로 돈다. 이때 내비 경로가 없어 도로 제한속도(`onCurrentRoadSpeedLimit`, 에뮬레이터 실측 0 → 없음)와 주의 지점(보호구역)이 오지 않는다: 과속·보호구역 속도 판정은 기준이 없어 하지 않는다(잘못된 기본값으로 판정하지 않는다, `GuidanceTest`). 켜면 코스를 차량 내비에 넘기고 타랑은 내비가 준 다음 회전(`NaviSnapshot.nextTurn`, TBT)을 읽어 길 안내와 코칭을 타랑 목소리로 한 문장에 말한다. 차량 내비 음성은 NaviHelper SDK로 끌 수 없어(공개 API에 음소거·안내 음량·음성 없는 경로가 없다) 이 설정을 켰을 때만 설정 문구로 내비 안내 음량을 꺼 달라고 안내한다. 길 안내 음성을 끄면 예전처럼 코칭만 말한다. 코스의 구간 제한속도(4.1 `speedLimits`, `Course.speedLimits`)는 내비 제한속도가 없을 때 진행 거리로 구간을 찾아 쓴다: `observed`만 과속 판정·기록(`TickContext.observedLimitKmh`), `zone_estimated`는 그 구간을 보호구역 안으로 보고 보호구역 속도 안내 문장만 한다(기록 없음, `SchoolZoneState.estimatedLimitKmh`), `estimated`(모르는 값 포함)는 주행 화면 제한속도 표지에만 쓴다. 코스를 벗어나 있으면(이탈 확정, 또는 지금 코스 선에서 `offCourseM` 밖) 진행 거리가 마지막 값에 멈춰 있으므로 구간 값을 쓰지 않는다(판정·안내·표지 모두. 판정 순서상 이탈 갱신이 구간 계산보다 먼저). 화면 표지는 엔진이 판정에 쓴 값과 어림값 여부(`TickResult.shownSpeedLimit`)를 그대로 그린다(화면이 우선순위를 따로 계산하지 않는다). 어림값 표지는 문구 없이 옅게 그린다(엔진 사정은 글로 쓰지 않는다). 내비 제한속도가 있으면 늘 그것이 먼저라 시연 재생(프레임에 내비 제한속도가 있다)은 바뀌지 않는다. 앱 검증: 60구간 이하, 0 ≤ fromM < toM ≤ 코스 거리+100m, kmh 10~120(문자열 숫자 거부), 오름차순·겹침 없음. 하나라도 어기면 필드 전체를 무시하고 코스는 그대로 읽는다. 시뮬레이터 `feedback_sim.speed_limit_spans`가 같은 규칙이다.
  - 입력(어댑터 둘, 규칙·문장·중재는 하나 `RouteGuide`): 내비 TBT가 1순위. 내비 경로가 살아 있는(`NaviSnapshot.route == ACTIVE`) 동안은 TBT가 비어도(직진만 남은 TBT는 다음 회전 없음으로 온다) 내비 입력으로 고정한다. 단 TBT 콜백이 5초 넘게 없으면 스냅샷에 남은 회전은 지금 회전으로 보지 않는다(다음 회전 없음). 경로 상태를 모르면 TBT 콜백 시각(`NaviSnapshot.nextTurnAtMs`, 스냅샷에 남은 회전 값이 아니다)이 5초(`naviTurnFreshMs`) 안에 회전을 줬는지로 보고, 아니면(내비 무응답·경로 없음) 코스 선 위 회전 지점(`CourseTurns`: 선 위에 제자리가 있는 우회전·좌회전·유턴·회전교차로, 진행 거리 기준)으로 같은 규칙을 돌린다. 시연 재생 로그에는 TBT가 들어 있어 재생도 내비 입력이다(nextTurn이 있는 프레임을 그 시각의 TBT 콜백으로 본다. 프레임의 선택 필드 `route`). 내비 회전이 코스 회전 지점과 한 번 맞으면(종류·남은 거리 40m 안) 그 회전의 안내 열쇠를 지점 번호로 고정해, 입력이 코스 선 ↔ 내비로 바뀌어도 같은 회전을 두 번 안내하지 않는다(코스 선 입력의 회전도 열쇠를 적어 두어, 같은 회전 id로 내비 입력이 되고 맞춤에 실패해도 같다). 맞은 결과는 회전 id마다 기억해 임박 안내 틱에 거리가 잠깐 어긋나도 예고·묶음을 잃지 않는다. TBT가 2초(`turnGapHoldMs`) 안에 잠깐 비었다가 같은 종류·이어지는 거리로 다시 오면 같은 회전이다(판정 거리 40m 안에서 사라진 회전은 지난 것). 코스 선 위 회전 지점은 길 안내 음성 설정과 무관하게 TurnTracker에 들어가 방향지시등 판정·재안내·회전 중 침묵이 내비 없이도 돈다(설정은 말할지만 정한다: 켬·끔에서 기록이 같고, 끄면 길 안내 문장만 없다). 코스 선 입력의 회전·도착 안내는 코스에 오른 뒤부터다(오르기 전에는 출발점 안내만. 순환 코스는 출발점 옆이 코스 끝과도 가깝다). 코스 이탈 문장("코스에서 벗어났어요. 화면의 코스 선으로 돌아와 주세요", 60초마다, 복귀 시 "코스로 돌아왔어요")과 출발점 안내("출발점까지 약 N미터예요")는 코스 선 입력일 때만 한다(내비가 있으면 재탐색·출발점까지의 길은 내비 몫).
  - 회전당 문장: 먼 예고 "N미터 앞에서 우회전이에요."(회전 22초 전, 200~500m, 100m 반올림) + 임박 "곧 우회전이에요. 깜빡이를 켜 주세요."(맞는 깜빡이가 이미 켜져 있으면 뒷문장 없음, 회전교차로는 붙이지 않음. 깜빡이 안내 거리 50m + 6.5초 전, 80~180m, 30m 안이면 포기: 회전 뒤 늦은 안내 없음). 두 거리 사이가 80m보다 좁으면 먼 예고를 건너뛴다. 다음 회전이 120m 안이면 "곧 우회전한 뒤 바로 좌회전이에요."로 묶고 다음 회전은 말하지 않는다. 연습 기술·내 길 지점 예고가 걸린 회전은 그 문장을 임박 문장에 합치고(내비 입력이면 코스 회전과 종류·남은 거리 40m 안이 맞을 때) 따로 예고하지 않는다. 임박 문장은 항상 회전 방향을 말한다: 예고가 회전 이름을 말하지 않으면(표시해 둔 지점, 급하게 멈춘 곳) "곧 우회전이에요. 표시해 두신 X 지점이에요. …"처럼 방향을 앞에 둔다. 임박 문장은 50자(`FeedbackMessages.GUIDANCE_NEAR_MAX_CHARS`) 안이다. 넘으면 이어지는 회전의 예고 → 예고의 뒷문장 → 예고 순으로 뺀다(지점 이름이 약 14자를 넘으면 지점 예고가 빠지고 방향·깜빡이 권고만 남는다). 그래도 깜빡이를 안 켠 채 50m 안에 들면 기존 깜빡이 안내("깜빡이를 켜 주세요.", 회전당 한 번·전용 상한 6·같은 시점)가 한 번 더 따로 말한다. 임박 안내 뒤 켰으면 재안내는 없다. 회전당 최대 먼 예고 1 + 임박 1 + 재안내 1. 내 길 "지난번 깜빡이를 놓친 구간이에요. 미리 켜 주세요."는 지난 기록 기반 예고라 그대로 둔다. 임박 문장(사전 무음 0.4초 + 재생 약 3.8초)이 끝나고 약 2.3초 숨 고른 뒤 재안내 시점(50m)이 온다(20·30·50km/h, `GuidanceTest`·`test_feedback_sim.py`). 예고를 합친 긴 임박 문장은 말하는 중 대기로 재안내가 말이 끝난 뒤 나오되, 50자 상한이라 30·50km/h에서 재안내가 회전 20m 전(침묵 구간)보다 먼저 나온다(발화 길이 모형 `modeledSpeechMs`로 확인). 재생 시간은 Pleos TTS 에뮬레이터 실측(11~43자 문장: 약 0.19초 + 글자당 0.123초)이고 실차는 미검증이다. 회전 뒤 다음 회전까지 1km 넘으면 "한동안 직진이에요" 한 번, 남은 회전이 없고 끝(내비 ARRIVE 또는 코스 끝)이 임박 거리 안이면 "곧 코스 끝이에요" 한 번. 숫자는 "미터"로 쓴다(음성 엔진이 "m"을 영어로 읽지 않게). 거리 근거: 임박은 30km/h 104m·50km/h 140m(임박 문장 + 숨 고르기 뒤 재안내 50m), 먼 예고는 50km/h 약 300m(시내 내비의 300m 예고와 비슷).
  - 중재(`FeedbackArbiter`): 길 안내는 코칭과 별개 계열이라 주행당 12회·최소 간격 20초·같은 타입 쿨다운·깜빡이 뒤 숨 고르기에 들지 않고 코칭의 마지막 발화도 바꾸지 않는다. 우선순위: 새 경고(1) > 회전 임박 `TURN_GUIDANCE`(2, 같은 우선순위 보호구역보다 앞) > 보호구역·과속·깜빡이 등 코칭 > 먼 예고 등 `ROUTE_GUIDANCE`(7). 회전 임박은 말하는 중에도 고르고 스피커가 코칭 문장을 끊고 말한다(경고·다른 길 안내는 끊지 않고 그 뒤에 서며 4초 넘게 기다리면 버린다, `SpeechQueue.GUIDANCE_STALE_MS`). 끊긴 문장이 회전과 무관한 코칭(보호구역 예고·보호구역 속도·과속·급제동, `SpeechQueue.RESAY_AFTER_GUIDANCE`)이면 대기열 맨 앞에 다시 넣어 길 안내 뒤 한 번 더 말한다(한 번만). 깜빡이 안내·예고·다른 길 안내는 그 회전에 묶인 말이라 다시 하지 않는다. 두 음성 경로(Pleos TTS, 대체 안드로이드 TTS)가 같은 `SpeechQueue` 규칙을 탄다. 먼 예고·복귀 안내는 말하는 중이면 기다리되, 기다리는 복귀 안내가 임박 안내를 막지 않는다(임박이 먼저이고, 임박이 나가면 늦은 복귀 안내는 하지 않는다). 회전 중 침묵(±20m)은 둘 다 지킨다. 길 안내는 알림음 없이 말한다.
  - 화면: 코스 선 입력이면 화살표·거리도 같은 코스 회전을 가리킨다(`LiveDriveState.guidanceTurn`, 없으면 내비 `nextTurn`). 문장 띠는 다른 피드백과 같다.
  - 두 구현: 앱 `FeedbackEngine`·`RouteGuide`·`CourseTurns`와 `course-engine/tests/feedback_sim.py`(`RouteGuide`, `run(guidance=True)`)가 같은 규칙이다. 고정하는 것:
    - 기대 파일(`scripts/build_replays.py`가 시뮬레이터로 쓴다): 발화 타입 순서·발화 시각(ms)·길 안내 종류(near/far/straight/arrive/start/off/back)·기록 수·코스 끝 시각. 시뮬레이터는 같은 값을 그대로, 앱 `DemoReplayAssetsTest`는 시각을 한 로그 프레임(0.5초) 안으로 본다(앱은 0.25초마다 판정한다).
    - 내비 입력: 시연 재생 5개(`assets/replay`, 모든 프레임에 TBT).
    - 코스 선 입력: 시험 전용 내비 없음 판 `demo_pt_highlight_course_only.json`(`app/src/test/resources/replay`, 앱 시연 목록 밖, `GuidanceInput.COURSE_LINE`으로 돈다). 끔 흐름과 같게 하이라이트에서 내비 값(TBT·제한속도·주의 지점)을 빼 제한속도는 코스 `speedLimits`로 돌고, 출발점 150m 밖에서 다가오기, 첫 직선의 코스 이탈(90m)·복귀, observed 구간(810~940m) 안에서의 두 번째 이탈(이탈 중 구간 값으로 과속을 판정하지 않아 과속 기록 0)을 넣었다. 출발점·이탈/복귀·회전·도착·코스 끝과 기록마다 붙인 지점 번호(`eventManeuvers`, 이 파일에만)를 두 구현이 같게 낸다.
    - 설정: 길 안내 음성 켬·끔에서 기록이 같다(재생 6개, 두 쪽 시험).
    - 상수: `test_replays.py`가 `FeedbackConfig.kt`의 길 안내·회전 추적 값을 읽어 시뮬레이터 상수와 비교한다.
    - 말하는 중(speaking): 기대 파일은 speaking 없이 만든다. 앱 시험이 재생마다 모든 문장이 앞 문장의 발화 길이 모형(`modeledSpeechMs`)이 끝난 뒤에 나오는지 본다. 그러면 실제 재생에서 말하는 중 대기·끊기·4초 버림이 없어 같은 문장이 빠짐없이 나온다.
    - 고정하지 않는 것: 내비 TBT가 실제로 끊기거나 경로 상태가 바뀌는 순간(입력 전환, TBT 빈 틱, 경로 ACTIVE 고정)은 `GuidanceTest`·`test_feedback_sim.py`의 같은 장면 시험으로만 본다. 문장 글자는 앱만 만든다(시뮬레이터는 타입·종류만 낸다).
    - 코칭 규칙만 보는 시험(`FeedbackEngineTest` 등)은 길 안내를 끄고 돈다.
- 음성 경로(`audio/`): 주 경로는 Pleos TextToSpeech SDK 온디바이스 엔진(`PleosVoiceFeedbackPlayer` + `vehicle/PleosSpeechEngine`), 대체는 안드로이드 TTS → 알림음(`VoiceFeedbackPlayer` + `AndroidSpeechEngine`: 안드로이드 TTS를 같은 `SpeechEngine` 계약에 맞춰 같은 `SpeechQueue`로 돌린다). `SelectingFeedbackSpeaker`가 Speech Service 패키지(`ai.pleos.playground.caas`)가 있고 초기화가 3초 안에 성공하면 주 경로를, 아니면 대체를 고르고 고르는 동안 온 문장은 잡아 두었다 순서대로 넘기고, 넘기는 사이에 온 문장은 그 뒤에 붙인다. 앱 시작·주행 준비·주행 시작에 `prepare()`로 붙이고, 주행이 끝나면 `release()`한다. 사용자가 누른 종료는 바로 놓고, 스스로 끝난 주행(재생 로그 끝·내비 도착/취소·루프 오류)은 복기 전환은 바로 하되 말하던 문장이 끝날 때까지(최대 6초) 해제만 미룬다. 그 사이 새 주행이 준비·시작되면 놓지 않는다. 어느 소리로 나가는지는 `AppContainer.voiceOutput`(`VoiceOutput`)으로 화면에 알린다. Pleos 엔진 사실(에뮬레이터 실측): 대기열이 없어 말하는 중 `speak()`가 앞 문장을 끊고 끊긴 문장에는 끝 알림이 없다, 콜백에 문장 id가 없고 binder 스레드에서 온다, 빈 문장은 끝 알림이 오지 않는다, 오디오 포커스를 잡지 않고 기본 재생 용도가 미디어다, `onStart`는 무음 재생 시작이라 실제 음성은 첫 `onUpdatedRms`다, 엔진이 처음 뜰 때 첫 음성까지 약 3.5초.
  - 대기열(`SpeechQueue`, 순수 Kotlin): 한 번에 한 문장. 각 항목은 포커스(`AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK`, 내비 안내 용도) → 알림음 → 250ms + 150ms 무음(Pleos 음성 안내 pre-roll 가이드) → 문장. 일반 문장은 앞 문장의 끝(onDone·onStop·onError·10초 감시)에 다음으로 간다. 새 경고(우선순위 1)는 말하는 중인 일반 문장을 `stop()`으로 끊고 페이드아웃(200ms) 뒤 말하며 기다리던 일반 문장은 버린다. 말하는 중인 경고는 끊지 않고 그 뒤(일반 문장보다 앞)에 잇는다. 끊은 문장은 끝 알림을 기다리지 않고 장부(`SpeechActivity`)에서 지우고, 우리가 부른 `stop()`의 onStop은 다음 문장을 끝내지 않게 버린다(콜백에 문장 id가 없어 stop()마다 2초 기한을 적어 두고 그 안에 온 onStop만 버린다. 다음 문장의 onStart보다 늦게 와도 버린다). 빈 문장·공백과 음성 끔은 알림음만. 대기열이 비면 포커스를 돌려주고, 포커스를 잃으면(LOSS·LOSS_TRANSIENT: Gleo 호출 등) 바로 멈추고 대기열을 비운다.
  - 데우기: 앱 프로세스당 한 번, 초기화 직후 짧은 문장("네.")을 보내고 `onStart`(소리 전)에서 멈춘다. 서비스가 모델을 읽고 소리는 나지 않는다(RMS 0). 6초 안에 시작 알림이 없거나 오류면 실패로 보고 다음 시작 때 다시 데운다.
  - 숫자 읽기: 음성으로 보내기 직전 숫자를 한자어 수사로 바꾸는 `SpokenNumbers`("시속 30" → "시속 삼십", "1.2km" → "일 점 이 킬로미터")가 있으나 기본 꺼짐(`DefaultAppContainer.SPEAK_NUMBERS_AS_SINO_KOREAN`). 엔진이 숫자를 어떻게 읽는지 귀로 확인한 뒤 정한다.
- 임계값은 모두 `FeedbackConfig` 한 곳에 두고, 각 값 옆 주석에 근거를 적는다.
- 근거와 성격(`hyundai/docs/research/FACT_CHECK_20261022.md`):
  - 법령 근거: 신호 시기 30m(도로교통법 시행령 별표 2, 2023-10-17 개정), 어린이보호구역 "시속 30km 이내"이며 구간·시간대별로 20km/h나 야간 50km/h도 있음(도로교통법 제12조, 시행규칙 제9조) → 고정 30 대신 지점 제한속도 우선.
  - 공단 기준 준용: 급제동(eTAS 택시 값).
  - **코칭 가설값**(법·공단 근거 없음, 초보용으로 eTAS 과속 +20보다 엄격하게 잡음): 제한속도+10이 5초, 보호구역 3초 지속, 예고 거리 150/300m, 발화 간격. 시험 주행으로 조정한다.
  - 장소 연습 세션(2026-12-01 확인, FACT_CHECK 10a·10b): 단지 20km/h는 「주택건설기준 등에 관한 규정」 제26조③의 단지 안 도로 설계속도(운전 제한속도가 아니다). 주차장 10km/h·장소 반경 150m·장소 밖 5초·단지 반경 선택지는 코칭 가설값.
  - 시설 앞 감속(2026-12-01 확인, FACT_CHECK 9a·9b): 과속방지턱 30km/h는 원호형 과속방지턱 기하구조가 30km/h 통과 때 불쾌감이 가장 적게 설계됐다는 설명(국토해양부 「도로안전시설 설치 및 관리지침」(2011)을 인용한 한국도로학회 논문, 지침 원문 미확인). 횡단보도 20km/h·판정 구간 10m/5m·짝 15m·짝 없는 판정 15초·한 걸음 50m는 코칭 가설값(도로교통법 제27조①은 보행자가 건너거나 건너려 할 때 일시정지를 요구하고, 앱은 보행자를 모른다).

## 6. 주행 기록과 단계 진행

- 기록을 붙일 코스 지점(`DriveEvent.maneuverIndex`): 깜빡이 판정은 판정한 회전(코스 선 입력이면 그 코스 회전 지점, 내비 입력이면 맞은 코스 회전 지점, 둘 다 없으면 같은 종류 중 진행 거리 + 남은 거리와 40m 안인 지점), 보호구역 과속은 진행 거리가 보호구역 지점(입구) 뒤 `schoolZoneAttachM`(300m, 보호구역 지정 범위 반경 300m) 안이면 그 지점, 그 밖의 기록과 나머지는 가장 가까운 지점(80m 안). 4단계 "지난번 깜빡이를 놓친 구간" 예고는 이 번호를 쓴다.
- 코스 이탈(OFF_COURSE)은 코스 선 `offCourseM`(60m) 안에 한 번 들어온 뒤에만 센다(`OffCourseDetector.joined`). 코스에 닿지 않은 주행은 "이탈"이 아니라 "아직 코스 밖"이다. 시뮬레이터 `feedback_sim.py`도 같다.
- 진행 거리(`drivenM`): 코스 선 위 진행 거리, 뒤로 가지 않는다. 한 번에 늘 수 있는 양은 마지막으로 늘어난 뒤 실제로 움직인 직선거리 + `FeedbackConfig.progressJumpSlackM`(120m)까지. 유턴해 출발점으로 돌아와도 순환 코스 끝으로 건너뛰지 않는다. 시뮬레이터 `course-engine/tests/feedback_sim.py`가 같은 규칙을 따른다.
- 단계 진행에 세는 주행(`SessionQueries`): 실차(LIVE) + 정상 종료 + 코스 거리의 70% 이상 진행. 코스 거리 열이 없는 v1 행만 3분 이상이면 센다(v2 행에 시간 기준을 쓰면 주차한 채 켜 둔 주행도 센다).
- 단계 잠금(`LevelProgress.isUnlocked`): 지금 단계까지와, 올라갈 준비가 됐으면 바로 다음 단계가 열린다. 홈의 단계 탭으로 어느 단계든 코스 목록을 볼 수 있고, 잠긴 단계는 "둘러보기·시연만" 안내를 붙인다. 잠긴 단계 코스는 시연(리플레이)만 되고 실차 주행(내비로 시작)은 막는다(초보가 앞 단계를 건너뛰고 실제 도로에서 어려운 코스를 달리지 않게). 시연 주행은 단계 진행에 세지 않는다.
- "일부만 주행"(`DriveSummary.partial`): 정상 종료했고 진행 거리를 아는데 코스의 70%에 못 미친 주행(직접 종료·내비 경로 취소 등). 복기에 표시한다. 진행 거리는 코스 선이 있는데 한 번도 못 올라왔으면 0으로 저장한다. 코스 거리는 주행 시작 때 세션 행에 적은 값(`sessions.courseDistanceM`, `DriveSession.isPartial()`)만 쓴다. 단계 진행 SQL과 복기·지난 주행이 같은 주행을 같게 판정한다(v1 행은 거리를 몰라 판정하지 않는다).
- 시설 판정 기록(Room v4 `facility_passes`, `FacilityPassEntity`: 세션 id·판정 순번·종류·시각·속도·기준·기준 이하인지·출처, 세션 삭제 시 CASCADE, (세션, 순번) 유일: 같은 판정의 재시도는 한 줄, 한 틱의 두 판정은 둘 다. 위치는 복기가 쓰지 않아 저장하지 않는다). 변경 기록: 이 표의 열·유일 키는 배포 전 v4 안에서 바뀌었다(위치 열 삭제, 키를 (세션, 종류, 시각)에서 (세션, 순번)으로). 이 기능 브랜치의 이전 빌드를 깐 시험 기기는 스키마가 맞지 않아 앱이 열리지 않으므로 앱 데이터를 지운 뒤 설치한다(실사용자 배포본에는 해당 없음): 이벤트(`events`)와 따로 둔다. `DriveEventType`을 늘리면 지난 주행 집계·복기 지표·Gleo 요약에 섞이기 때문이다. 판정 즉시 쓰고(`DriveControllerImpl`), 복기 요약(`DriveSummary.facilityPasses`)과 "지난번과 비교"(같은 코스·같은 방식의 직전 정상 종료 주행)에 쓴다. 기록 전체 삭제가 함께 지운다. 마이그레이션 `MIGRATION_3_4_SQL`(표·색인 생성만, 기존 행 그대로)은 `MigrationSqlTest`가 3.json → 4.json으로 확인한다.
- Room v5(`MIGRATION_4_5_SQL`, 기존 행 그대로, `MigrationSqlTest`가 4.json → 5.json으로 확인): `parking_results`(주차 연습 복기 숫자와 신호 끊김, 세션당 한 줄, 세션 삭제 시 CASCADE, 기록 전체 삭제가 함께 지운다. 이 표는 배포 전 v5 안에서 더해졌다: 이전 이 브랜치 빌드를 깐 시험 기기는 앱 데이터를 지운 뒤 설치), `sessions.maxSpeedKmh`(REAL, null 가능: 그 주행의 최고 추정 속도, v4 이전 행은 null, 0~180 밖·NaN은 버린다)와 `home_area` 표(내 단지 한 행, id 1 고정: 중심 위경도·반경·등록 시각). 내 단지는 기기 안에만 있고 서버로 보내지 않으며, 설정에 가까워 "기록 전체 삭제"는 지우지 않는다(목표와 같다). 내 단지를 지우면 지난 내 단지 세션(`P-home`, `P-home~park-…`)의 코스 스냅샷과 기록 위치를 비운다(`HomeAreaQueries`, 기록 자체는 남는다. 지난 주행 목록은 이름 "내 단지"만). 저장소(`HomeAreaRepositoryImpl`)가 한국 범위·반경 선택지(100·200·300m)를 검증한다.
- 장소 연습 세션(5장)은 `DriveRepository.startSession(course, mode)`로 넘긴 코스 그대로 스냅샷을 남긴다(코스 저장소에 없는 코스라 id로 찾지 않는다). 세션 코스 거리가 0이라 단계 진행 SQL(`drivenM ≥ 0.7 × courseDistanceM > 0`)에 들지 않고 "일부만 주행"도 아니다. "지난번과 비교"는 같은 id(같은 연습 장소, 내 단지는 늘 `P-home`)·같은 방식의 직전 정상 종료 주행이다. 복기는 연습 시간(분)·최고 속도·급제동 횟수와 지난번 값을 보이고(`ReviewSummary.place`: 최고 속도는 낮을수록, 급제동은 적을수록 나은 것, 연습 시간은 좋고 나쁨 없음), 회전 구간 표·궤적은 없다.
- 실패로 끝난 주행(시작 중 취소, 주행 루프 오류)은 `interrupted`로 저장한다. 단계 진행과 "지난번과 비교"에서 빠진다.
- "지난번과 비교"는 같은 코스·같은 방식(LIVE끼리, REPLAY끼리)의 직전 정상 종료 주행이다. 실차를 시연 기록과 비교하지 않는다. 내 길 지점 예고의 "지난 실수"(`lastDriveMistakes`)도 같은 주행 1회를 본다(시연 기록이 실차 코칭에 섞이지 않고, 시연 1회차 → 2회차가 REPLAY끼리 이어진다).
- 4단계 = 내 길: 목표 경로(1개)를 4단계 편도 코스로 만든 것이다(`GoalRoute.course`, 4.2 `/v1/goal-course`). 목표와 코스는 함께 저장·삭제한다. Room v3 `goals.courseJson`(TEXT, null 가능)에 세션 스냅샷과 같은 `CourseSnapshot` JSON으로 넣는다(캐시는 7일이면 버려지므로 쓰지 않는다). 분석 전·옛 행은 null이다. 저장소는 코스가 level 4이고 출발·도착이 목표와 각각 300m 안일 때만 저장한다(어기면 `InvalidInput`, 출발·도착을 고친 뒤 옛 코스가 남지 않게).
  - 4단계 탭 상태(`GoalRoute?.stage()` 한 곳): 목표 없음(`NoGoal`) / 목표는 있는데 코스 없음(`NeedsCourse`) / 준비됨(`Ready`, 그 코스 1개만). 순환 연습 코스는 4단계 탭에 섞지 않는다.
  - `CourseRepository.get(id)`은 저장된 목표 코스도 찾는다(코스 상세·세션 스냅샷·복기).
  - 해금은 그대로다: 3단계를 3회 끝내야 4단계 실차가 열리고, 잠긴 동안에도 시연은 된다. 4단계 LIVE 완주는 다른 단계와 같은 기준으로 센다. 4단계에는 완료(졸업) 개념이 없다(`canAdvance`는 항상 false).

## 7. 엔지니어링 체크리스트 (모든 담당 공통, 완료 조건)

구현을 끝냈다고 보고하기 전에 자기 범위에서 아래를 모두 점검한다. 해당 없으면 "해당 없음"과 이유를 보고한다.

| # | 영역 | 이 프로젝트에서의 기준 |
| --- | --- | --- |
| 1 | 서비스 로직 분리 | 판정·선택·대체 규칙은 domain/feedback/서비스 클래스에만. UI·DAO·어댑터에 규칙 금지 |
| 2 | 레이어·의존 방향 | ui → domain ← data/vehicle/feedback. 순환 의존 금지 |
| 3 | 인터페이스·주입 | 외부 자원(시계, 네트워크, SDK, 파일)은 주입받아 테스트에서 교체 가능 |
| 4 | 설정값 분리 | 임계값·URL·타임아웃은 Config/상수 한곳 |
| 5 | 예외처리 | 3장 정책. 경계에서 AppError로 변환, CancellationException 재전파, 빈 catch 금지 |
| 6 | 입력 검증 | 사용자 입력·API 응답·SDK 값·assets JSON 모두 검증. 잘못된 값은 거부하거나 안전한 기본값 + 로그 |
| 7 | 타임아웃·재시도·대체 | 모든 외부 호출에 타임아웃. 재시도는 멱등 요청과 일시적 오류만 |
| 8 | 부분 실패 허용 | 기능 하나의 실패가 화면·세션 전체를 죽이지 않음 |
| 9 | null·경계값 | 빈 목록, 0, 음수, NaN, 범위 밖 좌표, 아주 긴 문자열 |
| 10 | 동시성 | 메인 스레드에서 I/O 금지, 공유 상태는 단일 스코프/뮤텍스, 중복 시작 방지 |
| 11 | 생명주기 | 화면 회전·프로세스 종료·백그라운드 전환 시 동작 정의, 리스너·TTS·SDK 해제 |
| 12 | 상태 관리 | 단일 출처 StateFlow, 상태 전이를 명시(주행: Idle→Starting→Running→Stopping→Finished/Failed) |
| 13 | 데이터 무결성 | 관련 쓰기는 트랜잭션, 세션 종료·이벤트 저장은 멱등 |
| 14 | 마이그레이션 | Room version 명시, 스키마 내보내기, destructive fallback 금지(사용자 기록 보존). 변경 시 Migration 추가 규칙 주석 |
| 15 | 캐시 | 캐시 코스에 저장 시각과 유효기간(24시간), 오래된 캐시는 "저장된 코스" 표시, 서버 캐시는 TTL·크기 제한 |
| 16 | API 설계 | 4.2 형식·오류 형식, `/v1` 하위 호환(필드 추가만 허용), 앱은 모르는 필드 무시 |
| 17 | 외부 연동 격리 | Pleos 타입은 vehicle/ 밖으로 안 나감. 지원 여부(capability) 먼저 확인 |
| 18 | 보안 | 평문 HTTP는 10.0.2.2/localhost만, 비밀값 하드코딩 금지, 서버 입력 검증·요청 크기 제한·CORS 미허용, 서버 URL 설정값 검증(http/https만) |
| 19 | 개인정보 최소화 | 서버로 보내는 출발지 좌표는 소수점 3자리(약 100m)로 반올림. 위치·주행 기록은 기기 안에만. 로그는 LatLng.redact() |
| 20 | 로깅 | Logger만 사용, 태그 일관, 실패 경로는 원인과 함께 1회 기록(반복 스팸 금지) |
| 21 | 성능·자원 | 주행 틱은 가볍게(할당 최소), 지도 타일·이미지 메모리, 리플레이는 스트리밍 또는 한 번만 파싱, 서버 응답 목표 3초 이내(캐시 히트 100ms) |
| 22 | 장애 대응 | 서버 다운 → 번들 코스 + 안내, SDK 미연결 → 시연 모드 안내, `/healthz`가 GraphHopper 상태 포함 |
| 23 | 테스트 | 핵심 규칙·대체 순서·오류 변환·검증·마이그레이션 경로는 테스트 필수. 실패 경로 테스트 포함 |
| 24 | 가독성 | 작은 함수, 의도가 드러나는 이름, 주석은 "왜"만, 죽은 코드 금지 |
| 25 | 문서화 | 설계 결정과 이유를 README/KDoc에 짧게 |
| 26 | 로딩·빈·오류 화면 | 모든 비동기 화면에 세 상태와 재시도 |
| 27 | 접근성 | 대비 4.5:1 이상, 터치 76dp 이상, 아이콘에 contentDescription, 색만으로 의미 전달 금지 |

## 8. 디자인

- 색(공식 로고에서 측정, `brand/BRAND.md`가 출처): 주황 `#F06519`(Primary), 흰색 `#FFFFFF`(배경), 흑연 `#31383F`(텍스트·주요 면), 보조 흑연 `#5B6067`, 연한 회색 `#F2F3F5`(패널), 경고 빨강 `#D93025`(경고에만).
- 대비 규칙(WCAG AA): 주황 바탕 위 글자는 흰색 **굵게 24sp 이상**(큰 글자 기준 3:1, 실측 3.19:1)만 허용. 흰 바탕 위 주황 글자는 `#BA4D0E`(5.05:1). 흑연 on 흰색 11.88:1. 흑연 on 주황(3.72:1)은 쓰지 않는다.
- 차량 화면(가로, 넓음): 큰 터치 영역(최소 76dp), 글자는 각주·라벨까지 모두 24sp 이상. 위계는 작은 글자를 줄이지 않고 큰 글자를 키워 만든다(머티리얼 스타일 + 큰 표시용 `TaraangDisplay`, `ui/theme/Type.kt`, `TypographyTest`). 주행 중 화면은 글자 최소화.
- 디자인 문법(A안 목업, `docs/mockups/`): 흰 바탕 + 가는 선 + **흑연 블록**(`GraphiteBlock`, 흑연 면 + 흰 굵은 큰 글자, 화면의 핵심 한 덩어리, 화면당 하나: 홈 단계, 코스 상세 거리·회전 띠, 복기 첫 지표, 지난 주행 요약). 흑연 위에는 배지·칩 같은 면을 겹치지 않고, 글자는 흰색(11.88:1)과 `OnGraphite2`(7.5:1)만, 주황은 점·화살표 같은 도형에만(3.72:1). 연회색 면은 번호 칸·배지·미선택 칸 정도의 작은 면에만 쓰고 면 위에 면을 겹치지 않는다. 그림자·그라디언트·장식 색 띠·이모지 금지.
- 부품(`ui/components`): 브랜드 머리(`BrandLockup`, 공식 로크업 벡터), 메뉴 행(`NavRow`), 코스 행의 경로 그림(`RouteThumbnail`), 회전 지점 행(`ManeuverStepRow`, 회전 아이콘은 `turnVisual`/`skillIcon` 한 곳), 단계 점 스테퍼(`LevelStepper`), 칸 선택(`SegmentedChoice`), 대화상자(`TaraangDialog`). 목록은 1dp 가는 선으로 나눈 행(`LineRow`, 최소 76dp, 탭 가능한 행은 버튼 역할).
- 버튼: 주 행동은 주황 채움 + 흰 굵은 글자, 화면당 하나. 보조는 흰 면 + 흑연 2dp 외곽선 + 흑연 굵은 글자(주행 종료·시연 모드·궤적 재생·기록 삭제), 비활성은 외곽선 Divider + 글자 `MutedIcon`. 화면의 주 행동 자리는 큰 버튼(`ButtonSize.Large`, 104dp·34sp). 선택 상태 표시(느낌 칸)는 "화면당 하나" 규칙의 예외로 주황 채움 + 흰 굵은 24sp 이상 + 체크.
- 간격은 8/12/16/24/32/48dp가 기본이다. 예외: 넓은 화면의 입력·설정 두 열 사이 64dp, 흑연 블록·대화상자 안쪽 40dp, 메뉴 행 위아래 36dp, 행 안 보조 칸 20dp, 한 덩어리 안의 줄 사이·기준선 맞춤 4·3dp. 넓은 화면 좌우 여백 40dp(`ScreenGutter`, 주행 화면 포함), 좁은 화면 24dp. 거리·횟수·시간 숫자는 고정폭 숫자(`tnum`).
- 배치: 넓은 화면은 두 열(홈·지난 주행: 왼쪽 핵심 블록 + 오른쪽 목록 / 코스 상세: 왼쪽 지도 + 오른쪽 흑연 띠·회전 지점 / 설정: 왼쪽 알림 + 오른쪽 나머지 / 목표: 왼쪽 입력 + 오른쪽 결과). 머리줄은 뒤로가기 → 가는 세로 선 → 굵은 큰 제목. 저장·다음 연습 같은 화면의 주 버튼은 스크롤과 무관하게 아래 고정.
- 화면 맨 위에 결론: 결과를 보여 주는 화면은 맨 위에 한 줄 결론과 큰 숫자 요약을 두고, 세부는 그 아래에. 같은 정보(같은 숫자)는 한 화면에 한 번만 보여 준다. 지난번 대비는 문장으로 말하고(방향지시등은 "켠 비율"), 색은 보조로만 쓴다. 첫 주행이나 코스 일부만 달린 주행과 견줄 때는 결론 줄에 이번 결과("방향지시등을 3번 중 2번 켰어요")를 쓰고 칸마다 "지난번" 줄을 숨기며, 견주지 않는 이유는 그 아래 한 번만(`ui/review/ReviewSummary.kt`).
- 회전 지점 표기는 동작 이름이 먼저(굵게), 꼬리표("신호 미확인")와 도로명은 보조. 조립은 `Format.maneuverLabel` 한 곳(코스 상세·목표 화면은 `ManeuverStepRow`, 복기 구간 표는 같은 표기를 열로 나눠 그린다). 기술 개수는 "우회전 3곳"처럼 메타 줄과 같은 단위로 센다. 코스 이름은 바로 옆 메타 줄과 겹치는 거리 표기만 뗀다(`Format.courseDisplayName`). 홈 코스 행은 코스 경고 전문 대신 "출발 전 확인 N건"만 보여 주고, 전문은 코스 상세에 둔다.
- 주행 화면: 위 전체 폭 문장 띠(흑연, 3줄까지 늘어남) → 가운데 큰 주황 화살표 + 화면에서 가장 큰 거리 숫자(다음 안내까지) + 그 아래 작은 줄 | 세로 선 | 제한속도 표지(모르면 선과 표지를 숨김) → 가는 선 → 신호 표시 3개 + "주행 종료" 외곽선 버튼. 차량 경고는 띠가 경고 빨강 + 흰 경고 아이콘 + 흰 굵은 글자(4.77:1), 신호 표시의 "경고"도 빨강 채운 아이콘. 빨강은 차량 경고 전용.
- 큰 화살표는 "지금 할 일": 다음 회전이 `UiConfig.TURN_ARROW_NEAR_M`(300m, 보호구역 예고와 같고 음성 예고 50~150m보다 길다)보다 멀면 직진 화살표 + 작은 줄 "그다음 우회전"(작은 회전 아이콘 + 34sp), 안에 들면 그 회전 화살표(작은 줄은 비움). 좌회전·유턴·회전교차로·도착도 같은 규칙, 직진·모르는 안내는 그대로. 한 번 가까워지면 그 회전을 지날 때까지(종류가 바뀌거나 거리가 25m 넘게 늘면 다음 회전) 회전 화살표를 유지한다(`TurnNearLatch`, 화면 표시 전용). 작은 줄 자리는 늘 잡아 두어 거리 숫자가 움직이지 않는다.
- 주행 지도(넓은 화면): 가운데 영역 왼쪽에 고정 폭 560dp `DriveMap`, 오른쪽에 화살표·거리(150sp)·제한속도(240dp). 지도는 코스를 알 때만 두고, 지도 엔진이 실패하면 `DriveMap`이 대체 그림으로 그린다. 위치·방위·진행 거리는 `DriveUiState`가 아니라 지도 전용 `DriveViewModel.mapPose`로 지도 칸 안에서만 읽는다. 진행 거리는 `LiveDriveState.progressAlongM`(엔진이 재는 코스 위 진행 거리를 내보내기만 함, 판정에 쓰지 않음). 음성 엔진을 하나도 못 쓰면(`VoiceOutput.EARCON_ONLY`) 신호 줄 아래 "음성을 쓸 수 없어 알림음만 나가요" 한 줄, 정상이면 아무것도 더하지 않는다.
- 출발 전 점검 한 문장(코스 상세, 출발 버튼 위): 같은 코스의 직전 주행 실수(`lastDriveMistakes`, 실차 → 없으면 시연)에서 방향지시등 놓침 → 급제동 → 어려웠던 구간 순으로 하나, 기록이 없으면 가장 많이 나오는 연습 기술 하나. 템플릿 문장(`ui/course/PreDriveTip.kt` + strings.xml).
- 위치 권한: 홈이 "현재 위치 근처 코스를 찾으려면 위치 권한이 필요해요" 안내를 실행마다 한 번 보이고, 확인하면 시스템 요청(Pleos 권한은 시스템 창에 이름이 없다). 허용하면 홈이 출발지를 다시 확인해 목록을 바꾼다. 거절해도 목표·시연 출발지로 동작한다.
- 주행 종료는 화면 버튼과 시스템 뒤로 가기 모두 한 번 확인한다. 확인 창은 "계속 주행"이 주 버튼이고, 창이 떠 있는 동안 차량 경고가 켜지면 창을 닫아 경고 띠를 보인다. 되돌릴 수 없는 확인(기록 삭제·입력 버리기·주행 종료)은 `ConfirmDialog(destructive = true)`로 머무는 쪽을 주 버튼, 실행을 외곽선으로 둔다.
- 주행 화면의 큰 요소는 값이 바뀌어도 움직이지 않는다: 거리 칸 폭은 가장 넓은 표기("8.8km")의 고정폭 숫자 폭, 문장 띠는 두 줄 높이를 늘 잡아 둔다(세 줄일 때만 늘어남).
- 지도 표시: 회전 번호는 주황 핀(겹치면 비켜 그림), 내가 찍은 지점은 번호 없는 흑연 점 + 범례 "내가 찍은 지점"(4단계 코스만). 복기 범례는 색 하나에 뜻 하나(흑연 고리 = 구간 번호, 회색 점 = 방향지시등 켬, 주황 점 = 다시 볼 기록, 빨강 "!" = 차량 경고). 어려운 지점은 지도 탭(`CourseMap(onTap)`)이나 회전 지점 행 탭으로 찍고, 코스 선 40m 안만 받는다(`Course.snapToPath`).
- 홈 1단계 장소 묶음(`HomeUiState.showPlaces`): 1단계 탭이고 시연 코스 보기가 아닐 때, 코스 목록보다 먼저 "연습 장소" 제목 → "내 단지"(등록한 경우만) → 연습 장소 행(이름·거리·아는 태그만: 운영 중/지금은 운영 안 해요, 무료/유료, 지하, `PlaceTag`. 서버 `approach.warnings`가 있으면 그 첫 줄을 주황 글자로: 서버가 가는 길 경고를 한 줄로 묶어 보낸다. 가는 길은 장소 상세의 "내비로 입구까지 안내", 도착 뒤 연습). 장소를 못 받고 단지도 없으면 묶음째 없다. 내 단지 등록·바꾸기는 설정 화면의 행에서 연다(등록 전에는 홈에 항목이 없다).
- 장소 상세(연습 장소·내 단지 공통, `PlaceDetailScreen`): 왼쪽 지도(장소 범위 원 + 대표점 흑연 점 + 입구 주황 점, 범례 "입구", 출발점 표지 없음) / 오른쪽 흑연 띠(거리, 내 단지는 반경) → 태그 → 운영 시간 → 가는 길 경고 → 안전 고지, 아래 고정 버튼: 외곽선 "내비로 입구까지 안내"(연습 장소만, 기존 내비 연동으로 입구를 목적지로 보낸다. 주행은 시작하지 않는다) + 주황 "여기서 연습 시작"(장소 연습 세션). 장소는 잠기지 않는다(1단계).
- 주차 연습 고르기(개발 스위치를 켰을 때만, 장소 상세 외곽선 "주차 연습" → 대화상자): 종류 4칸(후진 직각주차·전면주차·평행주차·출차, 출차면 아래에 앞으로·뒤로·평행 자리 3칸) → 방향(종류에 따라 "칸 방향"·"연석 방향"·"나갈 방향", 왼쪽·오른쪽) → "시작"(차속 권한이 없으면 이때 묻고, 거절해도 시작한다). 본문 한 줄 "P단에 둔 채 시작해요."(연습은 P단에서 시작한다: 조사 문서 4.1). 후진 중에는 화면이 후방 카메라로 바뀔 수 있어 안내는 음성으로만 하고 주행 화면은 장소 연습과 같다(마지막 문장을 메시지 자리에). 고르기 창은 가장 최근 주차 연습이 이 차의 주차 신호를 받지 못했으면 "지난번 연습에서 이 차의 주차 신호(기어·핸들)를 받지 못했어요." 한 줄을 더한다. 주차 복기: 결론 한 줄(`ReviewSummary.ParkingHeadline`, 잰 것만: 신호를 처음부터 못 받았으면 "이 차에서는 주차 신호를 받지 못했어요."이고 숫자 칸을 그리지 않는다, 끊겼으면 "신호가 끊겨 일부만 기록했어요. 지난번과 비교하지 않았어요.", 끝까지 못 갔으면 "끝까지 못 갔어요.", 첫 기록이면 그 안내, 아니면 지난번과 가장 크게 달라진 지표 하나 "다시 넣은 전후진 4회 → 2회": 이번·지난번 모두 마지막 단계까지 왔고 신호가 끊기지 않았을 때만, 후진 중 정지는 고르지 않는다, 같으면 그 말) → P에서 바퀴가 돌아가 있었으면 한 줄 → 칸 넷(다시 넣은 전후진은 흑연 블록, 걸린 시간, 후진 중 정지, 멈춘 채 핸들)과 칸마다 지난번 값(신호가 끊긴 기록끼리는 견주지 않는다).
- 내 단지 등록(`HomeAreaEditScreen`): 이 화면에만 한 번 "입주민이 다닐 수 있는 단지에서만 연습해 주세요. 단지 안은 보행자와 아이가 많아요."(도로가 아닐 수 있어도 보행자 보호 조항은 적용된다: 조사 문서 1.3). "지금 위치를 단지 중심으로"(현재 위치일 때만, 목표·시연 출발지는 쓰지 않는다) → 범위 100·200·300m → 저장. 등록돼 있으면 지우기(확인 창).
- 시간대 안내(`Daylight`, 앱 안 일출·일몰 계산): 1·2단계 코스 상세와 장소 상세를 출발점(장소는 중심) 기준 일몰 30분 뒤 ~ 일출 30분 전에 열면 시작 버튼 위에 "처음 몇 번은 밝을 때 연습하는 걸 권해요." 한 줄만. 다른 화면·음성·코스 경고에는 넣지 않는다.
- 홈 4단계(내 길) 탭은 세 상태(6장): 목표 없음 → 빈 상태 + "내 길 등록" 주 버튼, 코스 없음 → 빈 상태 + "목표 경로로 가기" 주 버튼(경로 분석 안내), 준비됨 → 기존 코스 행 1개(잠김·저장 코스 안내 그대로). 4단계 블록 문구는 "내 길 주행 N회".
- 스플래시: 흰 배경 + 로고 마크와 "타랑" 워드마크 조합(`R.drawable.taraang_splash_lockup`).

### 8.1 지도

- 엔진: MapLibre Native Android 13.7.1(OpenGL, 버전 고정). 벡터 지도를 앱 안에서 그리고, 위치 권한·지도 API 키가 필요 없다. `MapHost`(`ui/map`)가 Compose 안에 `MapView` 하나를 둔다: TextureView 모드(둥근 모서리), 수명주기 전달, 재구성에도 다시 만들지 않음, 최대 30fps.
- 지도 데이터: Protomaps 기본 지도(OpenStreetMap 파생)를 PMTiles 한 파일로 읽는다. 내장 2종(`assets/map/`, 압축하지 않고 담음): 부산 전역 상세(`busan.pmtiles`, 줌 0–15, 약 16MB), 한국 전체 저해상도(`korea_low.pmtiles`, 줌 0–10, 약 20MB, 확대하면 큰길·해안선만). 코스 서버가 있으면 서버의 한국 전체 상세(`/tiles/korea.pmtiles`, 줌 0–15, 약 690MB)를 HTTP 범위 요청으로 읽는다.
- 스타일: 하나(`assets/map/style.json`, `tools/map/gen_style.mjs`가 만든다). 옅은 회색 땅, 넓은 흰 도로 + 연회색 테두리, 회색 건물, 옅은 물·녹지, 라벨은 큰길·동 이름 중심으로 24 이상(흑연 + 흰 후광). 한글은 기기 글꼴로 그리고 라틴 글리프만 내장한다. 소스 URL 하나만 실행 중에 바꾼다.
- 소스 고르는 순서(`MapTiles`): ① 코스가 부산 안 → 내장 상세(오프라인) ② 아니면 코스 서버가 1.5초 안에 답하면 → 서버 지도(설정의 서버 주소를 따름, release는 https만) ③ 아니면, 또는 서버 지도가 읽기에 실패하면 → 내장 저해상도 + 코스 선 ④ 지도를 띄울 수 없으면(초기화·스타일·셰이더 실패, 8초 안에 스타일이 안 읽힘, 레이어 그리기 예외, 미리보기) → `RouteCanvas`. 시연 중 지도가 검게 비거나 앱이 꺼지는 일이 없게 한다. 서버 확인 결과는 기억한다(성공은 앱이 끝날 때까지, 실패는 60초). 한 번 정한 소스는 새 경로·새 서버 주소의 확인이 끝날 때까지 그대로 두고, 바뀌면 같은 지도에 스타일만 다시 읽는다(지도를 다시 만들지 않음). 서버 주소가 앱 시작 뒤 늦게 와도 그때 다시 고른다.
- 정적 지도(`CourseMap`: 코스 상세·목표): 북쪽 위, 기울기 0, 코스 선이 여백 72dp를 두고 들어오게 맞춘다(먼 핀은 화면 밖). 핀 모양·겹침 회피는 `RouteCanvas`와 같다(`markerPosition`). 마커 정보 창은 없다. 핀만 바뀔 때(지점 찍기)는 사용자가 맞춘 확대를 풀지 않는다.
- 주행 지도(`DriveMap`): 진행 방향 위, 기울기 50°, 줌 17(폭 800dp 기준, 넓은 화면은 더 확대), 차는 화면 아래 1/3. 위치·방위·코스 위 진행 거리를 밖에서 받아 그리기만 한다(위치 엔진 없음). 지나온 구간은 바랜 주황, 남은 구간은 주황, 다음 회전 지점만 크게. 조작 제스처는 모두 끈다.
- 출처 표기: 지도마다 안 오른쪽 아래 "© OpenStreetMap" 한 줄(흰 반투명 바탕, `CourseMap`·`DriveMap` 공통, 끌 수 없음)이 ODbL 표기다. 그 밖의 데이터 출처(OSM ODbL 전문, Protomaps·MapLibre, 글꼴, 신호등·도로 속성·보호구역 공공데이터)는 설정 > 데이터 출처에만 둔다. 화면 본문(코스 상세, 목표 화면 지도 아래 등)에는 출처·기관명·라이선스 문구를 그리지 않는다(`Course.attributions`는 받아 저장하지만 화면에 쓰지 않는다, `UserTextTest`가 문구를 지킨다).
- 보이는 문장 규칙: "이 문장이 없으면 운전자가 손해를 보는가"로 남긴다. 운전자가 할 일·길에 있는 것(서버 `warnings`, 출발 전 한 가지), 실패·권한 안내, 버튼·이름은 남기고, 엔진 사정 설명(어림 범위, 정보 부족, 추정, "어려운 쪽으로 봤다")과 같은 내용 반복은 두지 않는다. 코스 행의 데이터 근거(`Maneuver.confidence`)는 화면에 쓰지 않는다(신호 없는 좌회전은 행 이름의 "신호 미확인"과 경고가 말한다). 안전 고지는 코스 목록·코스 상세 아래 한 줄("실제 도로 상황은 직접 확인하며 운전해 주세요.")만.

## 9. Gleo Interface (음성 비서 연동)

Gleo(Pleos의 AI 에이전트)가 음성 명령으로 타랑 기능을 부르는 규격. 출처는 Pleos App Integration Guide(core-concepts, app-capability, deliver-schema, examples, action_callback). 글레오는 물으면 답하는 비서, 타랑은 묻지 않아도 그 지점에서 짚어 주는 코치라, 글레오에는 "열기"와 "물어보기"만 내준다.

- 스키마: `assets/schema.json`. `packageName`·`version`은 빌드 설정(`applicationId`, `versionName`)과 같고, 함수 이름·컴포넌트·level enum은 코드(`GleoFunction`, `GleoParams.ALLOWED_LEVELS`)·매니페스트와 같다(`GleoSchemaTest`가 고정). 설명은 영어 1~2문장, 예시·Gleo 동작 지시 없음.
- 노출하는 함수(3개, 가이드 상한):

| 함수 | 컴포넌트 | 하는 일 | 응답 |
| --- | --- | --- | --- |
| `START_DRIVING_PRACTICE` | activity | 홈(연습 코스 목록)을 연다. `level` "1"~"4", 없으면 현재 단계 | success "Tarang opened the level N practice courses." |
| `OPEN_MY_ROUTE_PRACTICE` | activity | 4단계 내 길: 목표 없음·코스 없음 → 목표 화면, 준비됨 → 그 코스 상세(아래에 홈 4단계) | success + `myRouteState` needs_goal / needs_course / ready |
| `GET_LAST_DRIVE_SUMMARY` | service | 화면 없이 가장 최근 정상 종료 주행 요약 | success + 코스 이름·단계·날짜·방향지시등 켬/회전 수·급제동·제한속도 초과·보호구역 속도 초과·차량 경고·시연 여부·일부 주행. 기록 없으면 success "There is no finished drive in Tarang yet." |

- 일부러 노출하지 않는 것: 주행 시작(음성 한마디로 차가 안내를 시작하면 안 된다, 코스 선택과 시작은 화면에서 사용자가), 기록·목표 삭제, 설정 변경, 목표 등록(출발·도착 입력). 모두 되돌리기 어렵거나 개인정보를 받는 동작이다.
- 구조: `GleoActionActivity`(화면 없는 투명 Activity, 별도 task·최근 목록 제외) / `GleoActionReceiver`(goAsync) → `GleoActionHandler`(순수 Kotlin, 저장소 인터페이스만 읽음) → 회신 `GleoResponder`. 화면 이동은 Routes.kt 경로 목록(`ExternalNavigation`, 첫 항목 `HomeRoute`부터 다시 쌓음)을 프로세스 안 통로 `GleoNavigation`으로 MainActivity → `TaraangNavHost`에 넘긴다. 스플래시가 끝난 뒤 옮긴다.
- action 형식: 문서는 함수 이름 그대로("START_DRIVING_PRACTICE")를 action으로 쓴다고 하지만, 에뮬레이터의 Gleo 앱(`ai.umos.ambientai`)은 `패키지명.함수 이름`("com.taraang.app.START_DRIVING_PRACTICE")으로 보내고 시스템 미디어 앱 매니페스트도 그 형식이다. 두 형식만 받는다(`GleoFunction.fromAction`). 응답 `functionName`은 스키마 이름(접두어 없음).
- 주행 중: `DriveController.state`에 끝나지 않은 세션이 있으면 화면 이동 함수는 fail "A drive is in progress in Tarang, so the screen was not changed."만 회신하고 MainActivity를 띄우지 않는다(투명 Activity가 별도 task라 내비 화면이 그대로 남는다). 세션이 생기기 전(실차 시작 중)이나 이미 주행 화면이면 `TaraangNavHost`가 이동하지 않는다. 요약 조회는 읽기만 해서 주행 중에도 답한다.
- 시간: Gleo는 7초 뒤 취소한다. 저장소 읽기 1회 1.5초, 처리 전체 4초 상한(`GleoContract`). 넘기면 fail "A timeout occurred while processing the request in Tarang.". 현재 단계 읽기만 늦으면 단계 없이 홈을 연다.

보안 판단
- 누가 보낼 수 있나: 두 진입점은 Gleo가 부르려면 exported여야 한다. 문서는 보낸 쪽을 제한할 권한·패키지를 정하지 않았고, Android가 보낸 앱을 알려 주는 API(`getLaunchedFromPackage`, `getSentFromPackage`)는 보낸 쪽이 동의해야만 값을 준다. 그래서 설치된 어떤 앱이든 같은 Intent를 보낼 수 있다고 보고 기능 자체를 무해하게 만든다: 읽기와 화면 이동만, 주행 중에는 화면도 바꾸지 않는다. 에뮬레이터의 Gleo와 시스템 미디어 앱은 signature 권한 `ai.umos.gleo.permission.APP_ACTION`을 갖고 있지만 문서에 없는 권한이라 요구하지 않는다(실차에서 이름이 다르면 Gleo 호출이 모두 막힌다).
- 입력(`GleoParams`): `ACTION_PARAM` 2,048자 상한, 괄호 16개 상한, JSON 객체 / 문자열로 감싼 객체 / 바깥 따옴표만 붙인 객체(문서 예제)만 받고 그 밖은 fail. 모르는 필드는 무시, `level`은 "1"~"4"(숫자 1~4 정수 포함)만, 그 밖은 asking. extras를 읽다 예외(알 수 없는 Parcelable)면 fail. 모르는 action·컴포넌트가 다른 함수는 응답 없이 버린다.
- 화면 이동 내용은 Intent extra로 넘기지 않는다: MainActivity는 런처라 exported이고, extra로 받으면 다른 앱이 임의 화면 이동을 꾸밀 수 있다.
- 응답 브로드캐스트(`ai.pleos.playground.intent.action.APP_ACTION_RESPONSE`)는 문서 예시와 달리 Gleo 에이전트 패키지(`GleoContract.RESPONSE_PACKAGES`: 에뮬레이터에서 받는 것을 확인한 `ai.umos.ambientai`, Pleos TTS SDK가 Gleo로 인정하는 `ai.pleos.ambientai`·`ai.pleos.playground.ambientai`)마다 `setPackage`로 보낸다. 다른 앱은 위반 횟수가 든 회신을 듣지 못한다. 실차의 Gleo 패키지가 이 목록 밖이면 회신이 닿지 않으므로 실차에서 확인한다. 요청을 보낸 앱을 플랫폼이 알려 주면(API 34+, 보낸 쪽이 신원 공유를 켰을 때만) Gleo·자기 자신·셸이 아니면 무시하고, 모르면 받는다. 처리와 회신은 프로세스 수명 범위(`GleoScope`)에서 해 투명 Activity가 먼저 닫혀도 회신한다. 응답에는 여전히 좌표·목표의 출발/도착·지점 이름·세션/코스 id(좌표 포함)는 넣지 않는다. 4단계 코스 이름은 사용자가 적은 목표 이름이라 "My Route course"로 바꾼다. 오류 원인(DB 메시지 등)도 넣지 않는다.
- 로그: 인자 원문을 남기지 않는다(거절 이유는 고정 문구). 응답 전문은 debug 빌드에서만 남긴다(민감 정보가 없는 응답이라 시험용).
