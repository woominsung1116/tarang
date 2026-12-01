"""앱 FeedbackEngine(tarang-android/app/src/main/java/com/taraang/app/feedback/)의 파이썬 이식.

리플레이 로그가 앱에서 실제로 어떤 문장을 말하고 어떤 이벤트를 남기는지 서버 쪽 테스트에서 확인하려는 용도다.
Kotlin 구현이 정답이며, 여기 값과 동작은 그 파일들(FeedbackConfig, SpeedEstimator, TurnTracker, CourseTrackers,
TurnSignalJudge, rules/*, FeedbackArbiter, FeedbackEngine)을 그대로 옮긴 것이다. 앱이 바뀌면 같이 바꾼다.
리플레이는 모든 신호가 AVAILABLE이고 프레임마다 틱 1회라고 본다(ReplaySignalSource).
"""

import math
from collections import deque
from dataclasses import dataclass, field
from typing import NamedTuple

from tarang_course.geo import haversine

# FeedbackConfig
MIN_GAP_MS = 20_000
MAX_MESSAGES = 12
SAME_TYPE_COOLDOWN_MS = 60_000
SILENT_NEAR_TURN_M = 20.0
MAX_NAGS = 6  # 깜빡이 안내 상한(나머지는 높은 우선순위 몫)
AFTER_NAG_BREATH_MS = 3_000  # 깜빡이 안내 바로 뒤 쉬는 시간
RENAG_MS = 8_000  # 안내한 회전을 아직 못 지났는데 새 회전 id가 생긴 경우(TBT 흔들림) 다시 말하지 않는 최대 시간
NAG_M = 50.0
JUDGE_M = 40.0  # 법 30m(교차로 가장자리) + 교차로 반폭 10m
MIN_SPACING_M = 40.0  # 앞 회전과 이보다 붙은 회전은 판정하지 않는다
NEW_TURN_JUMP_M = 25.0
SCHOOL_AHEAD_M = 300
SCHOOL_FALLBACK_KMH = 30.0
SCHOOL_SUSTAIN_MS = 3_000
OVER_LIMIT_KMH = 10.0
SPEED_SUSTAIN_MS = 5_000
HYSTERESIS_KMH = 3.0
PREVIEW_MAX_M = 150.0
PREVIEW_MIN_M = 50.0
KNOWN_SPOT_MAX_M = 150.0  # 내 길 지점 예고 창(연습 기술 예고와 같은 값)
KNOWN_SPOT_MIN_M = 50.0
KNOWN_SPOT_MERGE_M = 30.0  # 선을 따라 이 안의 지점은 하나로 합친다
KNOWN_SPOT_ON_PATH_M = 40.0  # 코스 선에서 이보다 먼 지점은 이 코스의 지점이 아니다
MAX_KNOWN_SPOTS = 6  # 지점 예고 전용 상한(같은 타입 쿨다운 대신)
MANEUVER_REACHED_M = 25.0
MANEUVER_MATCH_M = 80.0
HARD_SPLIT_KMH = 30.0
HARD_DROP_LOW_KMH = 14.0
HARD_DROP_HIGH_KMH = 15.0
HARD_MIN_END_KMH = 6.0
HARD_MIN_START_SMOOTHED_KMH = 10.0  # 감속 시작 표본의 평활 속도. 신호 대기 중 위치 떨림을 급제동으로 세지 않게
HARD_WINDOW_MS = 1_000
HARD_SPEED_WINDOW_MS = 500
HARD_REPEAT = 3
HARD_QUIET_MS = 5_000
OFF_COURSE_M = 60.0
PROGRESS_JUMP_SLACK_M = 120.0  # FeedbackConfig.progressJumpSlackM
OFF_COURSE_SUSTAIN_MS = 5_000
SPEED_WINDOW_MS = 1_500
ALPHA = 0.6
STATIONARY_KMH = 3.0
MAX_PLAUSIBLE_KMH = 180.0
JUMP_RESET = 3
STALE_MS = 5_000
PASSED_FALLBACK_MS = 3_000
TURN_GAP_HOLD_MS = 2_000  # FeedbackConfig.turnGapHoldMs
# 시설 앞 감속(FeedbackConfig facility*, ARCHITECTURE.md 5장). 복기 기록만 만들고 말하지 않는다.
FACILITY_BUMP_SLOW_KMH = 30.0
FACILITY_CROSSING_SLOW_KMH = 20.0
FACILITY_PASS_BEFORE_M = 10.0
FACILITY_PASS_AFTER_M = 5.0
FACILITY_PAIR_M = 15.0
FACILITY_DEDUP_MS = 15_000
FACILITY_MAX_STEP_M = 50.0
FACILITY_NAVI_MATCH_M = 25.0
FACILITY_NAVI_LOST_M = 50.0
MAX_FACILITIES = 40  # CourseJson.MAX_FACILITIES
# 장소 연습 세션(FeedbackConfig place*, ARCHITECTURE.md 5장 "장소 연습 세션"). run(area=...)일 때만 돈다.
PLACE_LOT_CAP_KMH = 10  # 주차장 권장 상한(코칭 가설값, FACT_CHECK 10)
PLACE_COMPLEX_CAP_KMH = 20  # 아파트 단지 권장 상한(주택건설기준 등에 관한 규정 제26조 설계속도 20)
PLACE_LEAVE_SUSTAIN_MS = 5_000  # 장소 밖에 이만큼 머물면 종료를 제안한다
PLACE_LEAVE_VOICE_MAX = 2  # "장소 밖" 음성은 세션당 이만큼까지
PLACE_LEAVE_VOICE_COOLDOWN_MS = 60_000  # 그리고 이 간격으로
PLACE_SPEED_SLACK_KMH = 3.0  # 권장 상한 + 이 여유가 기준. 안내는 세션당 한 번
PLACE_CAP = {"PARKING_LOT": PLACE_LOT_CAP_KMH, "HOME_COMPLEX": PLACE_COMPLEX_CAP_KMH}
# 길 안내(FeedbackConfig guidance*, ARCHITECTURE.md 5장 "길 안내"). run(guidance=True)일 때만 돈다.
GUIDE_NEAR_LEAD_S = 6.5  # 깜빡이 안내 거리(NAG_M) + 속도 × 이 시간: 알림음 자리·사전 무음 0.4초 + 임박 문장 실측 약 3.8초(31자) + 숨 고르기 약 2.3초
GUIDE_NEAR_MIN_M = 80.0
GUIDE_NEAR_MAX_M = 180.0
GUIDE_NEAR_END_M = 30.0
GUIDE_FAR_LEAD_S = 22.0
GUIDE_FAR_MIN_M = 200.0
GUIDE_FAR_MAX_M = 500.0
GUIDE_FAR_NEAR_GAP_M = 80.0
GUIDE_CHAIN_M = 120.0
GUIDE_STRAIGHT_M = 1_000.0
GUIDE_FALLBACK_KMH = 30.0
OFF_COURSE_REPEAT_MS = 60_000
GUIDE_TO_START_M = 50.0
NAVI_TURN_FRESH_MS = 5_000
GUIDE_MATCH_M = 40.0
NAVI_KEY_OFFSET = 1_000_000
COURSE_END_M = 30.0
PROGRESS_BACK_M = 50.0
PROGRESS_AHEAD_M = 300.0
M_PER_DEG_LAT = 111_320.0

PRIORITY = {
    "NEW_WARNING": 1,
    "SCHOOL_ZONE_AHEAD": 2,
    "SCHOOL_ZONE_SPEED": 2,
    "SPEED_LIMIT_SUSTAINED": 3,
    "TURN_SIGNAL_MISSING": 4,
    "KNOWN_SPOT_PREVIEW": 5,  # SKILL_PREVIEW와 같은 우선순위, 후보는 그보다 먼저 낸다
    "SKILL_PREVIEW": 5,
    "HARD_BRAKE_REPEAT": 6,
    "TURN_GUIDANCE": 2,  # 길 안내 계열(코칭 상한·간격 밖). 회전 임박: 말하는 중에도 고른다
    "ROUTE_GUIDANCE": 7,  # 먼 예고·직진·도착·이탈·출발점: 말하는 중이면 기다린다
    "PARKING_GUIDANCE": 2,  # 주차 안내(run(parking=)): 길 안내 계열, 말하는 중이면 기다린다
}
GUIDANCE = frozenset({"TURN_GUIDANCE", "ROUTE_GUIDANCE", "PARKING_GUIDANCE"})
# FeedbackType.defaultEnabled. 보호구역 진입 예고는 차량 내비가 이미 안내해 기본으로 끈다(설정에서 켤 수 있다).
DEFAULT_ENABLED = frozenset(PRIORITY) - {"SCHOOL_ZONE_AHEAD"} - GUIDANCE  # 길 안내는 run(guidance=)로 켠다
NAG = "TURN_SIGNAL_MISSING"
# 같은 타입 쿨다운 대신 쓰는 타입 전용 상한(규칙이 회전당·지점당 한 번만 낸다)
TYPE_CAP = {"TURN_SIGNAL_MISSING": MAX_NAGS, "KNOWN_SPOT_PREVIEW": MAX_KNOWN_SPOTS}
MANEUVER_KINDS = {"LEFT", "RIGHT", "UTURN", "ROUNDABOUT"}


def dist(a, b) -> float:
    return haversine(a[0], a[1], b[0], b[1])


class SpeedEstimator:
    def __init__(self):
        self.samples: deque = deque()
        self.smoothed = None
        self.short = None
        self.jumps = 0

    def update(self, pos, ts):
        last = self.samples[-1] if self.samples else None
        if last and ts <= last[1]:
            return
        if last and dist(last[0], pos) / ((ts - last[1]) / 1000) * 3.6 > MAX_PLAUSIBLE_KMH:
            self.jumps += 1
            if self.jumps < JUMP_RESET:
                return
            self.samples.clear()
            self.smoothed = self.short = None
        self.jumps = 0
        self.samples.append((pos, ts))
        while len(self.samples) > 2 and self.samples[1][1] <= ts - SPEED_WINDOW_MS:
            self.samples.popleft()
        raw = self._raw()
        if raw is not None:
            nxt = raw if self.smoothed is None else ALPHA * raw + (1 - ALPHA) * self.smoothed
            self.smoothed = 0.0 if nxt < STATIONARY_KMH else nxt
        short = self._raw_span(HARD_SPEED_WINDOW_MS)
        if short is not None:
            self.short = short

    def _raw(self):
        if len(self.samples) < 2:
            return None
        (p0, t0), (p1, t1) = self.samples[0], self.samples[-1]
        if t1 - t0 < SPEED_WINDOW_MS / 2:
            return None
        return _kmh(p0, t0, p1, t1)

    def _raw_span(self, min_span):
        """마지막 점과, 그보다 min_span 이상 앞선 점 중 가장 최근 점 사이 속도(평활 없음)."""
        if not self.samples:
            return None
        p1, t1 = self.samples[-1]
        for p0, t0 in reversed(list(self.samples)[:-1]):
            if t1 - t0 >= min_span:
                return _kmh(p0, t0, p1, t1)
        return None

    def _fresh(self, now) -> bool:
        return bool(self.samples) and now - self.samples[-1][1] <= STALE_MS

    def current(self, now):
        return self.smoothed if self._fresh(now) else None

    def current_short(self, now):
        return self.short if self._fresh(now) else None


def _kmh(p0, t0, p1, t1) -> float:
    raw = dist(p0, p1) / ((t1 - t0) / 1000) * 3.6
    return 0.0 if raw < STATIONARY_KMH else raw


@dataclass
class Turn:
    id: int
    kind: str
    distance: float
    max_seen: float


