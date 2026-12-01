"""수집 스크립트의 요청 규칙(scripts/collect_facilities.py). 네트워크는 쓰지 않는다."""

import importlib.util
import urllib.error
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "collect_facilities.py"


@pytest.fixture
def cf(monkeypatch):
    spec = importlib.util.spec_from_file_location("collect_facilities", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module.time, "sleep", lambda s: module.slept.append(s), raising=True)
    module.slept = []
    return module


def test_service_key_endpoints_are_https(cf):
    urls = [ds["url"] for ds in cf.STD_API.values()] + [cf.BUMPS_URL, cf.ZONE_FCLTY_URL]
    assert all(u.startswith("https://") for u in urls)


@pytest.mark.parametrize("name", ["serviceKey", "ServiceKey"])
def test_get_refuses_to_send_service_key_over_http(cf, monkeypatch, name):
    def no_network(*args, **kwargs):
        raise AssertionError("요청을 보내면 안 된다")

    monkeypatch.setattr(cf._OPENER, "open", no_network)
    with pytest.raises(ValueError, match="https"):
        cf._get(f"http://api.data.go.kr/openapi/x?{name}=SECRET&pageNo=1")


def test_get_retries_three_times_with_growing_waits_and_hides_url(cf, monkeypatch):
    calls = []

    def timeout(request, timeout):
        calls.append(request.full_url)
        raise urllib.error.URLError("timed out")

    monkeypatch.setattr(cf._OPENER, "open", timeout)
    with pytest.raises(SystemExit) as e:
        cf._get("https://apis.data.go.kr/x?serviceKey=SECRET")
    assert len(calls) == 3
    assert cf.slept == [10, 30] and cf.slept == sorted(cf.slept)
    assert "SECRET" not in str(e.value) and "apis.data.go.kr" not in str(e.value)
    assert cf.CALL_GAP_S >= 1


def test_get_does_not_follow_redirects_so_the_key_cannot_leak(cf, monkeypatch):
    """https 주소가 http(또는 다른 곳)로 리다이렉트해도 따라가지 않는다: 서비스키 쿼리가 평문으로 다시 나가지 않게.
    네트워크 없이: 진짜 urllib 리다이렉트 처리 앞에 응답을 지어내는 가짜 처리기를 둔다."""
    import email.message
    import io
    import urllib.request
    import urllib.response

    seen = []

    class FakeNet(urllib.request.BaseHandler):
        handler_order = 100  # 기본 HTTP(S) 처리기보다 먼저

        def https_open(self, req):
            seen.append(req.full_url)
            headers = email.message.Message()
            headers["Location"] = "http://apis.data.go.kr/x?serviceKey=SECRET"
            resp = urllib.response.addinfourl(io.BytesIO(b""), headers, req.full_url, code=302)
            resp.msg = "Found"
            return resp

        def http_open(self, req):
            seen.append(req.full_url)
            raise AssertionError("http로 따라가면 안 된다")

    monkeypatch.setattr(cf, "_OPENER", urllib.request.build_opener(cf.NoRedirect, FakeNet))
    with pytest.raises(SystemExit) as e:
        cf._get("https://apis.data.go.kr/x?serviceKey=SECRET")
    assert seen == ["https://apis.data.go.kr/x?serviceKey=SECRET"]
    assert "SECRET" not in str(e.value) and "리다이렉트" in str(e.value)
    assert cf.slept == []  # 다시 시도하지 않는다


def _fake_body(cf, monkeypatch, body: bytes):
    monkeypatch.setattr(cf, "_get", lambda url: body)


def test_rti_call_stops_on_a_non_normal_result_code_and_keeps_the_gap(cf, monkeypatch):
    _fake_body(cf, monkeypatch, b'{"header": {"resultCode": "K22", "resultMsg": "SERVICE_KEY_IS_NOT_REGISTERED"}}')
    with pytest.raises(SystemExit) as e:
        cf._rti_call("SECRET", {"pageNo": 1})
    assert "K22" in str(e.value) and "SECRET" not in str(e.value)
    assert cf.slept == [cf.RTI_CALL_GAP_S] and cf.RTI_CALL_GAP_S >= 3
    assert cf.RTI_URL.startswith("https://")


