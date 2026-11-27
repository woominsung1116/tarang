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

서비스키: 환경변수 TARAANG_DATA_GO_KR_KEY 또는 course-engine/.env. 키는 출력·저장하지 않는다(오류 메시지에도 URL을 넣지 않는다).
활용신청이 안 된 API는 403 SERVICE_KEY_IS_NOT_REGISTERED_ERROR가 온다: 그 데이터셋은 건너뛰고 다음으로 간다.

사용: uv run python scripts/collect_facilities.py std|bumps|std-api|files|zone-fclty [--only slug,...] [--max-calls N]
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
            body = e.read()[:400]
            if e.code == 403 and b"NOT_REGISTERED" in body:
                raise NotRegistered from None
            if e.code < 500 and e.code != 429:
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
            doc = json.loads(body)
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


def zone_fclty(today: str, zones_file: Path, max_calls: int) -> None:
    """보호구역관리번호마다 pointlist·linelist·polygonlist를 받는다(한 구역 3회 이상). 응답은 손대지 않고 저장한다."""
    key, calls = service_key(), 0
    d = RAW / "zone_facilities" / today
    d.mkdir(parents=True, exist_ok=True)
    for no in [z.strip() for z in zones_file.read_text().split() if z.strip()]:
        for op in ("polygonlist", "linelist", "pointlist"):
            f = d / f"{no}_{op}.json.gz"
            if f.exists():
                continue
            if calls >= max_calls:
                print(f"zone-fclty: 호출 상한 {max_calls}에서 멈춤. 받은 구역 파일은 {d}")
                return
            q = urllib.parse.urlencode({"serviceKey": key, "pageNo": 1, "numOfRows": PAGE, "ptznMngNo": no, "type": "json"})
            try:
                body = _get(f"{ZONE_FCLTY_URL}/{op}?{q}")
            except NotRegistered:
                print("zone-fclty: 403 등록되지 않은 서비스키 — 공공데이터포털 15142023 활용신청(심의승인) 반영을 확인")
                return
            calls += 1
            f.write_bytes(gzip.compress(body, mtime=0))
            time.sleep(CALL_GAP_S)
    print(f"zone-fclty: 호출 {calls}회 → {d}")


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
    ap.add_argument("cmd", choices=["std", "bumps", "std-api", "zone-fclty", "files"])
    ap.add_argument("--only", help="쉼표로 나눈 slug")
    ap.add_argument("--max-calls", type=int, default=250, help="서비스키 API 호출 상한(이 실행, 데이터셋마다)")
    ap.add_argument("--start-page", type=int, default=1, help="bumps: 이 페이지부터")
    ap.add_argument("--zones", type=Path, help="zone-fclty: 보호구역관리번호 목록 파일")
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
    else:
        if not args.zones:
            raise SystemExit("--zones 파일이 필요하다")
        zone_fclty(today, args.zones, args.max_calls)


if __name__ == "__main__":
    main()
