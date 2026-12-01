# 주차 연습 기능 조사와 설계 제안 (2026-12-01)

대상: 타랑(Pleos 차량용 앱)의 주차 연습 기능. 차량 신호는 기어, 앞바퀴 조향각, 브레이크 페달, 문, 위치만 쓴다고 가정한다. 주차 센서 거리, 카메라 영상, 주차선 위치는 받을 수 없다. 후진에서는 화면이 후방 카메라로 바뀌므로 안내는 음성으로 한다.

근거 표기
- **[공식]** 법령, 면허기관(도로교통법 시행규칙, DVSA·gov.uk, 미국 주 DMV/DDS), 플랫폼 문서(AOSP, developer.android.com, Pleos 공식 문서, 현대차 매뉴얼), 정부 연구(NHTSA)
- **[학원·업체]** 운전학원, 보험사, 정유사·자동차 매체 가이드, 강사 영상
- **[커뮤니티]** 개인 블로그, 포럼, 설문 보도
- **[가설]** 출처가 없는 추정. 쓰기 전에 실차 확인이 필요하다.
- **[SDK]** 이 저장소의 SDK 소스(`docs/pleos-sdk/src/`, Vehicle 2.3.2)를 직접 읽고 확인한 사실

---

## 0. 결론

1. **표준 절차는 공통 뼈대가 있다.** 모든 주차는 다음 순서를 반복한다. 기준점에서 **멈춤** → 핸들 **끝까지** → **크리프로 천천히** 이동 → 각도가 맞으면 **멈춤** → **핸들 풀기(바퀴 정렬)** → 직진 마무리. 눈 기준(어깨, B필러, 미러, 옆 차 범퍼)은 출처마다 다르다. 차 길이와 운전석 위치에 따라 달라지기 때문이다. 공식 기관(한국 시행규칙, DVSA)은 눈 기준을 정하지 않는다. 결과(선 안, 검지선 비접촉, 시간)와 관찰만 본다.
2. **앱이 잴 수 있는 것은 차 안의 행동뿐이다.** 기어, 바퀴 방향, 멈췄는지(브레이크) 세 가지가 차 밖의 위치를 대신한다. 그래서 단계의 경계는 **"운전자가 멈춘 순간"**으로 정한다. 기준점에 왔는지는 운전자가 판단하고, 앱은 멈춤과 기어·핸들 상태로 다음 단계를 안다.
3. **SDK에서 확인한 핵심 [SDK]**
   - 조향각은 **핸들 회전각이 아니라 앞바퀴 각도(도)**다. **왼쪽이 음수**다.
   - 기어 API는 Pleos Vehicle SDK에서 `@hide`, `@Deprecated`다. SDK 주석은 "Google GEAR_SELECTION property"를 쓰라고 한다.
   - **차속 API는 Pleos Vehicle SDK에 없다.**
   - 현재 앱(`PleosSignalSource.kt`)은 기어와 조향각을 **구독하지 않는다**. 새로 붙여야 한다.
4. **가장 큰 위험은 음성이 묻히는 것이다.** 현대차에는 "Parking Safety Priority" 설정(주차 중 오디오 볼륨 자동 감소)이 있다 [공식]. Pleos Platform SDK 색인에도 `AudioManager.setDrivingSafetyPriorityEnabled`가 있다 [공식]. 후진 중 코칭 음성이 줄어들 수 있으므로 **실차에서 가장 먼저 확인**해야 한다.
5. **차량 기능과 겹치지 않는 몫**
   - 단계별 연습 구조
   - 정지 순간에만 주는 다음 단계 한 문장
   - 후진 핸들 방향 교정
   - "바퀴 정렬" 음성 신호
   - P단 복기(전후진 전환 수, 시간, 정지 상태 핸들 조작)

   RSPA나 서라운드 뷰가 켜져 있으면 앱은 말하지 않는다.

---

## 1. 초보 주차 표준 절차와 근거

### 1.1 공식 기준이 정하는 것과 정하지 않는 것

| 출처 | 내용 | 구분 |
| --- | --- | --- |
| 도로교통법 시행규칙 [별표 24] (개정 2026.2.24), 1·2종 보통 기능시험 | 직각주차 **감점 10점**: ① 바퀴가 검지선에 닿음 ② 주차브레이크 미체결 ③ 지정시간 **120초** 초과(이후 120초마다 10점 추가). **실격**: "차고에 진입해서 확인선을 접촉하지 않거나" 코스 미이행, 연석 접촉, 안전사고. 합격 80점 | [공식] |
| 같은 별표, 1종 대형 평행주차 | 전·후 확인선 미접촉 또는 **전진으로 진입**하면 감점. 평행주차는 후진 진입이 표준이다 | [공식] |
| 직각주차(T자) 부활 | 2016.12.22 시행. 경찰 설명은 "방향전환보다 주차 능력 검증" | [공식 발표 인용 언론] |
| DVSA DT1 (영국 시험관 지침) | 결함 항목: "unnecessary shunting backwards and forwards", **"turning the steering wheel the wrong way"**, "finishing at an acute angle", "no blind spot checks", "relying too much or entirely on the mirrors". 선을 넘으며 들어가는 것은 보통 감점하지 않는다. 칸 밖에서 끝나면 불합격 | [공식] |
| Highway Code Rule 202 | 후진 전 모든 미러와 사각을 확인한다. "Reverse slowly while checking all around… being aware that the front of your vehicle will swing out as you turn." | [공식] |
| Highway Code Rule 201·203 | 가능하면 후진으로 들어가 전진으로 나온다. 필요 이상으로 후진하지 않는다 | [공식] |

**미확인**
- 한국 시험의 직각주차가 전진 진입인지 후진 진입인지. 별표 24에는 "차고에 진입"만 있다.
- 코스 폭 규격(별표 23 등은 열지 못했다).

### 1.2 후진 직각주차 (주차칸이 오른쪽에 있을 때. 왼쪽이면 좌우를 바꾼다)

| 단계 | 눈 기준 | 핸들 | 속도·브레이크 | 출처 |
| --- | --- | --- | --- | --- |
| ① 접근 | 주차칸 옆 약 **1m**(출처에 따라 1–1.5m). 운전자 어깨가 주차칸 경계선과 일직선이 되면 정지. 다른 기준: 사이드미러를 옆 차 B필러에 맞춤, 양쪽 사이드미러가 나란해지는 지점 | 직진 | 크리프 후 정지 | [학원·업체] GS칼텍스 킥스, [커뮤니티] drivebegin, [언론] 카앤와이드 |
| ② 앞으로 빼기 | 차와 주차칸 앞선이 **약 45°**가 되면 정지 | 칸 **반대쪽(왼쪽) 끝까지** 돌린 채 전진 | 크리프 | [학원·업체] 킥스 |
| ③ 후진 회전 | 사이드미러와 백미러로 양쪽 차·선 확인 | 칸 쪽(**오른쪽) 끝까지** | **천천히**, 브레이크를 나눠 밟음 | 킥스, [언론] GQ Korea |
| ④ 정렬 | 양쪽 사이드미러에 주차선이 **나란히** 보이면(차가 선과 평행) | **핸들 풀기**(바퀴 정렬, 대부분 차에서 약 1.5바퀴) | 정지 후 풀거나 천천히 이동하며 풂 | 킥스, [학원·업체] Veygo·Drive Johnsons |
| ⑤ 마무리 | 뒤 연석·벽·옆 차 끝으로 깊이 판단. 모르겠으면 멈추고 P, 문을 열어 확인 | 직진 | 천천히, 정지 후 **P** | [학원·업체] Drive Johnsons |

