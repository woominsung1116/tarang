"""연습 장소 레이어 만들기(scripts/build_practice_places.py): 표준데이터 공영 노외 + OSM 평면·지하 주차장 → data/practice_places_korea.json.

원문 행·OSM 행·제외 영역을 손으로 만들어 넣는다(pbf는 읽지 않는다).
"""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build_practice_places.py"
DEG_M = 1 / 111_000  # 위도 1m


@pytest.fixture(scope="module")
def bp():
    spec = importlib.util.spec_from_file_location("build_practice_places", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def std(no="100-1-000001", name="연산공영주차장", se="공영", typ="노외", cap="150", lat=35.0, lon=129.0,
        oper="평일+토요일+공휴일", wk=("09:00", "18:00"), sat=("09:00", "13:00"), hol=("00:00", "00:00"), fee="무료") -> dict:  # fmt: skip
    return {
        "PRKPLCE_NO": no, "PRKPLCE_NM": name, "PRKPLCE_SE": se, "PRKPLCE_TYPE": typ, "PRKCMPRT": cap,
        "LATITUDE": str(lat), "LONGITUDE": str(lon), "OPER_DAY": oper,
        "WEEKDAY_OPER_OPEN_HHMM": wk[0], "WEEKDAY_OPER_COLSE_HHMM": wk[1],
        "SAT_OPER_OPER_OPEN_HHMM": sat[0], "SAT_OPER_CLOSE_HHMM": sat[1],
        "HOLIDAY_OPER_OPEN_HHMM": hol[0], "HOLIDAY_CLOSE_OPEN_HHMM": hol[1],
        "PARKINGCHRGE_INFO": fee, "INSTT_CODE": "3300000",
    }  # fmt: skip


OSM_FIELDS = ["lat", "lon", "kind", "parking", "access", "capacity", "fee", "name", "areaM2", "osm"]


def osm(*rows: dict) -> dict:
    defaults = {"kind": "parking", "parking": None, "access": None, "capacity": None, "fee": None, "name": None, "areaM2": None}
    return {"fields": OSM_FIELDS, "rows": [[{**defaults, **r}.get(f) for f in OSM_FIELDS] for r in rows]}


def lot(osm_id, lat, lon, **over) -> dict:
    return {"osm": osm_id, "lat": lat, "lon": lon, **over}


def build(bp, std_rows=(), osm_doc=None, areas=(), zones=None):
    return bp.build(list(std_rows), osm_doc or osm(), list(areas), zones=zones)


def places(doc) -> list[dict]:
    return [dict(zip(doc["fields"], row)) for row in doc["rows"]]


# --- 운영 시간·요금 정규화 ---


@pytest.mark.parametrize(
    "oper, wk, sat, hol, expect",
    [
        # 운영 요일에 없는 날은 닫힘, 운영 요일인데 시작=종료(00:00–00:00)면 모름(24시간인지 휴무인지 원문이 말하지 않는다)
        ("평일+토요일", ("09:00", "18:00"), ("10:00", "14:00"), ("00:00", "00:00"),
         [["09:00", "18:00"], ["10:00", "14:00"], "closed"]),
        ("평일+토요일+공휴일", ("00:00", "23:59"), ("00:00", "00:00"), ("08:00", "00:00"),
         [["00:00", "24:00"], None, ["08:00", "24:00"]]),  # 23:59·00:00 종료는 자정(24:00)
        ("평일", ("9:00", "abc"), ("", ""), ("", ""), [None, "closed", "closed"]),  # 깨진 시각은 모름
    ],
)  # fmt: skip
def test_schedule_marks_closed_days_and_unknown_hours(bp, oper, wk, sat, hol, expect):
    assert bp.schedule(std(oper=oper, wk=wk, sat=sat, hol=hol)) == expect


@pytest.mark.parametrize(
    "sched, text",
    [
        ([["00:00", "24:00"]] * 3, "24시간"),
        ([["09:00", "18:00"]] * 3, "매일 09:00-18:00"),
        ([["09:00", "18:00"], ["09:00", "13:00"], "closed"], "평일 09:00-18:00 · 토요일 09:00-13:00 · 공휴일 휴무"),
        ([["09:00", "18:00"], None, "closed"], "평일 09:00-18:00 · 공휴일 휴무"),  # 모르는 날은 적지 않는다
        ([None, None, None], None),
    ],
)
def test_hours_text_is_short_and_says_only_what_is_known(bp, sched, text):
    assert bp.hours_text(sched) == text


@pytest.mark.parametrize("info, free", [("무료", True), ("유료", False), ("혼합", None), ("유료+무료", None), ("", None)])
def test_fee_info(bp, info, free):
    assert bp.std_free(info) is free


# --- 표준데이터 후보와 버린 사유 ---


def test_standard_public_off_street_lots_with_100_spaces_are_kept(bp):
    doc = build(bp, [
        std(no="a"), std(no="b", se="민영", lat=35.01), std(no="c", typ="노상", lat=35.02), std(no="d", typ="부설", lat=35.03),
        std(no="e", cap="99", lat=35.04), std(no="f", lat="", lon=""), std(no="g", lat=10.0, lon=10.0),
    ])  # fmt: skip
    (p,) = places(doc)
    assert p["name"] == "연산공영주차장" and p["kind"] == "surface_lot" and p["capacity"] == 150 and p["free"] is True
    assert p["sources"] == ["std"] and p["entranceLat"] is None
    assert p["schedule"] == [["09:00", "18:00"], ["09:00", "13:00"], None]  # 공휴일 00:00–00:00은 모름
    assert p["hours"] == "평일 09:00-18:00 · 토요일 09:00-13:00"
    dropped = doc["stats"]["std"]["dropped"]
    assert dropped == {"notPublic": 1, "notOffStreet": 2, "small": 1, "noCoordinate": 2}


def test_campus_closed_and_structure_names_are_dropped(bp):
    doc = build(bp, [
        std(no="1", name="모라중학교 지하(노외)"), std(no="2", name="대원지하공영주차장(임시폐쇄)", lat=35.01),
        std(no="3", name="중앙공영주차타워", lat=35.02), std(no="4", name="명동상가 공영주차장", lat=35.03),
        std(no="5", name="럭키아파트 앞 둔치", lat=35.04),
    ])  # fmt: skip
    # 표준데이터 공영 노외는 운영 주체가 지자체다: 상가·아파트는 이름에 든 위치 설명일 뿐이라 빼지 않는다(마트·상가 금지는 부설·민영)
    assert sorted(p["name"] for p in places(doc)) == ["럭키아파트 앞 둔치", "명동상가 공영주차장"]
    assert doc["stats"]["std"]["dropped"] == {"nameCampus": 1, "nameClosed": 1, "notSurface": 1}


def test_lots_inside_a_campus_area_are_dropped(bp):
    d = 300 * DEG_M
    campus = ("campus", [(35.0 - d, 129.0 - d), (35.0 - d, 129.0 + d), (35.0 + d, 129.0 + d), (35.0 + d, 129.0 - d), (35.0 - d, 129.0 - d)])
    doc = build(bp, [std(no="a"), std(no="b", lat=35.01)], areas=[campus])
    assert [p["lat"] for p in places(doc)] == [35.01]
    assert doc["stats"]["std"]["dropped"] == {"inCampusArea": 1}


def test_duplicate_standard_rows_count_once(bp):
    doc = build(bp, [std(no="a"), std(no="a")])
    assert len(doc["rows"]) == 1 and doc["stats"]["std"]["dropped"] == {"duplicate": 1}


# --- OSM 평면 주차장, 같은 주차장 합치기 ---


def test_osm_surface_lots_need_area_access_and_a_name(bp):
    doc = build(bp, osm_doc=osm(
        lot("w1", 35.0, 129.0, parking="surface", areaM2=6000, name="삼락생태공원 주차장", fee="no", access="yes"),
        lot("w2", 35.01, 129.0, parking="surface", areaM2=4000, name="작은 주차장"),
        lot("w3", 35.02, 129.0, parking="surface", areaM2=9000, name="회사 주차장", access="private"),
        lot("w4", 35.03, 129.0, parking="surface", areaM2=9000, name="손님 주차장", access="customers"),
        lot("w5", 35.04, 129.0, parking="surface", areaM2=9000),
        lot("w6", 35.05, 129.0, parking="multi-storey", areaM2=9000, name="주차빌딩"),
        lot("w7", 35.06, 129.0, parking="surface", areaM2=9000, name="이마트 주차장"),
    ))  # fmt: skip
    (p,) = places(doc)
    assert p["name"] == "삼락생태공원 주차장" and p["sources"] == ["osm"] and p["free"] is True and p["capacity"] is None
    assert p["schedule"] == [None, None, None] and p["hours"] is None and p["areaM2"] == 6000
    assert doc["stats"]["osm"]["dropped"] == {"smallArea": 1, "accessBlocked": 2, "unnamed": 1, "notSurface": 1, "nameRetail": 1}


def test_same_lot_in_both_sources_is_one_place_with_standard_attributes(bp):
    # OSM 넓이 10,000㎡(등가 반지름 56m) 중심에서 90m: 반지름 + 여유 50m 안이라 같은 주차장
    doc = build(
        bp, [std(no="a", name="표준 이름", cap="300", fee="유료", lat=35.0 + 90 * DEG_M)],
        osm(lot("w1", 35.0, 129.0, parking="surface", areaM2=10000, name="OSM 이름", fee="no", capacity="50")),
    )  # fmt: skip
    (p,) = places(doc)
    assert (p["name"], p["capacity"], p["free"]) == ("표준 이름", 300, False)
    assert (p["lat"], p["lon"]) == (35.0, 129.0)  # 위치는 주차장 면의 중심(OSM)
    assert p["sources"] == ["std", "osm"] and p["areaM2"] == 10000
    assert doc["stats"]["merged"] == 1


def test_small_standard_lot_keeps_its_osm_twin_out(bp):
    """표준 속성이 우선이다: 표준데이터가 100면 미만이라고 하면 같은 주차장의 OSM 면적으로 되살리지 않는다."""
    doc = build(bp, [std(no="a", cap="40")], osm(lot("w1", 35.0, 129.0, parking="surface", areaM2=8000, name="공원 주차장")))
    assert doc["rows"] == []
    assert doc["stats"]["osm"]["dropped"] == {"sameAsStandard": 1}


def test_osm_lot_that_is_a_private_standard_lot_is_dropped(bp):
    doc = build(bp, [std(no="a", se="민영")], osm(lot("w1", 35.0, 129.0, parking="surface", areaM2=8000, name="공원 주차장")))
    assert doc["rows"] == [] and doc["stats"]["osm"]["dropped"] == {"privateStandardLot": 1}


def test_osm_retail_area_drops_osm_only_lots(bp):
    d = 200 * DEG_M
    mall = ("retail", [(35.0 - d, 129.0 - d), (35.0 - d, 129.0 + d), (35.0 + d, 129.0 + d), (35.0 + d, 129.0 - d)])
    doc = build(bp, osm_doc=osm(lot("w1", 35.0, 129.0, parking="surface", areaM2=8000, name="큰 주차장")), areas=[mall])
    assert doc["rows"] == [] and doc["stats"]["osm"]["dropped"] == {"inRetailArea": 1}


# --- 공영 지하(입구가 확인된 곳만) ---


def test_public_underground_lot_needs_a_standard_twin_and_an_entrance(bp):
    doc = build(
        bp,
        [std(no="a", name="평촌지하 주차장", cap="60", lat=35.0 + 30 * DEG_M), std(no="b", name="덕현공원 지하", lat=35.1)],
        osm(
            lot("w1", 35.0, 129.0, parking="underground", areaM2=3000),
            lot("n9", 35.0 + 70 * DEG_M, 129.0, kind="entrance", parking="underground"),
            lot("w2", 35.2, 129.0, parking="underground", name="민간 지하주차장"),  # 표준데이터 공영이 50m 안에 없다
            lot("n8", 35.2 + 20 * DEG_M, 129.0, kind="entrance", parking="underground"),
        ),
    )
    (p,) = places(doc)
    assert p["kind"] == "underground_lot" and p["name"] == "평촌지하 주차장" and p["capacity"] == 60  # 지하는 면수 하한이 없다
    assert (p["entranceLat"], p["entranceLon"]) == (round(35.0 + 70 * DEG_M, 6), 129.0)
    assert p["sources"] == ["std", "osm"]
    assert doc["stats"]["std"]["dropped"] == {"undergroundNoEntrance": 1}  # 이름에 "지하"가 있지만 OSM 지하·입구가 없다
    assert doc["stats"]["osm"]["dropped"] == {"undergroundNotPublic": 1}


def test_underground_lot_without_an_entrance_point_is_not_recommended(bp):
    doc = build(bp, [std(no="a", name="지하 공영주차장")], osm(lot("w1", 35.0, 129.0, parking="underground")))
    assert doc["rows"] == [] and doc["stats"]["std"]["dropped"] == {"undergroundNoEntrance": 1}


# --- 파일 형식 ---


def test_document_has_a_format_header_stable_ids_and_reason_counts(bp):
    doc = build(bp, [std(no="a"), std(no="b", lat=35.01)])
    assert doc["taraangLayer"]["name"] == "practice_places" and doc["taraangLayer"]["version"] == bp.FORMAT_VERSION
    ids = [p["id"] for p in places(doc)]
    assert all(i.startswith("pp-") and len(i) == 13 for i in ids) and len(set(ids)) == 2
    assert ids == [p["id"] for p in places(build(bp, [std(no="b", lat=35.01), std(no="a")]))]  # 원문 순서가 바뀌어도 같은 id·순서
    assert doc["stats"]["places"] == {"surface_lot": 2, "underground_lot": 0}
    assert doc["attribution"] == ["공공데이터포털(data.go.kr) 전국주차장정보표준데이터", "© OpenStreetMap contributors (ODbL)"]


def test_osm_only_lots_need_a_name_that_says_where_they_are(bp):
    """이름이 "주차장"·"제2주차장"뿐이면 사용자가 어디인지 알 수 없고 누가 운영하는지도 모른다."""
    doc = build(bp, osm_doc=osm(*(
        lot(f"w{i}", 35.0 + i * 0.01, 129.0, parking="surface", areaM2=9000, name=name, access="yes")
        for i, name in enumerate(["주차장", "제2주차장", "3주차장", "주차구역 D", "Parking 5", "임시주차장", "부산시민공원 주차장"])
    )))  # fmt: skip
    assert [p["name"] for p in places(doc)] == ["부산시민공원 주차장"]
    assert doc["stats"]["osm"]["dropped"] == {"nameGeneric": 6}


def test_lots_for_trucks_taxis_or_a_closed_group_are_dropped_from_both_sources(bp):
    doc = build(
        bp, [std(no="a", name="화물자동차 공영차고지"), std(no="b", name="천제연폭포 버스전용 공영주차장", lat=35.01),
             std(no="c", name="시외버스터미널 공영주차장", lat=35.02)],
        osm(lot("w1", 35.1, 129.0, parking="surface", areaM2=9000, name="택시 주차장")),
    )  # fmt: skip
    assert [p["name"] for p in places(doc)] == ["시외버스터미널 공영주차장"]
    assert doc["stats"]["std"]["dropped"] == {"nameRestricted": 2} and doc["stats"]["osm"]["dropped"] == {"nameRestricted": 1}


def test_lots_inside_a_military_area_are_dropped(bp):
    d = 500 * DEG_M
    base = ("military", [(35.1 - d, 129.0 - d), (35.1 - d, 129.0 + d), (35.1 + d, 129.0 + d), (35.1 + d, 129.0 - d)])
    doc = build(bp, [std(no="a", lat=35.1)], osm(lot("w1", 35.1 + 0.002, 129.0, parking="surface", areaM2=9000, name="Commissary Parking lot")),
                [base])  # fmt: skip
    assert doc["rows"] == []
    assert doc["stats"]["std"]["dropped"] == {"inRestrictedArea": 1} and doc["stats"]["osm"]["dropped"] == {"inRestrictedArea": 1}


def test_a_point_twin_keeps_the_standard_position(bp):
    """OSM 점(넓이 없음)과 겹친 경우는 위치도 표준데이터 그대로(면의 중심이 아니라 다른 점일 수 있다)."""
    doc = build(bp, [std(no="a", lat=35.0 + 30 * DEG_M)], osm(lot("n1", 35.0, 129.0, parking="surface")))
    (p,) = places(doc)
    assert p["lat"] == round(35.0 + 30 * DEG_M, 6) and p["sources"] == ["std", "osm"] and p["areaM2"] is None


# --- 글자 수 상한(places.NAME_MAX·HOURS_MAX: 이름·hours 60자) ---


def test_hours_never_exceed_the_contract_limit(bp, monkeypatch):
    from itertools import product

    from tarang_course import places as server_places

    assert bp.HOURS_MAX == server_places.HOURS_MAX == 60
    days = [None, "closed", ["00:00", "24:00"], ["09:00", "18:00"], ["22:00", "06:00"]]
    assert max(len(bp.hours_text(list(s)) or "") for s in product(days, repeat=3)) <= bp.HOURS_MAX  # 지금 형식의 가장 긴 문구는 50자
    monkeypatch.setattr(bp, "HOURS_MAX", 20)  # 상한을 넘는 문구는 null(모름)로 둔다
    (p,) = places(build(bp, [std()]))
    assert p["hours"] is None and p["schedule"] == [["09:00", "18:00"], ["09:00", "13:00"], None]


def test_names_longer_than_the_contract_limit_are_dropped_and_names_lose_hidden_characters(bp):
    long_name = "가" * 55 + "공영주차장"  # 60자: 받는다
    doc = build(bp, [std(name=long_name), std(no="2", name="나" * 56 + "공영주차장", lat=35.1), std(no="3", name="연산‮공영주차장", lat=35.2)],
                osm(lot(7, 34.9, 129.0, parking="surface", areaM2=9000, name="다" * 61)))  # fmt: skip
    assert sorted(p["name"] for p in places(doc)) == sorted([long_name, "연산공영주차장"])
    assert doc["stats"]["std"]["dropped"]["nameTooLong"] == 1 and doc["stats"]["osm"]["dropped"]["nameTooLong"] == 1


@pytest.mark.skipif(not (Path(__file__).resolve().parents[1] / "data" / "practice_places_korea.json").exists(), reason="레이어 없음")
def test_the_built_layer_keeps_the_limits_the_server_enforces(bp):
    import json

    from tarang_course import places as server_places

    path = Path(__file__).resolve().parents[1] / "data" / "practice_places_korea.json"
    rows = [dict(zip(json.loads(path.read_text())["fields"], r)) for r in json.loads(path.read_text())["rows"]]
    assert all(len(r["name"]) <= bp.NAME_MAX and len(r["hours"] or "") <= bp.HOURS_MAX for r in rows)
    assert len(server_places.read_places(path)) == len(rows)  # 서버 검증(기동 실패 조건)을 모두 통과한다


# --- 보호구역 안·출입 제한(구조로 막는다: 이름 목록을 늘리지 않는다) ---


def test_multipolygon_outer_ways_are_stitched_into_rings(bp):
    """학교 면이 여러 way로 나뉜 멀티폴리곤(outer)도 고리로 이어 붙여 판정한다(뒤집힌 way 포함). 닫히지 않는 조각은 버린다."""
    a, b, c, d = (35.0, 129.0), (35.0, 129.01), (35.01, 129.01), (35.01, 129.0)
    rings = bp.stitch_rings([[a, b], [c, b], [c, d, a]])  # 둘째 way는 거꾸로
    assert len(rings) == 1 and set(rings[0]) == {a, b, c, d}
    assert bp.stitch_rings([[a, b], [b, c]]) == []  # 닫히지 않는다
    assert bp.stitch_rings([[a, b, c, d, a]]) == [[a, b, c, d]]  # 이미 닫힌 way


def test_places_inside_protection_zones_are_dropped(bp):
    """보호구역 경계(경찰청 v2 폴리곤)와 표준데이터 시설 원(150m) 안의 장소는 뺀다: 초보 연습 장소로 보호구역 안을 권하지 않는다."""
    square = [(35.1 - 0.003, 129.0 - 0.003), (35.1 - 0.003, 129.0 + 0.003), (35.1 + 0.003, 129.0 + 0.003), (35.1 + 0.003, 129.0 - 0.003)]
    zones = bp.ProtectionZones([square], [(35.2, 129.0)])
    doc = build(bp, [std(no="a", lat=35.1), std(no="b", lat=35.2 + 100 * DEG_M), std(no="c", lat=35.2 + 200 * DEG_M), std(no="d", lat=35.3)],
                osm(lot("w1", 35.102, 129.002, parking="surface", areaM2=9000, name="공원 주차장", access="yes")), zones=zones)  # fmt: skip
    assert sorted(p["lat"] for p in places(doc)) == [round(35.2 + 200 * DEG_M, 6), 35.3]
    assert doc["stats"]["std"]["dropped"] == {"inProtectionZone": 2} and doc["stats"]["osm"]["dropped"] == {"inProtectionZone": 1}
    assert bp.PROTECTION_BUFFER_M == 150


def test_osm_only_lots_need_access_or_operator_confirmed_public(bp):
    """OSM에만 있는 주차장은 운영 주체를 모르므로 access(yes·public·permissive)나 운영 주체(operator:type·ownership 공공)로 공개가
    확인된 것만 받는다("정부서울청사 주차장" 같은 출입 제한 주차장이 이름만으로 들어오지 않게)."""
    lots = [lot("w1", 35.0, 129.0, parking="surface", areaM2=9000, name="정부서울청사 주차장"),
            lot("w2", 35.1, 129.0, parking="surface", areaM2=9000, name="생태공원 주차장", access="yes"),
            lot("w3", 35.2, 129.0, parking="surface", areaM2=9000, name="체육공원 주차장")]  # fmt: skip
    doc = bp.build([], osm(*lots), [], public_osm={"w3"})
    assert sorted(p["name"] for p in places(doc)) == ["생태공원 주차장", "체육공원 주차장"]
    assert doc["stats"]["osm"]["dropped"] == {"notConfirmedPublic": 1}


def test_lots_whose_footprint_touches_a_campus_area_are_dropped(bp):
    """학교 바로 옆 주차장(줄인 학교 이름 "경기 스마트고"처럼 이름으로는 못 거른다)은 주차장 면(등가 반지름)이 학교 면에 닿으면 뺀다."""
    school = ("campus", [(35.0, 129.0), (35.0, 129.002), (35.002, 129.002), (35.002, 129.0)])
    touching = 35.002 + 40 * DEG_M  # 학교 북쪽 경계에서 40m: 9,000㎡ 면(등가 반지름 53m)이 닿는다
    doc = build(bp, [std(no="a", name="경기 스마트고", lat=touching, lon=129.001), std(no="b", lat=35.01, lon=129.001)],
                osm(lot("w1", touching, 129.001, parking="surface", areaM2=9000)), areas=[school])  # fmt: skip
    assert [p["lat"] for p in places(doc)] == [35.01]
    assert doc["stats"]["std"]["dropped"] == {"nextToCampus": 1}


# --- 평면 주차장 확인(OSM 주차장 면이 면수를 담을 만큼 넓다)과 들어가는 자리 ---


def square(lat, lon, side_m, osm_id="w9", parking="surface") -> dict:
    """중심 (lat, lon), 한 변 side_m인 주차장 면(위경도 고리)."""
    h = side_m / 2
    dlat, dlon = h * DEG_M, h * DEG_M / 0.8192  # cos(35°)
    ring = [(lat - dlat, lon - dlon), (lat - dlat, lon + dlon), (lat + dlat, lon + dlon), (lat + dlat, lon - dlon)]
    return {"osm": osm_id, "parking": parking, "ring": ring}


def test_a_standard_lot_is_surface_only_when_an_osm_face_holds_its_spaces(bp):
    # 150면: parking=surface 면은 150 × 20 = 3,000㎡ 이상, 태그 없는 면은 150 × 25 = 3,750㎡ 이상이어야 한다
    rows = [std(no="a", lat=35.0), std(no="b", lat=35.1), std(no="c", lat=35.2), std(no="d", lat=35.3), std(no="e", lat=35.4),
            std(no="f", lat=35.5)]  # fmt: skip
    faces = [
        square(35.0, 129.0, 60, "w1"),  # 3,600㎡ surface → 확인
        square(35.1, 129.0, 50, "w2"),  # 2,500㎡ surface → 모자람
        square(35.2, 129.0, 60, "w3", parking=None),  # 3,600㎡ 태그 없음 → 모자람(3,750 필요)
        square(35.3, 129.0, 70, "w4", parking=None),  # 4,900㎡ 태그 없음 → 확인
        square(35.4, 129.0, 90, "w5", parking="underground"),  # 지하 면은 평면 근거가 아니다
        square(35.5 + 120 * DEG_M, 129.0, 100, "w6"),  # 경계가 장소 점에서 70m: 50m 밖
    ]
    doc = bp.build(rows, osm(), [], faces=faces)
    assert sorted(p["lat"] for p in places(doc)) == [35.0, 35.3]
    assert doc["stats"]["std"]["dropped"] == {"notVerifiedSurface": 4} and doc["stats"]["surfaceCheck"] is True
    assert (bp.SURFACE_M2_PER_SPACE, bp.UNTAGGED_M2_PER_SPACE, bp.FACE_MATCH_M) == (20, 25, 50)


def test_osm_only_lots_without_capacity_need_5000_m2_and_underground_lots_are_unchanged(bp):
    doc = bp.build(
        [std(no="u", name="지하 공영주차장", lat=35.1)],
        osm(lot("w1", 35.0, 129.0, parking="surface", areaM2=6000, name="생태공원 주차장", access="yes"),
            lot("w2", 35.1, 129.0, parking="underground"), lot("e1", 35.1 + 60 * DEG_M, 129.0, kind="entrance", parking="underground")),
        [], faces=[square(35.0, 129.0, 72, "w1")],  # 5,184㎡: 면수를 모르면 5,000㎡ 이상
    )  # fmt: skip
    assert sorted(p["kind"] for p in places(doc)) == ["surface_lot", "underground_lot"]  # 지하는 입구 점 규칙 그대로(면 확인 없음)
    small = bp.build([], osm(lot("w1", 35.0, 129.0, parking="surface", areaM2=6000, name="생태공원 주차장", access="yes")), [],
                     faces=[square(35.0, 129.0, 65, "w1")])  # fmt: skip
    assert places(small) == [] and small["stats"]["osm"]["dropped"] == {"notVerifiedSurface": 1}


def test_the_drive_in_point_is_the_nearest_car_road_point_within_30m_of_the_face(bp):
    face = square(35.0, 129.0, 60, "w1")  # 경계는 중심에서 북쪽 30m
    near_road = {"highway": "residential", "coords": [[35.0 + 50 * DEG_M, 128.99], [35.0 + 50 * DEG_M, 129.01]]}  # 경계에서 20m
    far_road = {"highway": "residential", "coords": [[35.0 - 75 * DEG_M, 128.99], [35.0 - 75 * DEG_M, 129.01]]}  # 45m
    motorway = {"highway": "motorway", "coords": [[35.0 + 35 * DEG_M, 128.99], [35.0 + 35 * DEG_M, 129.01]]}  # 5m지만 들어갈 수 없다
    doc = bp.build([std(no="a")], osm(), [], faces=[face], road_ways=lambda *box: [near_road, far_road, motorway])
    (p,) = places(doc)
    # 북쪽 도로 위, 면 북쪽 변(경도 ±30m)과 마주 보는 자리
    assert abs(p["driveInLat"] - (35.0 + 50 * DEG_M)) < 1e-6 and abs(p["driveInLon"] - 129.0) <= 30 * DEG_M / 0.8192 + 1e-6
    lonely = places(bp.build([std(no="a")], osm(), [], faces=[face], road_ways=lambda *box: [far_road, motorway]))
    assert lonely[0]["driveInLat"] is None  # 30m 안에 들어갈 도로가 없다: 장소는 남고(엔드포인트), 코스는 쓰지 않는다


# --- 실험 빌드 옵션(README 3-3장 "탐구"): 작은 평면 공영(--min-capacity), 공원·하천 옆 주차장(--parks) ---


def test_min_capacity_is_a_build_option_and_the_surface_check_still_applies(bp):
    rows = [std(no="a", cap="40", lat=35.0), std(no="b", cap="40", lat=35.1)]
    faces = [square(35.0, 129.0, 30, "w1"), square(35.1, 129.0, 25, "w2")]  # 900㎡ ≥ 40 × 20, 625㎡ < 800
    assert places(bp.build(rows, osm(), [], faces=faces)) == []  # 기본 하한 100
    doc = bp.build(rows, osm(), [], faces=faces, min_capacity=30)
    assert [p["lat"] for p in places(doc)] == [35.0] and doc["stats"]["minCapacity"] == 30
    assert doc["stats"]["std"]["dropped"] == {"notVerifiedSurface": 1}


def park_face(lat, lon, side_m, osm_id, **tags) -> dict:
    return {**square(lat, lon, side_m, osm_id, parking=tags.pop("parking", None)),
            **{"access": None, "name": None, "capacity": None, "fee": None, **tags}}  # fmt: skip


def nature_square(kind, lat, lon, side_m, name) -> dict:
    ring = square(lat, lon, side_m)["ring"]
    return {"kind": kind, "name": name, "line": ring + ring[:1], "closed": True}


def test_park_and_riverside_lots_need_confirmed_public_access_2000_m2_and_an_honest_name(bp):
    """공원·하천 옆 주차장(park_lots): 공개 확인(access yes·public / 공공 운영 주체 / 표준데이터 공영과 겹침 / 공원 면 안에 완전히 듦)이
    있어야 하고, 이름은 자기 이름 → 담고 있는 공원 + " 주차장" → 30m 안 하천 + " 둔치 주차장"이다. 근거가 없으면 뺀다."""
    park = nature_square("park", 35.0, 129.0, 400, "삼락생태공원")
    river_lon = 129.0 + 70 * DEG_M / 0.8192
    river = {"kind": "river", "name": "낙동강", "line": [(35.2 - 0.01, river_lon), (35.2 + 0.01, river_lon)], "closed": False}
    edge = 35.0 + 200 * DEG_M + 28 * DEG_M  # 공원 북쪽 변 바로 밖(맞닿음, 면 한 변 50m의 중심)
    faces = [
        park_face(35.0, 129.0, 50, "w1"),  # 공원 안 2,500㎡, 이름 없음 → "삼락생태공원 주차장"(park)
        park_face(35.0 + 150 * DEG_M, 129.0, 50, "w2", name="생태공원 제1주차장"),  # 공원 안, 자기 이름(osm)
        park_face(35.0 - 150 * DEG_M, 129.0, 40, "w3"),  # 1,600㎡: 작다
        park_face(35.0 - 100 * DEG_M, 129.0 + 100 * DEG_M, 50, "w4", access="private"),  # 사유
        park_face(35.2, 129.0, 50, "w5", access="yes"),  # 하천 선에서 45m: 공개지만 하천 이름을 쓸 거리가 아니다 → 이름 없음
        park_face(35.2, 129.0 + 45 * DEG_M / 0.8192, 50, "w9", access="yes"),  # 하천에서 0m → "낙동강 둔치 주차장"(river)
        park_face(edge, 129.0, 50, "w6", name="KT 목동지점 주차장"),  # 공원에 맞닿았을 뿐, 공개 근거 없음 → 뺀다
        park_face(edge, 129.0 + 0.002, 50, "w7", name="체육공원 주차장", operator="부산광역시 사상구"),  # 공공 운영 주체
        park_face(35.4, 129.0, 50, "w8", parking="underground", access="yes"),
    ]
    doc = bp.build([], osm(), [], faces=faces, nature=[park, river])
    got = {p["name"]: p["nameFrom"] for p in places(doc)}
    assert got == {"삼락생태공원 주차장": "park", "생태공원 제1주차장": "osm", "낙동강 둔치 주차장": "river", "체육공원 주차장": "osm"}
    assert all(p["schedule"] == [None, None, None] and p["sources"] == ["osm"] for p in places(doc))  # 운영 시간 모름 → openNow null
    parks = doc["stats"]["parks"]
    assert (parks["notConfirmedPublic"], parks["unnamed"], parks["kept"]) == (1, 1, 4)
    assert places(bp.build([], osm(), [], faces=faces)) == []  # nature 없이는 넣지 않는다


def test_a_standard_public_lot_on_the_face_confirms_it_public(bp):
    park = nature_square("park", 35.0, 129.0, 400, "공원")
    face = park_face(35.0 + 228 * DEG_M, 129.0, 50, "w1", name="공원 앞 주차장")  # 공원 밖에 맞닿음
    doc = bp.build([std(no="s", cap="40", lat=35.0 + 228 * DEG_M)], osm(), [], faces=[face], nature=[park])
    assert [p["name"] for p in places(doc)] == ["공원 앞 주차장"]  # 표준데이터 공영(40면이라 장소는 아니다)이 그 자리에 있다


def test_lakes_count_as_water_nearby_but_never_name_a_riverside_lot(bp):
    lake = nature_square("lake", 35.0, 129.0, 200, "경포호")
    face = park_face(35.0 + 115 * DEG_M, 129.0, 30, "w1", access="yes")  # 호수 면에서 0m, 900㎡ → 작다
    big = park_face(35.0 + 125 * DEG_M, 129.0, 50, "w2", access="yes")  # 2,500㎡, 이름 근거 없음(호수는 "둔치"가 아니다)
    doc = bp.build([], osm(), [], faces=[face, big], nature=[lake])
    assert places(doc) == [] and doc["stats"]["parks"]["unnamed"] == 1


# --- 주차장 안 통로 순환(aisleLoop) ---


def rect(lat, lon, h_m, w_m):
    """중심 (lat, lon), 남북 h_m · 동서 w_m 직사각형 꼭짓점(반시계: 남서 → 남동 → 북동 → 북서)."""
    dlat, dlon = h_m / 2 * DEG_M, w_m / 2 * DEG_M / 0.8192
    return [(lat - dlat, lon - dlon), (lat - dlat, lon + dlon), (lat + dlat, lon + dlon), (lat + dlat, lon - dlon)]


def test_the_aisle_loop_starts_and_ends_at_the_entry_and_respects_oneway(bp):
    face = square(35.0, 129.0, 80, "w1")["ring"]
    sw, se, ne, nw = rect(35.0, 129.0, 50, 50)
    entry = (35.0 - 45 * DEG_M, 129.0 - 25 * DEG_M / 0.8192)  # 남서 모서리에서 남쪽 20m(면 밖 도로 점)
    ring_way = {"line": [sw, se, ne, nw, sw], "oneway": None}
    loop = bp.aisle_loop(face, entry, bp.Aisles([ring_way]))
    assert loop["path"][0] == loop["path"][-1] == [round(entry[0], 6), round(entry[1], 6)]
    assert 195 <= loop["lengthM"] <= 245  # 통로 한 바퀴 200m + 들어가고 나오는 연결 20m × 2
    # 일방통행: 한 바퀴를 이루는 두 way가 서로 맞서면(둘 다 남서에서 출발) 돌아올 수 없다
    a = {"line": [sw, se, ne], "oneway": "yes"}
    b = {"line": [sw, nw, ne], "oneway": "yes"}
    assert bp.aisle_loop(face, entry, bp.Aisles([a, b])) is None
    b_back = {"line": [ne, nw, sw], "oneway": "yes"}  # 북동에서 남서로: 한 방향 한 바퀴
    assert bp.aisle_loop(face, entry, bp.Aisles([a, b_back]))["lengthM"] >= 200


def test_no_aisle_loop_for_dead_ends_short_loops_far_entries_or_aisles_outside_the_face(bp):
    face = square(35.0, 129.0, 80, "w1")["ring"]
    sw, se, ne, nw = rect(35.0, 129.0, 50, 50)
    entry = (35.0 - 45 * DEG_M, 129.0 - 25 * DEG_M / 0.8192)
    assert bp.aisle_loop(face, entry, bp.Aisles([{"line": [sw, se, ne], "oneway": None}])) is None  # 막다른 통로
    small = rect(35.0 - 15 * DEG_M, 129.0 - 15 * DEG_M / 0.8192, 15, 15)  # 한 바퀴 60m < 100m
    assert bp.aisle_loop(face, entry, bp.Aisles([{"line": [*small, small[0]], "oneway": None}])) is None
    far = (35.0 - 140 * DEG_M, 129.0)  # 통로에서 100m 넘게 떨어진 들어가는 자리
    assert bp.aisle_loop(face, far, bp.Aisles([{"line": [sw, se, ne, nw, sw], "oneway": None}])) is None
    outside = rect(35.01, 129.0, 50, 50)
    assert bp.aisle_loop(face, entry, bp.Aisles([{"line": [*outside, outside[0]], "oneway": None}])) is None


def test_the_layer_gets_aisle_loops_only_when_aisles_are_given(bp):
    sw, se, ne, nw = rect(35.0, 129.0, 50, 50)
    road = {"highway": "residential", "coords": [[35.0 - 45 * DEG_M, 128.99], [35.0 - 45 * DEG_M, 129.01]]}
    args = ([std(no="a")], osm(), [])
    kw = {"faces": [square(35.0, 129.0, 80, "w1")], "road_ways": lambda *box: [road]}
    with_aisles = places(bp.build(*args, **kw, aisles=[{"line": [sw, se, ne, nw, sw], "oneway": None}]))
    assert with_aisles[0]["aisleLoop"]["lengthM"] >= 200
    assert places(bp.build(*args, **kw))[0]["aisleLoop"] is None


# --- 붐비는 자리(역·시장·환승 주차장)는 첫 연습 장소에서 뺀다(이름 목록이 아니라 OSM 근거) ---


def test_lots_by_a_station_or_a_market_or_tagged_park_and_ride_are_dropped(bp):
    rows = [std(no="a", lat=35.0), std(no="b", lat=35.1), std(no="c", lat=35.2), std(no="d", lat=35.3)]
    faces = [square(35.0, 129.0, 60, "w1"), square(35.1, 129.0, 60, "w2"), square(35.2, 129.0, 60, "w3"),
             {**square(35.3, 129.0, 60, "w4"), "parkRide": "yes"}]  # fmt: skip
    busy = [{"kind": "station", "lat": 35.0 + 110 * DEG_M, "lon": 129.0},  # 면 북쪽 변(30m)에서 80m: 역 근처
            {"kind": "market", "lat": 35.1 + 120 * DEG_M, "lon": 129.0},  # 90m: 시장 근처
            {"kind": "station", "lat": 35.2 + 200 * DEG_M, "lon": 129.0}]  # 170m: 멀다  # fmt: skip
    doc = bp.build(rows, osm(), [], faces=faces, busy=busy)
    assert [p["lat"] for p in places(doc)] == [35.2]
    assert doc["stats"]["busyDropped"] == {"nearStation": 1, "nearMarket": 1, "parkAndRide": 1}
    assert len(places(bp.build(rows, osm(), [], faces=faces))) == 4  # 근거를 주지 않으면(옛 빌드·시험) 그대로
