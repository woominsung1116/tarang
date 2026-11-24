import math

import pytest
from conftest import make_gh_path, turn_point

from tarang_course.analysis import Maneuver, analyze, classify, pick_waypoints
from tarang_course.geo import SignalIndex, cumulative, haversine, point_at
from tarang_course.roads import RoadLayer, load_road_layer

NO_SIGNALS = SignalIndex([])


@pytest.mark.parametrize(
    "sign, signalized, skill",
    [
        (-2, False, "LEFT_TURN_UNKNOWN"),
        (-3, False, "LEFT_TURN_UNKNOWN"),
        (-2, True, "LEFT_TURN_SIGNALIZED"),
        (-3, True, "LEFT_TURN_SIGNALIZED"),
        (2, False, "RIGHT_TURN"),
        (3, True, "RIGHT_TURN"),
        (-98, False, "U_TURN"),
        (-8, False, "U_TURN"),
        (8, False, "U_TURN"),
        (6, False, "ROUNDABOUT"),
        (0, False, None),  # 직진
        (1, False, None),  # 약간 오른쪽
        (-1, False, None),
        (7, False, None),  # 차로 유지
        (-7, False, None),
        (4, False, None),  # 도착
        (5, False, None),  # 경유지
    ],
)
def test_classify_gh_signs(sign, signalized, skill):
    assert classify(sign, signalized) == skill


def test_analyze_real_response(pnu_gh_response):
    a = analyze(pnu_gh_response["paths"][0], NO_SIGNALS)
    assert a.distance_m == 1356
    # 세 번째 우회전은 경유지(sign 5) 뒤 sign 0 자리를 경로 기하로 잡은 것. OSM에서 way 3개가 만나는 교차로다
    assert [m.skill for m in a.maneuvers] == ["RIGHT_TURN", "LEFT_TURN_UNKNOWN", "RIGHT_TURN", "RIGHT_TURN", "RIGHT_TURN"]
    assert [m.street for m in a.maneuvers] == ["금강로279번길", "부산대학로64번길", "부산대학로64번길", "금강로", "금정로"]
    assert a.skill_counts == {"RIGHT_TURN": 4, "LEFT_TURN_UNKNOWN": 1}
    assert all(m.confidence == "UNKNOWN" for m in a.maneuvers)
    d = [m.distance_from_start_m for m in a.maneuvers]
    assert d == sorted(d) and 0 < d[0] < d[-1] < a.distance_m
    # GraphHopper는 [lon, lat], 코스 JSON은 [lat, lon]
    assert a.path[0] == [35.230986, 129.084092]
    assert max(a.street_lengths, key=a.street_lengths.get) == "금강로"


def test_signal_within_30m_marks_left_turn_verified():
    lat, lon = turn_point(0)
    near = SignalIndex([[lat + 0.0002, lon]])  # 약 22m
    a = analyze(make_gh_path([-2, 2]), near)
    assert a.maneuvers[0].skill == "LEFT_TURN_SIGNALIZED"
    assert a.maneuvers[0].confidence == "VERIFIED"
    assert a.maneuvers[1].confidence == "UNKNOWN"  # 다음 회전은 100m 떨어져 있다


def test_signal_beyond_30m_is_unknown():
    lat, lon = turn_point(0)
    far = SignalIndex([[lat, lon + 0.0004]])  # 약 36m
    assert haversine(lat, lon, lat, lon + 0.0004) > 30
    a = analyze(make_gh_path([-2]), far)
    assert a.maneuvers[0].skill == "LEFT_TURN_UNKNOWN"
    assert a.maneuvers[0].confidence == "UNKNOWN"


def test_maneuver_distance_and_counts():
    a = analyze(make_gh_path([2, -2, -98, 6, 0, 1]), NO_SIGNALS)
    assert [m.skill for m in a.maneuvers] == ["RIGHT_TURN", "LEFT_TURN_UNKNOWN", "U_TURN", "ROUNDABOUT"]
    assert a.skill_counts == {"RIGHT_TURN": 1, "LEFT_TURN_UNKNOWN": 1, "U_TURN": 1, "ROUNDABOUT": 1}
    assert a.maneuvers[0].distance_from_start_m == pytest.approx(100, abs=1)
    assert a.maneuvers[3].distance_from_start_m == pytest.approx(400, abs=2)