- 영국 학원 기준(왼쪽 칸)
  - 칸을 2대 길이쯤 지나 세 번째 칸 선에 맞춰 선다.
  - 1–2m 곧게 후진한 뒤 "동승석 문손잡이가 선에 올 때"(Drive Johnsons, 해치백 기준) 또는 "다음 칸 선이 어깨에 올 때"(Veygo) 끝까지 돌린다.
  - 두 곳 모두 **차에 따라 다르다**고 적는다 [학원·업체].
- "천천히 이동하면서 핸들은 빠르게"(Veygo: "remain slow and steady but perform the steering quickly"). **정지 상태에서 끝까지 돌리지 않는다** [학원·업체].
  - 국내 근거: 정지 상태에서 핸들을 계속 끝까지 돌리면 MDPS 과부하 보호가 작동해 핸들이 무거워진다(현대 매뉴얼 MX5, 검색 요약으로만 확인).
  - 끝까지 돌린 채 반복하면 타이어가 편마모된다(언론, 검색 요약).
  - "정지 조향 금지"를 주차 요령으로 직접 권하는 국내 공식 자료는 **미확인**이다.
- 후진 기어에서 외부 미러가 아래로 기울어 주차선과 뒷바퀴가 보이는 기능이 있다(현대 매뉴얼). 미러 선택 스위치가 L/R일 때만 동작한다 [공식].

### 1.3 전면(전진) 주차

| 단계 | 눈 기준 | 핸들 | 속도 | 출처 |
| --- | --- | --- | --- | --- |
| ① 접근 | 칸에서 가능한 한 넓게(커뮤니티는 2–3m). 들어갈 칸 앞쪽 차의 "차 본체 시작 부분"에서 일단 정지. 대안: 어깨가 칸 모서리와 일직선 | 직진 | 크리프 후 정지 | [언론] 오토데일리(2005), [커뮤니티] brunch(원문 미열람) |
| ② 진입 | — | 들어갈 방향으로 **끝까지**, 진입하면서 **조금씩 풂** | 크리프 | 오토데일리 |
| ③ 확인 | 주차선을 넘으면 정지해 좌우 간격 확인. 부족하면 후진해 다시 | — | 정지 | 오토데일리 |
| ④ 마무리 | 앞 범퍼가 칸 끝에 가까우면 정지 | **핸들을 정 중앙에**(나중에 후진할 때 당황하지 않도록) | 정지 후 P | 오토데일리 |

- 초보가 좁은 곳에서 가장 많이 하는 실수는 **너무 일찍 꺾는 것**이다(내륜차) [언론 topictree].
- 미국 Georgia DDS 교재: 칸에서 5–6ft(1.5–1.8m) 떨어져 접근하고 "rapidly… controlling speed"로 꺾는다 [공식].
- DVSA는 "within the lines"를 요구하고, 두 칸에 걸치는 것을 결함으로 본다 [공식].
- 전면 주차의 눈 기준을 정한 공식 자료는 **없다**.

### 1.4 평행주차 (오른쪽 연석, 후진 진입)

| 단계 | 눈 기준 | 핸들 | 출처 |
| --- | --- | --- | --- |
| ① 정렬 | 앞차와 **0.5–1m**(캘리포니아 약 2ft=60cm) 간격으로 나란히. 두 차의 뒷범퍼를 맞춤(캘리포니아: 내 뒷범퍼가 빈 칸 앞쪽과 일치). 자리는 내 차보다 **3ft(약 0.9m) 이상 길게**(캘리포니아) 또는 **1.5배**(커뮤니티) | 직진 정지 | [공식] California DMV, [커뮤니티] brunch·drivebegin |
| ② 진입 | **왼쪽 사이드미러에 뒤차 번호판이나 헤드라이트가 보이면** 약 45°이므로 정지 | 오른쪽 **끝까지** 돌려 후진 | [커뮤니티] brunch, [언론] 카앤와이드(미러 좌우 표기가 다름). 캘리포니아: "about a 45-degree angle" |
| ③ 직진 후진 | 오른쪽 사이드미러가 앞차 왼쪽 뒷모서리를 지나면 정지 | **핸들 풀기**, 조금 후진 | brunch. Pennsylvania: 앞문이 앞차 뒷범퍼를 지나면 직진 |
| ④ 정렬 | 차가 연석과 평행해질 때까지 | 왼쪽 **끝까지** 돌려 후진 | brunch. New York: 앞바퀴가 앞차 뒷범퍼와 마주하면 반대로. California: 뒷바퀴가 연석에서 18in(45cm) 안쪽이면 반대로 |
| ⑤ 마무리 | 연석에서 30–45cm(NY 1ft, CA 18in), 앞뒤 간격 조정 | 정렬 후 P | [공식] NY·CA DMV |

- 핸들을 꺾기 시작하는 시점은 출처마다 다르다. 측면 간격에 따라 달라지므로 **앱이 한 기준을 고정하면 안 된다** [가설].
- 가장 흔한 실패는 핸들을 **너무 일찍 푸는 것**이다 [커뮤니티 brunch].

### 1.5 출차

| 상황 | 절차 | 출처 |
| --- | --- | --- |
| 후진 주차 자리에서 전진 출차 | 직진으로 나오다가 **앞 유리나 어깨가 옆 차 범퍼를 지난 뒤** 꺾는다(일찍 꺾으면 내륜차로 긁음) | [언론] topictree, [공식] Georgia DDS(후진 출차 기준) |
| 전진 주차 자리에서 후진 출차 | 뒤 유리를 보며 곧게 후진. **앞 유리가 회전 방향 쪽 차 범퍼와 나란해지면** 꺾는다. 앞이 반대쪽으로 쓸려 나가는 것을 의식한다 | [공식] Georgia DDS, Highway Code 202 |
| 평행주차 자리에서 출차 | 바퀴를 정렬하고 뒤차 쪽으로 붙인 뒤, 연석 반대로 꺾는다. 오른쪽 어깨 → 실내 미러 → 신호 → 사이드미러 → 왼쪽 어깨 → "slowly drive forward" → 차로 진입 전 마지막 어깨 확인 | [공식] New York DMV |
| 공통 | 출발 전 모든 미러와 사각, 신호, 마지막 어깨 확인 | [공식] Highway Code 159 |

- 평행주차 출차를 단계별로 설명한 국내 자료는 **미확인**이다.

### 1.6 후진 일반 원칙

| 원칙 | 출처 |
| --- | --- |
| 후진할 때 **"차 뒤를 보내고 싶은 쪽으로 핸들을 돌린다"**("in the direction you want the rear to go") | [공식] Georgia DDS |
| 앞이 왼쪽으로 쏠리면 핸들을 왼쪽으로 돌려 바로잡는다. 천천히 후진하며 시선은 뒤쪽 진행 방향 | [공식] SGI(사스캐처원) |
| 핸들을 돌린 쪽으로 바퀴가 향하고 차 뒤도 그쪽으로 간다 | [학원·업체] JAF(일본, 검색 요약) |
| 카메라와 센서는 보조로만 쓰고 계속 주위를 확인한다 | [공식] DVSA readytopass |
| 후방카메라의 노란선은 현재 조향의 예상 궤적이고, 파란선은 바퀴를 똑바로 했을 때의 궤적이다 | [공식] 현대 매뉴얼(NX4a) |