def test_rti_call_treats_no_data_as_zero_rows(cf, monkeypatch):
    _fake_body(cf, monkeypatch, b'{"header": {"resultCode": "K3", "resultMsg": "NODATA_ERROR"}}')
    assert cf._rti_call("SECRET", {"stdgCd": "2600000000"})["body"]["totalCount"] == 0


def test_rti_call_refuses_to_keep_a_response_that_echoes_the_key(cf, monkeypatch):
    _fake_body(cf, monkeypatch, b'{"header": {"resultCode": "K0"}, "echo": "SECRET"}')
    with pytest.raises(SystemExit) as e:
        cf._rti_call("SECRET", {"pageNo": 1})
    assert "SECRET" not in str(e.value)


# --- zone-list: 경찰청 전국 보호구역 현황(15142010) ---


def zone_page(total, n):
    import json

    return json.dumps({"response": {"header": {"resultCode": "00", "resultMsg": "성공"},
                                    "body": {"items": {"item": [{"ptznMngNo": i} for i in range(n)]}, "totalCount": total}}}).encode()


EMPTY_ZONE_PAGE = '{"response":{"header":{"resultCode":"ERR_03","resultMsg":"조회된 데이터가 없습니다. : 0건"}}}'.encode()


def test_zone_list_endpoint_is_https(cf):
    assert cf.ZONE_LIST_URL.startswith("https://")


def test_zone_list_page_reads_total_and_rows(cf):
    assert cf.zone_list_page(zone_page(49, 49)) == (49, 49)
    assert cf.zone_list_page(EMPTY_ZONE_PAGE) == (0, 0)
    assert cf.zone_list_page(b'{"response":{"header":{"resultCode":"22","resultMsg":"LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR"}}}') == (None, 0)
    assert cf.zone_list_page(b"<html>gateway</html>") == (None, 0)


@pytest.fixture
def zone_run(cf, monkeypatch, tmp_path):
    """가짜 게이트웨이: sggCd·pageNo로 응답을 고른다. 부른 (시군구, 쪽) 목록을 돌려준다."""
    import urllib.parse

    calls, pages = [], {}
    monkeypatch.setattr(cf, "ZONE_LIST_RAW", tmp_path / "raw")
    monkeypatch.setattr(cf, "service_key", lambda: "SECRET")

    def fake_get(url):
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        calls.append((q["sggCd"][0], int(q["pageNo"][0])))
        return pages[calls[-1]]

    monkeypatch.setattr(cf, "_get", fake_get)
    sgg = tmp_path / "sgg.txt"
    return calls, pages, sgg, tmp_path / "raw" / "20261201"


def test_zone_list_pages_through_each_district_and_keeps_empty_answers(cf, zone_run):
    calls, pages, sgg, out = zone_run
    sgg.write_text("26410\n11110\n41110\n")
    pages.update({("26410", 1): zone_page(1500, 1000), ("26410", 2): zone_page(1500, 500), ("11110", 1): EMPTY_ZONE_PAGE, ("41110", 1): zone_page(3, 3)})
    cf.zone_list("20261201", sgg, max_calls=10)
    assert calls == [("26410", 1), ("26410", 2), ("11110", 1), ("41110", 1)]
    assert sorted(p.name for p in out.glob("*.json.gz")) == ["11110_p001.json.gz", "26410_p001.json.gz", "26410_p002.json.gz", "41110_p001.json.gz"]
    manifest = __import__("json").loads((out / "manifest.json").read_text())
    assert manifest["rows"] == 1503 and manifest["sggCodes"] == 3 and len(manifest["pages"]) == 4


def test_zone_list_stops_at_the_call_cap_and_resumes_without_refetching(cf, zone_run):
    calls, pages, sgg, out = zone_run
    sgg.write_text("26410\n11110\n41110\n")
    pages.update({("26410", 1): zone_page(2, 2), ("11110", 1): EMPTY_ZONE_PAGE, ("41110", 1): zone_page(3, 3)})
    cf.zone_list("20261201", sgg, max_calls=2)
    assert calls == [("26410", 1), ("11110", 1)] and not (out / "manifest.json").exists()
    cf.zone_list("20261201", sgg, max_calls=2)
    assert calls[2:] == [("41110", 1)] and (out / "manifest.json").exists()