class TurnTracker:
    def __init__(self):
        self.current = None
        self.next_id = 0
        self.gone, self.gone_at = None, 0  # 지나지 않은 채 잠깐 사라진 회전(TURN_GAP_HOLD_MS 안에 다시 오면 잇는다)
        self.passed_at = None
        self.passed_ms = None
        self.last_passed_id = -1  # 마지막으로 지난 회전 id(TurnTracker.lastPassedId)
        self.near = False

    def update(self, nt, pos, now):
        prev = self.current
        base = prev if prev is not None else (self.gone if self.gone is not None and now - self.gone_at <= TURN_GAP_HOLD_MS else None)
        if nt is None:
            nxt = None
        elif base is None or base.kind != nt["type"] or nt["distanceM"] > base.distance + NEW_TURN_JUMP_M:
            nxt = Turn(self.next_id, nt["type"], nt["distanceM"], nt["distanceM"])
            self.next_id += 1
        else:
            nxt = Turn(base.id, base.kind, nt["distanceM"], max(base.max_seen, nt["distanceM"]))
        if nxt is not None:
            self.gone = None
        if nxt is None and prev is not None and prev.distance > JUDGE_M:
            self.gone, self.gone_at = prev, now
        if prev and prev.kind in MANEUVER_KINDS and (nxt is None or prev.id != nxt.id) and prev.distance <= JUDGE_M:
            self.passed_at, self.passed_ms = pos, now
            self.last_passed_id = prev.id
        self.current = nxt
        approaching = nxt is not None and nxt.kind in MANEUVER_KINDS and nxt.distance <= SILENT_NEAR_TURN_M
        if self.passed_at is not None:
            just_passed = dist(self.passed_at, pos) <= SILENT_NEAR_TURN_M
        else:
            just_passed = self.passed_ms is not None and now - self.passed_ms <= PASSED_FALLBACK_MS
        self.near = approaching or just_passed
        return nxt


class CoursePath:
    """코스 선과 누적 거리. project는 (선까지 거리, 선을 따라 간 거리)."""

    def __init__(self, path):
        self.points = [tuple(p) for p in path]
        self.cum = [0.0]
        for a, b in zip(self.points, self.points[1:]):
            self.cum.append(self.cum[-1] + dist(a, b))

    @property
    def usable(self) -> bool:
        return len(self.points) >= 2

    def _project_segment(self, p, i):
        a, b = self.points[i], self.points[i + 1]
        kx = M_PER_DEG_LAT * math.cos(math.radians(p[0]))
        ax, ay = (a[1] - p[1]) * kx, (a[0] - p[0]) * M_PER_DEG_LAT
        dx, dy = (b[1] - a[1]) * kx, (b[0] - a[0]) * M_PER_DEG_LAT
        ln = dx * dx + dy * dy
        t = 0.0 if ln == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / ln))
        return math.hypot(ax + t * dx, ay + t * dy), self.cum[i] + t * (self.cum[i + 1] - self.cum[i])

    def project(self, p, from_m=0.0, to_m=math.inf):
        """구간 [from_m, to_m]과 겹치는 선분 중 가장 가까운 투영."""
        best = None
        for i in range(len(self.points) - 1):
            if self.cum[i + 1] < from_m or self.cum[i] > to_m:
                continue
            proj = self._project_segment(p, i)
            if best is None or proj[0] < best[0]:
                best = proj
        return best

    def first_within(self, p, max_offset, from_m=0.0):
        """from_m부터 선을 따라 max_offset 안에 처음 들어오는 투영(순환 코스에서 끝으로 건너뛰지 않게)."""
        for i in range(len(self.points) - 1):
            if self.cum[i + 1] < from_m:
                continue
            proj = self._project_segment(p, i)
            if proj[0] <= max_offset and proj[1] >= from_m:
                return proj
        return None


class PathProgress:
    def __init__(self, path: CoursePath):
        self.path = path
        self.progress = None
        self.last_pos = None
        self.moved_since_advance = 0.0  # 진행 거리가 마지막으로 늘어난 뒤 움직인 직선거리 합

    def update(self, pos):
        if not self.path.usable:
            return self.progress
        if self.last_pos is not None:
            self.moved_since_advance += dist(self.last_pos, pos)
        self.last_pos = pos
        current = self.progress
        last = current or 0.0
        near = self.path.project(pos, last - PROGRESS_BACK_M, last + PROGRESS_AHEAD_M)
        if near is None or near[0] > OFF_COURSE_M:
            near = self.path.first_within(pos, OFF_COURSE_M, last)
        if near is None:
            return self.progress
        # 한 번에 늘 수 있는 양은 실제로 움직인 거리 + 여유까지(유턴 후 순환 코스 끝으로 건너뛰지 않게). 첫 위치는 그대로 받는다.
        if current is not None and near[1] - last > self.moved_since_advance + PROGRESS_JUMP_SLACK_M:
            return self.progress
        if near[1] > last:
            self.moved_since_advance = 0.0
        self.progress = max(near[1], last)  # 뒤로 가지 않는다
        return self.progress


class ManeuverTracker:
    def __init__(self, maneuvers, path: CoursePath):
        self.ordered = sorted(maneuvers, key=lambda m: m["index"])
        self.trusted = [path.usable and self._on_path(path, m) for m in self.ordered]
        self.cursor = 0

    @staticmethod
    def _on_path(path, m) -> bool:
        d = m["distanceFromStartM"]
        proj = path.project((m["lat"], m["lon"]), d - MANEUVER_MATCH_M, d + MANEUVER_MATCH_M)
        return proj is not None and proj[0] <= MANEUVER_REACHED_M and abs(proj[1] - d) <= MANEUVER_MATCH_M

    def update(self, pos, progress, include):
        while self.cursor < len(self.ordered):
            m = self.ordered[self.cursor]
            if progress is not None and self.trusted[self.cursor]:
                passed = progress > m["distanceFromStartM"] + MANEUVER_REACHED_M
            else:
                passed = dist(pos, (m["lat"], m["lon"])) <= MANEUVER_REACHED_M
            if not passed:
                break
            self.cursor += 1
        i = self.cursor
        while i < len(self.ordered) and not include(self.ordered[i]):
            i += 1
        if i >= len(self.ordered):
            return None
        m = self.ordered[i]
        if progress is not None and self.trusted[i]:
            return m, max(m["distanceFromStartM"] - progress, 0.0)
        return m, dist(pos, (m["lat"], m["lon"]))


def school_zone(cautions):
    """(aheadM, inside, cautionPresent). remainM ≤ 0이면 구역 안, 1..300이면 예고 대상. 상태 없음."""
    remains = [c["remainM"] for c in cautions if c["type"] == "SCHOOL_ZONE"]
    if not remains:
        return None, False, False
    nearest = min(remains)
    return (nearest if 1 <= nearest <= SCHOOL_AHEAD_M else None), nearest <= 0, True


class SustainedOver:
    def __init__(self, sustain_ms):
        self.sustain = sustain_ms
        self.since = None
        self.in_episode = False

    def reset(self):
        self.since, self.in_episode = None, False

    def update(self, speed, threshold, now) -> bool:
        if speed is None or threshold is None:
            self.reset()
            return False
        if speed <= threshold:
            self.since = None
            if speed <= threshold - HYSTERESIS_KMH:
                self.in_episode = False
            return False
        if self.since is None:
            self.since = now
        if not self.in_episode and now - self.since >= self.sustain:
            self.in_episode = True
            return True
        return False


def expected_signal(kind):
    return {"LEFT": "LEFT", "UTURN": "LEFT", "RIGHT": "RIGHT"}.get(kind)


def practice_skills(maneuvers) -> set[str]:
    """SkillPreviewRule.practiceSkills: 보호구역은 전용 규칙이 있어 빼고, 우회전은 우회전뿐인 코스에서만."""
    skills = {m["skill"] for m in maneuvers} - {"SCHOOL_ZONE"}
    return skills - {"RIGHT_TURN"} if any(s != "RIGHT_TURN" for s in skills) else skills


class Arbiter:
    """FeedbackArbiter. 판단 순서는 allowed 한 곳이고 Kotlin isAllowed와 같다(ARCHITECTURE.md 5장).
    speaking: 스피커가 말하는 중인가(FeedbackSpeaker.isSpeaking). 리플레이 판정에는 스피커가 없어 늘 False다."""

    def __init__(self):
        self.last_spoken = None
        self.last_non_nag = None
        self.last_nag = None
        self.last_by_type: dict[str, int] = {}
        self.count_by_type: dict[str, int] = {}
        self.spoken_count = 0  # 새 경고(우선순위 1)도 센다. 길 안내는 세지 않는다
        self.guidance_count = 0

    def allowed(self, c: str, now: int, speaking: bool = False) -> bool:
        if PRIORITY[c] == 1:
            return True
        if c == "TURN_GUIDANCE":
            return True
        if c in ("ROUTE_GUIDANCE", "PARKING_GUIDANCE"):
            return not speaking
        if speaking:
            return False
        if self.spoken_count >= MAX_MESSAGES:
            return False
        cap = TYPE_CAP.get(c)
        if cap is not None and self.count_by_type.get(c, 0) >= cap:
            return False
        if c == NAG:  # 회전 단위: 최소 간격·숨 고르기·쿨다운이 없다
            return True
        if _since(self.last_nag, now) < AFTER_NAG_BREATH_MS:
            return False
        # 깜빡이보다 높은 우선순위는 깜빡이 안내를 뺀 마지막 발화 기준으로 간격을 잰다
        ref = self.last_non_nag if PRIORITY[c] < PRIORITY[NAG] else self.last_spoken
        if _since(ref, now) < MIN_GAP_MS:
            return False
        # 전용 상한이 있는 타입은 규칙이 한 번씩만 내므로 같은 타입 쿨다운이 없다
        return cap is not None or _since(self.last_by_type.get(c), now) >= SAME_TYPE_COOLDOWN_MS

    def select(self, cands: list[str], now: int, near: bool, speaking: bool = False):
        """같은 우선순위에서는 cands 앞쪽(규칙 순서)이 이긴다."""
        if near:
            return None
        chosen = None
        for c in cands:
            if (chosen is None or PRIORITY[c] < PRIORITY[chosen]) and self.allowed(c, now, speaking):
                chosen = c
        if chosen is None:
            return None
        if chosen in GUIDANCE:  # 별개 계열: 코칭의 마지막 발화·횟수를 바꾸지 않는다
            self.guidance_count += 1
            return chosen
        self.last_spoken = now
        if chosen == NAG:
            self.last_nag = now
        else:
            self.last_non_nag = now
        self.last_by_type[chosen] = now
        self.count_by_type[chosen] = self.count_by_type.get(chosen, 0) + 1
        self.spoken_count += 1
        return chosen


def _since(at, now) -> float:
    return math.inf if at is None else now - at


# KnownSpotKind: 앞이 우선(같은 곳에 겹치면 앞 종류 하나만 남긴다)
SPOT_KINDS = ["USER_MARKED", "PAST_SIGNAL_MISS", "PAST_MISTAKE", "PAST_HARD_BRAKE", "PAST_TENSE"]
MISTAKE_TO_SPOT = {"SIGNAL_MISSED": "PAST_SIGNAL_MISS", "FELT_MISTAKE": "PAST_MISTAKE", "HARD_BRAKE": "PAST_HARD_BRAKE", "FELT_TENSE": "PAST_TENSE"}


@dataclass
class KnownSpot:
    id: int
    along: float
    kind: str
    label: str | None
    maneuver: dict | None


def build_known_spots(course: dict, path: CoursePath, hard_spots, last_mistakes):
    """KnownSpots.build. hard_spots: [{"lat","lon","label"}], last_mistakes: past_mistakes() 결과와 같은 모양
    [{"kind","position": (lat, lon) | None, "maneuverIndex": int | None}]. (지점 목록, 가져간 회전 번호 집합)."""
    if not path.usable or (not hard_spots and not last_mistakes):
        return [], set()
    trusted = [m for m in course["maneuvers"] if ManeuverTracker._on_path(path, m)]
    trusted_ids = {id(m) for m in trusted}
    by_index = {m["index"]: m for m in course["maneuvers"]}

    def along_of(pos):
        proj = path.project(pos)
        return proj[1] if proj is not None and proj[0] <= KNOWN_SPOT_ON_PATH_M else None

    raws = []
    for h in hard_spots:
        a = along_of((h["lat"], h["lon"]))
        if a is not None:
            raws.append((a, "USER_MARKED", h.get("label"), None))
    for pm in last_mistakes:
        idx = pm.get("maneuverIndex")
        m = by_index.get(idx) if idx is not None else None
        pos = pm.get("position")
        if m is not None and id(m) in trusted_ids:
            a = m["distanceFromStartM"]
        elif pos is not None:
            a = along_of(tuple(pos))
        elif m is not None:
            a = along_of((m["lat"], m["lon"]))
        else:
            a = None
        if a is not None:
            raws.append((a, MISTAKE_TO_SPOT[pm["kind"]], None, m))
    raws.sort(key=lambda r: r[0])

    spots, claimed, i = [], set(), 0
    while i < len(raws):
        anchor = raws[i][0]
        j = i
        while j < len(raws) and raws[j][0] - anchor <= KNOWN_SPOT_MERGE_M:
            j += 1
        group = raws[i:j]
        kept = min(group, key=lambda r: (SPOT_KINDS.index(r[1]), r[0]))
        maneuver = kept[3] or next((r[3] for r in group if r[3] is not None), None)
        if maneuver is None:
            near = [m for m in trusted if abs(m["distanceFromStartM"] - kept[0]) <= KNOWN_SPOT_MERGE_M]
            maneuver = min(near, key=lambda m: abs(m["distanceFromStartM"] - kept[0])) if near else None
        claimed |= {r[3]["index"] for r in group if r[3] is not None}
        if maneuver is not None:
            claimed.add(maneuver["index"])
        spots.append(KnownSpot(len(spots), kept[0], kept[1], kept[2], maneuver))
        i = j
    return spots, claimed