### 1.7 차종에 따라 달라지는 부분

| 요소 | 무엇이 바뀌나 | 근거 |
| --- | --- | --- |
| 휠베이스, 회전반경 | "45°" 지점, 끝까지 돌리기 시작하는 어깨·B필러·문손잡이 기준점 | [학원·업체] 영국 학원 둘 다 "차마다 다름" 명시. 국내는 [가설] |
| 전장, 뒤 오버행 | 평행주차에 필요한 자리 길이(+0.9m 또는 1.5배), 뒤차와의 간격 | [공식] CA DMV는 고정값, 1.5배는 [커뮤니티] |
| 운전석 높이(세단/SUV), 미러 크기 | 사이드미러에 선과 뒷바퀴가 보이는 위치. 미러 하향 각도는 좌우가 다를 수 있다 | [공식] 현대 매뉴얼 |
| 조향비, 록투록 회전수 | "반 바퀴", "끝까지"가 앞바퀴를 몇 도 돌리는지. 예: 아이오닉 5는 록투록 **2.67회**, 종합 조향비 **14.26:1** → 끝까지 ≈ 핸들 ±480°, 앞바퀴 ≈ **±34°**(계산값) | [공식] 현대 스펙시트, 계산은 [가설](가변 기어비면 다름) |

---

## 2. 초보가 주차에서 겪는 어려움 (근거 있는 것만)

| 어려움 | 근거 | 구분 |
| --- | --- | --- |
| **후진 핸들 방향 혼동** | DVSA DT1이 "turning the steering wheel the wrong way"를 별도 결함 항목으로 둔다(빈도는 없음). 미국 교재들이 "뒤를 보내고 싶은 쪽으로"라는 규칙을 따로 가르친다 | [공식] |
| **잦은 전후진(재조정)** | DVSA: "unnecessary shunting"은 경미 결함, "excessive re-positioning"은 중대 결함 | [공식] |
| **후진 출발점이 성패를 가름** | 일본 실차 연구(IEEE Access 2021): 후진 직각주차 성공의 주요 요인은 후진 시작 위치였다. 시뮬레이터에서 목표 위치를 보여주면 최종 위치가 좋아졌다(초록만 열람) | [공식/학술] |
| **너무 일찍 꺾거나 너무 일찍 풂** | 전면 주차·출차는 일찍 꺾음(내륜차), 평행주차는 일찍 풂 | [언론]/[커뮤니티] |
| **후진 사고 비중** | 보험개발원: 2012–2014 자동차보험 물적사고 중 **주차사고 30.2%**. 표본 291건 중 **후진 53.8%**, 사고 부위 **우측후방 23.5%** 최다 | [공식 성격 기관, 언론 보도] |
| | 보험개발원 자동차기술연구소, 블랙박스 4,071건: **후진 주차사고가 전진의 약 4배**, 79.1%가 정지 차량과 충돌. **조향 없는 후진 34.0%**, 조향 있는 대각 후진 24.2% | [공식 성격 기관, 논문] |
| | 삼성화재 교통안전문화연구소: 페달 오조작 사고 11,042건(2019–2024.6) 중 **48.0%**가 주차구역의 주차·후진·출차 중 발생 | [학원·업체, 언론 보도] |
| | IIHS: 2015년 미국 경찰 보고 후진 사고 약 18.8만 대. 연구 대상 640건 중 약 2/3가 주차장·사유지 | [공식 연구기관] |
| **자가 보고 난이도** | 영국 17–24세의 55%가 평행주차를 가장 어려운 주차로 꼽음(검색 요약만 확인) | [커뮤니티, 미확인] |
| **바퀴 각도 감각 없음** | 주차 게임 리뷰에 "초보는 감이 안 오니 앞바퀴 각도를 화면에 보여 달라"는 요청이 있다. 정량 근거는 없음 | [커뮤니티] |

- 다음 항목은 **정량 근거를 찾지 못했다**: 핸들 방향 혼동, 너무 빠른 후진, 잦은 전후진이 초보에게 **얼마나 자주** 일어나는지. 위 항목은 "이런 실패가 공식 결함 항목으로 존재한다"는 질적 근거다.
- 우측후방 사고가 가장 많은 것은 조수석 쪽 후방이 보이지 않기 때문으로 보인다 [가설]. 오른쪽 칸 후진을 연습 1순위로 두는 근거로 쓸 수 있다.

---

## 3. SDK 신호로 판정·안내할 수 있는 것과 없는 것

### 3.1 신호별 사실 (문서·소스에 적힌 것만)

| 신호 | 출처 | 단위·값 | 부호·범위 | 권한 | 갱신 |
| --- | --- | --- | --- | --- | --- |
| **조향각** `SteeringWheel.registerSteeringWheelAngle` / `getCurrentSteeringWheelAngle` → `Float?` | [SDK] `api/SteeringWheel.kt`, `listener/SteeringWheelAngleListener.kt`, 내부 속성 `PERF_STEERING_ANGLE` | **도(°)**, "front-wheel steering angle". "This value does not represent the rotation angle of the steering wheel." | "**Leftward steering angles are negative.**" 범위는 `checkSteeringWheelAngleCapabilities` → `AreaBounds<Float>(minValue, maxValue)`로 차마다 받는다(값은 문서에 없음) | `pleos.car.permission.CAR_DRIVE` (normal). **매니페스트에 이미 있음** | 문서에 주기 없음. AOSP `PERF_STEERING_ANGLE`은 CONTINUOUS 속성 [공식]. Pleos `registerPropertyCallback`에는 주기 인자가 없다 [SDK] → **실차 확인** |
| **기어** `Gear.registerGearSelection` → `VehicleGear?` | [SDK] `api/Gear.kt` | `GEAR_UNKNOWN, NEUTRAL, REVERSE, PARK, DRIVE, GEAR_1…9` | — | `CAR_DRIVE` | **`@suppress @hide`, `@Deprecated("use the Google GEAR_SELECTION property")`**. 공개 API가 아니다 |
| **기어(대안)** AAOS `VehiclePropertyIds.GEAR_SELECTION` (CarPropertyManager) | [공식] developer.android.com | `VehicleGear` 정수. configArray가 지원 기어 목록 | — | **`Car.PERMISSION_POWERTRAIN` (Normal)** | ON_CHANGE |
| **브레이크 페달** `Brake.registerBrakePedalStatus` → `Boolean?` | [SDK] `api/Brake.kt` | "If true, the brake pedal is being pressed." **세기 정보 없음** | — | `CAR_DRIVE`. 앱이 이미 구독 중 | 주기 미기재 → 실차 확인 |
| **문 위치** `Door.registerDoorPosition(DoorArea, …)` → `Int?` | [SDK] `api/Door.kt` | **Int의 의미(0=닫힘? 열림 정도?)가 문서에 없음** | — | `pleos.car.permission.CAR_DOORS`. **매니페스트에 없음** | 실차 확인 |
| **위치** FusedLocation, NaviHelper | 앱 코드 주석 | 1초 주기, **속도 필드 없음** | — | `FUSED_LOCATION`, NAVI | 지하에서 끊김 |
| **주차 브레이크** | [SDK] `TelltaleType.PARKING_BRAKE`, `ELECTRONIC_PARKING_BRAKE` | 경고등 | — | 통합 경고등은 **PRIVATE 권한**(앱 주석) | 쓸 수 없음 |