def test_waypoints_without_turns_split_path_in_thirds():
    path = analyze(make_gh_path([0] * 10), NO_SIGNALS).path
    wps = pick_waypoints(path)
    assert len(wps) == 2
    total = cumulative(path)[-1]
    # 북쪽으로 1.1km 갔다가 직선으로 돌아오는 경로: 1/3 지점은 가는 길, 2/3 지점은 돌아오는 길 위
    assert haversine(*path[0], *wps[0]) == pytest.approx(total / 3, abs=1)
    assert haversine(*path[0], *wps[1]) == pytest.approx(total / 3, abs=1)
    assert all(abs(w[1] - 129.0) < 1e-6 for w in wps)


def square_loop() -> list[list[float]]:
    """한 변 400m 정사각형 순환(북 → 동 → 남 → 서), 총 1.6km."""
    d_lat, d_lon = 400 / 111_195, 400 / (111_195 * 0.8192)
    return [[35.0, 129.0], [35.0 + d_lat, 129.0], [35.0 + d_lat, 129.0 + d_lon], [35.0, 129.0 + d_lon], [35.0, 129.0]]


def turn(skill: str, at_m: float) -> Maneuver:
    return Maneuver(skill, "", 0.0, 0.0, at_m, "UNKNOWN")


def test_waypoints_sit_just_after_the_practice_turns_that_split_the_loop_best():
    path = square_loop()
    ms = [turn("RIGHT_TURN", 400), turn("LEFT_TURN_UNKNOWN", 500), turn("U_TURN", 800), turn("LEFT_TURN_SIGNALIZED", 1100)]
    wps = pick_waypoints(path, ms)
    cum = cumulative(path)
    # 연습 회전 500·800·1100 중 (시작~a, a~b, b~끝) 가장 짧은 구간이 가장 긴 쌍은 500·1100. 각 30m 뒤
    expected = [point_at(path, cum, 530)[:2], point_at(path, cum, 1130)[:2]]
    for w, (lat, lon) in zip(wps, expected):
        assert haversine(w[0], w[1], lat, lon) < 1


def test_waypoints_fall_back_to_right_turns_and_ignore_turns_near_the_ends():
    path = square_loop()
    ms = [turn("RIGHT_TURN", 50), turn("RIGHT_TURN", 400), turn("RIGHT_TURN", 800), turn("RIGHT_TURN", 1200)]
    wps = pick_waypoints(path, ms)
    cum = cumulative(path)
    # 50은 출발 근처라 제외. 430·830 쌍이 세 구간(430, 400, 770) 중 최소가 가장 길다
    expected = [point_at(path, cum, 430)[:2], point_at(path, cum, 830)[:2]]
    for w, (lat, lon) in zip(wps, expected):
        assert haversine(w[0], w[1], lat, lon) < 1


def test_waypoints_use_thirds_when_turns_bunch_together():
    path = square_loop()
    wps = pick_waypoints(path, [turn("LEFT_TURN_UNKNOWN", 700), turn("LEFT_TURN_UNKNOWN", 760)])
    cum = cumulative(path)
    for w, s in zip(wps, (1600 / 3, 3200 / 3)):
        assert haversine(w[0], w[1], *point_at(path, cum, s)[:2]) < 1


def test_waypoints_short_path():
    assert pick_waypoints([[35.0, 129.0]]) == []
    assert pick_waypoints([[35.0, 129.0], [35.0, 129.0]]) == []
    assert len(pick_waypoints([[35.0, 129.0], [35.001, 129.0]])) == 2


def test_turn_at_round_trip_waypoint_is_measured_from_the_path(pnu_gh_response):
    """경유지(sign 5) 바로 뒤 instruction은 GraphHopper가 sign 0으로 준다. 그 자리(549m)에서 경로가 약 +90° 꺾인다."""
    a = analyze(pnu_gh_response["paths"][0], NO_SIGNALS)
    (at_via,) = [m for m in a.maneuvers if 540 < m.distance_from_start_m < 560]
    assert at_via.skill == "RIGHT_TURN" and at_via.street == "부산대학로64번길" and at_via.confidence == "UNKNOWN"


M_LAT = 111_195.0
M_LON = 111_195.0 * 0.8192  # cos(35°)