class KnownSpotTracker:
    """창 끝(KNOWN_SPOT_MIN_M)보다 가까워진 지점은 넘긴다(창을 놓친 지점은 포기). 진행 거리가 없으면 None."""

    def __init__(self, spots):
        self.spots = spots
        self.cursor = 0

    def update(self, progress):
        if progress is None:
            return None
        while self.cursor < len(self.spots) and self.spots[self.cursor].along - progress < KNOWN_SPOT_MIN_M:
            self.cursor += 1
        if self.cursor >= len(self.spots):
            return None
        spot = self.spots[self.cursor]
        return spot, spot.along - progress


SKILL_TO_TURN = {"RIGHT_TURN": "RIGHT", "LEFT_TURN_SIGNALIZED": "LEFT", "LEFT_TURN_UNKNOWN": "LEFT", "U_TURN": "UTURN", "ROUNDABOUT": "ROUNDABOUT"}


class CourseTurns:
    """CourseTurns: 선 위에 제자리가 있는 회전 지점만, 선을 따라 간 거리 순."""

    def __init__(self, maneuvers, path: CoursePath):
        if not path.usable:
            self.turns = []
        else:
            ordered = sorted(maneuvers, key=lambda m: m["distanceFromStartM"])
            self.turns = [(m, SKILL_TO_TURN[m["skill"]]) for m in ordered if ManeuverTracker._on_path(path, m) and m["skill"] in SKILL_TO_TURN]
        self.indices = {m["index"] for m, _ in self.turns}

    def next(self, progress):
        if progress is None:
            return None
        for i, (m, kind) in enumerate(self.turns):
            if m["distanceFromStartM"] > progress:
                return (m, kind), (self.turns[i + 1] if i + 1 < len(self.turns) else None)
        return None


class RouteGuide:
    """RouteGuide(Kotlin)와 같은 규칙. evaluate는 (타입, 종류) 또는 None. 종류: near/far/straight/arrive/start/off/back."""

    def __init__(self):
        self.near_done, self.far_done = set(), set()
        self.last_key = None
        self.skip_next = False
        self.straight_key, self.straight_done = None, False
        self.arrive_done = self.start_done = False
        self.off_at = None
        self.pending = None

    @staticmethod
    def near_m(speed):
        v = (speed if speed and speed > 0 else GUIDE_FALLBACK_KMH) / 3.6
        return min(max(NAG_M + v * GUIDE_NEAR_LEAD_S, GUIDE_NEAR_MIN_M), GUIDE_NEAR_MAX_M)

    @staticmethod
    def far_m(speed):
        v = (speed if speed and speed > 0 else GUIDE_FALLBACK_KMH) / 3.6
        return min(max(v * GUIDE_FAR_LEAD_S, GUIDE_FAR_MIN_M), GUIDE_FAR_MAX_M)

    def evaluate(self, now, turn, speed, joined, off_course, to_start, remain):
        """turn: (key, distance, following_gap or None) 또는 None."""
        self.pending = None
        key = turn[0] if turn else None
        if key != self.last_key:
            self.last_key = key
            if key is not None and self.skip_next:
                self.near_done.add(key)
                self.far_done.add(key)
            self.skip_next = False
            if key != self.straight_key:
                self.straight_key, self.straight_done = key, False
        if off_course:
            if self.off_at is None or now - self.off_at >= OFF_COURSE_REPEAT_MS:
                return self._c(("off",), "ROUTE_GUIDANCE")
            return None
        near = self.near_m(speed)
        if turn is not None and key not in self.near_done:
            if turn[1] < GUIDE_NEAR_END_M:
                self.near_done.add(key)
            elif turn[1] <= near:
                chained = turn[2] is not None and turn[2] <= GUIDE_CHAIN_M
                return self._c(("near", key, chained), "TURN_GUIDANCE")
        if self.off_at is not None:  # 복귀 안내는 임박 안내 다음(기다리는 복귀 안내가 임박 안내를 막지 않게)
            return self._c(("back",), "ROUTE_GUIDANCE")
        if not joined and not self.start_done and to_start is not None and to_start > GUIDE_TO_START_M:
            return self._c(("start",), "ROUTE_GUIDANCE")
        if joined:
            self.start_done = True
        if turn is not None and key not in self.far_done and key not in self.near_done:
            if turn[1] <= near + GUIDE_FAR_NEAR_GAP_M:
                self.far_done.add(key)
            elif turn[1] <= self.far_m(speed):
                return self._c(("far", key), "ROUTE_GUIDANCE")
        if turn is None and remain is not None and not self.arrive_done:
            if remain < GUIDE_NEAR_END_M:
                self.arrive_done = True
            elif remain <= near:
                return self._c(("arrive",), "ROUTE_GUIDANCE")
        if joined and not self.straight_done:
            ahead = turn[1] if turn is not None else remain
            if ahead is not None and ahead >= GUIDE_STRAIGHT_M:
                return self._c(("straight",), "ROUTE_GUIDANCE")
        return None

    def alias(self, src, dst):
        """같은 회전의 열쇠가 src에서 dst로 바뀌었다(내비 회전이 코스 회전 지점과 맞음). src로 한 안내를 dst에도 남긴다."""
        if src in self.near_done:
            self.near_done.add(dst)
        if src in self.far_done:
            self.far_done.add(dst)
        if self.last_key == src:
            self.last_key = dst
        if self.straight_key == src:
            self.straight_key = dst

    def _c(self, p, t):
        self.pending = p
        return t

    def on_spoken(self, now):
        p = self.pending
        if p is None:
            return None
        kind = p[0]
        if kind == "near":
            self.near_done.add(p[1])
            self.far_done.add(p[1])
            if p[2]:
                self.skip_next = True
            self.off_at = None  # 회전 안내가 나갔으면 늦은 복귀 안내는 하지 않는다
        elif kind == "far":
            self.far_done.add(p[1])
        elif kind == "straight":
            self.straight_done = True
        elif kind == "arrive":
            self.arrive_done = True
        elif kind == "start":
            self.start_done = True
        elif kind == "off":
            self.off_at = now
        elif kind == "back":
            self.off_at = None
        self.pending = None
        return kind


class Event(NamedTuple):
    t: int
    type: str
    position: tuple | None  # (lat, lon)
    maneuver_index: int | None  # ManeuverTracker.nearestIndex: 가장 가까운 회전 지점이 80m 안일 때만


@dataclass
class Result:
    spoken: list = field(default_factory=list)  # (t ms, type)
    events: list = field(default_factory=list)  # Event
    spot_previews: list = field(default_factory=list)  # (t ms, KnownSpot)
    guidance: list = field(default_factory=list)  # (t ms, 종류 near/far/straight/arrive/start/off/back)
    finished_at: int | None = None  # 코스 선 입력으로 코스 끝에 닿은 첫 시각(TickResult.courseFinished)
    facility_passes: list = field(default_factory=list)  # (t ms, FacilityPass) 시설 앞 감속 판정(TickResult.facilityPasses)
    outside: list = field(default_factory=list)  # (t ms, bool) 장소 연습 세션의 TickResult.outsideArea가 바뀐 시각
    parking: list = field(default_factory=list)  # (t ms, 열쇠) 말한 주차 안내(ParkingCoach 열쇠)
    parking_result: dict | None = None  # 주행 끝 ParkingCoach.result()

    def spoken_types(self) -> list[str]:
        return [t for _, t in self.spoken]

    def event_types(self) -> list[str]:
        return [e.type for e in self.events]


def past_mistakes(result: Result, feelings=()) -> list[dict]:
    """PastMistake.from(event)·from(feeling)과 같은 규칙. 다음 run(last_mistakes=...)에 그대로 넣는다.
    기록: TURN_SIGNAL_MISSED → SIGNAL_MISSED, HARD_BRAKE → HARD_BRAKE, 그 밖은 대상 아님. 위치도 0 이상 번호도 없으면 버린다.
    feelings: [(maneuverIndex, "MISTAKE" | "TENSE" | "OK")]. OK와 음수 번호는 버린다."""
    out = []
    for e in result.events:
        kind = {"TURN_SIGNAL_MISSED": "SIGNAL_MISSED", "HARD_BRAKE": "HARD_BRAKE"}.get(e.type)
        if kind is None:
            continue
        index = e.maneuver_index if e.maneuver_index is not None and e.maneuver_index >= 0 else None
        if e.position is None and index is None:
            continue
        out.append({"kind": kind, "position": e.position, "maneuverIndex": index})
    for index, feeling in feelings:
        kind = {"MISTAKE": "FELT_MISTAKE", "TENSE": "FELT_TENSE"}.get(feeling)
        if kind is None or index < 0:
            continue
        out.append({"kind": kind, "position": None, "maneuverIndex": index})
    return out


def facilities(course: dict) -> list[tuple[str, tuple, float]]:
    """4.1 facilities 검증(앱 CourseJson.facilities): speedBumps·unsignalizedCrossings만(raised: true면 RAISED_CROSSING).
    종류마다 ≤40개, 좌표 한국 범위, 0 ≤ alongM ≤ 코스 거리+100, 오름차순, 숫자는 문자열 아님. 어기면 그 종류만 버린다. 진행 거리순 (kind, (lat, lon), alongM)."""
    obj = course.get("facilities")
    if not isinstance(obj, dict):
        return []

    def num(v):
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise ValueError
        return float(v)

    def kind_list(items, kind_of):
        if not isinstance(items, list) or len(items) > MAX_FACILITIES:
            return []
        out = []
        try:
            for it in items:
                lat, lon, along = num(it["lat"]), num(it["lon"]), num(it["alongM"])
                if not (33.0 <= lat <= 39.0 and 124.0 <= lon <= 132.0) or math.isnan(along) or not 0 <= along <= course["distanceM"] + DISTANCE_SLACK_M:
                    return []
                out.append((kind_of(it), (lat, lon), along))
        except (KeyError, TypeError, ValueError):
            return []
        if any(b[2] < a[2] for a, b in zip(out, out[1:])):
            return []
        return out

    bumps = kind_list(obj.get("speedBumps"), lambda it: "SPEED_BUMP")
    crossings = kind_list(obj.get("unsignalizedCrossings"), lambda it: "RAISED_CROSSING" if it.get("raised") is True else "UNSIGNALIZED_CROSSING")
    return sorted(bumps + crossings, key=lambda f: f[2])


class FacilityPass(NamedTuple):
    seq: int  # 이 주행에서의 판정 순번(0부터)
    kind: str
    position: tuple | None  # 판정기 안의 짝짓기에만 쓴다(앱은 저장하지 않는다)
    speed_kmh: float
    limit_kmh: int
    slowed: bool
    source: str  # NAVI | COURSE


def _bump_like(kind):
    return kind in ("SPEED_BUMP", "RAISED_CROSSING")


