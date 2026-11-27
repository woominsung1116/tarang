"""표준노드링크 원문(MOCT_LINK·MOCT_NODE·TURNINFO)을 numpy 배열로 읽는다. build_road_layer_v2.py·build_turn_restrictions.py가 같이 쓴다.

원문은 data/public/roadnet/raw/extracted/(collect_roadnet.py가 zip에서 푼 것, EPSG:5186, DBF CP949).
MOCT_LINK 156만 행을 pyshp로 읽는 데 몇 분 걸려서 한 번 읽은 결과를 data/public/roadnet/cache/에 둔다(원문 dbf보다 오래되면 다시 읽는다).
zip에는 MOCT_NODE·TURNINFO도 들어 있지만 collect_roadnet.py는 MOCT_LINK만 푼다. 없으면 extract_all()이 나머지를 푼다.
"""

import zipfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
ROADNET = ROOT / "data" / "public" / "roadnet"
EXTRACTED = ROADNET / "raw" / "extracted"
CACHE = ROADNET / "cache"
VERSION = "2026-10-14"  # raw/[2026-10-14]NODELINKDATA.zip

# 지능형교통체계 표준 노드·링크 구축기준 링크 속성 코드표(collect_roadnet.ROAD_RANK와 같다)
ROAD_RANK = {
    101: "고속국도", 102: "도시고속국도", 103: "일반국도", 104: "특별·광역시도",
    105: "국가지원지방도", 106: "지방도", 107: "시·군도", 108: "기타",
}


def extract_all() -> None:
    """raw/의 최신 zip에서 아직 풀지 않은 파일을 푼다."""
    zips = sorted((ROADNET / "raw").glob("*NODELINKDATA.zip"))
    if not zips:
        raise SystemExit(f"{ROADNET / 'raw'}에 NODELINKDATA.zip이 없다. scripts/collect_roadnet.py --download 먼저")
    EXTRACTED.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zips[-1]) as z:
        for n in z.namelist():
            if not (EXTRACTED / n).exists():
                z.extract(n, EXTRACTED)


def _fresh(cache: Path, source: Path) -> bool:
    return cache.exists() and cache.stat().st_mtime >= source.stat().st_mtime


def load_links() -> dict[str, np.ndarray]:
    """링크 배열. xy(전체 꼭짓점, EPSG:5186)·n(링크별 꼭짓점 수)·link_id·f_node·t_node·lanes·spd·rank·name·use·connect·updated·road_type."""
    import shapefile

    cache = CACHE / "links.npz"
    if not (EXTRACTED / "MOCT_LINK.shp").exists():
        extract_all()
    if _fresh(cache, EXTRACTED / "MOCT_LINK.dbf"):
        cached = dict(np.load(cache))
        if "updated" in cached:  # 필드를 더한 뒤의 캐시인지
            return cached
    r = shapefile.Reader(str(EXTRACTED / "MOCT_LINK"), encoding="cp949")
    xy, n = [], []
    for s in r.iterShapes():
        xy.append(np.asarray(s.points, dtype=float))
        n.append(len(s.points))
    cols: dict[str, list] = {k: [] for k in ("LINK_ID", "F_NODE", "T_NODE", "LANES", "MAX_SPD", "ROAD_RANK", "ROAD_NAME", "ROAD_USE", "CONNECT", "UPDATEDATE", "ROAD_TYPE")}
    for rec in r.iterRecords(fields=list(cols)):  # 돌려주는 순서는 DBF 필드 순서라 이름으로 꺼낸다
        for k in cols:
            cols[k].append(rec[k])
    out = {
        "xy": np.concatenate(xy), "n": np.asarray(n, dtype=np.int32),
        "link_id": np.asarray(cols["LINK_ID"], dtype="U10"),
        "f_node": np.asarray(cols["F_NODE"], dtype="U10"), "t_node": np.asarray(cols["T_NODE"], dtype="U10"),
        "lanes": np.asarray([int(v or 0) for v in cols["LANES"]], dtype=np.int16),
        "spd": np.asarray([int(v or 0) for v in cols["MAX_SPD"]], dtype=np.int16),
        "rank": np.asarray([int(v or 0) for v in cols["ROAD_RANK"]], dtype=np.int16),
        "name": np.asarray([(v or "").strip() for v in cols["ROAD_NAME"]], dtype="U30"),
        "use": np.asarray([v == "0" for v in cols["ROAD_USE"]]),
        "connect": np.asarray([str(v).strip() == "1" for v in cols["CONNECT"]]),
        "updated": np.asarray([(v or "").strip() for v in cols["UPDATEDATE"]], dtype="U8"),
        "road_type": np.asarray([int(v or 0) for v in cols["ROAD_TYPE"]], dtype=np.int16),
    }
    CACHE.mkdir(parents=True, exist_ok=True)
    np.savez(cache, **out)
    return out


def load_nodes() -> dict[str, np.ndarray]:
    """노드 배열. node_id·xy(EPSG:5186)·node_type·turn_p."""
    import shapefile

    cache = CACHE / "nodes.npz"
    if not (EXTRACTED / "MOCT_NODE.shp").exists():
        extract_all()
    if _fresh(cache, EXTRACTED / "MOCT_NODE.dbf"):
        return dict(np.load(cache))
    r = shapefile.Reader(str(EXTRACTED / "MOCT_NODE"), encoding="cp949")
    xy = np.asarray([s.points[0] for s in r.iterShapes()], dtype=float)
    recs = list(r.iterRecords(fields=["NODE_ID", "NODE_TYPE", "TURN_P"]))
    out = {
        "node_id": np.asarray([x["NODE_ID"] for x in recs], dtype="U10"), "xy": xy,
        "node_type": np.asarray([x["NODE_TYPE"] for x in recs], dtype="U3"),
        "turn_p": np.asarray([x["TURN_P"] for x in recs], dtype="U1"),
    }
    CACHE.mkdir(parents=True, exist_ok=True)
    np.savez(cache, **out)
    return out


def load_turninfo() -> list[dict]:
    import shapefile

    if not (EXTRACTED / "TURNINFO.dbf").exists():
        extract_all()
    with open(EXTRACTED / "TURNINFO.dbf", "rb") as f:
        return [rec.as_dict() for rec in shapefile.Reader(dbf=f, encoding="cp949").iterRecords()]


def link_lines(links: dict[str, np.ndarray]):
    """링크 선형(shapely 배열, EPSG:5186)."""
    import shapely

    return shapely.linestrings(links["xy"], indices=np.repeat(np.arange(len(links["n"])), links["n"]))