def test_zone_list_does_not_save_an_error_answer_and_stops(cf, zone_run):
    calls, pages, sgg, out = zone_run
    sgg.write_text("26410\n11110\n")
    pages[("26410", 1)] = b'{"response":{"header":{"resultCode":"22","resultMsg":"LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR"}}}'
    with pytest.raises(SystemExit):
        cf.zone_list("20261201", sgg, max_calls=10)
    assert calls == [("26410", 1)] and list(out.glob("*.json.gz")) == []


def test_zone_list_refuses_to_save_an_answer_that_echoes_the_key(cf, zone_run):
    calls, pages, sgg, out = zone_run
    sgg.write_text("26410\n")
    pages[("26410", 1)] = zone_page(1, 1) + b"SECRET"
    with pytest.raises(SystemExit):
        cf.zone_list("20261201", sgg, max_calls=10)
    assert list(out.glob("*.json.gz")) == []


# --- zone-fclty: 경찰청 전국 보호구역 시설물 현황(15142023) ---

# 2026-12-01 실측: 시설물이 없는 종류는 body 없이 이 헤더로 온다(금정구 49곳 × 3종 중 24회)
EMPTY_FCLTY_PAGE = '{"response":{"header":{"resultCode":"ERR_03","resultMsg":"조회된 데이터가 없습니다. : 0건"}}}'.encode()


@pytest.fixture
def fclty_run(cf, monkeypatch, tmp_path):
    """가짜 게이트웨이: (관리번호, 종류, 쪽)으로 응답을 고른다. 부른 목록을 돌려준다."""
    import urllib.parse

    calls, pages = [], {}
    monkeypatch.setattr(cf, "RAW", tmp_path / "raw")
    monkeypatch.setattr(cf, "service_key", lambda: "SECRET")

    def fake_get(url):
        parts = urllib.parse.urlsplit(url)
        q = urllib.parse.parse_qs(parts.query)
        calls.append((q["ptznMngNo"][0], parts.path.rsplit("/", 1)[1], int(q["pageNo"][0])))
        return pages.get(calls[-1], EMPTY_FCLTY_PAGE)

    monkeypatch.setattr(cf, "_get", fake_get)
    zones = tmp_path / "zones.txt"
    return calls, pages, zones, tmp_path / "raw" / "zone_facilities" / "20261201"


def test_zone_fclty_keeps_empty_answers_and_does_not_refetch(cf, fclty_run):
    calls, pages, zones, out = fclty_run
    zones.write_text("A\n")
    pages[("A", "polygonlist", 1)] = zone_page(2, 2)
    cf.zone_fclty("20261201", zones, max_calls=10)
    assert calls == [("A", "polygonlist", 1), ("A", "linelist", 1), ("A", "pointlist", 1)]
    assert sorted(p.name for p in out.glob("*.json.gz")) == ["A_linelist_p001.json.gz", "A_pointlist_p001.json.gz", "A_polygonlist_p001.json.gz"]
    cf.zone_fclty("20261201", zones, max_calls=10)
    assert len(calls) == 3


def test_zone_fclty_pages_through_a_zone_past_one_page(cf, fclty_run):
    """한 쪽은 numOfRows(1000)까지다. 금정구 264101008812 polygonlist는 8,374행이었다(2026-12-01)."""
    calls, pages, zones, out = fclty_run
    zones.write_text("A\nB\n")
    pages.update({("A", "polygonlist", 1): zone_page(2500, 1000), ("A", "polygonlist", 2): zone_page(2500, 1000),
                  ("A", "polygonlist", 3): zone_page(2500, 500)})
    cf.zone_fclty("20261201", zones, max_calls=20)
    assert calls[:4] == [("A", "polygonlist", 1), ("A", "polygonlist", 2), ("A", "polygonlist", 3), ("A", "linelist", 1)]
    assert len(calls) == 8 and (out / "A_polygonlist_p003.json.gz").exists()
    manifest = __import__("json").loads((out / "manifest.json").read_text())
    assert manifest["rows"] == 2500 and manifest["zones"] == 2 and len(manifest["pages"]) == 8