class FacilityPassJudge:
    """앱 FacilityPassJudge와 같은 규칙.
    - 지나는 속도: 시설 앞 10m~뒤 5m의 추정 속도 최고값. 한 걸음에 구간을 통째로 건너뛰면 그 앞뒤 두 틱의 속도 최고값,
      한 걸음이 FACILITY_MAX_STEP_M보다 길면 판정하지 않는다.
    - 내비 SPEED_BUMP는 남은 거리 - 움직인 거리로 어림. 목록이 바뀐 틱만 새 알림.
    - 같은 시설 판단은 출처가 다를 때만, 일대일: 코스 위에서 내비 어림 거리와 코스 과속방지턱·고원식의 남은 거리가 FACILITY_PAIR_M 안이면
      가장 가까운 하나와 짝. 짝지은 코스 결과는 보류했다가 짝 내비 판정이 오면 그것으로(종류·기준은 코스 항목의 것), 내비가 판정 없이
      끝나거나 사라지면 코스 결과로 기록. 짝 없는 판정끼리는 출처가 다르고 FACILITY_PAIR_M·FACILITY_DEDUP_MS 안이면 먼저 것 하나만.
    - 움직인 거리: 평활 속도가 정지 기준(STATIONARY_KMH) 아래면 쌓지 않는다(정차 중 위치 떨림). 짝지은 내비 지점은 코스 위에 있는 동안
      움직인 거리를 코스 진행 거리로 잰다(내비 남은 거리 어림을 위치 떨림이 아니라 코스 진행으로 맞춘다)."""

    def __init__(self, facility_list):
        self.pending = [{"f": f, "max": None, "navi": None, "ever": False, "consumed": False} for f in sorted(facility_list, key=lambda f: f[2])]
        self.held = []
        self.navi = []
        self.finished_ids: set[str] = set()
        self.unpaired = []  # dict(source, kind, pos, t, consumed)
        self.odo = 0.0
        self.last_pos = None
        self.last_cautions = None
        self.last_course_progress = None
        self.last_speed = None
        self.seq = 0
        self.last_now = 0

    def _est(self, t):
        return t["remain"] - (self.odo - t["odo"])

    def update(self, now, pos, progress_m, on_course, speed, cautions):
        course_progress = progress_m if on_course else None
        if not self.pending and not self.held and not self.navi and not any(c["type"] == "SPEED_BUMP" for c in cautions):
            self._remember(pos, course_progress, speed)
            return []
        # 서 있는 동안 위치가 떨려도 움직인 거리로 치지 않는다(속도를 모르면 예전처럼 쌓는다)
        step = 0.0
        if pos is not None and self.last_pos is not None and (speed is None or speed >= STATIONARY_KMH):
            step = dist(self.last_pos, pos)
            self.odo += step
        self.unpaired = [u for u in self.unpaired if now - u["t"] <= FACILITY_DEDUP_MS]
        out = []
        self._navi_list(cautions, now, out)
        if course_progress is not None:
            self._pair(course_progress)
            # 짝지은 내비 지점은 이번 틱에 움직인 거리를 위치 거리 대신 코스 진행 거리로 친다(이번 틱에 내비가 새로 알린 것은 그대로)
            if self.last_course_progress is not None:
                moved = course_progress - self.last_course_progress
                for t in self.navi:
                    if t["course"] is not None and t["odo"] != self.odo:
                        t["remain"] += step - moved
        self._advance_navi(now, pos, speed, out)
        if course_progress is not None:
            self._advance_course(now, course_progress, speed, out)
        # 보조 상한: 보류한 뒤 FACILITY_PAIR_M보다 더 갔는데 짝 내비가 판정하지 않으면 코스 결과를 기록한다
        for c in [h for h in self.held if self.odo - h["held_odo"] > FACILITY_PAIR_M]:
            self._release_held(c, now, out)
        self._remember(pos, course_progress, speed)
        self.last_now = now
        return out

    def finish(self):
        """주행 끝(앱 FeedbackEngine.finishFacilities): 짝 내비를 기다리며 보류한 코스 결과를 기록한다. 다시 불러도 다시 내지 않는다."""
        out = []
        for c in list(self.held):
            self._release_held(c, self.last_now, out)
        return out

    def _release_held(self, c, now, out):
        self.held = [h for h in self.held if h is not c]
        n = c["navi"]
        if n is not None:
            n["suppressed"], n["course"] = True, None
        c["navi"] = None
        self._record_course(c, now, out)

    def _remember(self, pos, course_progress, speed):
        if pos is not None:
            self.last_pos = pos
        self.last_course_progress = course_progress
        self.last_speed = speed

    def _navi_list(self, cautions, now, out):
        if cautions == self.last_cautions:
            return
        self.last_cautions = cautions
        bumps = [c for c in cautions if c["type"] == "SPEED_BUMP"]
        self.finished_ids &= {c.get("id", "") for c in bumps}
        for t in self.navi:
            t["seen"] = False
        for c in bumps:
            cid = c.get("id", "")
            target = next((t for t in self.navi if not t["seen"] and (
                t["id"] == cid if cid else t["id"] == "" and abs(self._est(t) - c["remainM"]) <= FACILITY_NAVI_MATCH_M)), None)
            if target is None and not (cid and cid in self.finished_ids):
                target = {"id": cid, "remain": float(c["remainM"]), "odo": self.odo, "max": None, "crossed": None, "seen": True,
                          "prev": None, "course": None, "suppressed": False}
                self.navi.append(target)
            if target is not None:
                target.update(remain=float(c["remainM"]), odo=self.odo, seen=True)
        keep = []
        for t in self.navi:
            if t["seen"] or self._est(t) <= FACILITY_NAVI_LOST_M:
                keep.append(t)
            else:
                self._release(t, now, out)
        self.navi = keep

    def _pair(self, progress):
        for t in self.navi:
            if t["course"] is not None:
                continue
            e = self._est(t)
            cands = [c for c in self.pending if _bump_like(c["f"][0]) and c["navi"] is None and not c["consumed"]]
            if not cands:
                continue
            c = min(cands, key=lambda c: abs(c["f"][2] - progress - e))
            if abs(c["f"][2] - progress - e) <= FACILITY_PAIR_M:
                t["course"], c["navi"], c["ever"] = c, t, True

    def _advance_navi(self, now, pos, speed, out):
        keep = []
        for t in self.navi:
            e, prev = self._est(t), t["prev"]
            if -FACILITY_PASS_AFTER_M <= e <= FACILITY_PASS_BEFORE_M:
                if speed is not None:
                    t["max"] = max(t["max"] or 0.0, speed)
            elif prev is not None and prev > FACILITY_PASS_BEFORE_M and e < -FACILITY_PASS_AFTER_M and prev - e <= FACILITY_MAX_STEP_M:
                step = [v for v in (self.last_speed, speed) if v is not None]
                if step:
                    t["max"] = max(t["max"] or 0.0, max(step))
            if t["crossed"] is None and e <= 0:
                t["crossed"] = pos
            t["prev"] = e
            if e >= -FACILITY_PASS_AFTER_M:
                keep.append(t)
                continue
            if t["id"]:
                self.finished_ids.add(t["id"])
            self._finish_navi(t, pos, now, out)
        self.navi = keep

    def _advance_course(self, now, progress, speed, out):
        prev_p = self.last_course_progress
        for t in self.pending:
            start = t["f"][2] - FACILITY_PASS_BEFORE_M
            if start > progress:
                break
            if progress <= t["f"][2] + FACILITY_PASS_AFTER_M:
                if speed is not None:
                    t["max"] = max(t["max"] or 0.0, speed)
            elif t["max"] is None and prev_p is not None and prev_p < start and progress - prev_p <= FACILITY_MAX_STEP_M:
                step = [v for v in (self.last_speed, speed) if v is not None]
                if step:
                    t["max"] = max(step)
        while self.pending and progress > self.pending[0]["f"][2] + FACILITY_PASS_AFTER_M:
            self._finish_course(self.pending.pop(0), now, out)

    def _finish_course(self, t, now, out):
        if t["consumed"]:
            return
        partner = t["navi"]
        if t["max"] is None:
            if partner is not None:
                partner["course"] = None
            return
        if partner is not None and any(n is partner for n in self.navi):
            t["held_odo"] = self.odo
            self.held.append(t)
            return
        self._record_course(t, now, out)

    def _record_course(self, t, now, out):
        kind, fpos, _ = t["f"]
        if not t["ever"] and self._consume("NAVI", kind, fpos, now):
            return
        if not t["ever"]:
            self.unpaired.append({"source": "COURSE", "kind": kind, "pos": fpos, "t": now, "consumed": False})
        out.append(self._draft(kind, fpos, t["max"], "COURSE"))

    def _finish_navi(self, t, pos, now, out):
        if t["suppressed"]:
            return
        if t["max"] is None:
            self._release(t, now, out)
            return
        c, at = t["course"], t["crossed"] or pos
        if c is not None:
            c["consumed"] = True
            self.held = [h for h in self.held if h is not c]
            out.append(self._draft(c["f"][0], at, t["max"], "NAVI"))
            return
        if self._consume("COURSE", "SPEED_BUMP", at, now):
            return
        self.unpaired.append({"source": "NAVI", "kind": "SPEED_BUMP", "pos": at, "t": now, "consumed": False})
        out.append(self._draft("SPEED_BUMP", at, t["max"], "NAVI"))

    def _release(self, t, now, out):
        c = t["course"]
        if c is None:
            return
        t["course"], c["navi"] = None, None
        if any(h is c for h in self.held):
            self.held = [h for h in self.held if h is not c]
            self._record_course(c, now, out)

    def _consume(self, source, kind, pos, now):
        for u in self.unpaired:
            if (not u["consumed"] and u["source"] == source and now - u["t"] <= FACILITY_DEDUP_MS and _bump_like(u["kind"]) and _bump_like(kind)
                    and u["pos"] is not None and pos is not None and dist(u["pos"], pos) <= FACILITY_PAIR_M):
                u["consumed"] = True
                return True
        return False

    def _draft(self, kind, pos, mx, source):
        limit = FACILITY_BUMP_SLOW_KMH if kind == "SPEED_BUMP" else FACILITY_CROSSING_SLOW_KMH
        p = FacilityPass(self.seq, kind, pos, mx, round(limit), mx <= limit, source)
        self.seq += 1
        return p


MAX_SPEED_LIMITS = 60  # CourseJson.speedLimitSpans와 같은 검증
LIMIT_KMH_RANGE = (10, 120)
DISTANCE_SLACK_M = 100.0


def speed_limit_spans(course: dict) -> list[tuple[float, float, int, str]]:
    """4.1 speedLimits 검증(앱 CourseJson.speedLimitSpans): 하나라도 어기면 빈 목록. 모르는 source는 estimated."""
    items = course.get("speedLimits")
    if not isinstance(items, list) or len(items) > MAX_SPEED_LIMITS:
        return []
    spans = []
    try:
        for it in items:
            a, b, kmh = float(it["fromM"]), float(it["toM"]), it["kmh"]
            if not (isinstance(kmh, int) and 0 <= a < b <= course["distanceM"] + DISTANCE_SLACK_M and LIMIT_KMH_RANGE[0] <= kmh <= LIMIT_KMH_RANGE[1]):
                return []
            src = it.get("source")
            spans.append((a, b, kmh, src if src in ("observed", "zone_estimated") else "estimated"))
    except (KeyError, TypeError, ValueError):
        return []
    if any(nb[0] < pa[1] for pa, nb in zip(spans, spans[1:])):
        return []
    return spans


def span_at(spans, progress_m):
    if progress_m is None:
        return None
    return next((sp for sp in spans if sp[0] <= progress_m < sp[1]), None)


def zone_entry_index(maneuvers, progress_m):
    """보호구역 과속 기록을 붙일 보호구역 지점: 진행 거리가 그 지점(입구) 뒤 SCHOOL_ZONE_ATTACH_M 안인 가장 가까운 것. 없으면 None."""
    if progress_m is None:
        return None
    zones = [m for m in maneuvers if m["skill"] == "SCHOOL_ZONE" and 0 <= progress_m - m["distanceFromStartM"] <= SCHOOL_ZONE_ATTACH_M]
    return max(zones, key=lambda m: m["distanceFromStartM"])["index"] if zones else None


def turn_index_by_progress(maneuvers, turn, progress_m, pos):
    """판정한 회전과 맞는 코스 회전 지점이 없을 때: 같은 종류 중 진행 거리 + 남은 거리와 GUIDE_MATCH_M 안인 가장 가까운 지점.
    진행 거리가 없으면(코스 선 없음) 같은 종류 중 직선거리 80m 안 가장 가까운 지점."""
    same = [m for m in maneuvers if SKILL_TO_TURN.get(m["skill"]) == turn.kind]
    if progress_m is None:
        return nearest_index(same, pos)
    target = progress_m + turn.distance
    near = [m for m in sorted(same, key=lambda m: m["index"]) if abs(m["distanceFromStartM"] - target) <= GUIDE_MATCH_M]
    return min(near, key=lambda m: abs(m["distanceFromStartM"] - target))["index"] if near else None


