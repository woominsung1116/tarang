"""데이터 레이어를 만드는 범위(스크립트 --region 인자). 좌표는 (min lon, min lat, max lon, max lat).

서버는 범위를 가정하지 않는다. 레이어에 없는 곳은 "정보 없음"(신호 UNKNOWN, 도로 속성 모름, 구역 없음)으로 본다.
"""

# 한국 전체: 서버 좌표 검증(lat 33–39, lon 124–132)과 같은 범위. 제주·울릉·독도를 포함한다
KOREA_BBOX = (124.0, 33.0, 132.0, 39.0)
# 부산: 기존 부산 레이어(generate_course.py·build_signal_layer.py)와 같은 범위. 바꾸면 부산 파일이 달라진다
BUSAN_BBOX = (128.75, 34.88, 129.32, 35.40)

REGIONS = {"korea": KOREA_BBOX, "busan": BUSAN_BBOX}


def in_bbox(bbox: tuple[float, float, float, float], lat: float, lon: float) -> bool:
    minlon, minlat, maxlon, maxlat = bbox
    return minlon <= lon <= maxlon and minlat <= lat <= maxlat