def test_zone_fclty_resumes_a_cut_zone_from_the_missing_page(cf, fclty_run):
    calls, pages, zones, out = fclty_run
    zones.write_text("A\n")
    pages.update({("A", "polygonlist", 1): zone_page(1500, 1000), ("A", "polygonlist", 2): zone_page(1500, 500)})
    cf.zone_fclty("20261201", zones, max_calls=1)
    assert calls == [("A", "polygonlist", 1)] and not (out / "manifest.json").exists()
    cf.zone_fclty("20261201", zones, max_calls=10)
    assert calls[1:] == [("A", "polygonlist", 2), ("A", "linelist", 1), ("A", "pointlist", 1)]
    assert (out / "manifest.json").exists()


def test_zone_fclty_does_not_save_an_error_answer_and_stops(cf, fclty_run):
    calls, pages, zones, out = fclty_run
    zones.write_text("A\nB\n")
    pages[("A", "polygonlist", 1)] = b'{"response":{"header":{"resultCode":"22","resultMsg":"LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR"}}}'
    with pytest.raises(SystemExit):
        cf.zone_fclty("20261201", zones, max_calls=10)
    assert calls == [("A", "polygonlist", 1)] and list(out.glob("*.json.gz")) == []


def test_zone_fclty_refuses_to_save_an_answer_that_echoes_the_key(cf, fclty_run):
    calls, pages, zones, out = fclty_run
    zones.write_text("A\n")
    pages[("A", "polygonlist", 1)] = zone_page(1, 1) + b"SECRET"
    with pytest.raises(SystemExit) as e:
        cf.zone_fclty("20261201", zones, max_calls=10)
    assert list(out.glob("*.json.gz")) == [] and "SECRET" not in str(e.value)


def test_zone_list_page_does_not_take_a_quota_error_mentioning_a_count_for_no_data(cf):
    # "300건" 안에 "0건"이 들어 있다: 메시지 글자로 0건을 판정하면 한도 초과 응답이 정상 0건으로 저장된다
    quota = '{"response":{"header":{"resultCode":"22","resultMsg":"일일 트래픽 300건 초과"}}}'.encode()
    assert cf.zone_list_page(quota) == (None, 0)
    assert cf.zone_list_page(b'{"response":{"header":{"resultCode":"00","resultMsg":"OK"},"body":{"totalCount":0}}}') == (0, 0)


# --- 배포 전 점검 L5–L7 ---


def test_paging_follows_rows_received_not_rows_requested(cf, zone_run):
    """서버가 한 쪽에 1000행보다 적게 줘도 totalCount까지 다음 쪽을 받는다."""
    calls, pages, sgg, out = zone_run
    sgg.write_text("26410\n")
    pages.update({("26410", 1): zone_page(1500, 1000), ("26410", 2): zone_page(1500, 300), ("26410", 3): zone_page(1500, 200)})
    cf.zone_list("20261201", sgg, max_calls=10)
    assert calls == [("26410", 1), ("26410", 2), ("26410", 3)]
    assert __import__("json").loads((out / "manifest.json").read_text())["rows"] == 1500


def test_paging_stops_loudly_when_rows_run_out_before_total(cf, zone_run):
    calls, pages, sgg, out = zone_run
    sgg.write_text("26410\n")
    pages.update({("26410", 1): zone_page(1500, 1000), ("26410", 2): zone_page(1500, 0)})
    with pytest.raises(SystemExit):
        cf.zone_list("20261201", sgg, max_calls=10)
    assert not (out / "manifest.json").exists()


@pytest.mark.parametrize("echo", [b"SE/CRET", b"SE%2FCRET"])
def test_url_encoded_key_echo_is_caught_too(cf, zone_run, monkeypatch, echo):
    calls, pages, sgg, out = zone_run
    monkeypatch.setattr(cf, "service_key", lambda: "SE/CRET")
    sgg.write_text("26410\n")
    pages[("26410", 1)] = b'{"response":{"header":{"resultCode":"99","resultMsg":"bad key ' + echo + b'"}}}'
    with pytest.raises(SystemExit) as e:
        cf.zone_list("20261201", sgg, max_calls=10)
    assert list(out.glob("*.json.gz")) == [] and "CRET" not in str(e.value)