def nearest_index(maneuvers, pos, accept=lambda m: True, max_m=None):
    """ManeuverTracker.nearestIndex([accept]인 지점만, [max_m] 안. 기본은 MANEUVER_MATCH_M)."""
    max_m = MANEUVER_MATCH_M if max_m is None else max_m
    maneuvers = [m for m in maneuvers if accept(m)]
    if not maneuvers:
        return None
    m = min(sorted(maneuvers, key=lambda m: m["index"]), key=lambda m: dist(pos, (m["lat"], m["lon"])))
    return m["index"] if dist(pos, (m["lat"], m["lon"])) <= max_m else None



# --- 주차 연습(앱 feedback/ParkingCoach.kt, ARCHITECTURE.md 5장 "주차 연습") ---
# FeedbackConfig parking* 값. 모두 실차 보정 전 시작값.
PARKING_STEER_MAX_DEFAULT_DEG = 34.0
PARKING_CENTER_DEG = 1.5
PARKING_FULL_RATIO = 0.85
PARKING_TURNED_RATIO = 0.5
PARKING_SIDE_DEG = 3.0
PARKING_MOVING_MS = 500
PARKING_STOPPED_MS = 800
PARKING_STILL_MPS = 0.3  # 차속이 이보다 작으면 서 있다
PARKING_SETTLED_FALLBACK_MS = 1_500  # 차속을 모를 때 단계 경계: 브레이크를 이만큼 밟고 핸들 가만
PARKING_STOP_STEER_DEG = 5.0
PARKING_STOP_STEER_WINDOW_MS = 500
PARKING_WRONG_WAY_MS = 700
PARKING_OFF_CENTER_DEG = 4.0
PARKING_OFF_CENTER_MS = 1_000
PARKING_ALIGN_FROM_DEG = 10.0
PARKING_INTRO_SESSIONS = 3
PARKING_MAX_REPEATS = 3
PARKING_CORRECTION_STALE_MS = 1_500
PARKING_MIN_PLAUSIBLE_MAX_DEG = 10.0
PARKING_MAX_PLAUSIBLE_MAX_DEG = 60.0  # 조향 한계는 10~60°만 믿는다(밖이면 기본값)
PARKING_MAX_STEERING_DEG = 90.0  # 앞바퀴 각도가 이보다 크면 모름
# R단 교정(반대예요·핸들 가운데로·바퀴 정렬)을 말할지. RSPA·근접 경고 상태를 읽을 수 없어 실차 확인 전까지 끈다(앱 FeedbackConfig.parkingReverseCorrections)
PARKING_REVERSE_CORRECTIONS_DEFAULT = False
CUES = ("wrong", "center", "wheels")  # 교정 열쇠(버려지면 조건이 이어지는 동안 한 번 다시 건다)
GEAR_CODES = {"P": "PARK", "R": "REVERSE", "N": "NEUTRAL", "D": "DRIVE"}
SIDE_SIGN = {"LEFT": -1, "RIGHT": 1}
OPPOSITE = {"LEFT": "RIGHT", "RIGHT": "LEFT"}
EXITS = {"EXIT_FORWARD", "EXIT_REVERSE", "EXIT_PARALLEL"}
FINAL_STEPS = {"STRAIGHT_BACK", "FINISH"}
# FeedbackMessages.parkingStep이 문장을 두는 단계(문장 자체는 앱만 만든다: 여기서는 열쇠 ("step", 단계)만 낸다)
STEP_SENTENCES = {
    "REVERSE_BAY": {"READY", "APPROACH", "PULL_FORWARD", "REVERSE_TURN", "ALIGN", "STRAIGHT_BACK"},
    "FORWARD_BAY": {"READY", "APPROACH", "ENTER", "FINISH"},
    "PARALLEL": {"READY", "ALIGN_FORWARD", "ENTER", "STRAIGHT", "COUNTER", "FINISH"},
    "EXIT_FORWARD": {"READY", "TURN_OUT"},
    "EXIT_REVERSE": {"READY", "TURN_OUT"},
    "EXIT_PARALLEL": {"READY", "TURN_OUT"},
}


