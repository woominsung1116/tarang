"""도로 시설 공공데이터 원문을 내려받는다(가공 없음). 레이어 만들기는 build_facility_layers.py.

원문은 data/public/facilities/raw/<slug>/<YYYYMMDD>/ 에 받은 그대로(gzip) 두고 manifest.json에 행 수·해시를 적는다.
같은 날짜 폴더에 이미 있는 페이지는 다시 받지 않는다(끊겨도 이어받기, 호출 한도 절약).

  std       공공데이터포털 표준데이터 "파일 다운로드" 공개 엔드포인트(로그인·키 없음, collect_zones.py와 같은 방식).
            한 번에 5만 행까지만 준다. 5만에서 잘린 데이터셋은 manifest에 truncated=true.
  bumps     행정안전부 과속방지턱정보 조회서비스(15155087, 서비스키, 개발계정 10,000건/일). 전국 약 14만 행. 한 번에 100행까지만 줘서 약 1,420회(--max-calls 1500)
  std-api   표준데이터 OpenAPI(15028194 안전표지, 15028198 신호등, 15028201 횡단보도. 서비스키, 각 10,000건/일): 5만 행 한도 없는 전체 행
  files     포털 파일데이터 CSV(로그인·키 없음): 서울특별시 신호등(T-GIS 보유) 15113147
  zone-fclty  경찰청 전국 보호구역 시설물 현황(15142023, 서비스키, 개발계정 300건/일): 보호구역관리번호마다 point/line/polygon 3회.
            --zones 파일(관리번호 한 줄에 하나)과 --max-calls로 하루 한도 안에서만 부른다
  zone-list   경찰청 전국 보호구역 현황(15142010, 서비스키, 개발계정 300건/일): 시군구코드마다 보호구역 목록과 실제 경계.
            --sgg 파일(시군구코드 한 줄에 하나, 기본 data/public/zones/sgg_codes.txt). 원문은 data/public/zones/raw/police_zone_list/<YYYYMMDD>/
  rti-crossroads  교통안전 신호등 실시간 정보의 교차로 맵 정보(15157604 /crsrd_map_info, 서비스키, 개발계정 5,000건/일).
            전국 약 4,200행. 원문은 data/public/signals/rti/crsrd_map_info/<YYYYMMDD>/. 호출 사이 RTI_CALL_GAP_S초,
            응답 결과 코드가 K0가 아니면(키 오류 포함) 바로 멈춘다. --region 지자체코드로 그 지역 건수만 볼 수 있다(1회)

서비스키: 환경변수 TARAANG_DATA_GO_KR_KEY 또는 course-engine/.env. 키는 출력·저장하지 않는다(오류 메시지에도 URL을 넣지 않는다).
활용신청이 안 된 API는 403 SERVICE_KEY_IS_NOT_REGISTERED_ERROR가 온다: 그 데이터셋은 건너뛰고 다음으로 간다.

사용: uv run python scripts/collect_facilities.py std|bumps|std-api|files|zone-fclty|zone-list|rti-crossroads [--only slug,...] [--max-calls N]
"""

import argparse
import gzip
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "public" / "facilities" / "raw"
PORTAL = "https://www.data.go.kr"
UA = {"User-Agent": "taraang-course-engine/0.1 (public data collection)", "Accept": "application/json"}
API_KEY_ENV = "TARAANG_DATA_GO_KR_KEY"
STD_LIMIT = 50_000  # 포털 표준 내려받기가 주는 최대 행 수

