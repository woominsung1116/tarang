# 도로 시설 데이터 출처 (과속방지턱·횡단보도·단속카메라·주차장·안전표지·신호등 등)

수집: 2026-11-26. 공공데이터 원문은 `raw/<slug>/<YYYYMMDD>/`에 받은 그대로(gzip) 두고 `manifest.json`에 행 수·해시를 적는다. OSM에서 뽑은 것은 `osm/<layer>.json`이다(원문은 `data/south-korea-latest.osm.pbf`, Geofabrik 2026-10-20).
산출 레이어는 `data/facilities_korea/<이름>.json`(전국, WGS84), 읽는 모듈은 `tarang_course/facilities.py`. **엔진·응답에는 아직 연결하지 않았다.**
회전 규칙(`data/turn_restrictions_korea.json`)과 표준노드링크 전국 결합은 `data/public/roadnet/PROVENANCE.md`에 있다.

이 폴더와 `data/facilities_korea/`는 `PROVENANCE.md`만 git에 넣는다(레이어 합계 35MB, 원문 약 22MB).

## 다시 만들기 (course-engine/ 에서)

```sh
uv run --with osmium python scripts/collect_osm_facilities.py          # OSM → osm/*.json (약 1분)
uv run python scripts/collect_facilities.py std                        # 포털 표준데이터 8종(키 없음)
uv run python scripts/collect_facilities.py files                      # 서울 신호등 CSV(키 없음)
uv run python scripts/collect_facilities.py bumps --max-calls 1500     # 과속방지턱 OpenAPI(서비스키, 약 1,420회)
uv run python scripts/collect_facilities.py std-api                    # 표준데이터 OpenAPI 전체 행(서비스키, 2026-11-26에는 403)
uv run python scripts/collect_facilities.py zone-fclty --zones <관리번호 파일> --max-calls 160  # 보호구역 시설물(서비스키, 금정구 157회)
uv run --with pyproj python scripts/build_facility_layers.py           # → data/facilities_korea/*.json
uv run python scripts/measure_layer_samples.py                         # 표본 7곳 반경 1km 개수
```

서비스키는 환경변수 `TARAANG_DATA_GO_KR_KEY` 또는 `course-engine/.env`에서 읽는다. 키는 출력·저장하지 않는다.

## 원문

### OpenStreetMap (키 없음)

© OpenStreetMap contributors, ODbL 1.0. 파생 레이어도 ODbL 출처 표기가 필요하다.

| `osm/` 파일 | 태그 | 행 | 그중 자동차 도로 위 |
| --- | --- | --- | --- |
| `speed_bumps` | `traffic_calming=*` 노드·way(way는 중점). hump 5,213 · rumble_strip 833 · bump 823 · table 656 · cushion 209 … | 7,893 | 6,011 |
| `crossings` | `highway=crossing` 노드. 신호 있음 14,988 · 없음 46,302 · 모름 17,465 | 78,755 | 59,927 |
| `stop_give_way` | `highway=stop` 422 · `give_way` 409 | 831 | 740 |
| `speed_cameras` | `highway=speed_camera` | 737 | 658 |
| `barriers` | `barrier=gate` 5,413 · `lift_gate` 1,826 | 7,239 | 679 |
| `parking` | `amenity=parking`(노드·닫힌 way·멀티폴리곤 중심점) 52,563 · `parking_entrance` 7,153 | 59,716 | — |
| `roundabouts` | `junction=roundabout|circular` 자동차 도로 way를 이어진 것끼리 묶은 중심·반지름 2,042 · `mini_roundabout` 165 | 2,207 | — |
| `schools` | `amenity=school` 13,825 · `kindergarten` 3,669(중심점) | 17,494 | — |
| `restrictions` | `type=restriction` 관계(28,017개 중 24,065개) | 24,065 | — |