def gh_from_xy(points_m: list[tuple[float, float]], instructions: list[tuple[int, int, int]]) -> dict:
    """(동 m, 북 m) 점과 (sign, 시작 인덱스, 끝 인덱스) instruction으로 GraphHopper path를 만든다."""
    coords = [[129.0 + x / M_LON, 35.0 + y / M_LAT] for x, y in points_m]
    ins = [{"sign": s, "street_name": f"길{k}", "interval": [i, j], "distance": 0.0} for k, (s, i, j) in enumerate(instructions)]
    return {"distance": 1000.0, "points": {"type": "LineString", "coordinates": coords}, "instructions": ins}


def via_path(after: list[tuple[float, float]]) -> dict:
    """북쪽으로 200m(10m 간격) 간 뒤 경유지, 그다음 after 점들. 경유지 뒤 instruction은 sign 0."""
    before = [(0.0, 10.0 * k) for k in range(21)]
    n = len(before) + len(after)
    return gh_from_xy(before + after, [(0, 0, 20), (5, 20, 20), (0, 20, n - 1), (4, n - 1, n - 1)])


def test_straight_through_waypoint_is_not_a_turn():
    a = analyze(via_path([(0.0, 200.0 + 10 * k) for k in range(1, 21)]), NO_SIGNALS)
    assert a.maneuvers == []


def test_gentle_curve_at_waypoint_is_not_a_turn():
    """반지름 100m 곡선 한가운데 경유지. 꼭짓점 하나의 각은 작고(2m 간격이면 약 1°), 앞뒤 20m 방위 차도 약 11°다."""
    for step in (10.0, 2.0):
        n = round(100 / step)
        pts = [(100 - 100 * math.cos(k * step / 100), 100 * math.sin(k * step / 100)) for k in range(-n, n + 1)]
        mid, last = n, 2 * n
        a = analyze(gh_from_xy(pts, [(0, 0, mid), (5, mid, mid), (0, mid, last), (4, last, last)]), NO_SIGNALS)
        assert a.maneuvers == [], step


def test_rounded_corner_at_waypoint_is_still_a_turn():
    """교차로 모서리를 3m 간격 꼭짓점 4개로 30°씩 돌아 나가는 우회전. 경유지 꼭짓점 하나의 각은 30°뿐이다."""
    corner = [(3 * sum(math.sin(math.radians(30 * j)) for j in range(1, k + 1)),
               200 + 3 * sum(math.cos(math.radians(30 * j)) for j in range(1, k + 1))) for k in range(1, 4)]
    x, y = corner[-1]
    a = analyze(via_path(corner + [(x + 10.0 * k, y) for k in range(1, 21)]), NO_SIGNALS)
    assert [m.skill for m in a.maneuvers] == ["RIGHT_TURN"]


def xy_ll(x: float, y: float) -> list[float]:
    return [35.0 + y / M_LAT, 129.0 + x / M_LON]


def road_layer(*lines: list[tuple[float, float]]) -> RoadLayer:
    ways = [{"id": i, "coords": [xy_ll(*q) for q in line], "oneway": 0, "lanes": None, "maxSpeedKmh": 30,
             "speedSource": "default_5030", "lanesSource": None, "highway": "residential"} for i, line in enumerate(lines)]
    return RoadLayer(ways)


# via_path 경유지(0, 200)에서 만나는 길: 남쪽에서 오는 길이 끝나고 동서로 지나가는 길(팔 3개, T자 교차로)
T_JUNCTION = road_layer([(0, 0), (0, 200)], [(-200, 200), (0, 200), (200, 200)])


def test_left_turn_and_u_turn_at_waypoint_follow_the_signal_rule():
    lat, lon = 35.0 + 200 / M_LAT, 129.0
    signal = SignalIndex([[lat, lon]])
    left_path = via_path([(-10.0 * k, 200.0) for k in range(1, 21)])
    left = analyze(left_path, signal, roads=T_JUNCTION)
    assert [(m.skill, m.confidence) for m in left.maneuvers] == [("LEFT_TURN_SIGNALIZED", "VERIFIED")]
    # 도로 레이어가 없어 교차로인지 모르면 세되 신호 근거를 ESTIMATED로 낮춘다. 신호가 없으면 UNKNOWN 그대로
    assert [(m.skill, m.confidence) for m in analyze(left_path, signal).maneuvers] == [("LEFT_TURN_SIGNALIZED", "ESTIMATED")]
    assert [(m.skill, m.confidence) for m in analyze(left_path, NO_SIGNALS).maneuvers] == [("LEFT_TURN_UNKNOWN", "UNKNOWN")]
    back = analyze(via_path([(0.0, 200.0 - 10 * k) for k in range(1, 21)]), NO_SIGNALS)
    assert [m.skill for m in back.maneuvers] == ["U_TURN"]


