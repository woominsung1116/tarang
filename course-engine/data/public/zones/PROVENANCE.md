# 보호구역·사고다발지역 데이터 출처

수집: 2026-10-22, `scripts/collect_zones.py download`. 원문은 `raw/<slug>/<YYYYMMDD>/`에 그대로(gzip) 두고 다시 쓰지 않는다. `manifest.json`의 `contentHash`는 원문 바이트, `canonicalHash`는 행 순서와 무관한 내용 해시다. 다음 수집에서 `canonicalHash`가 같으면 내용 변경 없음.

## 원문

세 데이터 모두 공공데이터포털 표준데이터다. 로그인·서비스키 없이 상세 페이지의 "파일 다운로드" 버튼과 같은 공개 엔드포인트(`/download/columList.json`, `/download/standard.json`)로 받았다. 포털 표기 이용허락범위는 **"제한 없음"**, 비용 무료다. 공공누리 유형 번호는 해당 페이지에 따로 적혀 있지 않다. 출처 표시는 "공공데이터포털(data.go.kr), <데이터명>"으로 한다.

| slug | 데이터 | 제공 | 포털 수정일 / 갱신주기 | 전국 행 | 부산 행 | 좌표 |
| --- | --- | --- | --- | --- | --- | --- |
| `child_zones` | 전국어린이보호구역표준데이터 [15012891](https://www.data.go.kr/data/15012891/standard.do) | 지방자치단체 227곳 병합(소관 경찰청·교육부) | 2026-09-22 / 반기 | 14,640 | 797 | 위경도(WGS84) 점 |
| `accident_hotspots` | 전국교통사고다발지역표준데이터 [15029185](https://www.data.go.kr/data/15029185/standard.do) | 한국도로교통공단(TAAS), 소관 경찰청 | 2025-09-25 / 연간 | 12,780 | 950 | 위경도 점 + 폴리곤(EPSG:5179) |
| `elderly_zones` | 전국노인장애인보호구역표준데이터 [15034532](https://www.data.go.kr/data/15034532/standard.do) | 지방자치단체 180곳 병합 | 2026-06-16 / 반기 | 4,184 | 58 | 위경도(WGS84) 점 |

필드:
- `child_zones`: 시설종류, 대상시설명, 도로명/지번주소, 위도, 경도, 관리기관명, 관할경찰서명, CCTV 설치여부·대수, 어린이보호구역지정여부(+수정일), 보호구역도로폭, 데이터기준일자, 제공기관코드·명. **제한속도·운영시간·구역 범위 필드 없음.**
- `accident_hotspots`: 사고지역관리번호, 사고연도, 사고유형구분, 위치코드, 시도시군구, 사고지역위치명, 사고건수, 사상자·사망자·중상자·경상자·부상신고자수, 위도, 경도, 사고다발지역폴리곤정보, 데이터기준일자.
- `elderly_zones`: 장소유형코드, 대상시설명, 시도명, 시군구명·코드, 주소, 위도, 경도, **제한속도**, 관리기관, 관할경찰서, CCTV, 보호구역도로폭, 데이터기준일자.

금정구 경계: OpenStreetMap relation [4064527](https://www.openstreetmap.org/relation/4064527) (금정구), ODbL, `data/south-korea-latest.osm.pbf`(Geofabrik)에서 추출. 다른 OSM 파일은 `ZONES_OSM`로 지정한다(OSM API `/api/0.6/relation/4064527/full`로 받은 것과 형상이 같음을 확인).

## 산출물 (모두 WGS84, EPSG:4326)

| 파일 | 부산 | 금정구 | 형상 |
| --- | --- | --- | --- |
| `busan_school_zones.geojson` / `geumjeong_school_zones.geojson` | 793 | 51 | 시설 좌표 중심 300m 원(`geometrySource: "buffer"`) |
| `busan_accident_hotspots.geojson` / `geumjeong_accident_hotspots.geojson` | 950 | 92 | 원문 폴리곤(`"dataset_polygon"`), 950건 모두 |
| `busan_elderly_zones.geojson` / `geumjeong_elderly_zones.geojson` | 58 | 1 | 시설 좌표 중심 300m 원 |
| `graphhopper_areas_geumjeong.json` | | 3개 id, 11KB | 종류별 union → 15m 단순화 |
| `boundary_geumjeong.geojson`, `build_report.json` | | | 경계, 건수·제외 사유 |

- 부산 선택: 주소·제공기관명이 "부산광역시"로 시작하고 좌표가 부산 범위 안인 행. 어린이보호구역은 좌표 범위 밖 2건, 같은 시설 중복행 2건을 뺐다.
- 금정구 파일: 금정구 경계와 **겹치는** 피처를 자르지 않고 통째로 담는다. 이웃 구 시설의 원이 경계를 넘어오는 경우가 포함된다(금정구 기관이 관리하는 어린이보호구역 44곳은 모두 경계 안 좌표).
- 어린이보호구역 `speedLimitKmh: 30`은 원문 값이 아니라 법정 기본값 가정이다(`speedLimitSource: "assumed_legal_default"`). `hours`는 원문에 없어 `null`.
- 사고다발지역 `id`는 `사고지역관리번호_해시(연도·유형·위치코드)`. 관리번호만으로는 유형 간 중복된다.
- GraphHopper 파일: id `school_zones`, `accident_hotspots`, `elderly_zones` → custom model에서 `in_school_zones` 등으로 쓴다. `accident_hotspots`에는 2020년 이후만 넣었다(`HOTSPOT_MIN_YEAR`). 로컬 GraphHopper 12.0에서 MultiPolygon 영역이 그대로 받아들여지는 것을 확인했다.

## 주의

1. **사고다발지역은 보행자·자전거 사고 다발지다.** 유형은 보행노인(부산 706), 자전거(119), 보행어린이(73), 스쿨존어린이(52) 4가지뿐이다. 차대차·법규위반 같은 운전자 관점의 다발지역은 이 표준데이터에 없다. 원은 반경 약 200m(대부분)·100m·300m다.
2. 사고다발지역은 2012~2024년 누적이다. 오래된 해의 지점은 도로가 바뀌었을 수 있다.
3. 보호구역 300m 원은 실제 구역보다 넓다. 실제 구역은 시설 주변 도로 구간이다. 부산대 앞(35.2310, 129.0840)에서 `in_school_zones`를 `multiply_by: "0"`으로 막으면 3km 순환 코스가 6개 seed 모두 "Connection between locations not found"로 실패한다. 150m로 줄이면(`ZONES_BUFFER_M=150`) 6/6 생성된다. 1~2단계 회피는 `multiply_by` 0.01~0.05 같은 감점 방식을 쓰거나 반경을 줄여야 한다. 사고다발지역만 막을 때는 300m 설정에서도 6/6 생성된다.
4. 노인·장애인보호구역은 부산 16개 구·군 중 11곳만 제출했다. 금정구 기관 제출분은 없고 금정구 파일의 1건은 이웃 구 시설이다.
5. 어린이보호구역 지정여부 필드는 부산 797행 중 37행만 "Y"이고 나머지는 비어 있다. 빈 값은 지정된 것으로 본다.

## 서비스키가 필요한 추가 소스 (사람이 할 일)

- **도로교통공단 TAAS 오픈API** (opendata.koroad.or.kr): 운전자 관점 다발지역이 여기 있다. 지자체별·법규위반별·결빙·이륜차·보행자·음주운전·화물차·연휴기간 교통사고 다발지역, 링크기반 교통사고 위험지역, 세부링크 도로위험지수. 절차: 사이트 회원가입 → 로그인 → "API 인증키 발급" 신청 → 받은 키를 `.env`의 `TAAS_API_KEY`처럼 커밋하지 않는 곳에 둔다. 이용조건은 키 발급 화면에서 확인할 것(미확인).
- **부산광역시_교통사고 다발지역 정보** OpenAPI [15164340](https://www.data.go.kr/data/15164340/openapi.do): 이용허락범위 제한 없음, 개발·운영 자동승인, 개발계정 1,000건/일. 절차: data.go.kr 로그인 → "활용신청" → 마이페이지의 일반 인증키(Decoding) 확인. 응답 필드(폴리곤 여부)는 키 발급 후 확인해야 한다.
- 실제 보호구역 경계는 경찰청 데이터에 있다(아래 "실제 경계"). 탄력 운영시간은 여전히 찾지 못했다. 경기도 광주시처럼 보호구역 경계 공간정보를 따로 공개한 지자체 사례도 있다(15120717).

## 코스 서버에서 쓰는 방식 (`tarang_course/zones.py`)

- 읽는 파일: `busan_school_zones.geojson`, `busan_elderly_zones.geojson`(시설 좌표 `lat`·`lon`과 `speedLimitKmh`만), `busan_accident_hotspots.geojson`(폴리곤, `year ≥ 2020`인 294곳). 300m 원 도형은 쓰지 않고 시설 좌표에서 반경을 다시 그린다. `graphhopper_areas_geumjeong.json`은 금정구 확인용이고 서버는 쓰지 않는다.
- 반경: 기본 150m(`TARAANG_SCHOOL_ZONE_BUFFER_M`). 위 주의 3의 측정(300m 차단 시 부산대 앞 순환 실패) 때문이다.
- 요청마다 출발지에서 목표 거리 0.75배 안의 구역만 모아 종류별로 합치고 10m로 단순화해 custom model `areas`(`school_zones`, `elderly_zones`, `accident_hotspots`)로 보낸다. 단계별 배수는 엔진 README 3장.
- 경로가 어린이보호구역 원에 들어가는 지점을 코스의 `SCHOOL_ZONE` 지점으로 표시한다(`confidence: "ESTIMATED"`). 제한속도는 30 가정값이다.
- 출처 표시: 응답 `dataNotes`에 "보호구역·사고다발지역: 공공데이터포털(data.go.kr) 전국어린이보호구역·노인장애인보호구역·교통사고다발지역 표준데이터".


## 한국 전체 `korea_*.geojson` (2026-11-24)

- 같은 원문(`raw/*/20261022`, 전국 표준데이터 3종)을 `scripts/collect_zones.py build --region korea`로 가공한다. 부산 파일과 규칙이 같고 주소(시·도 이름) 필터만 없다. 좌표가 한국 범위(경도 124–132, 위도 33–39) 밖인 행은 버린다(이번 원문에서는 0행).
- 결과: 어린이보호구역 14,611곳(지정 해제 1·중복 28행 제외), 노인·장애인보호구역 4,179곳(중복 5행 제외), 사고다발지역 12,780곳(서버는 2020년 이후 3,406곳만 쓴다). 크기 20MB / 5.7MB / 29MB라 git에 넣지 않는다. 집계는 `build_report_korea.json`.
- 금정구 GraphHopper areas 파일(`graphhopper_areas_geumjeong.json`)은 부산 빌드에서만 만든다. 서버는 요청마다 출발지 근처 구역만 모아 custom_model을 만든다(`zones.ZoneLayer`, 위경도 사각형으로 먼저 거른다). 강남역 1–3단계 본문 13–44KB, 만드는 데 3–9ms.


## 실제 경계 (2026-12-01 받음)

"실제 구간 데이터가 없다"는 위 서술은 틀렸다. 경찰청이 보호구역 영역 폴리곤을 공개하고, 서버는 그중 **전국 보호구역 현황**을 선택 레이어로 쓴다.

| 데이터 | 포털 | 받는 방법 | 상태 |
| --- | --- | --- | --- |
| 경찰청_전국 보호구역 현황 (**쓰는 것**) | [15142010](https://www.data.go.kr/data/15142010/openapi.do) | `GET https://apis.data.go.kr/1320000/safetyzonedtlinfo/getdtllist`. 시군구코드 `sggCd` 필수, 한 쪽 1,000행까지. 개발계정 300건/일, 심의승인 | 2026-12-01 키 승인 확인, 전국 수집 |
| 경찰청_전국 보호구역 시설물 현황 | [15142023](https://www.data.go.kr/data/15142023/openapi.do) | `apis.data.go.kr/1320000/safetyzonefcltyinfo/{pointlist,linelist,polygonlist}`, 보호구역관리번호 `ptznMngNo` 필수(구역 하나에 3회) | 2026-12-01 같은 키로 응답하는 것을 확인. 부산 금정구 49곳만 받아 시설 레이어(과속방지턱·횡단보도)에 쓴다(`data/public/facilities/PROVENANCE.md`). 구역 경계에는 쓰지 않는다 |
| 경찰청_전국 보호구역정보 | [15118616](https://www.data.go.kr/data/15118616/openapi.do) | LINK형. 도시교통정보센터로 연결되는데 그 서비스는 2025-01-06 이후 갱신이 멈췄고 15142010으로 안내한다 | 쓰지 않는다 |

15142010 응답 필드: `ptznMngNo`(보호구역관리번호), `pjtNo`, `trgtFcltNm`(대상 시설 이름), `fcltTypeCd`(1 어린이·2 노인·3 장애인), `fcltDtlTypeCd`, `useYn`, `sggCd`, `emdongCd`, `stdgCd`, `assignType`, `roadNmAddr`, `roadNmDaddr`, `lotnoAddr`, `lotnoDaddr`, `fturGeomVl`. 제한속도·운영시간 필드는 없다(산출물 `speedLimitKmh`는 전부 null, 서버는 30으로 본다).

좌표계: `fturGeomVl`은 WKT이고 좌표계는 응답에 없다. EPSG:5181(중부원점 TM)로 읽으면 표준데이터 시설 좌표와 맞는다(아래 대조). 시설물 현황(15142023)은 좌표계가 **EPSG:5186으로 다르다**(같은 구역의 y가 10만 m 차이). 두 원문을 섞을 때 조심한다.

받기·변환
- 받기: `uv run python scripts/collect_facilities.py zone-list`. 시군구 목록은 `sgg_codes.txt`(한 줄에 하나), 원문은 `raw/police_zone_list/<YYYYMMDD>/`에 그대로 둔다.
- 변환: `uv run --with pyproj python scripts/build_zone_boundaries.py` → `korea_zone_boundaries_v2.geojson`(FeatureCollection, 최상위 `taraangLayer`: `{name: "zone_boundaries", version: 2, builtFrom: {raw: 원문 날짜 폴더, rawSha256: 쪽 파일 해시, rawFiles, gitCommit}}`(머리 없는 옛 파일 `korea_zone_boundaries.geojson`은 v1 = 폴리곤만), Polygon/MultiPolygon (lon, lat), properties `zoneKind`(child|elderly|disabled)·`speedLimitKmh`·`zoneId`·`source`·`name`·`sggCd`·`address`(도로명, 없으면 지번 주소)·`memberNames`(이 경계를 같이 쓰는 시설 이름)·`facilityLat`·`facilityLon`(원문 시설 점, 없으면 null), 약 16MB, git 제외). 폴리곤 없는 행은 아래 "경계 없는 행"대로 나눈다.
- **건수의 기준은 `build_report_boundaries.json`이다.** 아래 숫자는 2026-12-01 수집분을 옮긴 것이고, 다시 받으면 그 파일이 맞다.

2026-12-01 수집 결과
- 시군구코드 296개 호출, 20,508행. 경계 폴리곤 있는 구역 15,542(어린이 10,975·노인 4,383·장애인 184), 폴리곤 없는 행 4,966(아래). 중복 관리번호 0.
- 좌표계 대조(EPSG:5181 가정): 표준데이터 시설과 이름·시도가 일치하는 6,704쌍, 거리 중앙 35.0m, p90 117.7m, 100m 안 85.4%(`crsCheck`). 경계와 시설 점은 같은 지점이 아니므로(경계는 시설 주변 도로) 이 거리는 좌표계가 맞는지만 말한다.
- 경계 없는 행 4,966(2026-12-01 재변환, `build_report_boundaries.json`): 원문 행의 대표 관리번호(`rprsPtznMngNo`)를 보면 4,072행은 경계가 있는 다른 구역을 대표로 둔 시설이다(병설유치원·같은 건물의 어린이집 등. 예: 재동초등학교병설유치원 → 재동초등학교 구역). 이 행들은 그 경계 Feature의 `memberNames`에 이름을 더한다(`dropped.sharesBoundary`, 이름이 붙은 경계 3,554곳). 나머지는 경계도 대표 경계도 없는 구역이다. 그중 표준데이터에 같은 시설이 있는 행은 버리고(`dropped.inStandardData`: 이름 열쇠가 맞고 500m 안, 150m보다 멀면 시군구도 맞을 때. 이름·시군구가 맞는 가장 가까운 시설까지 거리는 500m부터 거의 늘지 않는다: 첫 변환 기준 50m 안 380 · 150m 745 · 300m 769 · 500m 774 · 1km 777행), 나머지는 점 Feature(`geometrySource: "police_facility_point"`)로 같은 파일에 넣는다. 건수는 리포트의 `dropped.inStandardData`·`pointZones`·`pointZonesByKind`가 기준이다(이 문서에 옮겨 적지 않는다).
- 시설 점에서 2km 넘게 떨어진 폴리곤 조각은 버린다(`build_zone_boundaries.FRAGMENT_MAX_M`, 리포트 `dropped.farFragments`는 버린 조각 수): 원문에 다른 구역의 조각이 붙어 있는 행이 있다.
  - 왜 경계 파일에 넣나: 서버는 경계 레이어를 켰을 때만 이 파일을 읽는다. 표준데이터 구역 파일(`korea_school_zones.geojson`)에 넣으면 경계 레이어를 끈 서버의 응답까지 바뀐다. `read_boundaries`가 표시된 점을 `BoundaryLayer.facilities`로 읽고, `BoundedZoneLayer`가 표준데이터 시설과 똑같이 원 어림(진입·제한속도·회피 영역)에 넣는다. 옛 서버 코드는 점 Feature를 "폴리곤이 아닌 도형"으로 보고 뜨지 않으므로 파일과 코드를 함께 바꾼다.
  - 어린이 점 구역(첫 변환 때 살펴본 것): 강남구·도봉구·노원구에 많고 학원(강남최강학원·중계유투엠수학학원·토피아중등부학원)과 유치원·어린이집(소담어린이집 연제구·은로유치원 동작구·단양유치원 단양군)이 있다. 일부는 켜면 이웃 경계로 덮인다(서울관악초등학교병설유치원처럼 이름이 학교 경계와 맞거나 그 경계가 임자 없는 경계인 곳). 부산대 앞 5km 안에는 없다.
- 광주·전남은 2026년 '전남광주통합특별시'(시군구코드 12xxx)로 바뀌어 옛 코드(29xxx·46xxx)로는 0건(`ERR_03`)이다. 새 코드 27개로 1,733행을 받았다.
- 그 밖에 0건이던 16곳의 원인: 구가 있는 시의 상위 코드 11곳(수원 41110·성남 41130·안양 41170·안산 41270·고양 41280·용인 41460·청주 43110·천안 44130·포항 47110·창원 48120·전주 52110)은 데이터가 구 코드(예 41111·41113)에 실려 있어 빠진 것이 없다. 2026년 새로 생긴 화성시 4개 구(41591·41593·41595·41597)는 아직 옛 화성시 코드 41590(376행)에, 부천시 3개 구 중 41196은 옛 부천시 코드 41190(178행)에 실려 있다. 응답의 `sggCd`는 모두 요청 코드와 같았다.
- `sgg_codes.txt`는 위 상위 코드 11개와 옛 29·46 코드를 뺐다. 화성·부천 새 구 코드는 경찰청이 옮겨 실으면 받도록 남겼다.

코스 서버에서 쓰는 방식 (`tarang_course/zone_boundaries.py`, 선택 레이어 `TARAANG_ZONE_BOUNDARIES_FILE`, 기본 꺼짐)
- 켜면 구역 레이어와 한 묶음(`BoundedZoneLayer`)이 된다. 경로의 어린이보호구역 진입(`zone_entries`)과 구역 제한속도 구간(`school_limits`)을 같은 규칙으로 답한다. 진입은 `entries_with_fallback`이 답한다: 실제 경계 안으로 들어가는 지점은 `SCHOOL_ZONE` `confidence: "VERIFIED"`, 경계가 없는 시설은 지금처럼 150m 원 어림 `"ESTIMATED"`. 그 시설의 경계가 입력됐으면(`covered_facilities`, 기동 때 한 번) 그 시설의 원을 진입과 제한속도 구간 모두에서 버린다. 그 시설의 경계란 그 시설이 임자인 경계다(`boundary_owners`). 임자는 (1) 경계의 시설 이름(대표 이름 + `memberNames`)과 같은 시설이면서 경계에서 원 반경 + 200m(`COVERED_M`) 안인 시설과, 그와 같은 자리(10m, `SAME_SITE_M`: "유달초등학교"와 "유달병설유치원"처럼 한 좌표로 실린 시설)의 시설, (2) 이름 임자가 없으면 원문 시설 점(`facilityLat`·`facilityLon`)에서 150m(`FACILITY_MATCH_M`, 좌표 대조 p90 117.7m보다 조금 넓게) 안의 시설이다. 임자가 아니어도 시설 중심에서 원 반경 + 200m 안에 "임자 없는" 경계(어느 시설도 임자가 아닌 경계: 좌표가 어긋난 그 시설의 경계일 수 있다)가 있으면 덮였다. 다른 시설이 임자인 경계는 이웃 시설의 원을 지우지 않는다.
  - 같은 시설인지(`zones.same_facility`): 이름 열쇠(`zones.facility_name_keys`: NFKC·소문자, 공백·괄호 안 메모 제거, "/"·"+" 등으로 나누기, 끝의 구간 번호("-1구간")·병설(부설·부속) 유치원 떼기, 초등학교·초교·초등을 "초"로, 분교장을 분교로)가 같거나 한쪽이 다른 쪽의 끝과 같고(짧은 쪽 3자 이상: "서울재동초" ↔ "재동초"), 150m(`NAME_ONLY_M`)보다 떨어져 있으면 시군구(`zones.region_key`: 주소 둘째 낱말, "천안시 서북구"처럼 시 아래 구까지)도 맞아야 한다. 가까운 곳의 시군구는 보지 않는다: 이름이 맞는 13,591쌍 중 시군구가 어긋난 12쌍은 모두 95m 안이었고, 같은 도로명 주소를 표준데이터는 창원시 의창구, 경찰청은 성산구로 적는 식의 표기 차이였다.
  - 2026-12-01 파일로 어린이보호구역 표준데이터 시설 14,611곳 중 13,905곳이 덮였다(이름 대조 전 13,636곳, 거리만 보던 처음 규칙은 14,403곳). 이름 대조로 새로 덮인 시설은 433곳(원문 시설 점이 150m 넘게 어긋난 같은 학교, 대표 경계를 같이 쓰는 병설유치원 등), 덮이지 않게 된 시설은 164곳이다(경찰청 점 구역이 임자가 되어 임자 없는 경계가 줄어든 6곳 포함)(이웃 학교 경계의 시설 점 150m 안에 있던 다른 이름의 시설: 서울 성동구 솔유치원이 132m 옆 성모어린이집 경계에 덮이던 것 등). 여기에는 표준데이터가 같은 학교를 좌표만 다르게 두 번 실은 경우도 있다(김해 주촌초등학교: 경계에서 60m인 행은 덮이고, 1.4km 떨어진 다른 행은 이웃 어린이집 경계 옆에서 원 어림으로 남는다).
  - 경계와 원이 겹치는 곳의 제한속도는 둘 중 낮은 값이다(진입 제한속도도 같다).
- 파일에서 어린이보호구역(`child`) 폴리곤만 싣는다(노인·장애인보호구역 경계는 쓰지 않는다). 제한속도가 10–120 밖이면 모름(30으로 본다). 폴리곤이 아닌 도형이 있거나 어린이보호구역 폴리곤이 하나도 없으면 기동에 실패한다.
- 실제 경계 진입이 있는 응답에만 `attributions`에 "보호구역 경계: 경찰청, 공공데이터포털(data.go.kr) 전국 보호구역 현황"을 붙이고, 원 어림 진입이 있는 코스에만 어림 안내(`debug.notes`)를 붙인다.
- 지정한 파일이 없거나 깨졌으면 서버가 뜨지 않는다. 실린 어린이보호구역 폴리곤 수는 `/internal/status`의 `layers.zone_boundaries`. 켜면 기동이 약 0.8초 늘고 상주 메모리가 약 18MiB 는다(ps RSS, 2026-12-01 로컬).

한계
- 경로 탐색 회피 영역(GraphHopper `custom_model.areas`)은 원 어림 그대로다. 실제 경계로 바꾸지 않았다.
- 구간 제한속도(`speedLimits`)의 구역 구간은 진입과 같은 규칙으로 잡지만(`BoundedZoneLayer.school_limits`: 실제 경계 안은 경계 제한속도, 없으면 30, 경계가 덮은 시설의 원은 빼고, 경계 없는 시설은 원 어림) `source`는 `"zone_estimated"` 그대로다. 앱(`CourseJson.speedLimitSpans`)이 `"zone"`을 몰라 `estimated`로 읽고, 그러면 보호구역 속도 안내(`ZONE_ESTIMATED`만 본다)를 잃기 때문이다. 계약(ARCHITECTURE.md 4.1)에 `"zone"`이 추가되면 실제 경계 구간을 `"zone"`으로 바꾼다.
- 실제 경계 안 구역 조각은 30m보다 짧아도 이웃 구간에 붙이지 않는다(진입 지점과 구역 구간이 같은 곳을 가리키게). 원 어림 조각은 전처럼 붙인다. 실제 경계 값으로 이웃의 짧은 조각을 메우지 않는다(구역이 경계 밖으로 번지지 않게). 단 양옆이 같은 경계 값인 30m 미만 틈은 그 값으로 잇는다(한 구역 안이 쪼개지면 앱 보호구역 속도 안내가 구역을 나간 것으로 보고 다시 나간다). 코스가 60구간 상한을 넘으면 짧은 경계 조각도 이웃 값으로 바뀌고 틈을 잇지 않는다(구역 구간이 빠질 수 있다).
- 같은 시설을 원 어림과 실제 경계로 두 번 알리는 일이 드물게 남는다. 실제 경계 800곳을 직선으로 지나가 본 검사(시드 1, 2026-12-01)에서 원 어림 진입이 실제 경계 진입 400m 안에 함께 나온 직선은 이름 대조 전 59개, 후 51개다. 그 원의 시설 이름이 진입한 경계의 시설 이름과 맞는(`names_match`) 직선은 30개 → 1개다(남은 1개: 강서구 별빛어린이집, 359m 떨어진 같은 이름 경계라 원 반경 + 200m 밖). 나머지는 경계가 없는 다른 시설(경찰청 점 구역 포함)이다. 예전 판정(이름을 사람이 대조)의 "같은 학교 4개"와 달리 여기서는 병설유치원·같은 경계를 쓰는 시설까지 같은 시설로 센다.
- 관측 제한속도가 구역 값 이하인 표본은 실제 경계 안이어도 관측값(`observed`)으로 둔다. 그래서 경계 진입 지점이 `observed` 구간에 놓일 수 있고(앱은 그 구간에서 보호구역 속도 안내 대신 과속 판정을 한다), 한 경계 안 구역 구간이 관측 구간으로 끊겨 여러 조각이 될 수 있다.
- 경찰청 건수와 표준데이터 건수가 시마다 다르다(수원 346 vs 459, 창원 304 vs 398, 부천 182 vs 97). 지자체 입력 차이로 보이며 어느 쪽이 맞는지는 확인하지 않았다.