- 리스너 값은 AIDL로 **문자열**로 와서 변환된다(`PropertyCallback.onChangeEvent(propIdName, areaId, value: String?)`). **타임스탬프가 리스너에 넘어오지 않는다** [SDK]. 앱이 받은 시각으로 스탬프를 찍어야 한다(지금 `updateVehicle`이 이렇게 한다).
- **현재 앱 상태**: `PleosSignalSource.kt`는 방향지시등, 브레이크, 안전 경고, 전조등, 내비·Fused 위치만 구독한다. 기어와 조향각은 구독하지 않는다. `SignalKey`에도 GEAR, STEERING이 없다.

### 3.2 GPS가 없을 때 속도를 대신할 신호

| 후보 | 사실 | 쓸 수 있나 |
| --- | --- | --- |
| Pleos Vehicle SDK 차속·바퀴 속도 | `speed`, `velocity`, `wheel tick`을 grep한 결과 **없음**(팬·크루즈·단위 표시만 있음) [SDK] | ✗ |
| AAOS `PERF_VEHICLE_SPEED` | m/s, **"positive forward, negative backward"**, 기어와 무관. CONTINUOUS. **Dangerous 권한 `Car.PERMISSION_SPEED`** [공식] | Pleos가 서드파티에 허용하는지 **실차 확인**. 허용되면 가장 좋다(후진 속도를 직접 잼) |
| AAOS `WHEEL_TICK` | 바퀴 4개 누적 틱. 전진에 증가, 후진에 감소. configArray에 틱당 마이크로미터. `Car.PERMISSION_SPEED` [공식] | 같은 조건. 허용되면 이동 거리까지 잴 수 있다 |
| Pleos `Odometer.registerTripCurrentDrivingDistance` | "**meters (m)**", `CAR_DRIVE` [SDK] | 해상도와 갱신 주기가 문서에 없다. 1m 단위로 오면 "움직였다"를 판정할 수 있다 → **실차 확인** |
| Pleos `Odometer.registerDistanceDriven` | km Float, `CAR_DRIVE` [SDK] | 해상도 미상. 0.1km 단위면 주차에 쓸모없다 |
| `CarUxRestrictionsManager` | AOSP 기본 설정: Idling(P 아님 + 속도 0) = `no_video\|no_config`, Moving(속도 ≠ 0) = `fully_restricted` [공식]. 공개 API | Pleos 설정이 Idling과 Moving을 다르게 두면 **"움직이는 중" 1비트**로 쓸 수 있다. OEM 설정에 달렸다 → 실차 확인 [가설] |
| `CarDrivingStateManager` | 공개 SDK 레퍼런스에 페이지가 없다(404). 시스템 API로 보인다 [공식/가설] | ✗ |
| **기어 + 브레이크 조합** | R 또는 D이고 브레이크를 뗐으면 자동변속기는 크리프로 움직인다(R·D에서만 크리프) [학원·업체 Volvo] | **기본 대리 신호**. 오르막(안 움직임), 내리막(브레이크를 밟고도 구름)에서 틀린다 [가설] |

**결론**: 기본 설계는 **"기어 ∈ {R, D} 그리고 브레이크 뗌 = 이동 중, 브레이크 밟음 = 정지"**로 한다. `PERF_VEHICLE_SPEED`가 허용되면 그것으로 바꾼다. 허용되지 않으면 TripCurrentDrivingDistance나 UX 제한 변화를 보조로 쓴다.

### 3.3 판정 가능 / 불가능 표

| 판정 | 가능 여부 | 방법 |
| --- | --- | --- |
| 지금 어느 기어인가, 전후진 전환 횟수 | ✓ (GEAR_SELECTION 권한 확인 후) | 기어 이벤트 |
| 앞바퀴가 왼쪽·오른쪽·가운데인가, 끝까지 돌렸나 | ✓ | 조향각 부호와 크기. 끝까지 = `|각| ≥ 0.9 × maxValue` |
| 후진 중 핸들이 목표 방향과 반대인가 | ✓ (목표 쪽은 사용자가 고른 칸 방향) | §5.4 |
| 정지 상태에서 핸들을 돌렸나 | ✓ | 브레이크 밟음 + 조향각 변화 |
| 멈췄나 / 움직이나 | △ 대리 신호 | 기어 + 브레이크 |
| 속도, 이동 거리 | ✗ (CAR_SPEED가 열리면 ✓) | — |
| 주차선 안에 들어갔나, 비뚤어졌나, 옆 차와의 거리 | ✗ | 운전자 자기 보고(P단에서 탭) |
| 기준점(어깨가 선에 왔는지)에 왔나 | ✗ | 운전자가 멈추는 것으로 대신함 |
| 차 각도(45°, 평행) | ✗ (위치 1Hz·m급 오차, 지하 불가) | — |
| 문을 열어 확인했나 | △ (CAR_DOORS 권한 추가, Int 의미 확인 후) | — |
| 주차 브레이크 체결 | ✗ (PRIVATE) | — |

---

## 4. 안전과 규칙

### 4.1 CarUxRestrictions: 후진·저속에서

- AOSP 정의 [공식]
  - Parked = "Gear in Park"
  - Idling = "Gear not in Park and speed is zero"
  - Moving = "Gear not in Park and speed isn't zero"
- 기본 제한 [공식]
  - Parked = 제한 없음
  - Idling = no_video, no_config
  - Moving = fully_restricted
  - 예시 설정의 Moving은 `minSpeed="0.0"`이다.
- **후진(R)을 따로 정한 문서는 없다.** R도 "Park가 아님"이므로 정지 중이면 Idling, 움직이면 Moving이다 [공식 정의에서 도출].
- 데이터가 오기 전(부팅 중)에는 Parked처럼 동작한다. 설정을 읽지 못하면 Idling과 Moving이 모두 fully restricted가 된다 [공식].
- 앱은 운전 상태 대신 `CarUxRestrictionsManager`의 제한을 따라야 한다 [공식].
- **Pleos** [공식]
  - 제한은 "speed, gear, and brakes" 신호로 정한다.
  - DO(Distraction Optimization)를 선언하지 않은 앱은 **주차 중에만** 쓸 수 있고 주행 중에는 쓸 수 없다.
  - 북미는 주행 중 키보드를 막고, 검색은 "Voice only"다.
  - 후진과 저속은 언급이 없다.
  - Driving view는 앱이 가리거나 끌 수 없다.
- **후방 카메라 화면 위에 서드파티 앱 UI를 띄울 수 있는지**는 공개 문서에 없다. AAOS에서는 OEM이 정할 일이고, 카메라 접근에는 SYSTEM_CAMERA가 필요하다 [공식]. → **후진 중에는 화면 없이 음성만**으로 설계한다.
- 따라서 주차 연습 화면(단계 선택, 복기)은 **P단에서만** 보여준다. D·R에서는 음성과 최소 상태 표시만 쓴다. 주차장 안의 저속 주행도 Moving이다.

### 4.2 음성 안내 지침 (길이, 빈도)

