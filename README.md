# 타랑 (Tarang)

![타랑 — 초보 운전, 옆자리에서 같이 타요](docs/images/thumbnail@2x.png)

장롱면허·초보 운전자가 출근길·등하원길처럼 "내가 실제로 다녀야 하는 길"을 혼자 달릴 때, 차량 신호로 그 길의 어려운 지점마다 미리 짚어주고 그 길에 맞춘 연습 코스까지 만들어 주는 Pleos Connect 차량용 운전 코치 앱.

- 목표 경로를 기술(신호 좌회전·유턴·어린이보호구역 등)로 분해하고, 집 근처에서 쉬운 조건부터 연습하는 단계별 순환 코스를 만든다.
- 주행 중에는 방향지시등·브레이크·경고등·내비 신호로 필요한 순간에만 음성 한 문장을 준다.
- 주차 후에는 기록을 이전 주행과 비교해 다음 코스를 제안한다.

## APK

`apk/우민성_Tarang_release.apk` — release 빌드(versionName 0.1.0, minSdk 28, targetSdk 35). 공모전 시연용으로 debug 키로 서명했다. 네이티브 라이브러리는 arm64-v8a만 담았다(Pleos Connect 에뮬레이터 arm64 이미지 기준. x86_64 이미지에는 설치되지 않는다).

## 실행 방법

