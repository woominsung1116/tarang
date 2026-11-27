# 금정구 도로 속성(차로 수·제한속도·도로등급) 출처

수집: 2026-10-22. 원본 zip은 `raw/`에 그대로 두고 손대지 않는다. `raw/extracted/`는 그 zip에서 푼 파일이다.

## 데이터셋

| 항목 | 값 |
| --- | --- |
| 이름 | 전국 표준노드링크 (국토교통부, 국가교통정보센터 배포) |
| 포털 등록 | 공공데이터포털 [15025526](https://www.data.go.kr/data/15025526/fileData.do) "국토교통부_표준노드링크": 제공 방식 '기관자체에서 다운로드', 업데이트 '수시', 포털 수정일 2025-06-24 |
| 받은 곳 | [its.go.kr/nodelink/nodelinkRef](https://www.its.go.kr/nodelink/nodelinkRef) 노드링크 자료실(로그인 불필요). `scripts/collect_roadnet.py --download`가 그 페이지와 같은 요청 순서로 받는다 |
| 버전 | `[2026-10-14]NODELINKDATA.zip`. 자료실 설명: "2026-10-14까지 반영된 전국표준노드링크 및 회전제한정보, 링크부가정보". 금정구 링크의 `UPDATEDATE`는 20250512(2,706개)와 20251223(16개)이다 |
| 크기·해시 | 271,402,628 bytes, sha256 `ccddb655a96a4544cf71fbd91715aa4b2d0a617f92aa1b89a0cfc062118b70f3` |
| 자료실 목록 | `raw/its_filelist_2026-10-22.json` (조회 응답 원문), `raw/naeyeokseo_2026-10-14.csv` (변경 내역서, CP949) |
| 라이선스 | 포털 표기 "이용허락범위 제한 없음". 공공누리 유형 표기는 없다. 출처 표시: "국토교통부 국가교통정보센터, 표준노드링크(2026-10-14)" |
| 좌표계 | `MOCT_LINK.prj` = ITRF2000 Central Belt 60 (TM, 중부원점 127°E·38°N, FE 200,000, FN 600,000) = EPSG:5186. 산출 GeoJSON은 WGS84(EPSG:4326) |
| 인코딩 | DBF CP949 |

OSM 쪽: Geofabrik 한국 추출본 `data/south-korea-latest.osm.pbf`(2026-10-20), © OpenStreetMap contributors, ODbL 1.0. 금정구 경계는 OSM relation 4064527.
`osm_way_attributes_geumjeong.json`은 OSM way에 공공데이터 값을 붙인 파생 데이터라 ODbL 출처 표기도 함께 해야 한다.

## MOCT_LINK 필드

| 필드 | 뜻 | 산출물에서 |
| --- | --- | --- |
| `LINK_ID`, `F_NODE`, `T_NODE` | 링크 ID, 시작·끝 노드 ID. 링크는 방향이 있다(F→T가 진행 방향) | `linkId`, `fromNode`, `toNode` |
| `LANES` | 그 링크 진행 방향의 차로 수 | `lanes` (방향별), `lanesTotal` (반대 방향 짝과 합) |
| `MAX_SPD` | 제한속도 km/h | `maxSpeedKmh` |
| `ROAD_RANK` | 101 고속국도, 102 도시고속국도, 103 일반국도, 104 특별·광역시도, 105 국가지원지방도, 106 지방도, 107 시·군도, 108 기타 | `roadRank`, `roadRankName` |
| `ROAD_TYPE` | 000 일반도로, 001 고가차도, 002 지하차도, 003 교량, 004 터널 | `roadType` |
| `ROAD_NO`, `ROAD_NAME` | 노선 번호, 도로명(이름 없음은 `-`) | `roadNo`, `roadName` |
| `CONNECT` | 연결로 여부(1 = 연결로) | `isRamp` |
| `ROAD_USE` | 도로 사용 여부 코드. 금정구 '0' 2,611 / '1' 111 | `inUse` (= '0') |
| `MULTI_LINK` | 중용 구간 여부. 금정구 '1'은 2개 | 안 씀 |
| `REST_VEH`, `REST_W`, `REST_H` | 통행 제한 차량·중량·높이 | 안 씀 |
| `LENGTH` | 링크 길이 m | `lengthM` |
| `UPDATEDATE`, `HIST_TYPE`, `HISTREMARK`, `REMARK` | 갱신일, 변경 이력 유형·비고 | `updated`만 |

코드표(`ROAD_RANK`, `ROAD_TYPE`)는 지능형교통체계 표준 노드·링크 구축기준을 따랐다고 스크립트에 적혀 있다. 이 문서를 쓰면서 고시 원문과 다시 대조하지는 않았다.
`LANES`가 방향별이라는 점은 데이터로 확인했다. 금정구 특별·광역시도 링크의 72%(길이 기준)가 1차로이고, 링크의 97%(2,628/2,722)는 반대 방향 짝이 있다.
**`ROAD_USE='1'`의 정확한 뜻(미사용·공사 중·계획 등)은 확인하지 못했다.** 이 111개 링크는 다른 링크와 겹치지 않는 독립 구간(금사로·개좌로·범어천로 등)이라 버리지 않았다. 최종 매칭 중 8개 way가 이 링크에 붙어 있다(`osm_way_enrichment_geumjeong.json`의 `linkInUse: false`).

## 처리 방법

1. `scripts/collect_roadnet.py --zip raw/...zip`: zip에서 `MOCT_LINK.*`만 풀고, 금정구 경계와 겹치는 링크 2,722개를 잘라 `geumjeong_links.geojson`으로 쓴다.
   같은 도로명이고 진행 방향이 150° 이상 다른 링크가 40m 안에 있으면 양방향 짝(`oppositeLinkId`)으로 기록한다. 등급별 채움 비율은 `coverage_geumjeong.json`.
2. `scripts/enrich_osm_with_nodelink.py`: 금정구 OSM 자동차 도로 way 1,611개(355.3km)를 10m 간격으로 찍고, 점마다 15m 안·진행 방향 ±30° 안의 가장 가까운 링크를 고른다.
   일방통행 way는 통행 방향 링크만, 양방향 way는 양쪽 방향 링크를 모두 받는다. 점의 50% 이상이 잡힌 way만 매칭으로 본다(`matchScore` = 잡힌 점 비율).
   양방향 way의 차로 수는 양쪽 대표 링크 `LANES`의 합, 한쪽만 잡히면 짝 링크가 있을 때 `lanesTotal`, 짝도 없으면 비운다. 결과: `osm_way_enrichment_geumjeong.json`.
3. `scripts/build_way_attributes.py`: 필드마다 OSM 태그 → 노드링크 → 기본값 순으로 정한다. 다음 매칭은 버린다.
   - `name_conflict` (49 way): OSM 이름과 링크 도로명이 둘 다 있고 다르다. 이면도로가 옆 고속도로 링크에 붙거나 교차로에서 다른 도로에 붙은 경우가 이 유형이었다.
   - `expressway_on_local` (7 way): 고속국도·도시고속국도 링크가 motorway/trunk 계열이 아닌 way에 붙었다.
   OSM과 노드링크 값이 다르면 OSM 값을 쓰고 `agreement_geumjeong.json`에 남긴다.

## 매칭률 (OSM 길이 기준, `osm_way_enrichment_geumjeong.json` report)

| OSM 등급 | km | 노드링크 매칭 |
| --- | --- | --- |
| residential | 142.5 | 13.3% |
| tertiary | 56.0 | 84.8% |
| secondary | 48.1 | 98.8% |
| trunk | 29.6 | 80.6% |
| motorway | 22.4 | 100% |
| primary | 18.4 | 100% |
| unclassified | 13.7 | 21.3% |
| _link 5종 | 24.5 | 18–89% |
| 전체 | 355.3 | 56.9% (644/1,611 way) |

이름 충돌·고속도로 오매칭을 버린 뒤 최종 채움(길이 기준, 전체 355.3km):

| 필드 | OSM | 노드링크 | 기본값(5030) | 없음 |
| --- | --- | --- | --- | --- |
| 차로 수 | 12.5% | 42.2% | - | 45.2% |
| 제한속도 | 9.5% | 45.4% | 42.3% | 2.8% |

노드링크는 주로 간선도로만 담는다. residential 매칭률 13%는 데이터 범위의 한계이지 매칭 실패가 아니다.

## OSM과 노드링크 비교 (`agreement_geumjeong.json`)

두 값이 모두 있는 way만 비교했다. 비교 대상이 적고(차로 90 way, 속도 72 way) 절반 가까이가 motorway라서 일반도로 품질을 대표하지 못한다.

| 범위 | 차로 수 비교 | 정확히 같음 | ±1 이내 | 제한속도 비교 | 같음 |
| --- | --- | --- | --- | --- | --- |
| 전체 | 90 | 75.6% | 95.6% | 72 | 77.8% |
| motorway | 41 | 82.9% | 97.6% | 41 | 80.5% |
| motorway_link | 16 | 62.5% | 100% | 11 | 81.8% |
| secondary | 15 | 80.0% | 93.3% | 12 | 58.3% |

큰 불일치 예(way id, OSM → 노드링크):
- 차로: 1177759116 경부고속도로 2 → 5, 37399201 체육공원로399번길 4 → 2, 476853248 중앙대로 2 → 4, 545929989 식물원로 1 → 3, 787202235 범어사로 2 → 1 (2.3km).
- 속도: 1177759116 경부고속도로 100 → 40, 1177759115 경부고속도로 100 → 60, 1356632119·1552713108 secondary 30 → 60, 1177759112 경부고속도로 80 → 100.
- 경부고속도로 불일치는 노포동 끝 구간(톨게이트·감속 구간)에 몰려 있다. 노드링크는 링크 단위로 낮은 속도를 두고 OSM은 본선 값을 이어 단 것으로 보인다. 어느 쪽이 현장 표지와 맞는지는 확인하지 않았다.

이 비교는 두 2차 자료끼리의 일치율이지 정답 대비 정확도가 아니다. 현장 표지 확인이 정답 역할을 해야 한다.

## 제한속도 기본값 (`source: "default_5030"`, 관측값 아님)

근거: 도로교통법 시행규칙 제19조①1가 "주거지역·상업지역 및 공업지역의 일반도로에서는 매시 50킬로미터 이내"(시·도경찰청장 지정 노선·구간은 60). 30km/h는 제19조에 없고 시·도경찰청장이 도로교통법 제17조②로 구간을 지정해 정한다(`hyundai/docs/research/FACT_CHECK_20261022.md` 5b).

| OSM 등급 (OSM·노드링크 둘 다 값 없을 때) | 기본값 | `defaultBasis` |
| --- | --- | --- |
| residential, unclassified | 30 | `busan_5030_local_street_assumption`: 부산 안전속도 5030의 이면도로 30 지정 정책 + 이 구 노드링크가 붙은 residential way의 최빈 제한속도가 30(최종 채택 매칭 82 way 중 61) |
| primary/secondary/tertiary와 _link | 50 | `road_traffic_act_rule19_1ga_urban_cap`: 도시부 일반도로 상한 |
| motorway/trunk와 _link | 없음(null, `source: "none"`) | 고속도로·자동차전용도로는 제19조 다른 호를 따른다 |

차로 수와 도로등급에는 기본값을 두지 않는다.

## 알려진 한계

- **residential 30은 추정이다.** 법정 일률값이 아니고, 지정 구간이 아닌 이면도로의 법정 상한은 50이다. 금정산 일대처럼 녹지지역에 있는 도로는 제19조①1나가 적용되어 상한이 다르다. 용도지역 데이터로 way를 가르지 않았다.
- 노드링크 제한속도의 52%(1,422/2,722 링크)가 30이고, 이름 있는 간선(금샘로·산성로·금단로 등 secondary)도 30이 많다. 보호구역·5030 지정이 반영된 것으로 보이지만 현장 대조는 하지 않았다.
- 링크 하나의 값을 way 전체에 붙인다(점이 가장 많이 잡힌 링크). way 안에서 차로 수·속도가 바뀌는 구간은 뭉개진다. 양방향 속도가 다른 way 13개는 enrichment의 `speedSplit`에 남겼다.
- 양방향 way인데 한쪽 방향 링크만 잡히고 짝도 없는 9개 way는 차로 수를 비웠다(`lanesBasis: one_direction_only`, 방향 차로 수는 `lanesOneDirection`).
- 이름 충돌 규칙은 보수적이다. 정관산업로(OSM)·번영로(링크)처럼 같은 도로의 다른 이름일 수 있는 경우도 버렸다. 그 결과 trunk 22.6%가 차로·속도 모두 없음이다.
- 비교 표본이 작다(위 '비교' 참고).

## 코스 서버에서 쓰는 방식 (`tarang_course/roads.py`)

- `scripts/build_road_layer.py`가 `osm_way_attributes_geumjeong.json`(차로 수·제한속도·출처) + `osm_way_enrichment_geumjeong.json`(oneway) + OSM pbf의 way 선형을 합쳐 `data/roads_geumjeong.json`(1,611 way)을 만든다.
- 경로를 10m 간격으로 짚어 15m 안·진행 방향 ±30° 안의 가장 가까운 way에 붙인다(GraphHopper 경로에 way id가 없어서).
- 1단계 조건: 관측 제한속도(`source` osm·nodelink) 50km/h 초과 구간과, 왕복 기준 4차로 이상(일방통행은 `lanes` × 2) 구간이 없어야 한다. `default_5030`은 ESTIMATED로 따로 세고 판정에 쓰지 않는다.
- 출처 표시: 응답 `dataNotes`에 "차로 수·제한속도: 국토교통부 국가교통정보센터 표준노드링크(2026-10-14), 공공데이터포털(data.go.kr)"(포털 15025526). OSM 부분은 ODbL 표기(응답 마지막 줄)와 함께.


## 한국 전체 도로 속성 `data/roads_korea/` (2026-11-24)

- 만들기: `uv run --with osmium python scripts/build_road_layer.py --region korea`(입력 `south-korea-latest.osm.pbf`와 `data/roads_geumjeong.json`, 25초, 최대 메모리 2.1GB). git에 넣지 않는다(322MB).
- 대상: 자동차 도로 OSM way 763,273개(motorway–residential·living_street와 _link, GraphHopper가 무시하는 service 등 제외).
- 값: 금정구 way 1,611개는 금정구 레이어 값(표준노드링크 결합) 그대로. 나머지는 OSM `lanes`·`maxspeed` 태그(정수만), 없으면 안전속도 5030 기본값(residential·unclassified 30, primary–tertiary 계열 50, `source: default_5030`, 추정값). 단 motorway·trunk·primary와 그 _link는 `maxspeed`가 없으면 `source: class_unverified`(추정, 1단계에서 피하는 `MAJOR_ROAD`).
- 출처 분포: default_5030 593,856 · class_unverified 73,273 · osm 66,046 · none 29,582 · nodelink 516.
- 표준노드링크 전국 결합은 하지 않았다. 원문(`raw/extracted/MOCT_LINK.shp`)은 전국판이지만 `enrich_osm_with_nodelink.py`가 금정구 경계 안 way만 매칭한다. 전국으로 넓히려면 경계 대신 타일 단위로 매칭하도록 바꾸고 일치율(`agreement_*`)을 지역별로 다시 봐야 한다.
- 구조: `index.json`(타일 목록·집계·출처 범위) + `tiles/{i}_{j}.json`(위도 i·경도 j번째 0.05° 칸, way는 bbox가 걸치는 모든 칸에). 서버(`roads.TiledRoadLayer`)는 경로 근처 칸만 읽는다.


## 표준노드링크 전국 결합 `data/roads_korea_v2/` (2026-11-26)

기존 `data/roads_korea/`는 그대로 두고 같은 타일 형식으로 새 폴더를 만든다. 서버는 `TARAANG_ROADS_FILE=data/roads_korea_v2`로 바꿔 끼운다(로더 `roads.load_road_layer`는 폴더 경로를 그대로 받는다).

- 만들기: `uv run --with osmium --with pyproj --with pyshp python scripts/build_road_layer_v2.py`(약 3분. 처음에는 `MOCT_LINK` 156만 행을 읽어 `cache/links.npz`에 두느라 몇 분 더 걸린다). git에 넣지 않는다(334MB).
- 원문: 위와 같은 `raw/[2026-10-14]NODELINKDATA.zip`의 `MOCT_LINK`(1,564,022 링크). 금정구 때 잘라 쓰던 것을 전국 그대로 쓴다.
- 방법: 금정구와 같은 규칙(10m 간격 점, 15m·±30°, 점의 50% 이상, 대표 링크, 양방향 차로 합, `name_conflict`·`expressway_on_local` 버림, OSM 태그 → 노드링크 → 5030 기본값)을 배열 연산으로 옮겼다. 반대 방향 짝(같은 도로명·150° 이상·40m 안)은 1,519,541 링크에 있다.
- 금정구 way 1,611개는 `roads_geumjeong.json` 값을 그대로 넣는다(번들 시연 지역의 코스가 바뀌지 않게). 같은 way에 대한 전국 매칭 값과의 일치: 차로 1,602 · 제한속도 1,606 · 일방통행 1,606 / 1,611. 제한속도 출처 표기는 1,571만 같다: 제한속도 모르는 간선을 금정구 레이어는 `none`/`default_5030`, 전국 규칙은 `class_unverified`로 적기 때문이다.
- way마다 `roadRank`(노드링크 도로 등급 코드, 없으면 null)가 더해진다. 나머지 필드는 기존과 같다. `index.json`의 `attribution`에 노드링크 출처가 전역으로 들어간다(값이 전국에 있으므로).

결과(`nodelink_match_korea.json`, OSM 길이 기준):

| OSM 등급 | km | 매칭 | 쓴 매칭 | 차로 채움 전 → 후 | 관측 제한속도 전 → 후 |
| --- | --- | --- | --- | --- | --- |
| 전체 | 231,978 | 56.2% | 52.8% | 16.5 → 55.8% | 12.6 → 55.0% |
| residential | 76,122 | 24.6% | 23.1% | 3.8 → 24.9% | 1.1 → 23.7% |
| tertiary | 41,332 | 89.4% | 85.3% | 15.9 → 86.7% | 7.0 → 85.8% |
| unclassified | 37,792 | 14.1% | 13.4% | 3.8 → 15.9% | 0.5 → 13.8% |
| secondary | 25,524 | 96.9% | 93.4% | 20.8 → 94.8% | 12.8 → 94.4% |
| primary | 15,643 | 97.8% | 93.3% | 34.5 → 95.4% | 25.9 → 95.1% |
| trunk | 10,986 | 96.1% | 85.6% | 42.5 → 91.9% | 54.1 → 94.5% |
| motorway | 10,657 | 91.6% | 74.9% | 96.8 → 96.9% | 96.8 → 98.7% |
| living_street | 4,131 | 16.5% | 15.5% | 2.8 → 17.4% | 1.9 → 16.8% |

- 제한속도 출처(way 수): nodelink 250,504 · default_5030 407,313 · osm 66,046 · class_unverified 13,337 · none 26,073. 기존 타일은 nodelink 516 · default_5030 593,856 · class_unverified 73,273이었다.
- 버린 매칭: `name_conflict` 24,552 way, `expressway_on_local` 641 way.

한계
- **이면도로 등급 way에 큰길 값이 붙은 것이 21,886개 있다**(residential·unclassified·living_street인데 노드링크 값이 편도 2차로 이상이거나 50km/h 초과). 대부분 시·군도(107) 60km/h다. 실제로 넓고 빠른 길일 수도, 15m 안 옆 큰길 링크에 붙은 것일 수도 있다(OSM 이름이 없으면 `name_conflict`로 못 거른다). `roads._quiet_way`는 이들을 한적하지 않다고 보므로 틀려도 보수 쪽이다.
- 노드링크 `MAX_SPD`가 10인 residential way가 3,993개 있다. 값이 의심스럽다(현장 대조 없음). 제한속도를 문장으로 말할 때는 그대로 쓰지 않는 편이 안전하다.
- residential·unclassified의 75% 이상은 여전히 노드링크가 없다(도로법상 도로만 담는 데이터라서). 이면도로 차로·폭은 연속수치지형도 도로중심선(브이월드 로그인 다운로드)이 있어야 채워진다.
- `LANES`·`MAX_SPD`가 현장과 맞는지는 대조하지 않았다. 금정구 때의 한계(way 하나에 링크 하나의 값, 이름 충돌 규칙이 보수적)가 그대로다.

## 믿기 어려운 값을 버린 타일 `data/roads_korea_v3/` (2026-11-26)

v2를 코스 선택에 써 보니 1단계 조건을 못 채우는 곳이 늘었다(이면도로가 한적하지 않게 되는 곳). 의심 값을 대조해 세 가지를 버린 타일을 따로 만든다. v2는 비교용으로 둔다.

- 만들기: `uv run --with osmium --with pyproj --with pyshp python scripts/build_road_layer_v2.py --rules 3`. 보고서 `nodelink_match_korea_v3.json`.
- 버리는 것(버리면 5030 기본값·출처 `default_5030`, 차로는 모름):
  1. `MAX_SPD` 10 이하(5,336 way). 전국 47,747 링크가 10인데 시·군도 81%·1차로 99%이고 도로명이 천매봉길·구곡길·초당로16번길 같은 좁은 길이다. 고시 제한속도가 아니라 채움값으로 봤다. 20(2,280 링크)은 실제 구간일 수 있어 두었다.
  2. residential·living_street way에 붙은 50 초과 값(9,123 way, 그중 60이 9,032). 울산 삼산동 도심 "번길" 26곳이 60인 것처럼 안전속도 5030(2021-04) 이전 값이 남은 것으로 봤다. **링크 `UPDATEDATE`로는 오래된 값을 가릴 수 없다**: 96%(1,500,910 링크)가 같은 날짜 20250512다. 도시 지역 여부는 용도지역 자료가 없어 OSM 등급으로 대신했다. 비도시 마을길의 실제 60도 30 어림값이 된다(느린 쪽으로 틀린다). unclassified의 60은 두었다.
  3. 이면도로 등급(residential·living_street·unclassified) way의 매칭 중 일반국도·국지도·지방도 링크(등급 103·105·106)가 붙은 것(`arterial_on_local_street` 4,788 way)과 점 일치 비율 0.9 미만인 것(`weak_match_on_local_street` 10,208 way).
- 3의 근거(OSM `lanes` 태그와 노드링크 값이 둘 다 있는 이면도로 등급 way 6,272개): 정확히 같음 76%, ±1 안 92%. 노드링크가 "편도 2차로 이상"이라고 한 1,107개 가운데 OSM도 그렇다고 한 비율이 등급 103·105·106 링크는 10/58, 점 일치 0.9 미만은 22/90이었고, 그 밖(특별·광역시도·시군도 링크, 0.9 이상)은 73%였다. 도로명이 "…길"인지, 차로 합산 방식(양쪽·짝·일방)으로는 갈리지 않았다(68–86%).
- **남긴 것: 이면도로 등급의 "왕복 4차로".** 송도·세종·강남·제주·삼산 표본에서 넓다고 붙은 way는 OSM 이름과 링크 도로명이 같았고(갯벌로, 갯벌로145번길, 도움2로, 테헤란로8길, 서초대로74길, 삼산로278번길, 동광로2길), OSM `lanes` 태그가 있는 것은 값도 같았다. 옆 큰길에 붙은 것이 아니라 노드링크가 그 길을 편도 2차로로 적은 것이다. 계획도시(송도·세종)는 OSM residential이 실제 4차로다. 남은 불일치 27%가 노드링크 오류인지 OSM 태그 오류인지는 가리지 못했다.
- 결과: 제한속도 출처 nodelink 221,475 · default_5030 435,161 · osm 66,046 · class_unverified 13,381 · none 27,210. 차로 채움(길이) 53.7%, 관측 제한속도 51.0%. 이면도로 등급에 편도 2차로 이상이나 50 초과 값이 붙은 way 21,886 → 7,850.
- 반경 1km 이면도로 등급 길이 가운데 `roads._quiet_way`인 길이(km, 기존 / v2 / v3, `scripts/measure_layer_samples.py`): 송도 13.1 / 5.7 / 6.1(전체 14.4) · 삼산 35.8 / 31.1 / 35.2 · 제주 59.1 / 59.0 / 59.0 · 세종 12.5 / 12.2 / 12.2 · 강남역 38.1 / 37.2 / 37.6 · 목동 12.9 / 12.2 / 12.7 · 해운대 19.7 / 18.1 / 18.4 · 잠실·판교·일산 주엽·부산대는 차이 0.1 이하. 송도가 돌아오지 않는 것은 데이터상 실제로 넓은 길이라서다.

## 회전 규칙 `data/turn_restrictions_korea.json` (2026-11-26)

- 만들기: `uv run --with osmium python scripts/collect_osm_facilities.py`(OSM 관계) → `uv run --with pyproj --with pyshp python scripts/build_turn_restrictions.py`. 9.7MB, git에 넣지 않는다. 읽는 모듈은 `tarang_course/facilities.py`의 `TurnRules`.
- 행 68,118개 = 표준노드링크 `TURNINFO` 44,053 + OSM `type=restriction` 관계 24,065. 필드와 뜻은 `scripts/build_turn_restrictions.py` 머리말.
- `TURNINFO`(44,077행): `NODE_ID, TURN_ID, ST_LINK, ED_LINK, TURN_TYPE, TURN_OPER`. ST 링크는 그 노드에서 끝난다(44,069행). ED 링크는 94%가 **같은 교차로의 다른 노드**에서 시작한다(노드링크는 방향마다 노드가 따로다). 그 간격이 100m를 넘는 16행과 ST 링크가 그 노드에서 끝나지 않는 8행은 버렸다.
- **`TURN_TYPE` 코드 뜻은 추정이다.** 지능형교통체계 표준 노드·링크 구축기준 별표 원문을 대조하지 못했다. 쓴 해석: 001 비보호회전, 002 버스만회전, 003 회전금지, 011 U턴, 012 P턴, 101 좌회전금지, 102 직진금지, 103 우회전금지. 방향은 실제 회전각으로 확인했다.

  | 코드 | 행 | 실제 회전각(진입→진출) |
  | --- | --- | --- |
  | 011 | 27,740 | 유턴 27,712(99.9%) |
  | 101 | 13,004 | 좌 10,859(83.5%) · 유턴 각도 1,783 · 직진 349 |
  | 102 | 1,009 | 직진 973(96.4%) |
  | 103 | 2,274 | 우 1,952(85.8%) · 유턴 각도 274 |
  | 001 / 002 / 003 / 012 | 14 / 4 / 5 / 3 | 표본이 작다 |

  "금지인지 허용인지"는 회전각으로 알 수 없다. 011을 "U턴 지점(허용)"으로, 001을 금지가 아닌 정보로 둔 것은 확인되지 않은 해석이다. 그래서 노드링크 행은 모두 `codeEstimated: true`다.
- 같은 진입·진출 방위(40m·45° 안)에서 두 출처를 맞대 본 결과(OSM 관계 기준):
  - OSM `no_left_turn`과 겹친 노드링크 행: 101(좌회전금지) 373, 011(U턴) 69, 그 밖 4. OSM `no_right_turn`: 103(우회전금지) 122, 011 21, 102 8. 101·103이 금지라는 해석과 맞는다.
  - **OSM `no_u_turn`과 겹친 노드링크 행은 011(U턴)이 455로 대부분이다.** 011이 "U턴 허용 지점"이라면 서로 어긋난다. 011이 U턴 금지일 가능성, 또는 OSM의 유턴 금지 관계가 표지가 아니라 경로 탐색용으로 그려진 것일 가능성이 둘 다 남는다. 그래서 `u_turn_allowed` 행을 "여기서 유턴해도 된다"의 근거로 쓰면 안 된다(원문 대조 전까지는 "노드링크에 유턴 기록이 있는 지점" 정도).
- OSM 관계 28,017개 중 24,065개를 썼다. from·to·via 가운데 빠진 것이 있거나 여럿인 3,612개, via가 way 끝이 아닌 292개, via way가 이어지지 않는 36개, restriction 태그가 없는 12개는 뺐다(GraphHopper도 멤버가 빠진 관계는 무시한다: 그래프를 만들 때 같은 관계에 경고가 찍힌다). via가 빠졌지만 from·to가 끝 노드 하나를 나눠 쓰는 90개는 그 노드를 via로 봤다.
- 두 출처의 겹침은 작다: 노드링크 좌회전금지 13,004 중 40m·방위 45° 안에 OSM 좌회전금지가 있는 것은 366. 한쪽만으로는 부족하다는 뜻이기도 하고, 노드링크 코드 해석이 틀렸을 가능성을 배제하지 못한다는 뜻이기도 하다.
- 노드링크 행의 `fromWays`·`toWays`는 그 링크에 매칭된 OSM way(위 전국 결합 결과)다. 27,134행에 둘 다 있다.

## 회전 제한을 지키는 그래프 `data/gh-turncosts/` (2026-11-26)

- 설정 `graphhopper/config.turncosts.yml` = `config.yml` + car 프로필 `turn_costs: {vehicle_types: [motorcar, motor_vehicle], u_turn_costs: 60}` + encoded value `orientation`. 키는 이 이미지(graphhopper-web 12.0-SNAPSHOT)의 `config-example.yml`에서 확인했다. 예시 주석의 `allow_turn_penalty_in_request`는 이 jar가 받지 않는다(시작할 때 Unrecognized field).
- 기존 그래프 `data/default-gh`(113MB)와 컨테이너 `taraang-gh`(8989)는 건드리지 않았다. 새 그래프는 120MB, 컨테이너 `taraang-gh-tc`(호스트 127.0.0.1:8990), turn cost 항목 26,472개. `-Xmx3g`로 import부터 서버 시작까지 31초, 힙 최대 약 1.1GB.
- OSM 관계만 들어간다. 노드링크 금지 회전은 그래프가 모른다.