| 출처 | 내용 | 구분 |
| --- | --- | --- |
| NHTSA Visual-Manual Guidelines (2013) | 한 번 볼 때 2초 이하, 합계 12초 이하. "currently not applicable to the auditory-vocal portions." 장치는 경고음을 가리는 소리를 내면 안 되고, 완전 음소거가 가능해야 한다 | [공식] |
| NHTSA 음성(auditory-vocal) 지침 | 2014년에 3단계로 예고했다. 최종본은 **찾지 못했다**(발행되지 않은 것으로 보이나 미확인) | [공식] |
| NHTSA DOT HS 812 360 (2016), p.7-13 | 긴급 음성: "a single word or a short phrase". 주의 음성: "**three or four information units**"(핵심 명사·형용사). 속도 "**150 to 200 words per minute**". 음성 앞에 알림음을 넣지 않는다(이득이 입증되지 않으면). 한 상황에서 "**repeated no more than three times**". 음량은 마스킹 역치 +15dB 이상, 90dBA 이하 | [공식] |
| Alliance 원칙 3.4 | 운전자가 상호작용 속도를 정해야 한다. 시간에 쫓기는 응답을 요구하지 않는다 | [공식, 812 360 인용] |
| Google car app quality | 내비 오디오 채널은 내비 앱의 길 안내에만 쓴다 | [공식] |
| Pleos | 운전자는 "1–2초" 안에 정보를 받아들인다. 음성 상호작용을 권장한다. Audio Focus 처리가 **필수**다. 우선순위 표에 NAVIGATION, SAFETY, VEHICLE_STATUS, ANNOUNCEMENT가 있다. TTS SDK에 ON_DEVICE(오프라인) 모드가 있다 | [공식] |
| 현대 "Parking Safety Priority" | "automatically lower the audio volume while parking"(Setup ▶ Sound ▶ Driver Assistance) | [공식] |
| ISO 15006 / 15005 / ESoP | 유료이거나 원문을 받지 못해 수치를 **미확인** | — |

**적용 규칙** [가설, 위 근거에서 도출]
1. 한 문장은 **정보 단위 4개 이하**, 한국어로 대략 **12음절 안팎**이다. 예: "오른쪽 끝까지 돌리세요".
2. **다음 단계 안내는 정지했을 때만** 말한다(브레이크를 밟은 직후). 운전자가 멈추는 것이 "준비됐다"는 신호다. 이동 중에는 **교정 1–2단위만** 말한다("반대예요", "멈추세요").
3. 같은 교정은 한 단계에서 **최대 3번**이다. 타이머로 말하지 않고 상태 변화로만 말한다.
4. 알림음 없이 바로 음성을 낸다. 차의 주차 거리 경고음이 울리는 동안은 말하지 않는다(겹치면 경고를 가린다). 경고음 상태는 SDK로 받을 수 없으므로 실차 확인이 필요하다.
5. 긴 설명(왜 그렇게 하는지)은 P단 복기 화면으로 보낸다.

### 4.3 RSPA·서라운드 뷰와의 관계

| 기존 기능 | 하는 일 | 출처 |
| --- | --- | --- |
| 후방 모니터 동적 가이드라인 | 조향각을 따라 움직이는 노란 예상 궤적선, 파란 중립선(바퀴를 똑바로 했을 때), 0.5/1/2.3m 거리선, 근접 경고음 | [공식] 현대 매뉴얼 |
| RSPA / RSPA 2 | 차가 칸을 찾아 조향·속도·기어를 스스로 제어한다. 원격 전후진. SVM과 주차 거리 경고를 켠다 | [공식] 현대·기아 매뉴얼 |
| 주차 게임(주차의 달인 4 등), 튜토리얼 앱 | 시뮬레이션이나 영상만 있고 차량 데이터는 쓰지 않는다 | [업체] 앱스토어 |
| US 특허 10824882 | 카메라로 주차 과정을 녹화·채점해 복기한다 | [공식] USPTO |

**실차 신호로 조향을 코칭하거나 전후진 수를 세는 차량용 제품은 찾지 못했다**(검색에 없다고 없다는 증거는 아니다).

**앱이 보탤 몫**
1. 가이드라인은 **화면**에 있지만 운전자는 미러와 어깨 너머를 봐야 한다. "바퀴 정렬"과 "반대예요"를 **귀로** 준다.
2. 단계 구조(1단계 직진 후진 → 2단계 직각 → 3단계 평행)와 정지할 때마다 다음 할 일 한 문장.
3. **P단 복기 숫자**(차량 기능에는 없다).
4. 차량이 운전한다(RSPA). 앱은 절대 제어하지 않는다. RSPA가 켜져 있으면 앱은 말하지 않는다. Platform SDK의 auto-parking 상태를 Connect SDK로 읽을 수 있는지는 **미확인**이다.

---

## 5. 앱 설계 제안

### 5.1 공통 정의

입력 신호
- `G`: 기어 {P, R, N, D, UNKNOWN}
- `A`: 앞바퀴 조향각(°, 왼쪽 음수)
- `B`: 브레이크 밟음(bool)
- `T`: 목표 칸 방향 {L, R}. 연습을 시작할 때 P단 화면에서 고른다. `s(T)`는 L이면 −1, R이면 +1이다.

파생 값(임계값은 모두 **실차 보정값**이고, 숫자는 시작값이다)
- `A_max` = `checkSteeringWheelAngleCapabilities`의 `max(|minValue|, |maxValue|)`
  - 값이 없으면 34°를 쓴다(아이오닉 5 계산값) [가설].
- `가운데` = `|A| ≤ 1.5°`. 앞바퀴 1.5°는 조향비 14:1 기준 핸들 약 20°다 [가설].
- `끝까지(쪽 X)` = `s(X)·A ≥ 0.85·A_max`
- `반대(쪽 X)` = `s(X)·A ≤ −3°`
- `이동중` = `G ∈ {R, D}` 그리고 `!B`가 **0.5초 이상** 지속
  - 속도 권한이 열리면 `|speed| > 0.1 m/s`로 바꾼다.
- `정지` = `B`가 **0.8초 이상** 지속, 또는 `G ∈ {P, N}`
- `정지조향` = `정지` 상태이면서 `G ∈ {R, D}`이고, 0.5초 안에 `|ΔA| ≥ 5°`

공통 규칙
- **단계 완료 = `정지` 진입.** 완료 시 단계의 "끝 조건"을 확인한다.
  - 맞으면 다음 단계로 넘어가고, 다음 단계 문장을 1회 말한다.
  - 틀리면 현재 단계에 머문다. 같은 문장을 반복하되 최대 3회다.
- 어느 단계에서든 `G = P`가 되면 → **종료**로 가서 복기 화면을 띄운다.
- 문이 열리면(권한이 있을 때) 일시정지하고, 문이 닫히면 같은 단계를 이어간다(DVSA는 내려서 확인하는 것을 허용한다).
- 연습은 P단 화면에서만 시작한다.

### 5.2 단계 상태기계와 음성 문장

음성 문장의 근거 표기: (출처 § 번호). 문장은 모두 정보 단위 4개 이하다.

#### A. 후진 직각주차 (목표 칸 = T)