class ParkingCoach:
    """앱 ParkingCoach와 같은 상태기계. 말할 것은 열쇠로 낸다: ("step", 단계), ("retry",), ("intro",), ("wrong", 쪽), ("stop",),
    ("center",), ("wheels",), ("done",), ("done_center",). 앱 FeedbackMessages가 이 열쇠마다 문장 하나를 둔다.
    출차의 side는 "나갈 쪽"이다(뒤로 출차는 핸들을 반대로 돌린다). speed: 차속(m/s)이 있으면 멈춤·움직임을 그것으로 본다(N단 포함).
    pending 한 줄 = (열쇠, 단계 문장인가, 넣은 시각, 다시 건 교정인가)."""

    def __init__(self, maneuver: str, side: str, previous_sessions: int = 0, reverse_corrections: bool = PARKING_REVERSE_CORRECTIONS_DEFAULT):
        self.m = maneuver
        self.side = side
        self.reverse_corrections = reverse_corrections
        self.dropped = {}  # 말하지 못하고 버린 교정 열쇠 이름 → 열쇠
        self.intro_phase = previous_sessions < PARKING_INTRO_SESSIONS
        self.step = "READY"
        self.started = False
        self.last_gear = None
        self.last_drive_gear = None
        self.last_brake = None
        self.released_since = None
        self.pressed_since = None
        self.still_since = None
        self.stopped = False
        self.settled = False
        self.moving = False
        self.signal_lost = False
        self.first_drive_gear = None
        self.hold_steer = deque()
        self.offered = None
        self._reset_step()
        self.intro_said = False
        self.first_drive_at = None
        self.end_at = None
        self.last_tick_at = None
        self.shuttles = self.reverse_stops = self.stopped_steers = self.wrong_way = 0
        self.completed = False
        self.end_straight = None
        self.steer_window = deque()
        self.stop_steer_counted = False
        self.pending = deque()  # (key, step_sentence, at)

    def _reset_step(self):
        self.moved_in_step = False
        self.repeats = 0
        self.deferred = False
        self.turned_in_step = False
        self.was_off_center = False
        self.align_cued = False
        self.met_in_step = False
        self.wrong_since = None
        self.wrong_counted = False
        self.wrong_spoken = False
        self.off_center_since = None
        self.center_queued = False
        self.center_said = False

    def update(self, now, gear, steer, brake, steer_max, speed=None):
        a = steer if steer is not None and math.isfinite(steer) and abs(steer) <= PARKING_MAX_STEERING_DEG else None
        if gear is None or a is None or brake is None:
            if self.started and self.step != "DONE":
                self.signal_lost = True
            return self._candidate(now)
        ok_max = steer_max is not None and math.isfinite(steer_max) and PARKING_MIN_PLAUSIBLE_MAX_DEG <= steer_max <= PARKING_MAX_PLAUSIBLE_MAX_DEG
        a_max = steer_max if ok_max else PARKING_STEER_MAX_DEFAULT_DEG
        drive = gear in ("REVERSE", "DRIVE")
        v = abs(speed) if speed is not None and math.isfinite(speed) else None
        self.pressed_since = (self.pressed_since if self.pressed_since is not None else now) if brake else None
        if brake:
            self.hold_steer.append((now, a))
        else:
            self.hold_steer.clear()
        while self.hold_steer and now - self.hold_steer[0][0] > PARKING_SETTLED_FALLBACK_MS:
            self.hold_steer.popleft()
        if v is not None:
            # 차속이 있으면 N단도 차속으로 본다(N에서 굴러가는 것은 멈춤이 아니다). P만 늘 멈춤.
            rolling = gear != "PARK" and v >= PARKING_STILL_MPS
            self.released_since = (self.released_since if self.released_since is not None else now) if rolling else None
            self.still_since = (self.still_since if self.still_since is not None else now) if not rolling else None
            self.moving = self.released_since is not None and now - self.released_since >= PARKING_MOVING_MS
            self.stopped = gear == "PARK" or (self.still_since is not None and now - self.still_since >= PARKING_STOPPED_MS)
            now_settled = self.stopped
        else:
            self.released_since = (self.released_since if self.released_since is not None else now) if drive and not brake else None
            self.still_since = None
            self.moving = self.released_since is not None and now - self.released_since >= PARKING_MOVING_MS
            self.stopped = (not drive) or (self.pressed_since is not None and now - self.pressed_since >= PARKING_STOPPED_MS)
            steady = bool(self.hold_steer) and max(x for _, x in self.hold_steer) - min(x for _, x in self.hold_steer) < PARKING_STOP_STEER_DEG
            now_settled = (not drive) or (self.pressed_since is not None and now - self.pressed_since >= PARKING_SETTLED_FALLBACK_MS and steady)
        stop_edge = now_settled and not self.settled
        self.settled = now_settled
        gear_changed = self.started and gear != self.last_gear
        self.last_tick_at = now
        if self.step != "DONE":
            self._tally(now, gear, a, brake, drive)
        if self.moving:
            self.moved_in_step = True
        if not self.started:
            self.started = True
            self._start(gear, now)
        elif self.step != "DONE":
            self._advance(now, gear, a, a_max, gear_changed, stop_edge)
        if gear == "REVERSE" and gear_changed and self.intro_phase and not self.intro_said and self.step != "DONE":
            self.intro_said = True
            self._say(("intro",), True, now)
        self.last_gear = gear
        self.last_brake = brake
        return self._candidate(now)

    def on_spoken(self):
        """말한 뒤에 "말했다" 표시를 한다(넣을 때가 아니라: 말하는 중이라 버려진 교정은 다시 걸 수 있게)."""
        if self.offered is not None:
            try:
                self.pending.remove(self.offered)
            except ValueError:
                pass
            kind = self.offered[0][0]
            if kind == "wrong":
                self.wrong_spoken = True
            elif kind == "center":
                self.center_said = True
        self.offered = None

    def _say(self, key, step_sentence, at, retry=False):
        self.pending.append((key, step_sentence, at, retry))

    def result(self):
        dur = None
        if self.first_drive_at is not None:
            end = self.end_at if self.end_at is not None else (self.last_tick_at if self.last_tick_at is not None else self.first_drive_at)
            dur = max(0, end - self.first_drive_at)
        return {"maneuver": self.m, "side": self.side, "completed": self.completed, "shuttles": max(0, self.shuttles - self._planned_shuttles()),
                "durationMs": dur, "reverseStops": self.reverse_stops, "stoppedSteers": self.stopped_steers, "wrongWay": self.wrong_way,
                "endStraight": self.end_straight,
                "signalLost": self.signal_lost or not self.started}  # 처음부터 셋이 다 오지 않았으면 잰 것이 없다

    def _planned_shuttles(self):
        """앱 plannedShuttles: 이 연습에 원래 필요한 전후진 전환 수."""
        if self.m in ("REVERSE_BAY", "PARALLEL"):
            return 1 if self.first_drive_gear == "DRIVE" else 0
        if self.m in ("EXIT_REVERSE", "EXIT_PARALLEL"):
            return 1
        return 0

    def _exit_steer(self):
        return OPPOSITE[self.side] if self.m == "EXIT_REVERSE" else self.side

    # --- 단계 ---
    def _start(self, gear, now):
        if gear in ("PARK", "NEUTRAL"):
            self._enter("READY", True, now)
        else:
            e = self._gear_entry(gear)
            if e is not None:
                self._enter(e[0], e[1], now)
            else:
                self._enter("READY", True, now)

    def _gear_entry(self, gear):
        d = gear == "DRIVE"
        m = self.m
        if m == "REVERSE_BAY":
            return ("APPROACH", True) if d else ("REVERSE_TURN", True)
        if m == "FORWARD_BAY":
            return ("APPROACH", True) if d else None
        if m == "PARALLEL":
            return ("ALIGN_FORWARD", True) if d else ("ENTER", True)
        if m == "EXIT_FORWARD":
            return ("STRAIGHT_OUT", False) if d else None
        return ("STRAIGHT_OUT", False) if gear == "REVERSE" else None

    def _toward(self, x, a, deg):
        return SIDE_SIGN[x] * a >= deg

    def _advance(self, now, gear, a, a_max, gear_changed, stop_edge):
        if gear == "PARK" and self.step != "READY":
            self._finish(now, a)
            return
        center = abs(a) <= PARKING_CENTER_DEG
        turned_deg = PARKING_TURNED_RATIO * a_max
        if gear_changed and gear in ("DRIVE", "REVERSE"):
            self._on_gear(gear, now)
        if self.step == "DONE":
            return
        if abs(a) > PARKING_ALIGN_FROM_DEG:
            self.was_off_center = True
        tt = self._turn_target()
        if tt is not None and self._toward(tt, a, turned_deg):
            self.turned_in_step = True
        # 후진 회전 단계: 목표 쪽으로 돌린 채 실제로 움직였으면 돌린 것이다(서서 돌렸다가 반대로 가는 것은 아니다)
        rt = self._reverse_target()
        if rt is not None and self.moving and gear == "REVERSE" and self._toward(rt, a, turned_deg):
            self.turned_in_step = True
        if self.moving:
            # 목표 쪽으로 돌렸다가 가운데로 풀며(가운데를 지나도) 움직이면 그 단계는 한 것이다
            unwound = rt is not None and self.turned_in_step and gear == "REVERSE" and SIDE_SIGN[rt] * a <= PARKING_CENTER_DEG
            if self.step == "APPROACH" and self.m == "FORWARD_BAY" and self._toward(self.side, a, PARKING_FULL_RATIO * a_max):
                self._enter("ENTER", False, now)
            elif self.step == "STRAIGHT_OUT" and self.m != "EXIT_PARALLEL" and self._toward(self._exit_steer(), a, turned_deg):
                self._enter("TURN_OUT", False, now)
            elif self.step == "TURN_OUT" and self._exit_done(gear, center):
                self._exit_finished(now)
            elif unwound and self.m == "REVERSE_BAY" and self.step == "REVERSE_TURN":
                self._enter("STRAIGHT_BACK", True, now)
            elif unwound and self.m == "PARALLEL" and self.step == "ENTER":
                self._enter("STRAIGHT", False, now)
            elif unwound and self.m == "PARALLEL" and self.step == "COUNTER":
                self._enter("FINISH", True, now)
            elif self.m == "PARALLEL" and self.step == "STRAIGHT" and gear == "REVERSE" and self._toward(OPPOSITE[self.side], a, turned_deg):
                self._enter("COUNTER", False, now)
            elif self._wheel_cue_step() and self.was_off_center and center and not self.align_cued:
                self.align_cued = True
                if self._may_correct(gear):
                    self._say(("wheels",), False, now)
                nxt = self._next_after_align()
                if nxt is not None:
                    self._enter(nxt, True, now)
        if self.step == "DONE":
            return
        goal = self._goal(gear, center, a, a_max)
        if self.moving and goal is not None and goal[1]:  # 움직이는 동안 채웠을 때만(서서 맞춘 것은 세지 않는다)
            self.met_in_step = True
        if stop_edge:
            if self.deferred:
                self.deferred = False
                self._say_step(now)
            if self.moved_in_step:
                self._on_stop(now, goal)
        self._corrections(now, gear, a, center)

    def _may_correct(self, gear):
        """R단 교정은 설정이 켰을 때만(RSPA·근접 경고와 겹칠 수 있다). 앞으로 갈 때는 늘."""
        return self.reverse_corrections or gear != "REVERSE"

    def _on_stop(self, now, goal):
        """단계를 끝내는 멈춤. 맞으면 다음 단계, 아니면 그 단계 조건을 한 번도 못 채웠을 때만 같은 문장을 되풀이한다."""
        if goal is None:
            return
        nxt, ok = goal
        if ok:
            self._enter(nxt, True, now)
        elif not self.met_in_step:
            self._say_step(now)
        self.moved_in_step = False

    def _goal(self, gear, center, a, a_max):
        """이 단계를 끝내는 멈춤 조건: (다음 단계, 지금 맞는가). 멈춤으로 끝나지 않는 단계는 None."""
        sd = PARKING_SIDE_DEG
        td = PARKING_TURNED_RATIO * a_max
        m, st, T = self.m, self.step, self.side
        R, D = gear == "REVERSE", gear == "DRIVE"
        tw = lambda x, deg: self._toward(x, a, deg)  # noqa: E731
        table = {
            "REVERSE_BAY": {"APPROACH": ("PULL_FORWARD", D and center), "PULL_FORWARD": ("REVERSE_TURN", D and tw(OPPOSITE[T], td)),
                            "REVERSE_TURN": ("ALIGN", R and tw(T, sd)), "ALIGN": ("STRAIGHT_BACK", center)},
            "FORWARD_BAY": {"APPROACH": ("ENTER", D and center), "ENTER": ("FINISH", self.turned_in_step)},
            "PARALLEL": {"ENTER": ("STRAIGHT", R and tw(T, sd)), "STRAIGHT": ("COUNTER", R), "COUNTER": ("FINISH", R and tw(OPPOSITE[T], sd))},
            "EXIT_FORWARD": {"STRAIGHT_OUT": ("TURN_OUT", center)},
            "EXIT_REVERSE": {"STRAIGHT_OUT": ("TURN_OUT", center)},
            "EXIT_PARALLEL": {"STRAIGHT_OUT": ("TURN_OUT", R)},
        }
        return table[m].get(st)

    def _on_gear(self, gear, now):
        if self.step == "READY":
            e = self._gear_entry(gear)
            if e is not None:
                self._enter(e[0], e[1], now)
            return
        fwd = gear == "DRIVE"
        m, st = self.m, self.step
        if m == "REVERSE_BAY":
            if not fwd and st in ("APPROACH", "PULL_FORWARD"):
                self._enter("REVERSE_TURN", True, now)
            elif fwd and st in ("REVERSE_TURN", "ALIGN", "STRAIGHT_BACK"):
                self._retry("PULL_FORWARD", now)
        elif m == "FORWARD_BAY":
            if not fwd and st in ("ENTER", "FINISH"):
                self._retry("APPROACH", now)
        elif m == "PARALLEL":
            if not fwd and st == "ALIGN_FORWARD":
                self._enter("ENTER", True, now)
            elif fwd and st in ("ENTER", "STRAIGHT", "COUNTER"):
                self._retry("ALIGN_FORWARD", now)
        elif m == "EXIT_REVERSE":
            if fwd and st == "TURN_OUT":
                self._exit_finished(self.last_tick_at or 0)

    def _exit_done(self, gear, center):
        if self.m in ("EXIT_FORWARD", "EXIT_PARALLEL"):
            return gear == "DRIVE" and self.turned_in_step and center
        return False

    def _exit_finished(self, now):
        self.step = "DONE"
        self.completed = True
        self.end_at = now
        self.pending = deque(p for p in self.pending if not p[1])

    def _finish(self, now, a):
        center = abs(a) <= PARKING_CENTER_DEG
        self.completed = self.step in FINAL_STEPS
        exit_ = self.m in EXITS
        self.end_straight = None if exit_ else center
        self.end_at = now
        self.step = "DONE"
        self.pending.clear()
        if not center and not exit_:
            self._say(("done_center",), True, now)
        elif self.completed:
            self._say(("done",), True, now)

    def _retry(self, back, now):
        self._enter(back, False, now)
        self._say(("retry",), True, self.last_tick_at or 0)
        self.repeats = 1

    def _enter(self, nxt, say, now):
        self.step = nxt
        self._reset_step()
        self.pending = deque(p for p in self.pending if not p[1])
        if not say:
            return
        if self.stopped:
            self._say_step(self.last_tick_at or 0)
        else:
            self.deferred = True

    def _say_step(self, now):
        if self.step not in STEP_SENTENCES[self.m]:
            return
        if self.repeats >= PARKING_MAX_REPEATS:
            return
        self.repeats += 1
        self._say(("step", self.step), True, now)

    # --- 교정 ---
    def _corrections(self, now, gear, a, center):
        """반대 조향은 그 단계에서 목표 쪽으로 아직 돌린 적이 없을 때만 본다(돌렸다 푸는 중 가운데를 지나는 것은 정상).
        세기(복기)는 늘 하고, 말은 [_may_correct]일 때만. "말했다"는 on_spoken이 표시한다."""
        target = self._reverse_target()
        wrong = (target is not None and gear == "REVERSE" and self.moving and not self.turned_in_step
                 and SIDE_SIGN[target] * a <= -PARKING_SIDE_DEG)
        if wrong:
            if self.wrong_since is None:
                self.wrong_since = now
            if not self.wrong_counted and now - self.wrong_since >= PARKING_WRONG_WAY_MS:
                self.wrong_counted = True
                self.wrong_way += 1
                if not self.wrong_spoken and self._may_correct(gear):
                    self._say(("wrong", target), False, now)
        else:
            self.wrong_since = None
            self.wrong_counted = False
        off_center = self.intro_phase and self.step in self._center_steps() and self.moving and abs(a) > PARKING_OFF_CENTER_DEG and not center
        if off_center:
            if self.off_center_since is None:
                self.off_center_since = now
            if not self.center_queued and not self.center_said and now - self.off_center_since >= PARKING_OFF_CENTER_MS:
                self.center_queued = True
                if self._may_correct(gear):
                    self._say(("center",), False, now)
        else:
            self.off_center_since = None
            self.center_queued = False
        # 말하지 못하고 버린 교정: 조건이 아직이면 한 번 다시 건다
        holds = {"wrong": wrong and self.wrong_counted and not self.wrong_spoken, "center": off_center and not self.center_said,
                 "wheels": center and self.moving}
        for kind, key in list(self.dropped.items()):
            del self.dropped[kind]
            if holds[kind] and self._may_correct(gear) and all(q[0][0] != kind for q in self.pending):
                self._say(key, False, now, retry=True)

    def _reverse_target(self):
        m, st = self.m, self.step
        if m == "REVERSE_BAY":
            return self.side if st == "REVERSE_TURN" else None
        if m == "PARALLEL":
            return self.side if st == "ENTER" else (OPPOSITE[self.side] if st == "COUNTER" else None)
        if m == "EXIT_REVERSE":
            return self._exit_steer() if st == "TURN_OUT" else None
        return None

    def _turn_target(self):
        m, st = self.m, self.step
        if m == "FORWARD_BAY" and st == "ENTER":
            return self.side
        if m == "EXIT_FORWARD" and st == "TURN_OUT":
            return self.side
        if m == "EXIT_PARALLEL" and st == "TURN_OUT":
            return self.side
        return None

    def _center_steps(self):
        return {"REVERSE_BAY": {"STRAIGHT_BACK"}, "FORWARD_BAY": {"FINISH"}, "PARALLEL": {"STRAIGHT"}}.get(self.m, {"STRAIGHT_OUT"})

    def _wheel_cue_step(self):
        m, st = self.m, self.step
        if m == "REVERSE_BAY":
            return st == "ALIGN"
        if m == "FORWARD_BAY":
            return st == "ENTER" and self.turned_in_step
        if m == "PARALLEL":
            return st in ("STRAIGHT", "FINISH")
        return False

    def _next_after_align(self):
        return {"REVERSE_BAY": "STRAIGHT_BACK", "FORWARD_BAY": "FINISH"}.get(self.m)

    # --- 복기 ---
    def _tally(self, now, gear, a, brake, drive):
        if drive:
            if self.first_drive_at is None:
                self.first_drive_at = now
                self.first_drive_gear = gear
            if self.last_drive_gear is not None and self.last_drive_gear != gear:
                self.shuttles += 1
            self.last_drive_gear = gear
        if gear == "REVERSE" and brake and self.last_brake is False and self.last_gear == "REVERSE":
            self.reverse_stops += 1
        if self.stopped and drive:
            self.steer_window.append((now, a))
            while self.steer_window and now - self.steer_window[0][0] > PARKING_STOP_STEER_WINDOW_MS:
                self.steer_window.popleft()
            rng = max(v for _, v in self.steer_window) - min(v for _, v in self.steer_window)
            if not self.stop_steer_counted and rng >= PARKING_STOP_STEER_DEG:
                self.stop_steer_counted = True
                self.stopped_steers += 1
        else:
            self.steer_window.clear()
            self.stop_steer_counted = False

    def _candidate(self, now):
        """앱 candidate: 지난 것을 버리고, 맨 앞 단계 문장이 기다리는 중이면 그 뒤의 유효한 교정을 먼저 준다."""
        def stale(p):
            _, step_sentence, at, _ = p
            if step_sentence:
                return self.moving and not self.stopped and self.step != "DONE"
            return now - at > PARKING_CORRECTION_STALE_MS
        for p in self.pending:
            if stale(p) and not p[1] and not p[3] and p[0][0] in CUES:
                self.dropped[p[0][0]] = p[0]
        self.pending = deque(p for p in self.pending if not stale(p))
        ready = next((p for p in self.pending if (not p[1]) or self.stopped or self.step == "DONE"), None)
        self.offered = ready
        return ready[0] if ready is not None else None