STD = {
    "cameras": {"pk": "15028200", "name": "전국무인교통단속카메라표준데이터"},
    "parking": {"pk": "15012896", "name": "전국주차장정보표준데이터"},
    "safety_signs": {"pk": "15028194", "name": "전국도로안전표지표준데이터"},
    "traffic_lights": {"pk": "15028198", "name": "전국신호등표준데이터"},
    "crosswalks": {"pk": "15028201", "name": "전국횡단보도표준데이터"},
    "oneway_roads": {"pk": "15028199", "name": "전국일방통행도로표준데이터"},
    "bus_lanes": {"pk": "15028197", "name": "전국버스전용차로정보표준데이터"},
    "pedestrian_priority_roads": {"pk": "15028202", "name": "전국보행자우선도로표준데이터"},
}
STD_API = {
    "safety_signs_api": {"pk": "15028194", "url": "https://api.data.go.kr/openapi/tn_pubr_public_road_safety_mark_api"},
    "traffic_lights_api": {"pk": "15028198", "url": "https://api.data.go.kr/openapi/tn_pubr_public_traffic_light_api"},
    "crosswalks_api": {"pk": "15028201", "url": "https://api.data.go.kr/openapi/tn_pubr_public_crosswalk_api"},
}
BUMPS_URL = "https://apis.data.go.kr/1741000/speed_bump_info/info"
ZONE_FCLTY_URL = "https://apis.data.go.kr/1320000/safetyzonefcltyinfo"
PAGE = 1000
# 서비스키 API는 한 프로세스로만, 천천히 부른다. 2026-11-26에 두 프로세스를 나란히 돌리고 타임아웃마다 곧바로 다시 부르다가
# 게이트웨이(api·apis.data.go.kr)가 이 PC에서 응답하지 않게 됐다(차단인지 장애인지는 가리지 못함)
CALL_GAP_S = 1.0  # 호출 사이 간격
MAX_TRIES = 3
RETRY_WAIT_S = (10, 30)  # 실패 뒤 기다리는 시간(초): 첫 재시도 전, 둘째 재시도 전