def test_hairpin_without_junction_at_waypoint_is_not_a_turn():
    """반지름 15m로 도로만 휜 곳(교차로 없음) 꼭짓점에 경유지. 기하로는 우회전 각이지만 도로 레이어상 길 하나(팔 2개)."""
    bend = [(15 - 15 * math.cos(math.radians(a)), 200 + 15 * math.sin(math.radians(a))) for a in range(10, 91, 10)]
    pts = [(0.0, 10.0 * k) for k in range(21)] + bend + [(15 + 10.0 * k, 215.0) for k in range(1, 21)]
    mid = 20 + 4  # 굽은 길 한가운데 꼭짓점(45°)
    gh = gh_from_xy(pts, [(0, 0, mid), (5, mid, mid), (0, mid, len(pts) - 1), (4, len(pts) - 1, len(pts) - 1)])
    one_road = road_layer(pts)
    assert one_road.junction_arms(*xy_ll(*pts[mid])) == 2
    assert analyze(gh, NO_SIGNALS, roads=one_road).maneuvers == []
    # 레이어가 모르면 기하대로 센다(빼먹는 것보다 조심스러운 쪽)
    assert [m.skill for m in analyze(gh, NO_SIGNALS).maneuvers] == ["RIGHT_TURN"]


def test_waypoint_turn_in_the_real_road_layer(pnu_gh_response):
    """픽스처 549m 경유지는 금정구 도로 레이어에서 way 3개가 만나는 교차로(팔 4개)라 그대로 우회전이다."""
    layer = load_road_layer()
    a = analyze(pnu_gh_response["paths"][0], NO_SIGNALS, roads=layer)
    (at_via,) = [m for m in a.maneuvers if 540 < m.distance_from_start_m < 560]
    assert at_via.skill == "RIGHT_TURN" and layer.junction_arms(at_via.lat, at_via.lon) == 4


def test_waypoint_just_before_a_signed_turn_is_counted_once():
    """경유지 6m 뒤에 GraphHopper가 sign 2로 준 우회전. 경유지 자리의 나가는 창은 다음 instruction 시작에서 멈춘다.
    멈추지 않으면 20m 창이 꺾인 뒤까지 들어가 방위 차가 약 67°라 경유지 자리에서 우회전을 한 번 더 센다."""
    pts = [(0.0, 10.0 * k) for k in range(21)] + [(0.0, 206.0)] + [(10.0 * k, 206.0) for k in range(1, 21)]
    a = analyze(gh_from_xy(pts, [(0, 0, 20), (5, 20, 20), (0, 20, 21), (2, 21, 41), (4, 41, 41)]), NO_SIGNALS)
    assert [(m.skill, round(m.distance_from_start_m)) for m in a.maneuvers] == [("RIGHT_TURN", 206)]


def test_waypoint_just_after_a_signed_turn_is_counted_once():
    """sign 2 우회전 6m 뒤에 경유지. 경유지 자리의 들어오는 창은 직전 instruction(그 우회전) 시작에서 멈춘다.
    멈추지 않으면 창이 꺾이기 전 북쪽 길까지 들어가 방위 차가 약 67°라 우회전을 한 번 더 센다."""
    pts = [(0.0, 10.0 * k) for k in range(21)] + [(6.0, 200.0)] + [(6.0 + 10.0 * k, 200.0) for k in range(1, 21)]
    a = analyze(gh_from_xy(pts, [(0, 0, 20), (2, 20, 21), (5, 21, 21), (0, 21, 41), (4, 41, 41)]), NO_SIGNALS)
    assert [(m.skill, round(m.distance_from_start_m)) for m in a.maneuvers] == [("RIGHT_TURN", 200)]