GUIDANCE_DEFAULT = True  # 앱 FeedbackSettings.GUIDANCE_VOICE_DEFAULT
# 보호구역 과속 기록을 보호구역 지점(입구)에 붙이는 진행 거리 한도(FeedbackConfig.schoolZoneAttachM).
# 어린이보호구역은 시설 주 출입문 기준 반경 300m 이내로 지정한다(어린이·노인 및 장애인 보호구역의 지정 및 관리에 관한 규칙 제3조).
SCHOOL_ZONE_ATTACH_M = 300.0
GUIDANCE_INPUTS = ("NAVI", "COURSE_LINE")  # 앱 GuidanceInput


def run(course: dict, frames: list[dict], enabled: frozenset[str] = DEFAULT_ENABLED, hard_spots=(), last_mistakes=(), guidance: bool = GUIDANCE_DEFAULT,
        guidance_input: str = "NAVI", area: dict | None = None, parking: dict | None = None, steering_max: float | None = None) -> Result:
    """enabled: 설정에서 켠 피드백 타입(기본값 = 앱 기본 설정). NEW_WARNING은 끌 수 없다.
    꺼진 타입도 규칙 판정·기록(이벤트)은 그대로 하고 말할 후보에서만 뺀다(앱 FeedbackEngine과 같다).
    hard_spots·last_mistakes: CourseMemory(앱은 4단계 코스에서만 채운다, DriveControllerImpl). build_known_spots 참고.
    guidance: 길 안내(설정 guidanceVoice). 입력은 내비가 1순위: 프레임 route가 ACTIVE면 nextTurn이 비어도 내비, 아니면
    nextTurn이 있는 프레임(= TBT 콜백)이 NAVI_TURN_FRESH_MS 안에 있을 때 내비. 그 밖에는 코스 회전 지점.
    guidance_input: 시작 방식(앱 GuidanceInput). "NAVI"(코스를 내비에 넘김, 재생 로그도 이것)면 위 규칙, "COURSE_LINE"(내비에 보내지 않음)이면
    내비 nextTurn·route를 길 안내·판정 입력으로 쓰지 않고 주의 지점은 지금 구역 안(remainM ≤ 0)만 쓴다. 제한속도는 지금 도로 값이라 그대로 쓴다.
    area: 장소 연습 세션(앱 Course.area) {"lat","lon","radiusM","kind": "PARKING_LOT"|"HOME_COMPLEX", "underground"(선택, 지하면 장소 밖 음성 끔)}.
    코스 path·maneuvers는 비어 있다. 권장 상한 초과는 PLACE_SPEEDING으로 기록하고, 장소 밖 음성은 세션당 PLACE_LEAVE_VOICE_MAX번·
    PLACE_LEAVE_VOICE_COOLDOWN_MS 간격까지다.
    길 안내를 끄고, 내비 제한속도 대신 장소 권장 상한 자체(+여유 없음)로 과속을 보고, 장소 밖에 PLACE_LEAVE_SUSTAIN_MS 머물면
    ROUTE_GUIDANCE로 한 번 종료를 제안한다(다시 들어오면 풀린다).
    parking: 주차 연습(앱 Course.parking, area가 있을 때만) {"maneuver", "side", "previous"(지난 주차 연습 수, 기본 0),
    "reverseCorrections"(R단 교정을 말할지, 기본 PARKING_REVERSE_CORRECTIONS_DEFAULT = 앱 FeedbackConfig.parkingReverseCorrections)}.
    프레임의 gear("P"/"R"/"N"/"D")·steeringDeg·brake가 모두 있을 때만 ParkingCoach를 돌리고 PARKING_GUIDANCE 후보를 낸다.
    프레임마다 값이 오므로 앱의 오래된 차속 처리(FeedbackConfig.parkingSpeedStaleMs)는 여기서 일어나지 않는다.
    프레임의 선택 필드 "speaking"(시험 장면 전용, 로그 형식 아님)은 스피커가 말하는 중인지다(앱 tick(speaking=)).
    steering_max: 로그의 steeringMaxDeg(조향 한계)."""
    assert guidance_input in GUIDANCE_INPUTS, guidance_input
    navi_input = guidance_input == "NAVI"
    place_cap = PLACE_CAP[area["kind"]] if area is not None else None
    guidance = guidance and area is None
    outside_since = None
    outside_area = False
    leave_spoken = False
    leave_voice_count, leave_voice_at = 0, None
    place_speed_spoken = False
    coach = (ParkingCoach(parking["maneuver"], parking["side"], parking.get("previous", 0),
                          parking.get("reverseCorrections", PARKING_REVERSE_CORRECTIONS_DEFAULT))
             if parking is not None and area is not None else None)
    enabled = enabled | {"NEW_WARNING"}
    res = Result()
    speed_est = SpeedEstimator()
    turns = TurnTracker()
    path = CoursePath(course["path"])
    progress = PathProgress(path)
    mtrack = ManeuverTracker(course["maneuvers"], path)
    practice = practice_skills(course["maneuvers"])
    spots, claimed = build_known_spots(course, path, list(hard_spots), list(last_mistakes))
    spot_track = KnownSpotTracker(spots)
    arb = Arbiter()
    cturns = CourseTurns(course["maneuvers"], path)
    guide = RouteGuide()
    last_navi_turn = None
    merged: set[int] = set()
    navi_course_key: dict[int, int] = {}  # 코스 회전 지점과 맞은 회전 id → 지점 번호(길 안내 열쇠 고정). 코스 선 입력의 회전도 적는다
    matched_by_id: dict[int, tuple] = {}  # 회전 id → 한 번 맞은 (코스 회전 지점, 다음 코스 회전 또는 None)
    spans = speed_limit_spans(course)
    fac_judge = FacilityPassJudge(facilities(course))
    spot_by_maneuver = {s.maneuver["index"]: s for s in spots if s.maneuver is not None}

    # 규칙 상태
    prev_warn = None
    pending_warn: list[str] = []
    ahead_announced = False
    school_over = SustainedOver(SCHOOL_SUSTAIN_MS)
    school_spoken = False
    speed_over = SustainedOver(SPEED_SUSTAIN_MS)
    speed_spoken = False
    judged_id = -1
    nagged_id = -1
    previewed: set[int] = set()
    announced_spots: set[int] = set()
    brake_hist: deque = deque()
    brake_count = 0
    last_hard = None
    in_hard = False
    brake_spoken = False
    far_since = None
    off_course = False
    joined = False

    for f in frames:
        now = f["t"]
        pos = (f["lat"], f["lon"])

        def emit(kind, now=now, pos=pos, turn_index=None, turn_kind=None):
            # 기록을 붙일 지점(FeedbackEngine과 같다): 깜빡이 판정은 판정한 회전(turn_index), 보호구역 과속은 지나온 보호구역 지점(구역 안),
            # 다른 기록은 가장 가까운 지점(80m)
            if kind in ("TURN_SIGNAL_OK", "TURN_SIGNAL_MISSED"):
                index = turn_index
            elif kind == "SCHOOL_ZONE_SPEEDING":
                index = zone_entry_index(course["maneuvers"], progress_m)
                index = nearest_index(course["maneuvers"], pos) if index is None else index
            else:
                index = nearest_index(course["maneuvers"], pos)
            res.events.append(Event(now, kind, pos, index))

        speed_est.update(pos, now)
        speed = speed_est.current(now)
        quick = speed_est.current_short(now)
        progress_m = progress.update(pos)
        # 길 안내 입력: 내비 nextTurn 1순위, 최근에 없으면 코스 회전 지점(FeedbackEngine과 같다)
        if f["nextTurn"] is not None:
            last_navi_turn = now
        navi_source = navi_input and (f.get("route") == "ACTIVE" or (last_navi_turn is not None and now - last_navi_turn <= NAVI_TURN_FRESH_MS))
        # 회전 판정 입력은 길 안내 음성 설정과 무관(설정은 말할지만 정한다: 켬·끔에서 기록이 같다)
        course_turn_input = path.usable and not navi_source
        course_source = guidance and course_turn_input
        course_next = cturns.next(progress_m) if course_turn_input else None
        if course_turn_input:
            nt = {"type": course_next[0][1], "distanceM": course_next[0][0]["distanceFromStartM"] - progress_m} if course_next else None
        else:
            nt = f["nextTurn"]
        turn = turns.update(nt, pos, now)
        # 내비 회전과 같은 코스 회전 지점(종류·남은 거리 GUIDE_MATCH_M 안). 길 안내 설정과 무관하게 잰다(기록을 판정한 회전에 붙인다).
        # 한 번 맞은 회전은 그 id로 기억해, 임박 안내 틱에 거리가 잠깐 어긋나도 예고·묶음을 잃지 않는다.
        matched = None
        if not course_turn_input and turn is not None:
            cn = cturns.next(progress_m)
            if cn is not None and cn[0][1] == turn.kind and abs(cn[0][0]["distanceFromStartM"] - progress_m - turn.distance) <= GUIDE_MATCH_M:
                matched_by_id[turn.id] = cn
            matched = matched_by_id.get(turn.id)
        elif course_turn_input and turn is not None and course_next is not None:
            navi_course_key.setdefault(turn.id, course_next[0][0]["index"])  # 같은 id로 내비 입력이 돼도 같은 열쇠
        matched_gap = None  # 내비 회전이 코스 회전과 같을 때 코스가 아는 다음 회전까지 거리(묶어 말하기)
        if guidance and not course_source and matched is not None:
            m0 = matched[0][0]
            merged.add(m0["index"])
            if turn.id not in navi_course_key:  # 처음 맞은 순간: 내비 열쇠로 한 안내를 지점 번호로 옮긴다
                navi_course_key[turn.id] = m0["index"]
                guide.alias(turn.id + NAVI_KEY_OFFSET, m0["index"])
            if matched[1] is not None:
                matched_gap = matched[1][0]["distanceFromStartM"] - m0["distanceFromStartM"]
                if matched_gap <= GUIDE_CHAIN_M:
                    merged.add(matched[1][0]["index"])
        # 기록을 붙일 회전 지점: 코스 선 입력은 판정한 코스 회전, 내비 입력은 맞은 코스 회전, 둘 다 없으면 진행 거리 창
        if turn is None:
            turn_index = None
        elif course_turn_input:
            turn_index = course_next[0][0]["index"] if course_next is not None else None
        elif matched is not None:
            turn_index = matched[0][0]["index"]
        else:
            turn_index = turn_index_by_progress(course["maneuvers"], turn, progress_m, pos)
        guided = cturns.indices if course_source else (merged if guidance else set())

        # OffCourseDetector: 코스에 한 번 올라온 뒤에만 이탈을 센다(그 전은 "아직 코스 밖")
        proj = path.project(pos) if path.usable else None
        beyond = proj is not None and proj[0] > OFF_COURSE_M  # 지금 코스 선에서 offCourseM보다 멀다(이탈 확정 전 포함)
        if proj is not None and proj[0] <= OFF_COURSE_M:
            joined = True
        if proj is None or proj[0] <= OFF_COURSE_M or not joined:
            far_since, off_course = None, False
        else:
            far_since = now if far_since is None else far_since
            if not off_course and now - far_since >= OFF_COURSE_SUSTAIN_MS:
                off_course = True
                emit("OFF_COURSE")
        if res.finished_at is None and course_turn_input and joined and course_next is None and progress_m is not None and path.cum[-1] - progress_m <= COURSE_END_M:
            res.finished_at = now

        # 코스 선 입력이면 주의 지점은 지금 구역 안만(앞쪽 거리는 다른 내비 경로를 따라 잰 값일 수 있다)
        ahead_m, inside, caution_present = school_zone(f["caution"] if navi_input else [c for c in f["caution"] if c["remainM"] <= 0])
        # 구간 제한속도: 내비 값이 먼저. 없으면 observed만 과속 판정, zone_estimated는 보호구역 안내만(기록 없음).
        # 코스를 벗어나 있으면(이탈 확정 또는 선에서 offCourseM 밖) 진행 거리가 멈춰 있어 그 구간 값을 쓰지 않는다
        span = None if off_course or beyond else span_at(spans, progress_m)
        # 시설 앞 감속(FeedbackEngine과 같다): 코스 위 진행 거리는 코스 위에 있을 때만, 주의 지점은 위 school_zone과 같은 목록
        cautions = f["caution"] if navi_input else [c for c in f["caution"] if c["remainM"] <= 0]
        res.facility_passes += [(now, p) for p in fac_judge.update(now, pos, progress_m, not (off_course or beyond), speed, cautions)]
        # 장소 안은 도로가 아니라 내비의 도로 제한속도를 쓰지 않는다(FeedbackEngine과 같다)
        navi_limit = f["speedLimitKmh"] if f["speedLimitKmh"] and f["speedLimitKmh"] > 0 and place_cap is None else None
        observed_limit = span[2] if span and navi_limit is None and span[3] == "observed" else None
        zone_limit = span[2] if span and navi_limit is None and span[3] == "zone_estimated" else None
        zone_estimated = not inside and zone_limit is not None
        inside = inside or zone_estimated
        # 내 길 지점이 가져간 회전은 연습 기술 예고에서 뺀다. 길 안내가 맡은 회전은 예고를 임박 문장에 합친다
        nm = mtrack.update(pos, progress_m, lambda m: m["skill"] in practice and m["index"] not in claimed and m["index"] not in guided)
        next_spot = spot_track.update(progress_m)
        if next_spot is not None and next_spot[0].maneuver is not None and next_spot[0].maneuver["index"] in guided:
            next_spot = None

        cands: list[str] = []
        # 길 안내(맨 앞: 같은 우선순위에서 이긴다)
        guide_key = None
        if course_source:
            guide_key = course_next[0][0]["index"] if course_next is not None else None
        elif turn is not None:
            guide_key = navi_course_key.get(turn.id, turn.id + NAVI_KEY_OFFSET)
        if guidance:
            if course_source:
                g_turn = None
                if course_next is not None and joined:  # 코스에 오른 뒤에만(오르기 전에는 출발점 안내)
                    (m, _), after = course_next
                    gap = after[0]["distanceFromStartM"] - m["distanceFromStartM"] if after else None
                    g_turn = (guide_key, m["distanceFromStartM"] - progress_m, gap)
                remain = path.cum[-1] - progress_m if course_next is None and progress_m is not None and joined else None
            else:
                g_turn = None
                if turn is not None and turn.kind in MANEUVER_KINDS:
                    g_turn = (guide_key, turn.distance, matched_gap)
                remain = f["nextTurn"]["distanceM"] if f["nextTurn"] is not None and f["nextTurn"]["type"] == "ARRIVE" else None
            to_start = dist(tuple(course["path"][0]), pos) if course_source and not joined and course["path"] else None
            g = guide.evaluate(now, g_turn, speed, (not course_source) or joined, course_source and off_course, to_start, remain)
            if g is not None:
                cands.append(g)
        # 주차 안내: 기어·조향·브레이크가 모두 있을 때만(길 안내 다음, 장소 밖 안내·코칭 규칙 앞)
        # 앱 FeedbackEngine과 같이 프레임마다 부르고, 없는 값은 모름(None)으로 넘긴다(코치가 셋 다 있을 때만 판단하고 끊기면 기록)
        parking_key = None
        if coach is not None:
            steer_raw = f.get("steeringDeg")
            speed_raw = f.get("speedMps")
            parking_key = coach.update(
                now, GEAR_CODES.get(f.get("gear")) if f.get("gear") is not None else None,
                float(steer_raw) if steer_raw is not None else None,
                f.get("brake") if isinstance(f.get("brake"), bool) else None,
                steering_max, float(speed_raw) if speed_raw is not None else None,
            )
            if parking_key is not None:
                cands.append("PARKING_GUIDANCE")
        # 장소 연습 세션: 장소 밖에 PLACE_LEAVE_SUSTAIN_MS 넘게 있으면 한 번 종료를 제안한다(길 안내 다음, 규칙 앞)
        if area is not None:
            was_outside = outside_area
            if dist((area["lat"], area["lon"]), pos) <= area["radiusM"]:
                outside_since, outside_area, leave_spoken = None, False, False
            else:
                outside_since = now if outside_since is None else outside_since
                if now - outside_since >= PLACE_LEAVE_SUSTAIN_MS:
                    outside_area = True
            if outside_area != was_outside:
                res.outside.append((now, outside_area))
            # 음성은 세션당 상한·간격 안에서만, 지하 주차장은 끈다(앱 FeedbackEngine과 같다). 화면 상태(outside)는 늘 바뀐다
            voice_ok = (not area.get("underground", False) and leave_voice_count < PLACE_LEAVE_VOICE_MAX
                        and (leave_voice_at is None or now - leave_voice_at >= PLACE_LEAVE_VOICE_COOLDOWN_MS))
            if outside_area and not leave_spoken and voice_ok:
                cands.append("ROUTE_GUIDANCE")
        # NEW_WARNING
        active = set(f["warnings"])
        if prev_warn is not None:
            for w in sorted(active - prev_warn):
                emit("NEW_WARNING")
                pending_warn.append(w)
        prev_warn = active
        pending_warn = [w for w in pending_warn if w in active]
        if pending_warn:
            cands.append("NEW_WARNING")
        # SCHOOL_ZONE_AHEAD
        if not caution_present and not inside:
            ahead_announced = False
        if not ahead_announced and ahead_m is not None:
            cands.append("SCHOOL_ZONE_AHEAD")
        # SCHOOL_ZONE_SPEED: 지점 제한속도, 없으면 30
        if not inside:
            school_over.reset()
            school_spoken = False
        else:
            posted = navi_limit or (zone_limit if zone_estimated else None)
            if school_over.update(speed, posted or SCHOOL_FALLBACK_KMH, now) and not zone_estimated:
                emit("SCHOOL_ZONE_SPEEDING")
            if school_over.in_episode and not school_spoken:
                cands.append("SCHOOL_ZONE_SPEED")
        # SPEED_LIMIT_SUSTAINED: 장소 연습 세션은 권장 상한 + 여유가 기준, 안내는 세션당 한 번(기록은 구간마다)
        limit = navi_limit or observed_limit
        threshold = place_cap + PLACE_SPEED_SLACK_KMH if place_cap is not None else (limit + OVER_LIMIT_KMH if limit else None)
        if speed_over.update(speed, threshold, now):
            speed_spoken = False
            emit("PLACE_SPEEDING" if place_cap is not None else "SPEEDING")  # 장소 권장 상한은 법정 제한속도가 아니다(앱 DriveEventType.PLACE_SPEEDING)
        if speed_over.in_episode and not speed_spoken and not (place_cap is not None and place_speed_spoken):
            cands.append("SPEED_LIMIT_SUSTAINED")
        # TURN_SIGNAL_MISSING + 기록 판정(TurnSignalJudge)
        signal = f["turnSignal"]
        if turn is not None:
            exp = expected_signal(turn.kind)
            if off_course:
                judged_id = turn.id
            elif exp and turn.id != judged_id and turn.distance <= JUDGE_M and turn.max_seen >= MIN_SPACING_M:
                judged_id = turn.id
                emit("TURN_SIGNAL_OK" if signal == exp else "TURN_SIGNAL_MISSED", turn_index=turn_index)
            # 같은 회전에 새 id가 붙은 것(TBT 흔들림)만 막는다: 안내한 회전을 아직 못 지났을 때. 지난 뒤의 새 회전은 막지 않는다
            recently_nagged = nagged_id > turns.last_passed_id and arb.last_nag is not None and now - arb.last_nag < RENAG_MS
            if exp and turn.id != nagged_id and signal != exp and turn.distance <= NAG_M and not recently_nagged:
                cands.append("TURN_SIGNAL_MISSING")
        # KNOWN_SPOT_PREVIEW: SKILL_PREVIEW보다 앞(같은 우선순위에서 먼저 낸 후보가 이긴다)
        if next_spot is not None:
            spot, d = next_spot
            if spot.id not in announced_spots and KNOWN_SPOT_MIN_M <= d <= KNOWN_SPOT_MAX_M:
                cands.append("KNOWN_SPOT_PREVIEW")
        # SKILL_PREVIEW
        if nm is not None:
            m, d = nm
            if m["index"] not in previewed and PREVIEW_MIN_M <= d <= PREVIEW_MAX_M:
                cands.append("SKILL_PREVIEW")
        # HARD_BRAKE_REPEAT: 평활하지 않은 짧은 창 속도로 1초 감속을 잰다
        braking = f["brake"] is True
        if not braking:
            in_hard = False
        if quick is None:
            brake_hist.clear()
        else:
            brake_hist.append((now, quick, speed))
            while brake_hist and now - brake_hist[0][0] > HARD_WINDOW_MS:
                brake_hist.popleft()
            # 창 안 짧은 창 속도가 가장 높은 표본(동률이면 앞)이 감속 시작. 그때 평활 속도가 있어야 하고 10 이상
            _, start, start_smoothed = max(brake_hist, key=lambda h: h[1])
            drop = start - quick
            min_drop = HARD_DROP_LOW_KMH if start <= HARD_SPLIT_KMH else HARD_DROP_HIGH_KMH
            was_moving = (start_smoothed or 0.0) >= HARD_MIN_START_SMOOTHED_KMH
            if braking and not in_hard and was_moving and drop >= min_drop and quick >= HARD_MIN_END_KMH:
                in_hard = True
                brake_count += 1
                last_hard = now
                emit("HARD_BRAKE")
            if last_hard is not None and not (
                brake_spoken or braking or brake_count < HARD_REPEAT or now - last_hard < HARD_QUIET_MS
            ):
                cands.append("HARD_BRAKE_REPEAT")

        # FeedbackArbiter
        cands = [c for c in cands if c in enabled or c in GUIDANCE]
        c = arb.select(cands, now, turns.near, f.get("speaking", False))
        if c is None:
            continue
        res.spoken.append((now, c))
        if c == "PARKING_GUIDANCE":
            coach.on_spoken()
            res.parking.append((now, parking_key))
            continue
        if c in GUIDANCE:
            if area is not None:  # 장소 세션은 길 안내가 꺼져 있어 길 안내 후보는 종료 제안뿐이다
                leave_spoken = True
                leave_voice_count, leave_voice_at = leave_voice_count + 1, now
                res.guidance.append((now, "place_left"))
            else:
                res.guidance.append((now, guide.on_spoken(now)))
            continue
        if c == "NEW_WARNING":
            pending_warn.clear()  # 동시에 켜진 경고는 한 문장으로 말한다(기록은 경고마다)
        elif c == "SCHOOL_ZONE_AHEAD":
            ahead_announced = True
        elif c == "SCHOOL_ZONE_SPEED":
            school_spoken = True
        elif c == "SPEED_LIMIT_SUSTAINED":
            speed_spoken = True
            if place_cap is not None:
                place_speed_spoken = True
        elif c == "TURN_SIGNAL_MISSING":
            nagged_id = turn.id
        elif c == "KNOWN_SPOT_PREVIEW":
            announced_spots.add(next_spot[0].id)
            res.spot_previews.append((now, next_spot[0]))
        elif c == "SKILL_PREVIEW":
            previewed.add(nm[0]["index"])
        elif c == "HARD_BRAKE_REPEAT":
            brake_spoken = True
    # 주행 끝(앱 DriveControllerImpl.finishActive → FeedbackEngine.finishFacilities): 보류한 시설 결과를 기록한다
    if frames:
        res.facility_passes += [(frames[-1]["t"], p) for p in fac_judge.finish()]
    if coach is not None:
        res.parking_result = coach.result()
    return res