| 단계 | 진입 조건 | 이 단계에서 기대하는 상태 | 완료 조건 (`정지` 시점에 확인) | 진입할 때 음성 (1문장) | 근거 |
| --- | --- | --- | --- | --- | --- |
| A0 준비 | 연습 시작(P단) | G=P | G=D | "칸 옆 한 걸음, 천천히 가세요" | §1.2① 1m 간격 |
| A1 접근 | G=D | `가운데`, `이동중`으로 칸을 지나감 | 이동한 뒤 `정지`, G=D, `가운데` | (A0 문장이 대신함) 정지 시: "어깨가 칸 선에 오면 멈춤" | §1.2① 어깨=경계선 |
| A2 앞으로 빼기 | A1 완료 | `끝까지(반대쪽 −T)` + `이동중` | `정지`, 조향이 −T 쪽으로 50% 이상 | "{−T}쪽 끝까지, 조금 앞으로" | §1.2② 반대쪽 끝까지, 45° |
| A3 후진 회전 | A2 완료 후 G=R | `끝까지(T)` + `이동중` | `정지`, G=R, 조향 T쪽 | "후진, {T}쪽 끝까지" | §1.2③, §1.6 뒤 보낼 쪽 |
| A4 정렬 | A3 완료 | `가운데`로 가는 중 | `정지` 또는 이동 중 `가운데` 도달 | "미러 선 나란하면 핸들 풀기" | §1.2④ 양 미러 평행 |
| A5 곧게 후진 | `가운데` 그리고 G=R | `가운데` + `이동중` | `정지` 후 G=P | "곧게 천천히, 끝에서 P" | §1.2⑤ |
| 종료 | G=P | — | — | "잘했어요. 바퀴 정렬 확인" (P일 때 `가운데`가 아니면 "핸들 가운데로") | §1.3④ 핸들 정 중앙 |

- A2를 건너뛰고 바로 R로 갈 수 있다(넓은 통로, 경험자). G=R이 되면 A3으로 바로 넘어간다.
- A3에서 G=D로 바뀌면(재조정) **전후진 전환 수 +1**을 세고 A2로 되돌아간다. 이때 문장은 "괜찮아요, 앞으로 조금"이다.

#### B. 전면(전진) 주차 (목표 칸 = T)

| 단계 | 진입 | 기대 | 완료 | 음성 | 근거 |
| --- | --- | --- | --- | --- | --- |
| B0 준비 | 시작(P) | — | G=D | "칸에서 넓게, 천천히" | §1.3① 넓게 |
| B1 접근 | G=D | `가운데` + `이동중` | `정지`, `가운데` | 정지 시: "칸 앞 모서리 지나서 꺾어요" | §1.3①, 일찍 꺾음 실수 |
| B2 진입 | B1 완료 | `끝까지(T)` → 차츰 줄어듦 | `정지` | "{T}쪽 끝까지, 들어가며 풀기" | §1.3② |
| B3 마무리 | B2 완료(또는 `가운데` 도달) | `가운데` + `이동중` | `정지` 후 G=P | "곧게, 끝에서 멈춤" | §1.3④ |
| 종료 | G=P | — | — | `가운데`가 아니면: "핸들 가운데로 두세요" | §1.3④ |

- B2·B3에서 G=R로 바뀌면 전후진 전환 수 +1을 세고, "괜찮아요, 빼서 다시"라고 말한 뒤 B1로 돌아간다(§1.3③).

#### C. 평행주차 (연석 = T 쪽)

| 단계 | 진입 | 기대 | 완료 | 음성 | 근거 |
| --- | --- | --- | --- | --- | --- |
| C0 준비 | 시작(P) | — | G=D | "앞차 옆에 한 뼘 띄워요" (0.5–1m) | §1.4① |
| C1 정렬 | G=D | `가운데` | `정지` | 정지 시: "뒷범퍼 맞으면 후진" | §1.4① |
| C2 진입 | G=R | `끝까지(T)` + `이동중` | `정지`, G=R | "{T}쪽 끝까지 후진" | §1.4② |
| C3 직진 | C2 완료 | `가운데` + `이동중` | `정지` | "핸들 풀고 조금 뒤로" (C2 정지 시 말함) | §1.4②③ 45°에서 풂 |
| C4 반대 회전 | C3 완료 | `끝까지(−T)` + `이동중` | `정지` | "{−T}쪽 끝까지 후진" | §1.4④ |
| C5 마무리 | C4 완료 | `가운데`, 전후 조정(D/R 허용) | G=P | "핸들 풀고 앞뒤 맞춤" | §1.4⑤ |

- C2 정지 시점의 기준(왼쪽 미러에 뒤차 헤드라이트)은 C2에 들어갈 때 **문장을 하나 더 쓰지 않는다**. 대신 복기 화면에서 미리 가르친다(문장 길이 제한).

#### D. 출차

| 종류 | 단계 | 진입 → 완료 | 음성 | 근거 |
| --- | --- | --- | --- | --- |
| D-1 앞으로 나가기(후진 주차 자리) | D1 직진 | G=D, `가운데` → `정지` | "곧게 나가요, 아직 꺾지 마요" | §1.5 내륜차 |
| | D2 회전 | `끝까지(T)` + `이동중` → `가운데` | 정지 시: "어깨가 옆 차 지나면 {T}쪽" | §1.5 |
| D-2 뒤로 나가기(전면 주차 자리) | D1 곧게 후진 | G=R, `가운데` → `정지` | "곧게 뒤로, 앞이 쓸려요" | §1.5, Highway Code 202 |
| | D2 회전 | `끝까지(T)` + `이동중` → G=D | "{T}쪽 끝까지, 천천히" | §1.5 Georgia |
| D-3 평행 자리 | D1 뒤로 붙기 | G=R, `가운데` → `정지` | "곧게 조금 뒤로" | §1.5 NY |
| | D2 꺾어 나가기 | G=D, `끝까지(−T)` → `가운데` | "{−T}쪽 끝까지, 어깨 확인" | §1.5 NY |

### 5.3 복기 지표 (P단 화면, 이전 시도와 비교)

| 지표 | 계산 | 의미 / 근거 | 신뢰도 |
| --- | --- | --- | --- |
| **전후진 전환 수** | 시작부터 마지막 P까지 R↔D 전환 횟수 | DVSA "unnecessary shunting" | 높음 (기어) |
| **걸린 시간** | 첫 D/R부터 P까지 | 기능시험 120초 기준 | 높음 |
| **후진 중 브레이크 횟수** | G=R일 때 B false→true 횟수 | 나눠 밟기(§1.2③). 0이면 한 번에 쭉 감 | 높음 |
| **후진 중 최장 연속 브레이크 해제** | G=R이고 `!B`인 구간 중 가장 긴 시간(초) | 너무 빠르거나 긴 후진의 대리 지표 [가설] | 중간 (경사에 따라 틀림) |
| **정지 조향 횟수** | `정지조향` 이벤트 수 | "천천히 움직이며 돌리기"(§1.2). MDPS 과부하, 편마모 | 높음 |
| **반대 방향 조향** | §5.4 규칙 발동 수 | DVSA "steering the wrong way" | 높음 |
| **끝까지 사용** | 각 회전 단계에서 `끝까지`에 도달했나 | 덜 돌리면 회전반경이 커진다 | 높음 |
| **마칠 때 바퀴 정렬** | P 순간 `|A|` | §1.3④ | 높음 |
| **단계별 시간** | 각 단계 진입부터 완료까지 | 어느 단계에서 막히는지 | 높음 |
| **자기 평가** | P단에서 탭: 선 안 / 비뚤 / 다시 함 | 앱은 칸을 볼 수 없다 | 사용자 보고 |
| (권한 열리면) 최대 후진 속도 | `PERF_VEHICLE_SPEED` 최솟값(음수) | 직접 측정 | — |