1. Android Studio에서 Pleos Connect 시스템 이미지(Android 14, API 34, Automotive)로 AVD를 만든다. ([Pleos 에뮬레이터 가이드](https://document.pleos.ai/docs/connect/guide/getting-started/application-development/setup-connect-sdk-emulator))
2. APK 설치: `adb install -r apk/우민성_Tarang_release.apk`
3. 앱에는 부산대 정문 앞 시연 코스(단계 1–3, 각 3개)가 들어 있다. 위치가 부산대 근처이거나 코스 서버가 닿지 않으면 홈에 바로 이 코스가 나온다. 서버가 켜져 있고 위치가 부산이 아니면 홈에는 현재 위치 근처 코스가 나오고, 시연 주행은 홈 왼쪽 "발표용 5분 시연"으로 들어간다. 홈 오른쪽 위 지도가 내 위치와 첫 코스를 보여 주고, 위치를 옮겼으면 지도의 내 위치 버튼으로 코스를 다시 받는다.
4. 코스 상세 화면에서 "시연 모드로 주행"을 누르면(기록이 여러 개인 코스는 고른다), 차량 신호 대신 코스를 따라 만든 주행 신호(`course-engine/scripts/build_replays.py`)로 길 안내·코칭과 복기를 확인할 수 있다. 아래 순서는 기본 설정(길 안내 음성 켬, 어린이보호구역 예고 꺼짐) 기준이다.
   - `demo_l1_signal_miss`(1단계 · 방향지시등 놓침, 약 2분 25초. 화면에서는 고를 수 없고 `adb shell am start -a com.taraang.app.OPEN_DEMO_REPLAY -p com.taraang.app --es replay demo_l1_signal_miss`로 그 코스 상세를 연 뒤 "시연 모드로 주행"): 먼 예고 → 제한속도 초과 → 임박(듣고 깜빡이 켬) → 임박 → 보호구역 속도 → 먼 예고 → 임박 → 깜빡이 재안내 → 코스 끝
   - `demo_l2_warning_brake`(2단계 · 차량 경고·급제동, 약 4분): 길 안내(먼 예고·임박 3쌍) → 엔진 경고(실차의 동력 저하 경고) → 급제동 반복 → 코스 끝
5. 4단계(내 길) 시연: 설정에서 주행 기록을 지운 뒤, 목표 화면에서 "부산대 시연값 채우기"를 누르고 저장한다(등굣길: 집 → 부산대 넉넉한터 지하주차장). 홈 4단계 탭의 코스에서 `demo_l4_goal_run1`(1회차 · 방향지시등 놓침, 약 3분 5초: 찍은 지점 예고가 임박 문장 앞에 붙어 나오고, 좌회전에서 깜빡이를 안 켜 재안내)을 끝까지 재생하고 복기한 다음, `demo_l4_goal_run2`(2회차 · 지난번 지점 예고, 약 3분 10초: 지난번 놓친 좌회전을 임박 문장 앞에서 미리 알리고, 재안내 없음)를 재생해 복기에서 지난번과 비교한다. 2회차를 먼저 재생하면 지난번 지점 예고는 나오지 않는다.
6. 발표용 시연: 홈 왼쪽 메뉴 맨 아래 "발표용 5분 시연"을 누르면 1단계 보호구역 코스(금강로279번길·부산대학로38번길 우회전 순환, 약 1.3km) 상세가 열린다. "시연 모드로 주행"을 누르면 발표용 하이라이트(`demo_pt_highlight`, 약 2분 30초)가 바로 재생되어 엔진 경고, 급제동 반복, 안내를 듣고 깜빡이를 켠 회전과 안 켜서 재안내받은 회전, 보호구역 속도를 한 바퀴에 보여 준다. 복기의 "지난번" 비교와 코스 상세의 "출발 전 한 가지"는 같은 코스의 앞선 시연 기록(`demo_l1_signal_miss`)으로 만든다. 장면 시각·준비 체크리스트는 `docs/PT_DEMO_5MIN.md`.

타랑은 길 안내와 코칭을 한 목소리로 말한다(설정 "길 안내 음성", 기본 켬). 회전마다 먼 예고 "N미터 앞에서 우회전이에요." → 임박 "곧 우회전이에요. 깜빡이를 켜 주세요."(맞는 깜빡이가 이미 켜져 있으면 뒷문장 없음) → 그래도 안 켠 채 다가가면 "깜빡이를 켜 주세요."를 한 번 더 말한다. 실차 시작 방식은 설정 "차량 내비에도 코스 보내기"(기본 끔)가 정한다. 끄면 내비 요청 없이 타랑이 코스 선을 따라 혼자 안내해 목소리가 하나다. 켜면 코스를 차량 내비에 넘기고 내비가 주는 다음 회전을 타랑이 읽어 말한다. 차량 내비 음성을 끄는 SDK 기능이 없어, 켰을 때만 설정에 내비 안내 음량을 꺼 달라는 안내가 보인다. 과속 판정의 제한속도는 내비 값이 있으면 그것, 없으면 코스에 실린 구간 제한속도 중 관측값만 쓴다. 규칙은 `tarang-android/ARCHITECTURE.md` 5장.

음성은 Pleos TextToSpeech SDK의 온디바이스 엔진으로 말한다(네트워크·앱 등록 불필요, 내비 안내 용도로 재생). Pleos Speech Service가 없거나 초기화에 실패하면 안드로이드 기본 TTS로, 그것도 없으면 알림음만 낸다(Pleos Connect 에뮬레이터에는 안드로이드 기본 TTS 엔진이 없다). 에뮬레이터에서 소리를 들으려면 AVD를 오디오 출력이 켜진 상태로 띄운다(`-no-audio` 없이, Android Studio 기본 실행). 첫 실행 직후에는 Pleos 음성 엔진이 뜨느라 첫 문장이 몇 초 늦을 수 있어 앱이 시작할 때 엔진을 미리 데운다. 홈의 "현재 위치 근처" 코스는 Pleos FusedLocation 위치를 먼저 쓰므로 처음 실행할 때 위치 권한 요청을 허용한다(거절하면 내비 위치 → 목표 출발지 → 시연 출발지 순으로 정한다). 에뮬레이터 GPS가 기본값(미국)이면 위치 SDK 값은 쓰지 않고 내비 위치를 쓴다.

## 테스트 환경 및 필요한 설정

| 항목 | 값 |
| --- | --- |
| 실행 대상 | Pleos Connect AVD (Android 14, API 34, Automotive) |
| 빌드 | JDK 17, Gradle 8.10.2, AGP 8.8.2, Kotlin 2.0.0 |
| Pleos SDK | `ai.pleos.playground:Vehicle:2.3.2`, `ai.pleos.playground:NaviHelper:3.0.5`, `ai.pleos.playground:TextToSpeech:3.3.1`, `ai.pleos.playground:FusedLocation:1.1.3` (공개 Maven `https://nexus-playground.pleos.ai/repository/maven-releases/`) |
| 코스 서버(선택) | Python 3.12 + `uv`, GraphHopper(Docker). `course-engine/README.md` 참고 |

직접 빌드:

```sh
cd tarang-android
./gradlew assembleRelease     # app/build/outputs/apk/release/app-release.apk
./gradlew testDebugUnitTest   # 단위 테스트
```

앱(debug·release)은 공개 코스 서버 `https://tarang.168.138.36.235.sslip.io`에서 현재 위치 근처 코스·목표 경로 분석·한국 전체 지도를 받는다. 주소는 `tarang-android/app/build.gradle.kts`의 `COURSE_SERVER_URL` 한 곳에서 정한다. 노트북에 코스 서버를 띄워 시험할 때는 debug 빌드 설정 화면에서 주소를 `http://10.0.2.2:8000`으로 바꾼다(`course-engine/README.md` 1–2장). 서버가 닿지 않으면 번들 시연 코스와 내장 지도로 동작한다.

Gleo 연동(음성 비서가 부르는 기능 3개, 스키마 `tarang-android/app/src/main/assets/schema.json`, 설계는 `tarang-android/ARCHITECTURE.md` 9장)은 Gleo 없이 adb로 직접 시험할 수 있다. 연습 코스 열기 `adb shell am start -a com.taraang.app.START_DRIVING_PRACTICE -p com.taraang.app --es ACTION_PARAM '{"level":"2"}'`, 내 길 열기 `adb shell am start -a com.taraang.app.OPEN_MY_ROUTE_PRACTICE -p com.taraang.app`, 지난 주행 요약(화면 없음) `adb shell am broadcast -a com.taraang.app.GET_LAST_DRIVE_SUMMARY -p com.taraang.app`. action은 접두어 없는 함수 이름(`START_DRIVING_PRACTICE`)도 받는다. 회신(`ai.pleos.playground.intent.action.APP_ACTION_RESPONSE` 브로드캐스트)은 debug 빌드에서 `adb logcat -s Taraang/Gleo`에 전문이 찍힌다. 주행 중에는 화면 이동 기능이 "drive is in progress"만 답한다.

## 저장소 구성

| 경로 | 내용 |
| --- | --- |
| `tarang-android/` | 차량 앱. 구조·계약은 `tarang-android/ARCHITECTURE.md` |
| `course-engine/` | 연습 코스 생성 서버(FastAPI + GraphHopper + 공공데이터) |
| `docs/research/` | 판정 기준값 사실 검증, 지도 API 검토 |
| `IDEA_타랑.md` | 기획 |
| `apk/` | 제출용 release APK |

## 데이터 출처

© OpenStreetMap contributors ([ODbL 1.0](https://opendatacommons.org/licenses/odbl/)), 공공데이터포털(부산 신호, 전국 어린이·노인보호구역, 교통사고다발지역, 국가교통정보센터 표준노드링크), [GraphHopper](https://github.com/graphhopper/graphhopper) (Apache 2.0).

앱 지도: [Protomaps](https://protomaps.com) 기본 지도 타일(OpenStreetMap 데이터, ODbL)을 앱에 내장해 [MapLibre Native](https://github.com/maplibre/maplibre-native) (BSD 2-Clause)로 그린다. 지도 글꼴 [Noto Sans](https://fonts.google.com/noto) ([SIL OFL 1.1](https://openfontlicense.org)), 한글은 기기 글꼴. 구성은 `tarang-android/ARCHITECTURE.md` 8.1.

대표 이미지 배경 사진: [RAPHAEL MAKSIAN](https://unsplash.com/@photograffihk), [Unsplash](https://unsplash.com/photos/parked-black-hyundai-vehicle-lZp73a6-aK0) (Unsplash License).
