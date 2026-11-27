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