class NotRegistered(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """리다이렉트를 따라가지 않는다: https 주소가 http나 다른 호스트로 보내도 서비스키 쿼리가 다시 나가지 않게(3xx는 HTTPError)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(NoRedirect)


def _query_key(url: str) -> str:
    """주소 쿼리의 서비스키 값(이름은 대소문자 무관). 없으면 ""."""
    query = urllib.parse.urlsplit(url).query
    return next((v for k, v in urllib.parse.parse_qsl(query) if k.lower() == "servicekey"), "")


def _get(url: str, tries: int = MAX_TRIES) -> bytes:
    """5xx·타임아웃은 간격을 늘려 가며(RETRY_WAIT_S) 다시 시도. 오류 메시지에 URL(키 포함)을 넣지 않는다. 리다이렉트는 따라가지 않는다.

    서비스키가 붙은 주소는 https만 보낸다: http면 키가 평문으로 나가므로 요청하지 않고 ValueError."""
    if "servicekey=" in url.lower() and not url.lower().startswith("https://"):
        raise ValueError("서비스키가 붙은 요청은 https 주소로만 보낸다")
    for attempt in range(tries):
        try:
            with _OPENER.open(urllib.request.Request(url, headers=UA), timeout=180) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if 300 <= e.code < 400:
                raise SystemExit(f"HTTP {e.code}: 리다이렉트는 따라가지 않는다(서비스키 보호)") from None
            body = e.read()  # 키 검사는 자르기 전 전체 본문으로 한다(잘린 자리에 키가 걸치면 has_key가 놓친다)
            if e.code == 403 and b"NOT_REGISTERED" in body[:400]:
                raise NotRegistered from None
            if e.code < 500 and e.code != 429:
                key = _query_key(url)
                if key and has_key(body, key):  # 오류 본문이 키를 되돌려 주면 출력하지 않는다
                    raise SystemExit(f"HTTP {e.code}: 응답 본문에 서비스키가 들어 있어 출력하지 않는다") from None
                raise SystemExit(f"HTTP {e.code}: {body.decode('utf-8', 'replace')[:200]}") from None
            err = f"HTTP {e.code}"
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            err = type(e).__name__
        if attempt == tries - 1:
            raise SystemExit(f"요청 실패({err}), {tries}번 시도")
        time.sleep(RETRY_WAIT_S[min(attempt, len(RETRY_WAIT_S) - 1)])
    raise AssertionError


def service_key() -> str:
    key = os.environ.get(API_KEY_ENV, "")
    env = ROOT / ".env"
    if not key and env.exists():
        for line in env.read_text().splitlines():
            if line.startswith(API_KEY_ENV + "="):
                key = line.split("=", 1)[1].strip().strip("'\"")
    if not key:
        sys.exit(f"{API_KEY_ENV} 없음(.env 또는 환경변수)")
    return key


def _save_page(d: Path, name: str, body: bytes) -> dict:
    (d / name).write_bytes(gzip.compress(body, mtime=0))
    return {"file": name, "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body)}


def _write_manifest(d: Path, manifest: dict) -> None:
    manifest["retrievedAt"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    (d / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2))


def std(today: str, only: set[str] | None) -> None:
    for slug, ds in STD.items():
        if only and slug not in only:
            continue
        d = RAW / slug / today
        if (d / "manifest.json").exists():
            print(f"{slug}: {d} 이미 있음 — 건너뜀")
            continue
        d.mkdir(parents=True, exist_ok=True)
        col_raw = _get(f"{PORTAL}/download/columList.json?pk={ds['pk']}&ext=JSON")
        (d / "columns.json").write_bytes(col_raw)
        header = json.loads(col_raw)
        tv = header["tableVO"]
        total, per = int(header["totalCount"]), 10000
        pages, n = [], 0
        for page in range(1, -(-total // per) + 1):
            q = urllib.parse.urlencode(
                {"colNmList": tv["colNmList"], "totalCount": total, "svcTableNm": tv["svcTableNm"], "perPage": per, "page": page},
                doseq=True)
            body = _get(f"{PORTAL}/download/standard.json?publicDataPk={ds['pk']}&{q}")
            n += len(json.loads(body))
            pages.append(_save_page(d, f"page_{page:03d}.json.gz", body))
            time.sleep(1)
        _write_manifest(d, {
            "dataset": ds["name"], "publicDataPk": ds["pk"], "page": f"{PORTAL}/data/{ds['pk']}/standard.do",
            "endpoint": f"{PORTAL}/download/standard.json?publicDataPk={ds['pk']}", "svcTableNm": tv["svcTableNm"],
            "rows": n, "reportedTotal": total, "truncated": n >= STD_LIMIT, "pages": pages,
        })
        print(f"{slug}: {n}행{' (5만 행 한도에서 잘림)' if n >= STD_LIMIT else ''} → {d}")


def _paged(slug: str, url: str, today: str, params: dict, total_of, rows_of, max_calls: int, dataset: str, pk: str,
           start_page: int = 1) -> int:
    """pageNo 방식 OpenAPI를 끝까지(또는 max_calls까지) 받는다. 받은 페이지는 건너뛴다. 반환: 이번에 쓴 호출 수.

    start_page > 1: 그 페이지부터만 받는다(끊긴 뒤 뒤쪽부터 이어받을 때. 두 프로세스로 나눠 돌리지 말 것). manifest는 쓰지 않는다:
    다 받은 뒤 start_page 없이 한 번 더 실행하면 호출 없이 manifest만 쓴다."""
    d = RAW / slug / today
    d.mkdir(parents=True, exist_ok=True)
    key, calls, page, total, pages, rows = service_key(), 0, start_page, None, [], 0
    size = PAGE  # 서버가 한 페이지 행 수를 더 작게 자르면(과속방지턱 API는 100) 첫 응답의 행 수로 맞춘다
    while total is None or (page - 1) * size < total:
        f = d / f"page_{page:04d}.json.gz"
        if f.exists():
            body = gzip.decompress(f.read_bytes())
            pages.append({"file": f.name, "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body)})
        else:
            if calls >= max_calls:
                print(f"{slug}: 호출 상한 {max_calls}에서 멈춤(page {page}부터 남음). 같은 날짜에 다시 실행하면 이어받는다")
                break
            q = urllib.parse.urlencode({"serviceKey": key, "pageNo": page, "numOfRows": PAGE, **params})
            try:
                body = _get(f"{url}?{q}")
            except NotRegistered:
                print(f"{slug}: 403 등록되지 않은 서비스키 — 공공데이터포털 {pk} 활용신청(또는 승인 반영)을 확인. 건너뜀")
                return calls
            calls += 1
            if has_key(body, key):
                raise SystemExit(f"{slug}: 응답에 서비스키가 들어 있어 저장하지 않는다")
            try:
                doc = json.loads(body)
            except ValueError:
                raise SystemExit(f"{slug}: JSON이 아닌 응답 {body[:200].decode('utf-8', 'replace')}") from None
            if total_of(doc) is None:
                raise SystemExit(f"{slug}: 예상과 다른 응답 {body[:200].decode('utf-8', 'replace')}")
            pages.append(_save_page(d, f.name, body))
            time.sleep(CALL_GAP_S)
        doc = json.loads(body)
        total = total_of(doc)
        got = len(rows_of(doc))
        if page == start_page and got:
            size = got
        rows += got
        page += 1
    if start_page > 1:
        print(f"{slug}: page {start_page}부터 {page - 1}까지, 호출 {calls}회(manifest는 전체 실행에서 쓴다)")
        return calls
    _write_manifest(d, {"dataset": dataset, "publicDataPk": pk, "endpoint": url, "rows": rows, "reportedTotal": total,
                        "pageSize": size, "complete": total is not None and (page - 1) * size >= total, "pages": pages})
    print(f"{slug}: {rows}/{total}행, 호출 {calls}회 → {d}")
    return calls


def bumps(today: str, max_calls: int, start_page: int = 1) -> None:
    _paged("speed_bumps_mois", BUMPS_URL, today, {"returnType": "json"},
           lambda d: d.get("response", {}).get("body", {}).get("totalCount"),
           lambda d: d["response"]["body"]["items"]["item"], max_calls, "행정안전부_과속방지턱정보 조회서비스", "15155087", start_page)


def std_api(today: str, only: set[str] | None, max_calls: int) -> None:
    for slug, ds in STD_API.items():
        if only and slug not in only:
            continue
        _paged(slug, ds["url"], today, {"type": "json"},
               lambda d: (int(d["response"]["body"]["totalCount"]) if "body" in d.get("response", {}) else None),
               lambda d: d["response"]["body"]["items"], max_calls, slug, ds["pk"])


class _CallCap(Exception):
    """이 실행의 호출 상한에 닿았다. 받은 쪽은 저장돼 있고 다음 실행이 이어받는다."""


class _Calls:
    def __init__(self, cap: int):
        self.cap, self.n = cap, 0


def has_key(body: bytes, key: str) -> bool:
    """응답에 서비스키가 원문 또는 URL 인코딩 꼴로 되돌아왔는가. 그런 응답은 저장도 출력도 하지 않는다.
    인코딩 꼴: quote(일부·전부, 퍼센트 대소문자 무관), quote_plus, 섞인 꼴, 두 번 인코딩. 본문을 퍼센트 디코딩해 가며(+를 공백으로
    읽는 것과 아닌 것 둘 다) 키 원문이 나오는지 본다."""
    if not key:
        return False
    text = body.decode("latin-1")
    for unquote in (urllib.parse.unquote, urllib.parse.unquote_plus):
        seen = text
        for _ in range(3):
            if key in seen:
                return True
            seen = unquote(seen)
    return key in seen


def _police_pages(label: str, pk: str, url: str, params: dict, path_for, key: str, calls: _Calls, legacy: Path | None = None) -> int:
    """경찰청 OpenAPI 한 대상(시군구 하나, 또는 구역 하나 × 종류 하나)의 모든 쪽을 받아 저장하고 받은 행 수를 돌려준다.

    - 이미 있는 쪽 파일은 다시 부르지 않는다. legacy(옛 이름 파일)가 있으면 1쪽으로 본다.
    - 다음 쪽은 받은 행 수가 totalCount에 닿을 때까지 부른다(서버가 한 쪽에 numOfRows보다 적게 줘도 빠뜨리지 않는다).
      행이 0인 쪽이 totalCount 전에 오면 멈춘다(조용히 덜 받지 않는다).
    - 결과 코드가 성공·0건이 아닌 응답, 서비스키가 되돌아온 응답은 저장하지 않고 멈춘다: 저장하면 다음 실행이 받은 것으로 알고 건너뛴다.
    - 호출 상한에 닿으면 _CallCap."""
    page, got = 1, 0
    while True:
        f = path_for(page)
        if page == 1 and not f.exists() and legacy is not None and legacy.exists():
            f = legacy
        fresh = not f.exists()
        if fresh:
            if calls.n >= calls.cap:
                raise _CallCap(f"{label} {page}쪽")
            q = urllib.parse.urlencode({"serviceKey": key, "pageNo": page, "numOfRows": PAGE, **params, "type": "json"})
            try:
                body = _get(f"{url}?{q}")
            except NotRegistered:
                raise SystemExit(f"{label}: 403 등록되지 않은 서비스키 — 공공데이터포털 {pk} 활용신청(심의승인) 반영을 확인") from None
            calls.n += 1
            time.sleep(CALL_GAP_S)
            if has_key(body, key):
                raise SystemExit(f"{label}: 응답에 서비스키가 들어 있어 저장하지 않는다")
        else:
            body = gzip.decompress(f.read_bytes())
        total, n = zone_list_page(body)
        if total is None:
            raise SystemExit(f"{label}: 예상과 다른 응답 {body[:200].decode('utf-8', 'replace')}")
        if fresh:
            f.write_bytes(gzip.compress(body, mtime=0))
        got += n
        if got >= total:
            return got
        if n == 0:
            raise SystemExit(f"{label}: totalCount {total}인데 {got}행에서 빈 쪽이 왔다. 받은 쪽은 남기고 멈춘다")
        page += 1


def _page_manifest(d: Path) -> list[dict]:
    return [{"file": x.name, "bytes": x.stat().st_size, "sha256": hashlib.sha256(x.read_bytes()).hexdigest()} for x in sorted(d.glob("*.json.gz"))]


def zone_fclty(today: str, zones_file: Path, max_calls: int) -> None:
    """보호구역관리번호마다 polygonlist·linelist·pointlist를 끝 쪽까지 받는다(_police_pages). 파일 <관리번호>_<종류>_p<쪽>.json.gz.
    1쪽만 받던 때의 이름(<관리번호>_<종류>.json.gz)은 1쪽으로 읽는다."""
    key, calls, rows = service_key(), _Calls(max_calls), 0
    d = RAW / "zone_facilities" / today
    d.mkdir(parents=True, exist_ok=True)
    zones = [z.strip() for z in zones_file.read_text().split() if z.strip()]
    try:
        for no in zones:
            for op in ("polygonlist", "linelist", "pointlist"):
                rows += _police_pages(f"zone-fclty {no} {op}", "15142023", f"{ZONE_FCLTY_URL}/{op}", {"ptznMngNo": no}, key=key, calls=calls,
                                      path_for=lambda page, no=no, op=op: d / f"{no}_{op}_p{page:03d}.json.gz", legacy=d / f"{no}_{op}.json.gz")
    except _CallCap as e:
        print(f"zone-fclty: 호출 상한 {max_calls}에서 멈춤({e}부터 남음). 받은 파일은 {d}")
        return
    _write_manifest(d, {"dataset": "경찰청_전국 보호구역 시설물 현황", "publicDataPk": "15142023", "endpoint": ZONE_FCLTY_URL,
                        "zones": len(zones), "rows": rows, "pages": _page_manifest(d)})
    print(f"zone-fclty: 구역 {len(zones)}곳 {rows}행, 호출 {calls.n}회 → {d}")


ZONE_LIST_URL = "https://apis.data.go.kr/1320000/safetyzonedtlinfo/getdtllist"
ZONE_LIST_RAW = ROOT / "data" / "public" / "zones" / "raw" / "police_zone_list"
SGG_CODES = ROOT / "data" / "public" / "zones" / "sgg_codes.txt"
ZONE_LIST_EMPTY_CODE = "ERR_03"  # "조회된 데이터가 없습니다. : 0건"


def zone_list(today: str, sgg_file: Path, max_calls: int) -> None:
    """시군구코드마다 보호구역 목록(경계 포함)을 끝 쪽까지 받는다(_police_pages). 0건 응답도 저장한다(다시 부르지 않게)."""
    key, calls, rows = service_key(), _Calls(max_calls), 0
    d = ZONE_LIST_RAW / today
    d.mkdir(parents=True, exist_ok=True)
    codes = [c.strip() for c in sgg_file.read_text().split() if c.strip()]
    try:
        for sgg in codes:
            rows += _police_pages(f"zone-list {sgg}", "15142010", ZONE_LIST_URL, {"sggCd": sgg}, key=key, calls=calls,
                                  path_for=lambda page, sgg=sgg: d / f"{sgg}_p{page:03d}.json.gz")
    except _CallCap as e:
        print(f"zone-list: 호출 상한 {max_calls}에서 멈춤({e}부터 남음). 받은 파일은 {d}")
        return
    _write_manifest(d, {"dataset": "경찰청_전국 보호구역 현황", "publicDataPk": "15142010", "endpoint": ZONE_LIST_URL,
                        "sggCodes": len(codes), "rows": rows, "pages": _page_manifest(d)})
    print(f"zone-list: 시군구 {len(codes)}곳 {rows}행, 호출 {calls.n}회 → {d}")


def zone_list_page(body: bytes) -> tuple[int | None, int]:
    """(전체 건수, 이 페이지 행 수). 성공 응답이 아니면 (None, 0).

    0건은 결과 코드 ZONE_LIST_EMPTY_CODE(body 없음, 2026-12-01 실측) 또는 성공 코드에 totalCount 0으로 온다.
    결과 메시지 글자로 판정하지 않는다: "300건 초과" 같은 한도 오류 메시지에도 "0건"이 들어 있다."""
    try:
        r = json.loads(body)["response"]
    except (ValueError, KeyError, TypeError):
        return None, 0
    header, b = r.get("header") or {}, r.get("body") or {}
    if str(header.get("resultCode")) == ZONE_LIST_EMPTY_CODE:
        return 0, 0
    if str(header.get("resultCode")) != "00" or "totalCount" not in b:
        return None, 0
    items = (b.get("items") or {}).get("item") or []
    return int(b["totalCount"]), len(items if isinstance(items, list) else [items])


RTI_URL = "https://apis.data.go.kr/B551982/rti/crsrd_map_info"
RTI_RAW = ROOT / "data" / "public" / "signals" / "rti" / "crsrd_map_info"
RTI_PAGE = 1000
# 이 게이트웨이는 2026-11-26 병렬 호출 뒤 이 PC를 잠시 막았다. 한 프로세스로, 호출 사이 3초 넘게
RTI_CALL_GAP_S = 3.0


def _rti_call(key: str, params: dict) -> dict:
    """한 번 부르고 간격을 둔다. 결과 코드가 K0가 아니면 멈춘다(키 오류 코드에 계속 부르지 않는다). 응답에 키가 있으면 저장하지 않는다."""
    q = urllib.parse.urlencode({"serviceKey": key, "type": "json", **params})
    try:
        body = _get(f"{RTI_URL}?{q}")
    except NotRegistered:
        raise SystemExit("rti-crossroads: 403 등록되지 않은 서비스키 — 공공데이터포털 15157604 활용신청을 확인") from None
    finally:
        time.sleep(RTI_CALL_GAP_S)
    if has_key(body, key):
        raise SystemExit("rti-crossroads: 응답에 서비스키가 들어 있어 저장하지 않고 멈춘다")
    try:
        doc = json.loads(body)
    except ValueError:
        raise SystemExit(f"rti-crossroads: JSON이 아닌 응답 {len(body)}B(키 오류일 수 있음). 멈춘다") from None
    code = (doc.get("header") or {}).get("resultCode")
    if code == "K3":  # NODATA_ERROR: 그 조건에 행이 없다(키 문제 아님)
        doc["body"] = {"totalCount": 0, "items": {"item": []}}
    elif code != "K0":
        raise SystemExit(f"rti-crossroads: 결과 코드 {code}({(doc.get('header') or {}).get('resultMsg')}). 멈춘다")
    doc["_raw"] = body
    return doc


def rti_crossroads(today: str, max_calls: int, region: str | None) -> None:
    """교차로 맵 정보 전체(또는 --region 한 지역 건수만). 받은 페이지는 다시 받지 않는다."""
    key = service_key()
    if region:
        for code in region.split(",")[:max_calls]:
            doc = _rti_call(key, {"pageNo": 1, "numOfRows": 1, "stdgCd": code.strip()})
            print(f"rti-crossroads {code.strip()}: totalCount {doc['body'].get('totalCount')}")
        return
    d = RTI_RAW / today
    d.mkdir(parents=True, exist_ok=True)
    calls, page, total, pages, rows, size = 0, 1, None, [], 0, RTI_PAGE
    while total is None or (page - 1) * size < total:
        f = d / f"page_{page:04d}.json.gz"
        if f.exists():
            body = gzip.decompress(f.read_bytes())
            doc = json.loads(body)
            pages.append({"file": f.name, "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body)})
        else:
            if calls >= max_calls:
                print(f"rti-crossroads: 호출 상한 {max_calls}에서 멈춤(page {page}부터 남음)")
                return
            doc = _rti_call(key, {"pageNo": page, "numOfRows": RTI_PAGE})
            calls += 1
            body = doc.pop("_raw")
            pages.append(_save_page(d, f.name, body))
        b = doc["body"]
        total = int(b["totalCount"])
        got = len((b.get("items") or {}).get("item") or [])
        if page == 1 and got:
            size = got  # 서버가 한 페이지 행 수를 더 작게 자르면 그 수로 맞춘다
        rows += got
        page += 1
        if not got:
            break
    _write_manifest(d, {"dataset": "행정안전부 한국지역정보개발원_(전국 통합데이터) 교통안전 신호등 실시간 정보 — 교차로 맵 정보",
                        "publicDataPk": "15157604", "endpoint": RTI_URL, "rows": rows, "reportedTotal": total,
                        "pageSize": size, "complete": rows >= (total or 0), "pages": pages})
    print(f"rti-crossroads: {rows}/{total}행, 한 페이지 {size}행, 호출 {calls}회 → {d}")


def portal_file(slug: str, pk: str, detail_pk: str, name: str, today: str) -> None:
    """공공데이터포털 파일데이터(로그인 없이 받는 CSV): 상세 페이지의 "다운로드" 버튼과 같은 순서(파일 id 조회 → 내려받기)."""
    d = RAW / slug / today
    if (d / "manifest.json").exists():
        print(f"{slug}: {d} 이미 있음 — 건너뜀")
        return
    d.mkdir(parents=True, exist_ok=True)
    q = urllib.parse.urlencode({"publicDataPk": pk, "publicDataDetailPk": detail_pk, "fileDetailSn": 1})
    doc = json.loads(_get(f"{PORTAL}/tcs/dss/selectFileDataDownload.do?{q}"))
    info = doc["dataSetFileDetailInfo"]
    q = urllib.parse.urlencode({"atchFileId": doc["atchFileId"], "fileDetailSn": doc["fileDetailSn"], "dataNm": info["dataNm"]})
    body = _get(f"{PORTAL}/cmm/cmm/fileDownload.do?{q}")
    fname = f"{slug}.csv"
    (d / fname).write_bytes(body)
    _write_manifest(d, {"dataset": name, "publicDataPk": pk, "page": f"{PORTAL}/data/{pk}/fileData.do",
                        "originalFile": info["dataNm"], "referenceDate": info.get("stdrDe"), "license": info.get("license"),
                        "file": fname, "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()})
    print(f"{slug}: {len(body):,} B → {d / fname}")


# 포털 파일데이터(지자체 신호등). detail_pk는 상세 페이지의 publicDataDetailPk
PORTAL_FILES = {
    "seoul_signals": {"pk": "15113147", "detail": "uddi:a17e1e4d-3183-4516-bf67-932d13af990c", "name": "서울특별시_신호등(T-GIS 보유) 정보"},
}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=["std", "bumps", "std-api", "zone-fclty", "zone-list", "files", "rti-crossroads"])
    ap.add_argument("--region", help="rti-crossroads: 쉼표로 나눈 지자체코드(stdgCd)마다 건수만 본다(코드마다 1회)")
    ap.add_argument("--only", help="쉼표로 나눈 slug")
    ap.add_argument("--max-calls", type=int, default=250, help="서비스키 API 호출 상한(이 실행, 데이터셋마다)")
    ap.add_argument("--start-page", type=int, default=1, help="bumps: 이 페이지부터")
    ap.add_argument("--zones", type=Path, help="zone-fclty: 보호구역관리번호 목록 파일")
    ap.add_argument("--sgg", type=Path, default=SGG_CODES, help="zone-list: 시군구코드 목록 파일")
    args = ap.parse_args()
    today = date.today().strftime("%Y%m%d")
    only = set(args.only.split(",")) if args.only else None
    if args.cmd == "std":
        std(today, only)
    elif args.cmd == "bumps":
        bumps(today, args.max_calls, args.start_page)
    elif args.cmd == "std-api":
        std_api(today, only, args.max_calls)
    elif args.cmd == "files":
        for slug, f in PORTAL_FILES.items():
            if not only or slug in only:
                portal_file(slug, f["pk"], f["detail"], f["name"], today)
    elif args.cmd == "rti-crossroads":
        rti_crossroads(today, args.max_calls, args.region)
    elif args.cmd == "zone-list":
        zone_list(today, args.sgg, args.max_calls)
    else:
        if not args.zones:
            raise SystemExit("--zones 파일이 필요하다")
        zone_fclty(today, args.zones, args.max_calls)


if __name__ == "__main__":
    main()