"자동차 도로 위"는 그 노드가 GraphHopper가 쓰는 등급(`motorway`–`residential`·`living_street`와 `_link`)의 way에 속한다는 뜻이다(`road` 필드 → 레이어의 `carRoad`). 보행로·`service` 길 위의 방지턱·횡단보도가 20–25% 있다.
일방통행은 따로 뽑지 않았다: 도로 타일(`data/roads_korea*/`)의 way마다 `oneway`가 이미 있다.

### 공공데이터포털 표준데이터 (키 없음, 포털 "파일 다운로드" 공개 엔드포인트)

`scripts/collect_zones.py`와 같은 방식(`/download/columList.json`, `/download/standard.json`). 포털 표기 이용허락범위 "제한 없음". 출처 표시는 "공공데이터포털(data.go.kr), <데이터명>".
**이 엔드포인트는 5만 행까지만 준다.** 5만에서 잘린 데이터셋은 `manifest.json`에 `truncated: true`다. 전체 행은 같은 데이터의 OpenAPI(서비스키)로 받아야 한다.

| slug | 데이터 | 받은 행 | 잘림 | 기준일(행의 데이터기준일자 연도) | 범위 |
| --- | --- | --- | --- | --- | --- |
| `cameras` | 전국무인교통단속카메라표준데이터 [15028200](https://www.data.go.kr/data/15028200/standard.do) | 44,650 | 아니오(전체) | 2026 42,123 · 2025 1,930 · 2022 506 | 17개 시도 |
| `parking` | 전국주차장정보표준데이터 [15012896](https://www.data.go.kr/data/15012896/standard.do) | 19,012(좌표 유효 18,261) | 아니오 | 2026 전부 | 252개 기관. 노외 12,591 · 노상 4,720 · 부설 950 |
| `safety_signs` | 전국도로안전표지표준데이터 [15028194](https://www.data.go.kr/data/15028194/standard.do) | 50,000 | **예** | 2026 전부 | **25개 기관뿐**: 김해 13,245 · 아산 11,201 · 동해 5,554 · 양주 5,343 · 하남 4,608 · 의정부 3,894 · 인천 남동구 3,024 … |
| `traffic_lights` | 전국신호등표준데이터 [15028198](https://www.data.go.kr/data/15028198/standard.do) | 50,000 | **예** | 2026 48,664 | 57개 기관. 경기 25,808 · 경북 6,447 · 전북 5,978 · 서울 1,239 · **부산 0** |
| `crosswalks` | 전국횡단보도표준데이터 [15028201](https://www.data.go.kr/data/15028201/standard.do) | 50,000 | **예** | 2026 45,459 · 2023 3,102 | 55개 기관. **부산 0** |
| `oneway_roads` | 전국일방통행도로표준데이터 [15028199](https://www.data.go.kr/data/15028199/standard.do) | 2,581 | 아니오 | — | 서울 851 · 경기 621 … |
| `bus_lanes` | 전국버스전용차로정보표준데이터 [15028197](https://www.data.go.kr/data/15028197/standard.do) | 143 | 아니오 | — | 받아만 두었다(레이어 없음. 서울 1행) |
| `pedestrian_priority_roads` | 전국보행자우선도로표준데이터 [15028202](https://www.data.go.kr/data/15028202/standard.do) | 248 | 아니오 | — | 받아만 두었다(레이어 없음) |

쓰지 않은 것: 전국과속방지턱표준데이터(15028195)는 19,411행이 모두 2019–2020 기준이라 받지 않았다. 아래 행정안전부 데이터가 본체다. 전국주정차금지구역표준데이터(15034542)는 좌표가 없다.

### 공공데이터포털 파일데이터 (키 없음)

| slug | 데이터 | 행 | 기준일 | 좌표 | 이용 조건 |
| --- | --- | --- | --- | --- | --- |
| `seoul_signals` | 서울특별시_신호등(T-GIS 보유) [15113147](https://www.data.go.kr/data/15113147/fileData.do), CSV(CP949) | 93,102 | 2026-11-10 | `X좌표`·`Y좌표` = EPSG:5186(중부원점 TM): 강남구 개포동 행이 북위 37.49°에 떨어지는 것으로 확인 | 공공누리 제1유형(출처표시) |

필드: 시군구명, 도로종류, 주소, X·Y좌표, 부착방식, 관리번호, 신호등종류(보행등 42,349 · 3색등 26,386 · 4색등 12,120 · 경보등류 약 7,600 · 차량보조등 3,929 …), 광원종류, 보행자작동신호기·음향신호기·잔여시간표시장치 유무. **신호등 한 개가 한 행**이고 교차로 단위가 아니다.

### 서비스키가 필요한 것

| 데이터 | 포털 | 2026-11-26 상태 |
| --- | --- | --- |
| 행정안전부_과속방지턱정보 조회서비스 | [15155087](https://www.data.go.kr/data/15155087/openapi.do), `apis.data.go.kr/1741000/speed_bump_info/info` | **받음.** 아래 |
| 표준데이터 OpenAPI: 안전표지 15028194 · 신호등 15028198 · 횡단보도 15028201 | `api.data.go.kr/openapi/tn_pubr_public_{road_safety_mark,traffic_light,crosswalk}_api` | 403 `SERVICE_KEY_IS_NOT_REGISTERED_ERROR`("등록되지 않은 서비스키"). 5만 행에서 잘린 포털 내려받기분만 썼다 |
| 경찰청_전국 보호구역 시설물 현황 | [15142023](https://www.data.go.kr/data/15142023/openapi.do), `apis.data.go.kr/1320000/safetyzonefcltyinfo/{polygonlist,linelist,pointlist}` | **받음(2026-12-01, 부산 금정구 49곳만).** 아래 |
| 경찰청_전국 보호구역정보 | [15118616](https://www.data.go.kr/data/15118616/openapi.do) | LINK형이라 호출 주소를 모른다 |

403은 활용신청 승인이 게이트웨이에 아직 반영되지 않았거나, 신청 때 고른 인증키가 `.env`의 키와 다를 때 난다. 키가 듣게 되면 `collect_facilities.py std-api`를 다시 돌리고 `build_facility_layers.py`를 다시 돌리면 된다(OpenAPI 전체 행을 끝까지 받은 데이터셋은 그쪽을 쓴다. 단 OpenAPI 응답의 필드 이름은 받아 보지 못했다: camelCase로 가정하고 대문자 코드로 바꾸게 해 두었으니 처음 받을 때 확인할 것).

**과속방지턱정보(행정안전부)**: 지자체가 등록한 과속방지턱. 응답 필드: 개방자치단체코드, 관리번호, 도로명, 시도·시군구명, 주소, 설치장소, 재료, 형태구분(원호형·사다리꼴 등), 높이·폭·연장, 도로유형구분, 규격여부, `WGS84_LAT`·`WGS84_LOT`, 보차분리여부, 연속형여부, 설치연도, 관리기관, 데이터기준일자, 최종수정시점. 포털 설명에는 "좌표계 EPSG:5174"라고 적혀 있지만 응답에는 WGS84 위경도 필드가 온다(파주시 행이 37.747, 126.806). 서버가 한 페이지를 100행으로 자른다(`numOfRows=1000`을 보내도 100행). `DAT_CRTR_YMD`에 "2525-12-23" 같은 오타 값이 있다.

- **2026-11-26에는 다 받지 못했다**: 전체 141,883행(1,419쪽) 중 1,043쪽 104,300행. 13:04부터 API 응답이 쪽당 30초 이상으로 느려지고 타임아웃이 났다(일 한도 10,000건 중 약 1,100건 사용). 빠진 쪽은 594–799, 1,249–1,419이고 어느 지역인지는 모른다(받은 분은 경기 33,523 · 서울 15,422 · 충남 11,441 · 경남 9,581 · 강원 6,189 · 인천 5,884 · 부산 3,100 …, 울산 258). 같은 날짜에 `collect_facilities.py bumps --max-calls 500`을 다시 돌리면 빠진 쪽만 이어받고, 다 받으면 `manifest.json`이 생긴다. 레이어의 `stats.moisPartial`에 받은 쪽 수가 남는다.
- **좌표가 턱 위치가 아니라 주소(필지) 대표점인 행이 많다.** 받은 104,300행 가운데 49,300행이 다른 행과 좌표가 완전히 같다(수원시 수일로 한 필지에 28행, 한 좌표에 최대 1,903행). 레이어에서는 같은 좌표의 행을 한 점으로 묶어 `count`(행 수)와 `approx: true`를 붙이고, 10행 이상 몰린 좌표(8,906행)는 위치를 모르는 것으로 보고 버린다. 좌표가 혼자인 행도 주소 지오코딩일 수 있다(가릴 방법이 없다). OSM 과속방지턱 6,997개 중 15m 안에 공공 점이 있는 것은 834개뿐이다: 두 출처가 서로 다른 턱을 담고 있거나 공공 좌표가 15m 넘게 어긋나 있다는 뜻이다.

**보호구역 시설물 현황(경찰청)**: 보호구역마다 시설 정비 사업 도면(CAD)의 도형을 한 행씩 준다. 파라미터는 보호구역관리번호 `ptznMngNo`(필수). 개발계정 하루 300회.

- **받은 범위**: 부산 금정구 보호구역 49곳(관리번호는 `data/public/zones/raw/police_zone_list/20261201/26410_p001.json.gz`의 `ptznMngNo`) × 3종, 호출 157회, 47,855행 → `raw/zone_facilities/20261201/<관리번호>_<종류>_p<쪽>.json.gz`, `manifest.json`. 다른 지역은 받지 않았다.
- **한 쪽은 `numOfRows` 1,000행까지다.** 3곳이 넘었다: 공덕초 `polygonlist` 8,374행(9쪽), 장전초 `linelist` 1,585행 · `pointlist` 1,322행(2쪽씩). `zone-fclty`는 `totalCount`까지 쪽을 넘긴다.
- **0건**: body 없이 `resultCode` `ERR_03`, `resultMsg` "조회된 데이터가 없습니다. : 0건"(24회). 3종 모두 0건인 곳이 8곳이다(유치원 4 · 어린이집 1 · 부곡초 · 노인시설 2). 0건 응답도 원문으로 저장한다. 그 밖의 결과 코드는 저장하지 않고 멈춘다.
- **필드**: `ptznMngNo`, `pjtNo`(관리번호 + 사업연도 4자리 + 일련번호: 2025년 34,236 · 2024년 12,837 · 2026년 782행), `hndleId`(CAD 핸들), `lyrNm`(CAD 계층), `lineKndNm`, `enttyKndNm`(LWPOLYLINE · INSERT · TEXT · HATCH · SOLID · LINE · CIRCLE · POLYLINE · MTEXT), `blckNm`, `colrChcVl`, `tpclrColrVl`, `fturGeomVl`(WKT: `polygonlist` MULTIPOLYGON · LINESTRING, `linelist` LINESTRING, `pointlist` POINT), `ptznFcltySeCd`(계층 번호_세부 코드, 예 `301_224(30)`), `ptznFcltySttsCd`, `aprvDt`, `frstRegDt`, `lastMdfcnDt`(모두 2026). 문자·블록 도형에는 `scrnExpsrCn`(글자), `rttAng`(회전), `wdthSzRt`가 더 붙는다.
- **좌표계는 EPSG:5186**(중부원점 GRS80, 가산 Y 600,000): 도형 첫 꼭짓점이 금정구 경계(`data/public/zones/boundary_geumjeong.geojson`) 안에 드는 비율이 5186 47,425/47,855, 5181 0, 5187 15. 경계 밖 430행 가운데 414행은 서명초·서명초병설유치원의 같은 도면(경계에서 최대 436m), 나머지 16행은 경계선에 걸친 도형이다. 경계가 있는 44곳에서 각 행을 그 구역의 보호구역 경계(목록 API, EPSG:5181)와 맞춰 보면 65%가 경계 안, 90%가 23m 안이다. 금정구 OSM 횡단보도와 비교하면 평행이동 ±400m 격자 탐색에서 이동 0이 가장 잘 맞는다(체계적 어긋남 없음).
- **`ptznFcltySttsCd`**: 계층 이름과 맞춰 보면 01 = 현황(43,495), 02 = 제거·철거(1,462), 03 = 개선(2,898)이다. 다만 `0xx_보호구역 영역` 계층 26행도 02다. 코드 정의서와는 대조하지 못했다.
- **계층(`lyrNm`) 상위 행 수**: 405 노면표시 현황_기타 9,099 · 404 고원식횡단보도 9,071 · 301 안전표지 현황 8,302 · 403 횡단보도 5,925 · 201 신호기 4,824 · 401 주차금지(점선단선복선) 2,750 · 601 기타시설물 1,652 · 415 노면표시 제거_기타 1,087 · 425 노면표시 개선_기타 1,046 · 321 안전표지 개선 603 · 505 도로부속물 기타 451 · 423 횡단보도 개선 400 · 221 신호기 개선 355 · 503 방호울타리 350 · 101 CCTV 280 · 502 미끄럼방지포장 248 · 501 과속방지턱 184 · 504 무단횡단금지시설 82 · 202 경보등 40. 계층 번호의 십의 자리가 0이면 현황, 1이면 제거, 2면 개선이다.
- **한 행은 시설 하나가 아니라 도형 하나다.** 시설 하나가 여러 행이다(신호기는 LINE·TEXT·CIRCLE·HATCH 기호 묶음, 고원식횡단보도는 빗금 LINE: 공덕초 한 도면에 4,000여 행). 유치원과 이웃 학교가 한 도면을 같이 쓰는 6쌍(구서초·동래초·금사초·서명초·청룡초·금샘초와 각 유치원)은 같은 도형이 두 관리번호로 온다. 같은 계층·같은 도형을 한 번만 세면 40,301행이다. 이 40,301행에서 5m 안 도형을 한 묶음으로 세면 횡단보도 316 · 신호기 252 · CCTV 175 · 과속방지턱 138(묶음당 도형 1개) · 고원식횡단보도 38 묶음이다(시설 수 추정. 붙어 있는 시설은 한 묶음이 된다).
- 원문은 받기만 했다. 레이어와 서버 연결은 아직 없다.

## 레이어 `data/facilities_korea/`

형식은 모두 `{"generated", "layer", "description", "attribution", "stats", "fields": [...], "rows": [[...]]}`. 건수·출처별 집계는 각 파일의 `stats`가 기준이다.

| 레이어 | 내용 | 필드 |
| --- | --- | --- |
| `speed_bumps` | OSM 턱 종류(hump·bump·table·cushion·yes·mini_bumps) 6,997 + 행정안전부 과속방지턱 70,497점(받은 104,300행을 좌표별로 묶은 것). 15m 안에 겹치면 OSM 좌표 한 점으로. 71,122점 | `sources`(osm, mois), `kind`, `carRoad`, `continuous`(연속형), `count`(그 좌표의 행 수), `approx`(주소 대표점 좌표) |
| `crossings` | OSM 횡단보도 + 표준데이터. 15m 안 겹침 18,731건은 한 점 | `sources`, `signals`(보행 신호 유무, null = 모름), `raised`(고원식), `carRoad` |
| `cameras` | 표준데이터 44,649 + 50m 안에 공공 카메라가 없는 OSM 288 | `kind`(단속구분 코드), `speedLimitKmh`(null = 속도 단속 아님), `zone`(보호구역구분 코드), `sectionLengthM`, `direction`(도로노선방향 코드), `place`(설치장소) |
| `parking` | 표준데이터 18,261 + OSM 59,716(합치지 않았다: 좌표가 대표점이라 겹침 판정이 어렵다) | `kind`(노외·노상·부설 / OSM parking 값·entrance), `operator`(공영·민영), `capacity`, `name`, `access`, `public` |
| `signs` | 표준데이터 49,911 | `signNo`(안전표지종별일련번호), `speedLimitKmh`, `desc`, `agency` |
| `public_signals` | 표준데이터 50,000 + 서울 93,102 | `kind`, `leftArrow`, `order`(신호등화순서), `flashing`(점멸 운영), `agency` |
| `oneway_roads` | 표준데이터 2,580 구간 | 시작점 `lat`·`lon`, `endLat`·`endLon`, `name`, `lanes`, `widthM`, `lengthM` |
| `stop_give_way`, `barriers`, `roundabouts`, `schools` | OSM 그대로 | 위 OSM 표 |

- `carRoad`: OSM 점은 true/false, 공공데이터 점은 null(모름). `facilities.summarize_route`는 false만 뺀다.
- `parking.public`: 표준데이터의 노외·부설은 true, 노상(길가 주차면)은 false. OSM은 `access`가 yes·customers·permissive면 true, private·no 등이면 false, 태그가 없으면 null(OSM 주차장의 93%).
- `signs.signNo`(도로교통법 시행규칙 별표 6 번호): **329 비보호 좌회전 1,040** · 214 좌회전금지 432 · 216 유턴금지 81 · 311 유턴 800 · 224 최고속도제한 4,708 · 129 과속방지턱 2,508 · 132·322 횡단보도 4,485 · 324 어린이보호 994 · 227 일시정지 226 · 228 양보 423 · 211 진입금지 153 · 304 회전교차로 124 · 326–328 일방통행 234.
- `public_signals.leftArrow`: 표준데이터는 `신호등화순서`에 "화살표"가 있으면 true. 서울은 신호등종류가 4색등이면 true(화살표 등화가 있는 차량등), 3색·2색 차량등이면 false, 보행등·경보등은 null. 그 교차로에 좌회전 신호가 있는지는 같은 교차로의 신호등을 모아 봐야 한다(이 레이어는 신호등 단위다).

## 한계

1. **레이어에 없다고 그 시설이 없는 것이 아니다.** 지역마다 채움이 크게 다르다(아래 표본). 코칭 문장은 "있는 것을 알린다"까지만 하고 "없음 확인"으로 말하면 안 된다.
2. 안전표지·신호등·횡단보도 표준데이터는 5만 행에서 잘렸고, 원래도 제출한 지자체만 있다. 부산은 신호등·횡단보도가 0행, 안전표지는 25개 기관뿐이다.
3. 코드 값의 뜻을 표준 정의서와 대조하지 못했다: 카메라 `kind`(1·2·3·4·99), `zone`(1·2·99), `direction`, 신호등 `kind`(1–7·99). 분포로 본 추정은 카메라 `kind` 4가 주정차 단속(제한속도 0이 대부분)이라는 정도다. 그래서 속도 예고에는 `speedLimitKmh`가 있는 카메라만 쓴다(34,560대).
4. 카메라·표지·과속방지턱(공공) 좌표는 길 가운데가 아니라 지주·길가 위치이거나 주소 지오코딩일 수 있다. 어느 방향 차로의 시설인지 모른다: 경로에서 30m 안이면 반대 차로 카메라도 잡힌다.
5. 공공 과속방지턱은 위치 정밀도가 낮다(위 "좌표가 주소 대표점"). `approx`인 점(15,711)은 `facilities.summarize_route`가 코스 요약에서 뺀다. 실제 도로 위 어디인지(자동차 도로인지 단지 안 길인지)도 가리지 않았다(`carRoad` null). 과속방지턱 앞 감속 안내는 OSM 점과 `approx`가 아닌 공공 점에만, 그것도 시험 주행으로 위치를 확인한 지역부터 쓰는 편이 안전하다.
6. OSM 횡단보도 `signals`가 null인 것(17,465)은 신호 유무를 모른다. "신호 없는 횡단보도"는 false인 것만이다.
7. 주차장 좌표는 대표점이지 출입구가 아니다. OSM `parking_entrance`는 7,153개뿐이다.
8. 회전교차로는 OSM에 그려진 것만(2,042)이고, 전국 통합 공공데이터는 없다.
