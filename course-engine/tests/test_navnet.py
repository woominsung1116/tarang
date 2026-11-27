"""자체 최단 경로(navnet.NavNet): 차량 내비 경로의 근사를 GraphHopper 없이 낸다. 합성 격자(test_composer.grid)로 시험한다."""

from test_composer import grid, pt, street

from tarang_course.geo import path_length
from tarang_course.navnet import NavNet, cost_per_m

BOX = (34.99, 128.99, 35.02, 129.02)


def net(ways) -> NavNet:
    return NavNet(ways, *BOX)


def test_cost_follows_the_car_profile_speed_by_class_and_tagged_maxspeed():
    residential = street(1, (0, 0), (200, 0))
    primary = street(2, (0, 0), (200, 0), highway="primary")
    tagged = {**primary, "maxSpeedKmh": 50, "speedSource": "osm"}
    estimated = {**primary, "maxSpeedKmh": 50, "speedSource": "default_5030"}
    assert round(cost_per_m(residential), 3) == 0.21  # 30km/h + 거리 가중 0.09
    assert round(cost_per_m(primary), 4) == 0.1454  # 65km/h
    assert round(cost_per_m(tagged), 3) == 0.17  # OSM maxspeed 50 × 0.9
    assert cost_per_m(estimated) == cost_per_m(primary)  # 어림값(5030)은 GraphHopper가 모른다


def test_loop_through_two_waypoints_goes_around_the_block():
    # 모서리 블록(0,0)–(200,200)을 시계 방향으로: 출발 (0,100) → 경유지 (100,200), (200,100) → 출발
    (route,) = net(grid()).routes(tuple(pt(0, 100)), [[pt(100, 200), pt(200, 100)]])
    assert round(path_length(route), -1) == 800
    assert route[0] == pt(0, 100) and route[-1] == pt(0, 100)
    assert pt(100, 200) in route and pt(200, 100) in route and pt(100, 0) in route


def test_waypoints_that_do_not_force_the_loop_give_a_shortcut_route():
    # 두 경유지가 같은 변(북쪽 변)에 있으면 내비는 그 변까지 갔다가 되돌아온다(블록을 돌지 않는다)
    (route,) = net(grid()).routes(tuple(pt(0, 100)), [[pt(50, 200), pt(100, 200)]])
    assert round(path_length(route), -1) == 400
    assert pt(200, 100) not in route


def test_one_way_is_respected():
    # 블록 북쪽 변을 서쪽으로만 가게 하면 (0,200) → (200,200)은 한 블록을 돌아간다
    ways = grid({(0, 1, "동"): {"oneway": -1}})
    (route,) = net(ways).routes(tuple(pt(0, 200)), [[pt(100, 400), pt(200, 300)]], end=tuple(pt(200, 200)))
    assert pt(100, 200) not in route
    (back,) = net(ways).routes(tuple(pt(200, 200)), [[pt(100, 200), pt(50, 200)]], end=tuple(pt(0, 200)))
    assert round(path_length(back), -1) == 200  # 같은 선분 위 두 경유지는 바로 이어진다


def test_faster_road_wins_when_it_is_cheaper():
    # 남쪽 변(0,0)–(600,0)이 간선이어도 (0,200) → (600,200)은 이면도로 직선 600m(126)가 간선으로 도는 1000m(171)보다 싸다
    ways = grid({(i, 0, "동"): {"highway": "primary"} for i in range(3)})
    (route,) = net(ways).routes(tuple(pt(0, 200)), [[pt(200, 200), pt(400, 200)]], end=tuple(pt(600, 200)))
    assert round(path_length(route), -1) == 600
    # 직선 길이 living_street(5km/h)면 간선으로 돈다
    slow = grid({**{(i, 0, "동"): {"highway": "primary"} for i in range(3)}, (1, 1, "동"): {"highway": "living_street"}})
    (detour,) = net(slow).routes(tuple(pt(0, 200)), [[pt(100, 200), pt(500, 200)]], end=tuple(pt(600, 200)))
    assert round(path_length(detour), -1) == 1000


def test_points_far_from_any_road_have_no_route():
    routes = net(grid()).routes(tuple(pt(0, 100)), [[pt(100, 200), pt(5000, 5000)], [pt(100, 200), pt(200, 100)]])
    assert routes[0] is None and routes[1] is not None
    assert net(grid()).routes(tuple(pt(5000, 5000)), [[pt(100, 200), pt(200, 100)]]) == [None]
    # 출발점은 길에서 수십 m 떨어져 있어도(요청 좌표 반올림) 가장 가까운 길에서 출발한다
    (off_road,) = net(grid()).routes(tuple(pt(-60, 100)), [[pt(100, 200), pt(200, 100)]])
    assert off_road[0] == pt(0, 100) and round(path_length(off_road), -1) == 800
    assert NavNet([], *BOX).routes(tuple(pt(0, 100)), [[pt(100, 200), pt(200, 100)]]) == [None]


def test_routes_are_deterministic():
    pairs = [[pt(100, 200), pt(200, 100)], [pt(400, 200), pt(200, 400)], [pt(250, 200), pt(200, 50)]]
    assert net(grid()).routes(tuple(pt(0, 100)), pairs) == net(grid()).routes(tuple(pt(0, 100)), pairs)