복기 문장은 하나만 보여준다(지난 시도와 가장 크게 달라진 지표). 예: "전후진 4번 → 2번".

### 5.4 실시간 "후진 핸들 방향 도움" 규칙

전제: 후진에서는 **앞바퀴가 향한 쪽으로 차 뒤가 간다**(§1.6, Georgia DDS "direction you want the rear to go"). 조향각 부호는 SDK에 정의돼 있다(왼쪽 음수).

1. **R에 처음 들어갈 때 한 번만**(세션당 1회): "뒤가 갈 쪽으로 돌려요". 두 번째 연습부터는 생략한다.
2. **반대 방향 교정**: 목표 쪽 X가 정해진 단계(A3, C2, C4, D-2 D2)에서
   - 조건: `G=R`, `이동중`, `반대(X)`가 **0.7초 이상** 지속
   - 동작: "반대예요, {X}쪽" 1회
   - 그 뒤 2초 안에 고쳐지지 않으면 "멈추세요" 1회. 이후 그 단계에서는 더 말하지 않는다(최대 3회 규칙).
3. **정렬 단계 교정**: 목표가 가운데인 단계(A5, C3, D1류)에서
   - `이동중`이고 `|A| > 4°`가 1초 이상이면 "핸들 가운데로" 1회
4. **바퀴 정렬 확인음**: 정렬 단계(A4→A5, C3, C5, B3)에서 조향이 `|A| > 10°`였다가 `가운데`에 들어온 순간 "바퀴 정렬" 1회
   - 화면의 파란 중립선을 귀로 옮긴 것이다(§4.3).
5. **정지 조향**은 실시간으로 말하지 않는다(소음, 주의 분산). 복기에서만 센다.
6. 말하지 않는 경우
   - 차의 근접 경고음이 울리는 중일 때(받을 수 있으면)
   - RSPA가 동작 중일 때
   - 오디오 포커스를 잃었을 때. 이때는 포커스를 다시 얻어도 **밀린 교정을 재생하지 않는다**. 이미 지난 상황이다.

---

## 6. 사실과 추정 구분 요약

| 주장 | 상태 |
| --- | --- |
| 조향각 = 앞바퀴 각도(°), 왼쪽 음수, 범위는 capability로 받음 | 사실 [SDK][공식 AOSP] |
| Pleos 기어 API는 hide·deprecated, Google GEAR_SELECTION 권장 | 사실 [SDK] |
| GEAR_SELECTION은 normal 권한(CAR_POWERTRAIN) | 사실 [공식 AOSP] / Pleos에서 허용되는지는 미확인 |
| Pleos Vehicle SDK에 차속 없음 | 사실 [SDK grep] |
| PERF_VEHICLE_SPEED는 후진 시 음수, dangerous CAR_SPEED | 사실 [공식] / Pleos 허용 여부 미확인 |
| 갱신 주기 | 미확인 (Pleos 문서·소스에 없음) |
| 기어+브레이크로 이동 여부 추정 | 가설 |
| 앞바퀴 최대각 약 34°, 가운데 ±1.5° | 가설 (아이오닉 5 스펙으로 계산) |
| 후진 중 앱 음성이 줄어들 수 있음 | 가설 (설정 존재는 공식) |
| 단계 경계 = 운전자 정지 | 설계 선택 |

---

## 7. 실차 확인 목록

1. **음성이 묻히는가**: R 기어와 후방 카메라가 켜진 상태에서 Pleos TTS(ON_DEVICE)가 들리는지, 볼륨이 줄어드는지 확인한다. 이때 "Parking Safety Priority"를 켜고 끈 두 경우를 비교한다. 오디오 포커스 컨텍스트(VEHICLE_STATUS, ANNOUNCEMENT 등) 중 어느 것이 덕킹되지 않는지 본다.
2. **기어 받기**: `CarPropertyManager`의 `GEAR_SELECTION`을 `android.car.permission.CAR_POWERTRAIN`으로 읽을 수 있는지 확인한다. 안 되면 deprecated Pleos `Gear.registerGearSelection`이 동작하는지 본다.
3. **조향각**
   - capability의 min/max 값
   - 실제 끝까지 돌렸을 때 값
   - 핸들을 똑바로 했을 때 영점 오차
   - 갱신 주기(정지 상태에서 빠르게 돌렸을 때 이벤트 간격)
   - 부호가 문서와 같은지(왼쪽 음수)
4. **브레이크 이벤트 주기와 지연**: 밟고 뗄 때 콜백이 오는 시간.
5. **속도 대체**
   - `CAR_SPEED` 권한 요청이 Pleos에서 허용되는지(`PERF_VEHICLE_SPEED`, `WHEEL_TICK`)
   - `registerTripCurrentDrivingDistance`의 해상도와 주기
   - R 기어에서 정지와 크리프 때 `CarUxRestrictions`가 달라지는지
6. **크리프 가정**: 평지, 약한 오르막, 지하주차장 경사로에서 브레이크를 떼면 실제로 움직이는지. 전기차는 크리프 설정(i-PEDAL, 크리프 끔)에 따라 브레이크를 떼도 서 있을 수 있다.
7. **문 위치 값**: `CAR_DOORS` 권한을 추가하고 `onPositionUpdated(Int)`의 값 의미를 확인한다.
8. **화면**: R 기어에서 앱 창이 후방 카메라 위나 옆에 남는지, 상태 표시가 가능한지.
9. **RSPA와 근접 경고 상태**를 Connect SDK로 읽을 수 있는지(Platform SDK `auto-parking-state` 등).
10. **차종 기준점**: 연습 차량에서 어깨·B필러·미러 기준이 1–1.5m 간격에서 실제로 맞는지 강사와 함께 확인한다. 기준이 다르면 문장의 기준점만 바꾼다.

---

## 출처 (확인 2026-12-01)

SDK·코드 [SDK]
- `docs/pleos-sdk/src/vehicle/ai/pleos/playground/vehicle/api/SteeringWheel.kt`, `listener/SteeringWheelAngleListener.kt`, `api/implement/SteeringWheelImpl.kt`
- `api/Gear.kt`, `constant/control/VehicleGear.kt`, `api/implement/GearImpl.kt`
- `api/Brake.kt`, `api/Door.kt`, `listener/DoorPositionListener.kt`, `api/Odometer.kt`, `listener/DistanceDrivenListener.kt`
- `constant/PleosPermission.kt`, `callback/PropertyCallback.kt`, `service/VehicleServiceManager.kt`
- 앱: `tarang-android/app/src/main/java/com/taraang/app/vehicle/PleosSignalSource.kt`, `domain/signal/Signals.kt`, `app/src/main/AndroidManifest.xml`