def test_zone_fclty_reads_files_saved_under_the_old_name_as_page_one(cf, fclty_run):
    import gzip

    calls, pages, zones, out = fclty_run
    zones.write_text("A\n")
    out.mkdir(parents=True)
    for op in ("polygonlist", "linelist", "pointlist"):
        (out / f"A_{op}.json.gz").write_bytes(gzip.compress(zone_page(2, 2)))
    cf.zone_fclty("20261201", zones, max_calls=10)
    assert calls == []
    assert __import__("json").loads((out / "manifest.json").read_text())["rows"] == 6


KEY = "Ab+c/D9=="  # 공공데이터포털 키처럼 +·/·=가 든 값


@pytest.mark.parametrize("echo", [
    KEY,  # 원문
    "Ab%2Bc%2FD9%3D%3D",  # quote(safe="")
    "Ab%2bc%2fD9%3d%3d",  # 소문자 퍼센트 인코딩
    "Ab%2Bc%2FD9%3D%3D".replace("%2B", "+"),  # 섞인 꼴
    "Ab%2Bc/D9==",  # quote(safe="/=")
])
def test_has_key_sees_every_encoding_of_the_key(cf, echo):
    assert cf.has_key(f'{{"msg": "bad key {echo}"}}'.encode(), KEY)


def test_has_key_sees_quote_plus_form(cf):
    import urllib.parse

    assert cf.has_key(urllib.parse.quote_plus("a b+c").encode(), "a b+c")  # "a+b%2Bc"
    assert not cf.has_key(b"nothing here", KEY)


def test_a_4xx_body_that_echoes_the_key_is_not_printed(cf, monkeypatch):
    import io
    import urllib.parse

    def echo(request, timeout):
        url = request.full_url
        body = f"<error>SERVICE_KEY_IS_NOT_REGISTERED {url.split('serviceKey=')[1].split('&')[0]}</error>".encode()
        raise urllib.error.HTTPError(url, 401, "Unauthorized", {}, io.BytesIO(body))

    monkeypatch.setattr(cf._OPENER, "open", echo)
    with pytest.raises(SystemExit) as e:
        cf._get("https://apis.data.go.kr/x?" + urllib.parse.urlencode({"serviceKey": KEY, "pageNo": 1}))
    message = str(e.value)
    assert "401" in message and "서비스키" in message
    assert not cf.has_key(message.encode(), KEY) and "Ab" not in message


def test_a_4xx_body_without_the_key_is_still_shown(cf, monkeypatch):
    import io

    def plain(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 400, "Bad", {}, io.BytesIO(b"INVALID_REQUEST_PARAMETER_ERROR"))

    monkeypatch.setattr(cf._OPENER, "open", plain)
    with pytest.raises(SystemExit, match="INVALID_REQUEST_PARAMETER_ERROR"):
        cf._get("https://apis.data.go.kr/x?serviceKey=SECRET&pageNo=1")


# --- _paged(과속방지턱·표준데이터 OpenAPI): 키가 되돌아온 응답은 저장도 출력도 하지 않는다 ---


@pytest.mark.parametrize("echo", [b"SE/CRET", b"SE%2FCRET"])
def test_paged_refuses_answers_that_echo_the_key(cf, monkeypatch, tmp_path, echo):
    monkeypatch.setattr(cf, "RAW", tmp_path / "raw")
    monkeypatch.setattr(cf, "service_key", lambda: "SE/CRET")
    good = b'{"response":{"body":{"totalCount":1,"items":{"item":[{"a":1}]}},"k":"' + echo + b'"}}'
    bad = b'{"oops":"' + echo + b'"}'
    for body in (good, bad):
        monkeypatch.setattr(cf, "_get", lambda url, body=body: body)
        with pytest.raises(SystemExit) as e:
            cf._paged("t", "https://example.invalid/x", "20261201", {}, lambda d: d.get("response", {}).get("body", {}).get("totalCount"),
                      lambda d: d["response"]["body"]["items"]["item"], 5, "test", "0")
        assert "CRET" not in str(e.value)
        assert not any(p.is_file() for p in (tmp_path / "raw").rglob("*"))