[공식]
- [도로교통법 시행규칙 별표 24 (law.go.kr)](https://www.law.go.kr/LSW/flDownload.do?flSeq=168840619)
- [서울신문 2016-10-21 기능시험 T자 코스 부활](https://seoul.co.kr/news/society/2016/10/21/20161021010023)
- [DVSA DT1 1. Car driving test](https://www.gov.uk/guidance/guidance-for-driving-examiners-carrying-out-driving-tests-dt1/1-car-driving-test)
- [DVSA DT1 12. Finding and recording faults](https://www.gov.uk/guidance/guidance-for-driving-examiners-carrying-out-driving-tests-dt1/12-finding-and-recording-faults-on-the-digital-test-report)
- [DVSA DT1 11. Guide to assessment and marking](https://www.gov.uk/guidance/guidance-for-driving-examiners-carrying-out-driving-tests-dt1/11-guide-to-assessment-and-marking)
- [The Highway Code 159–203](https://www.gov.uk/guidance/the-highway-code/using-the-road-159-to-203)
- [DVSA Ready to Pass: manoeuvres](https://readytopass.campaign.gov.uk/driving-skills/manoeuvres)
- [California Driver's Handbook (parallel parking)](https://www.dmv.ca.gov/portal/handbook/california-driver-handbook/navigating-the-roads-cont1/)
- [New York DMV Ch.7 Parallel parking](https://dmv.ny.gov/about-dmv/chapter-7-parallel-parking)
- [Pennsylvania Driver's Manual: Parking](https://www.pa.gov/agencies/dmv/driver-services/pennsylvania-drivers-manual/online-drivers-manual/everyday-driving-skills/parking.html)
- [Georgia DDS driver manual (angle/perpendicular)](https://dds.georgia.gov/node/34941)
- [SGI low-speed skills](https://sgi.sk.ca/handbook/-/knowledge_base/drivers/low-speed-skills)
- [AOSP Car UX Restrictions](https://source.android.com/docs/automotive/driver_distraction/car_uxr)
- [AOSP Consume driving state](https://source.android.com/docs/automotive/driver_distraction/consume)
- [Android VehiclePropertyIds](https://developer.android.com/reference/android/car/VehiclePropertyIds)
- [Android CarPropertyManager](https://developer.android.com/reference/android/car/hardware/property/CarPropertyManager)
- [Android CarUxRestrictions](https://developer.android.com/reference/android/car/drivingstate/CarUxRestrictions)
- [AOSP Camera2 migration (EVS)](https://source.android.com/docs/automotive/camera/acs/camera2-migration)
- [Android car app quality](https://developer.android.com/docs/quality-guidelines/car-app-quality)
- [Pleos Driving Restriction Policy by Region](https://document.pleos.ai/en/docs/pleos-only/vehicle-app-planning-guide/driving-restiction-policy)
- [Pleos Design Considering Driving Safety](https://document.pleos.ai/en/docs/pleos-only/vehicle-app-planning-guide/driver-distraction-guideline)
- [Pleos Audio Focus Dev Guide](https://document.pleos.ai/en/docs/pleos-only/vehicle-app-developer-guide/audio-focus-development-guide/audio-focus-development)
- [Pleos TextToSpeech SDK](https://document.pleos.ai/en/docs/pleos-only/connect-sdk-pleos/TextToSpeech/intro)
- [Pleos Designing apps for driving](https://document.pleos.ai/en/docs/connect/guide/docs-design/Introduction/designing-apps-for-driving)
- [Pleos sitemap (AudioManager.setDrivingSafetyPriorityEnabled)](https://document.pleos.ai/sitemap.xml)
- [현대 매뉴얼 Parking Safety Priority](https://ownersmanual.hyundai.com/ivi/STD_GEN5W/AVNT/USA/English/002_Features_3.html)
- [현대 매뉴얼 후방 모니터 가이드라인 NX4a](https://ownersmanual.hyundai.com/full_webhelp/NX4a/2026/en_US/id0ccab24c3eb.html)
- [현대 매뉴얼 후진 시 미러 하향 CE1](https://ownersmanual.hyundai.com/full_webhelp/CE1/2024/ko_KR/id754c73d5e23.html)
- [현대 매뉴얼 MDPS MX5 (검색 요약)](https://ownersmanual.hyundai.com/full_webhelp/MX5/2026/ko_KR/idb0250f87d44.html)
- [현대 RSPA 매뉴얼 DN8](https://ownersmanual.hyundai.com/full_webhelp/DN8/2026/ko_KR/ide8a49083051.html)
- [Hyundai IONIQ 5 MY27 spec sheet (2.67 turns)](https://www.hyundai.com/content/dam/hyundai/au/en/models/ioniq5/docs/MY27_Specification_Sheet_IONIQ5_Electric.pdf)
- [NHTSA Visual-Manual Guidelines, 78 FR 24817](https://www.govinfo.gov/link/fr/78/24861)
- [NHTSA DOT HS 812 360 (archive)](https://web.archive.org/web/2023/https://www.nhtsa.gov/sites/nhtsa.gov/files/documents/812360_humanfactorsdesignguidance.pdf)
- [NHTSA 2014 FR (Phase 3 예고)](https://www.govinfo.gov/content/pkg/FR-2014-09-16/pdf/2014-21991.pdf)
- [IIHS park assist and backing crashes](https://iihs.org/news/detail/park-assist-helps-drivers-avoid-backing-crashes)
- [IEEE Access 2021 reverse parking study](https://doi.org/10.1109/access.2021.3091757)
- [보험개발원 주차사고 30.2% (뉴스토마토)](https://newstomato.com/ReadNews.aspx?no=727389)
- [보험개발원 자동차기술연구소 블랙박스 분석 (earticle)](https://www.earticle.net/Article/A467643)

[학원·업체]
- [GS칼텍스 킥스 주차 요령](https://www.kixxstory.com/life/32657)
- [Veygo reverse bay parking](https://veygo.com/learner-driver-insurance/guides/reverse-parking-into-bay)
- [Veygo parallel parking](https://www.veygo.com/learner-driver-insurance/guides/parallel-parking)
- [Drive Johnsons reverse bay parking](https://www.drivejohnsons.co.uk/learning-centre/how-to-drive-a-car/manoeuvres/reverse-bay-parking/)
- [삼성화재 교통안전문화연구소 페달 오조작 (SBS Biz)](https://biz.sbs.co.kr/amp/article/20000196495)
- [Volvo creep](https://volvocars.com/uk/support/car/v60/article/844bae67ce57e895c0a8b04a7050f94b-54203776596e4219c0a8b0977f452789-8664b2fa77a7e089c0a8296870d1a409)
- [헤이딜러 초보 주차](https://www.heydealer.com/blog/beginner-driver-parking-options-4-things)
- [주차의 달인 4 앱스토어](https://apps.apple.com/kr/app/dr-parking-4/id1021117809?l=en)

[언론]
- [GQ Korea 2026-05-08 주차 습관](https://www.gqkorea.co.kr/?p=376064)
- [카앤와이드 (다음)](https://v.daum.net/v/Ubz48WkLOP)
- [오토데일리 전면 주차](https://www.autodaily.co.kr/news/articleView.html?idxno=1644)
- [topictree 내륜차](https://topictree.co.kr/automobiles/news/car-scratch-prevention-narrow-cornering-guide/)

[커뮤니티]
- [drivebegin 초보 주차](https://www.drivebegin.com/guide/beginner-parking)
- [brunch 평행주차](https://brunch.co.kr/@241a534def2b4cf/1010)
- [IAM RoadSmart 설문 (검색 요약)](https://www.mynewsdesk.com/uk/iam-roadsmarts-media-centre/pressreleases/steering-clear-the-parking-challenges-drivers-would-rather-avoid-3475778)

열지 못한 곳
- readray.ai 강의 노트: 410
- thewiki.kr: 403
- AA·RAC 주차 가이드: 본문 없음 / 403
- ISO 15005·15006, ESoP 원문: 유료이거나 받지 못함
- Pleos 카메라 API 페이지: 404
