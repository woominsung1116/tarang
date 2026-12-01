package com.taraang.app.feedback

import com.taraang.app.domain.model.Course
import com.taraang.app.domain.model.CourseMemory
import com.taraang.app.domain.model.FAR_FROM_START_M
import com.taraang.app.domain.model.farFromStartM
import com.taraang.app.domain.model.startPoint
import com.taraang.app.core.Geo
import com.taraang.app.domain.model.DriveEvent
import com.taraang.app.domain.model.DriveEventType
import com.taraang.app.domain.model.FacilityPass
import com.taraang.app.domain.model.FeedbackMessage
import com.taraang.app.domain.model.FeedbackSettings
import com.taraang.app.domain.model.FeedbackType
import com.taraang.app.domain.model.GuidanceInput
import com.taraang.app.domain.model.ShownSpeedLimit
import com.taraang.app.domain.model.Maneuver
import com.taraang.app.domain.model.PracticeAreaKind
import com.taraang.app.domain.model.Skill
import com.taraang.app.domain.model.SpeedLimitSource
import com.taraang.app.domain.model.SpeedLimitSpan
import com.taraang.app.domain.model.at
import com.taraang.app.domain.signal.NaviSnapshot
import com.taraang.app.domain.signal.NextTurn
import com.taraang.app.domain.signal.RouteStatus
import com.taraang.app.domain.signal.SignalStatus
import com.taraang.app.domain.signal.TurnKind
import com.taraang.app.domain.signal.SignalAvailability
import com.taraang.app.domain.signal.SignalKey
import com.taraang.app.domain.signal.VehicleSnapshot
import com.taraang.app.domain.signal.WarningType
import com.taraang.app.feedback.rules.FeedbackRule
import com.taraang.app.feedback.rules.HardBrakeRule
import com.taraang.app.feedback.rules.KnownSpotPreviewRule
import com.taraang.app.feedback.rules.NewWarningRule
import com.taraang.app.feedback.rules.RuleEvent
import com.taraang.app.feedback.rules.SchoolZoneAheadRule
import com.taraang.app.feedback.rules.SchoolZoneSpeedRule
import com.taraang.app.feedback.rules.SkillPreviewRule
import com.taraang.app.feedback.rules.SpeedLimitRule
import com.taraang.app.feedback.rules.TickContext
import com.taraang.app.feedback.rules.TurnSignalRule

data class TickResult(
    val message: FeedbackMessage?,
    val events: List<DriveEvent>,
    val speedKmh: Double?,
    /** 주행 중 새로 켜졌고 아직 켜져 있는 경고. 화면 경고 표시의 단일 출처(비면 경고 표시를 내린다). */
    val newWarnings: Set<WarningType> = emptySet(),
    /** 코스 선에 한 번이라도 올라왔는가. 그 전에는 코스 이탈을 세지 않는다. */
    val joinedCourse: Boolean = false,
    /** 아직 코스에 오르지 않았고 출발점에서 [FAR_FROM_START_M](길 안내 중이면 [FeedbackConfig.guidanceToStartM])보다 멀면 출발점까지 직선거리. 아니면 null. */
    val farFromStartM: Double? = null,
    /** 회전 입력이 코스 선일 때(길 안내 음성 설정과 무관) 화면 화살표·거리에 쓸 다음 회전. 내비 TBT를 쓰면 null(화면은 내비 값을 쓴다). */
    val guidanceTurn: NextTurn? = null,
    /** 길 안내가 코스 선 기준으로 돌고 코스 끝에 닿았다(남은 회전 없음, 끝까지 30m 안). 내비 없이 달리는 실차 주행을 닫는 데 쓴다. */
    val courseFinished: Boolean = false,
    /** 지금 진행 거리가 든 코스 구간 제한속도(4.1 speedLimits, 근거 포함). 코스를 벗어나 있으면 null(진행 거리가 멈춰 있다). */
    val speedLimitSpan: SpeedLimitSpan? = null,
    /** 화면 제한속도 표지: 판정에 쓴 값(내비 값 우선, 없으면 [speedLimitSpan]). 화면은 이것만 그린다(우선순위를 따로 계산하지 않는다). */
    val shownSpeedLimit: ShownSpeedLimit? = null,
    /** 이번 틱에 판정을 마친 감속 시설(복기 코칭, 말하지 않는다). 시각은 엔진 시각이라 저장할 때 바꾼다. */
    val facilityPasses: List<FacilityPass> = emptyList(),
    /** 장소 연습 세션에서 장소 밖에 [FeedbackConfig.placeLeaveSustainMs] 넘게 머문 채다. 돌아오면 false. 보통 코스는 늘 false. */
    val outsideArea: Boolean = false,
)

/**
 * 주행 1회의 피드백 판정. 신호 스냅샷을 틱마다 받아 말할 문장(최대 1개)과 기록할 이벤트를 돌려준다.
 * Android 의존성이 없고 시간은 인자로만 받으므로 리플레이·단위 테스트에서 그대로 돈다.
 * 스레드 안전하지 않다. 한 코루틴에서만 부른다.
 */
class FeedbackEngine(
    private val sessionId: String,
    private val course: Course,
    private val settings: FeedbackSettings,
    private val config: FeedbackConfig = FeedbackConfig(),
    /** 내 길 지점 예고 입력(ARCHITECTURE.md 5장). 기본 [CourseMemory.EMPTY]면 지점이 없어 기존 호출·시연 결과는 그대로다. */
    memory: CourseMemory = CourseMemory.EMPTY,
    /** 길 안내를 할지. 기본은 설정 값([FeedbackSettings.guidanceVoice], 기본 켬). 코칭 규칙만 보는 시험은 false로 고정한다. */
    guidance: Boolean = settings.guidanceVoice,
    /** 시작 방식이 정한 길 안내·판정 입력([GuidanceInput]). 기본 NAVI는 예전 규칙(내비 TBT 1순위, 없으면 코스 선)이다. */
    private val guidanceInput: GuidanceInput = GuidanceInput.NAVI,
    /** 이번 전에 마친 주차 연습 수(주차 연습 코스만 쓴다). 처음 몇 번만 하는 안내를 정한다. */
    parkingSessions: Int = 0,
) {
    private val speedEstimator = SpeedEstimator(config)
    private val turnTracker = TurnTracker(config)
    private val coursePath = CoursePath(course.path)
    private val pathProgress = PathProgress(coursePath, config)
    private val maneuverTracker = ManeuverTracker(course.maneuvers, config, coursePath)
    private val practiceSkills = SkillPreviewRule.practiceSkills(course.maneuvers)
    private val knownSpots = KnownSpots.build(course, coursePath, memory, config)
    private val knownSpotTracker = KnownSpotTracker(knownSpots.spots, config)
    // 내 길 지점이 가져간 회전은 연습 기술 예고에서 뺀다(같은 교차로에서 두 문장이 나오지 않게).
    private val isPractice: (Maneuver) -> Boolean = { it.skill in practiceSkills && it.index !in knownSpots.claimedManeuverIndices }

    /** 코스 선 기준 길 안내 중이면 회전 지점의 예고는 길 안내 임박 문장이 맡는다(같은 회전에 두 문장이 나오지 않게). */
    private fun isPracticeOutsideGuide(guided: Set<Int>): (Maneuver) -> Boolean =
        if (guided.isEmpty()) isPractice else { m -> isPractice(m) && m.index !in guided }
    private val offCourseDetector = OffCourseDetector(coursePath, config)
    private val facilityJudge = FacilityPassJudge(course.facilities, config)
    private val arbiter = FeedbackArbiter(config)

    // 장소 연습 세션(course.area): 경로가 없어 회전·코스 이탈·구간 제한속도는 저절로 꺼지고, 도로 제한속도 대신 장소 권장 상한을 쓴다.
    private val area = course.area
    private val placeCapKmh: Int? = area?.let {
        when (it.kind) {
            PracticeAreaKind.PARKING_LOT -> config.placeLotSpeedCapKmh
            PracticeAreaKind.HOME_COMPLEX -> config.placeComplexSpeedCapKmh
        }
    }
    // 주차 연습(course.parking, 장소 연습 세션 위): 기어·앞바퀴·브레이크로 단계 안내와 후진 핸들 교정을 한다(ParkingCoach).
    private val parkingCoach: ParkingCoach? = course.parking?.takeIf { area != null }?.let { ParkingCoach(it, config, parkingSessions) }
    private var outsideSince: Long? = null
    private var outsideArea = false
    private var leaveSpoken = false
    private var leaveVoiceCount = 0
    private var leaveVoiceAtMs: Long? = null

    // 길 안내(설정 guidanceVoice). 꺼져 있으면 아래는 쓰이지 않고 판정은 예전과 같다.
    // 장소 연습 세션은 길 안내가 없다(경로가 없다).
    private val guideOn = guidance && course.area == null
    private val courseTurns = CourseTurns(course.maneuvers, coursePath, config)
    private val guide = RouteGuide(config)
    private val spotByManeuver = knownSpots.spots.mapNotNull { spot -> spot.maneuver?.let { it.index to spot } }.toMap()

    /** 내비 TBT 콜백이 마지막으로 다음 회전을 준 시각([NaviSnapshot.nextTurnAtMs]). 최근이면 길 안내 입력은 내비(1순위), 아니면 코스 선. */
    private var lastNaviTurnAtMs: Long? = null

    /**
     * 코스 회전 지점과 맞은 회전([TrackedTurn.id]) → 그 지점 번호. 한 번 맞으면 그 회전의 길 안내 열쇠는 지점 번호로 고정한다.
     * 코스 선 입력의 회전도 적어 둔다: 같은 id로 내비 입력이 되고 맞춤에 실패해도 같은 열쇠라 두 번 안내하지 않는다.
     */
    private val naviCourseKey = HashMap<Int, Int>()

    /** 회전([TrackedTurn.id]) → 그 회전에서 한 번 맞은 코스 회전 지점(와 이어지는 회전). 임박 안내 틱에 거리가 잠깐 어긋나도 예고·묶음을 잃지 않게. */
    private val matchedById = HashMap<Int, Pair<CourseTurns.Entry, CourseTurns.Entry?>>()

    /** 내비 회전과 같은 회전으로 확인된 코스 회전 지점(예고를 길 안내 문장에 합친 것). */
    private val mergedIndices = mutableSetOf<Int>()

    private val rules: List<FeedbackRule> = listOf(
        NewWarningRule(),
        SchoolZoneAheadRule(),
        SchoolZoneSpeedRule(config),
        SpeedLimitRule(config),
        TurnSignalRule(config),
        // 같은 우선순위 5에서는 앞선 후보가 이기므로 SkillPreviewRule 바로 앞에 둔다.
        KnownSpotPreviewRule(config),
        SkillPreviewRule(config),
        HardBrakeRule(config),
    )
    private val activeRules = mutableSetOf<FeedbackRule>()
    private var previousWarnings: Set<WarningType>? = null
    private var newWarnings: Set<WarningType> = emptySet()
    private val eventBuffer = ArrayList<RuleEvent>()
    private val candidates = ArrayList<FeedbackCandidate>(rules.size)
    private val candidateRules = ArrayList<FeedbackRule>(rules.size)

    /** [speaking]: 스피커가 지금 말하는 중인가. 그동안은 새 경고만 고른다(나머지는 다음 틱에 다시 판단). 리플레이 판정·테스트는 false. */
    fun tick(vehicle: VehicleSnapshot, navi: NaviSnapshot, availability: SignalAvailability, nowMs: Long, speaking: Boolean = false): TickResult {
        val position = navi.position.takeIf { availability.isAvailable(SignalKey.POSITION) }
        val hasFix = position != null && navi.timestampMs > 0
        if (hasFix) speedEstimator.update(position, navi.timestampMs)
        val speed = if (hasFix) speedEstimator.current(nowMs) else null
        val responsiveSpeed = if (hasFix) speedEstimator.currentShort(nowMs) else null
        val progressM = pathProgress.update(position)
        // 코스 이탈을 먼저 갱신한다: 아래 구간 제한속도가 이탈 여부를 본다. 틱은 초당 4번 돈다. 버퍼를 재사용해 할당을 줄인다.
        val events = eventBuffer.apply { clear() }
        if (offCourseDetector.update(position, nowMs)) events += RuleEvent(DriveEventType.OFF_COURSE, "코스에서 벗어남")
        // 길 안내의 회전 입력은 시작 방식([guidanceInput])이 정한다. 코스 선(내비에 보내지 않음)이면 차량 내비에 다른 경로가 살아 있어도
        // 그 TBT·경로 상태는 이 코스가 아니라 쓰지 않는다. 내비(코스를 넘김, 시연 재생)면 내비 TBT가 1순위:
        // 내비 경로가 살아 있는(ACTIVE) 동안은 TBT가 비어도(긴 직진은 다음 회전 없음으로 온다) 내비 입력으로 고정한다.
        // 경로 상태를 모를 때는 TBT 콜백이 [FeedbackConfig.naviTurnFreshMs] 안에 회전을 줬는지로 보고, 아니면(내비 무응답·경로 없음)
        // 코스 선 위 회전 지점으로 같은 규칙을 돌린다. 스냅샷에 남은 회전 값이 아니라 콜백 시각으로 잰다.
        val naviInput = guidanceInput == GuidanceInput.NAVI
        val naviTurnAvailable = naviInput && availability.isAvailable(SignalKey.NEXT_TURN)
        if (naviTurnAvailable && navi.nextTurn != null && navi.nextTurnAtMs > 0) {
            lastNaviTurnAtMs = maxOf(lastNaviTurnAtMs ?: 0L, navi.nextTurnAtMs)
        }
        val naviSource = naviTurnAvailable &&
            (navi.route == RouteStatus.ACTIVE || lastNaviTurnAtMs?.let { nowMs - it <= config.naviTurnFreshMs } == true)
        // 회전 판정(깜빡이 판정·재안내) 입력은 길 안내 음성 설정과 무관하다: 설정은 말할지만 정한다(켬·끔에서 기록이 같다).
        val courseTurnInput = coursePath.isUsable && !naviSource
        val courseSource = guideOn && courseTurnInput
        // 구간 제한속도(4.1 speedLimits): 내비 제한속도가 있으면 그것이 먼저. 없으면 observed만 과속 판정, zone_estimated는 보호구역 안내만.
        // 코스를 벗어나 있으면(이탈 확정, 또는 지금 선에서 offCourseM 밖) 진행 거리가 마지막 값에 멈춰 있어 그 구간 값을 쓰지 않는다(판정·안내·표지).
        val span = if (offCourseDetector.offCourse || offCourseDetector.beyond) null else course.speedLimits.at(progressM)
        // 장소 안은 도로가 아니라 내비의 도로 제한속도(옆 도로 값일 수 있다)를 쓰지 않는다.
        val naviLimit = navi.speedLimitKmh?.takeIf { it > 0 && placeCapKmh == null && availability.isAvailable(SignalKey.SPEED_LIMIT) }
        val observedLimit = span?.takeIf { naviLimit == null && it.source == SpeedLimitSource.OBSERVED }?.kmh
        val zoneLimit = span?.takeIf { naviLimit == null && it.source == SpeedLimitSource.ZONE_ESTIMATED }?.kmh
        val courseFills = buildMap {
            if (courseTurnInput && !availability.isAvailable(SignalKey.NEXT_TURN)) put(SignalKey.NEXT_TURN, SignalStatus.AVAILABLE)
            if ((observedLimit != null || placeCapKmh != null) && !availability.isAvailable(SignalKey.SPEED_LIMIT)) put(SignalKey.SPEED_LIMIT, SignalStatus.AVAILABLE)
            if (zoneLimit != null && !availability.isAvailable(SignalKey.CAUTIONS)) put(SignalKey.CAUTIONS, SignalStatus.AVAILABLE)
        }
        val effective = if (courseFills.isEmpty()) availability else availability.copy(status = availability.status + courseFills)
        val courseNext = if (courseTurnInput) courseTurns.next(progressM) else null
        val nextTurn = when {
            courseTurnInput -> courseTurns.nextTurn(progressM)
            // 경로가 ACTIVE여도 TBT 콜백이 naviTurnFreshMs 넘게 없으면(내비 무응답) 스냅샷에 남은 회전은 지금 회전이 아니다.
            navi.nextTurnAtMs > 0 && nowMs - navi.nextTurnAtMs > config.naviTurnFreshMs -> null
            else -> navi.nextTurn.takeIf { availability.isAvailable(SignalKey.NEXT_TURN) }
        }
        val turn = turnTracker.update(nextTurn, position, nowMs)
        // 내비 입력일 때: 내비가 말하는 회전과 같은 코스 회전 지점(종류·거리 일치). 길 안내 설정과 무관하게 재서 기록을 판정한 회전에 붙인다.
        // 그 회전에서 한 번 맞았으면 기억한 결과를 쓴다(임박 안내 틱에 거리가 잠깐 어긋나도 예고·묶음이 사라지지 않게).
        val matched = if (!courseTurnInput && turn != null) {
            matchCourseTurn(turn, progressM)?.also { matchedById[turn.id] = it } ?: matchedById[turn.id]
        } else {
            null
        }
        // 코스 선 입력의 회전도 열쇠를 적어 둔다(같은 id로 내비 입력이 돼도 같은 회전으로 본다).
        if (courseTurnInput && turn != null && courseNext != null) naviCourseKey.putIfAbsent(turn.id, courseNext.first.maneuver.index)
        // 내비 회전이 코스 회전과 같으면 그 지점의 예고를 길 안내 문장에 합친다.
        if (guideOn && !courseSource) matched?.let { (e, after) ->
            mergedIndices += e.maneuver.index
            // 바로 이어지는 코스 회전도 임박 문장에 묶는다(같은 교차로 묶음에서 예고가 따로 나오지 않게).
            if (after != null && after.maneuver.distanceFromStartM - e.maneuver.distanceFromStartM <= config.guidanceChainM) mergedIndices += after.maneuver.index
        }
        val guided = when {
            courseSource -> courseTurns.indices
            guideOn -> mergedIndices
            else -> emptySet()
        }
        // 코스 선 입력이면 주의 지점은 지금 구역 안(남은 거리 0 이하)만: 앞쪽 거리는 다른 내비 경로를 따라 잰 값일 수 있다.
        val cautions = when {
            !availability.isAvailable(SignalKey.CAUTIONS) -> emptyList()
            naviInput -> navi.cautions
            else -> navi.cautions.filter { it.remainM <= 0 }
        }

        // 시설 앞 감속(복기 코칭): 코스 위 진행 거리는 구간 제한속도와 같은 조건(코스 위에 있을 때)으로만 쓴다.
        val onCourse = !(offCourseDetector.offCourse || offCourseDetector.beyond)
        val facilityPasses = facilityJudge.update(nowMs, position, progressM, onCourse, speed, cautions)
            .let { drafts -> if (drafts.isEmpty()) emptyList() else drafts.map { FacilityPass(sessionId, it.seq, it.kind, nowMs, it.speedKmh, it.limitKmh, it.slowed, it.source) } }

        val ctx = TickContext(
            nowMs = nowMs,
            vehicle = vehicle,
            // 보호구역 과속은 제한속도를 선택적으로 쓴다. 신호가 없으면 값을 믿지 않고 기본값으로 가게 지운다.
            navi = if (availability.isAvailable(SignalKey.SPEED_LIMIT)) navi else navi.copy(speedLimitKmh = null),
            speedKmh = speed,
            responsiveSpeedKmh = responsiveSpeed,
            turn = turn,
            schoolZone = SchoolZone.evaluate(cautions, config).let { zone ->
                if (!zone.inside && zoneLimit != null) zone.copy(inside = true, estimatedLimitKmh = zoneLimit) else zone
            },
            nextPracticeManeuver = maneuverTracker.update(position, progressM, isPracticeOutsideGuide(guided)),
            nextKnownSpot = knownSpotTracker.update(progressM)
                ?.takeUnless { it.spot.maneuver?.index in guided },
            offCourse = offCourseDetector.offCourse,
            lastPassedTurnId = turnTracker.lastPassedId,
            observedLimitKmh = observedLimit,
            placeCapKmh = placeCapKmh,
        )

        candidates.clear()
        candidateRules.clear()
        val guideCandidate = if (guideOn) {
            guide.evaluate(guideInput(nowMs, vehicle, availability, courseSource, courseNext, turn, nextTurn, progressM, position, speed, matched.takeIf { !courseSource }))
        } else {
            null
        }
        // 같은 우선순위(회전 임박 안내와 보호구역)에서는 앞선 후보가 이긴다: 길 안내를 맨 앞에 둔다.
        if (guideCandidate != null) {
            candidates += guideCandidate
            candidateRules += GUIDE_MARKER
        }
        // 주차 안내: 틱마다 부르고, 쓸 수 없는 신호는 모름(null)으로 넘긴다. 코치는 셋 다 있을 때만 판단하고 시작 뒤 끊기면 기록한다.
        // 차속은 있을 때만 멈춤 판정에 쓴다. 길 안내 다음, 코칭 규칙 앞(시뮬레이터 run(parking=)과 같다).
        if (parkingCoach != null) {
            fun <T> ifAvailable(key: SignalKey, value: T?): T? = value.takeIf { availability.isAvailable(key) }
            parkingCoach.update(
                nowMs,
                ifAvailable(SignalKey.GEAR, vehicle.gear),
                ifAvailable(SignalKey.STEERING, vehicle.steeringDeg),
                ifAvailable(SignalKey.BRAKE, vehicle.brakePressed),
                vehicle.steeringMaxDeg,
                // 차속은 주기적으로 오는 값이라 오래되면(구독이 멈춤) 모름으로 본다.
                ifAvailable(SignalKey.SPEED, vehicle.speedMps)?.takeIf { vehicle.speedAtMs == 0L || nowMs - vehicle.speedAtMs <= config.parkingSpeedStaleMs },
            )?.let {
                candidates += FeedbackCandidate(FeedbackType.PARKING_GUIDANCE, it)
                candidateRules += PARKING_MARKER
            }
        }
        updateArea(position, nowMs)
        // "장소 밖" 음성: 나갈 때마다 한 번이되 세션당 상한·간격 안에서만, 지하 주차장은 끈다(위치가 튀어 믿을 수 없다). 화면은 outsideArea로 늘 보인다.
        val leaveVoiceOk = area?.underground != true && leaveVoiceCount < config.placeLeaveVoiceMax &&
            leaveVoiceAtMs.let { it == null || nowMs - it >= config.placeLeaveVoiceCooldownMs }
        if (outsideArea && !leaveSpoken && leaveVoiceOk) {
            candidates += FeedbackCandidate(FeedbackType.ROUTE_GUIDANCE, FeedbackMessages.PLACE_LEFT)
            candidateRules += LEAVE_MARKER
        }
        for (rule in rules) {
            if (!rule.requires.all(effective::isAvailable)) {
                if (activeRules.remove(rule)) rule.reset()
                continue
            }
            activeRules += rule
            val candidate = rule.evaluate(ctx, events) ?: continue
            if (!settings.isEnabled(rule.type)) continue
            candidates += candidate
            candidateRules += rule
        }
        trackNewWarnings(vehicle, availability)
        val chosen = arbiter.select(candidates, nowMs, turnTracker.nearTurn, speaking)
        if (chosen != null) {
            // 고른 후보 그 자체의 자리(같은 타입·문장의 후보가 둘이어도 고른 쪽 규칙을 찾게 동일성으로 본다).
            val rule = candidateRules[candidates.indexOfFirst { it === chosen }]
            when {
                rule === GUIDE_MARKER -> guide.onSpoken(nowMs)
                rule === LEAVE_MARKER -> {
                    leaveSpoken = true
                    leaveVoiceCount++
                    leaveVoiceAtMs = nowMs
                }
                rule === PARKING_MARKER -> parkingCoach?.onSpoken()
                else -> rule.onSpoken(ctx)
            }
        }

        val drafted = if (events.isEmpty()) {
            emptyList()
        } else {
            val maneuverIndex = maneuverTracker.nearestIndex(position)
            // 깜빡이 판정은 판정한 회전: 코스 선 입력이면 그 코스 회전, 내비 입력이면 맞은 코스 회전, 둘 다 없으면 진행 거리 창.
            val turnIndex by lazy {
                when {
                    turn == null -> null
                    courseTurnInput -> courseNext?.first?.maneuver?.index
                    matched != null -> matched.first.maneuver.index
                    else -> turnIndexByProgress(turn, progressM, position)
                }
            }
            // 보호구역은 구역이고 지점은 그 입구라, 진행 거리가 그 지점 뒤 schoolZoneAttachM 안이면 그 지점에 붙인다. 아니면 가장 가까운 지점.
            val zoneIndex by lazy { zoneEntryIndex(progressM) ?: maneuverIndex }
            events.map {
                val index = when (it.type) {
                    DriveEventType.TURN_SIGNAL_OK, DriveEventType.TURN_SIGNAL_MISSED -> turnIndex
                    DriveEventType.SCHOOL_ZONE_SPEEDING -> zoneIndex
                    else -> maneuverIndex
                }
                DriveEvent(sessionId, it.type, nowMs, position, index, it.detail)
            }
        }
        return TickResult(
            message = chosen?.let { FeedbackMessage(it.type, it.text, nowMs) },
            events = drafted,
            speedKmh = speed,
            newWarnings = newWarnings,
            joinedCourse = offCourseDetector.joined,
            farFromStartM = when {
                offCourseDetector.joined -> null
                courseSource -> course.farFromStartM(position, config.guidanceToStartM)
                else -> course.farFromStartM(position)
            },
            // 코스 선 입력이면 길 안내 음성을 꺼도 화면 화살표는 코스 회전(내비 nextTurn은 다른 경로일 수 있다).
            guidanceTurn = if (courseTurnInput) nextTurn else null,
            speedLimitSpan = span,
            facilityPasses = facilityPasses,
            // 장소 권장 상한은 법정 제한속도가 아니라 어림값처럼 옅게 그린다.
            shownSpeedLimit = placeCapKmh?.let { ShownSpeedLimit(it, estimated = true) }
                ?: naviLimit?.let { ShownSpeedLimit(it, estimated = false) } ?: span?.let { ShownSpeedLimit(it.kmh, it.source != SpeedLimitSource.OBSERVED) },
            outsideArea = outsideArea,
            // 코스 끝 종료는 흐름이라 길 안내 음성 설정과 무관하다(내비 없이 시작한 주행은 이것으로 끝난다).
            courseFinished = courseTurnInput && offCourseDetector.joined && courseNext == null &&
                progressM != null && coursePath.lengthM - progressM <= COURSE_END_M,
        )
    }

    /**
     * 장소 연습 세션: 장소 밖에 [FeedbackConfig.placeLeaveSustainMs] 넘게 있으면 벗어난 것으로 보고 한 번 말한다(종료는 운전자가 정한다).
     * 다시 들어오면 풀고, 또 나가면 다시 말한다. 위치를 모르는 틱은 상태를 바꾸지 않는다.
     */
    private fun updateArea(position: com.taraang.app.core.LatLng?, nowMs: Long) {
        val a = area ?: return
        val p = position ?: return
        if (a.contains(p)) {
            outsideSince = null
            outsideArea = false
            leaveSpoken = false
            return
        }
        val since = outsideSince ?: nowMs.also { outsideSince = it }
        if (nowMs - since >= config.placeLeaveSustainMs) outsideArea = true
    }

    private fun guideInput(
        nowMs: Long,
        vehicle: VehicleSnapshot,
        availability: SignalAvailability,
        courseSource: Boolean,
        courseNext: Pair<CourseTurns.Entry, CourseTurns.Entry?>?,
        turn: TrackedTurn?,
        nextTurn: NextTurn?,
        progressM: Double?,
        position: com.taraang.app.core.LatLng?,
        speed: Double?,
        matched: Pair<CourseTurns.Entry, CourseTurns.Entry?>?,
    ): GuideInput {
        val signal = vehicle.turnSignal.takeIf { availability.isAvailable(SignalKey.TURN_SIGNAL) }
        fun signalOn(kind: TurnKind): Boolean = signal != null && signal == TurnSignalJudge.expectedSignal(kind)
        // 코스 선 입력은 코스에 오른 뒤에만 회전·도착을 말한다(오르기 전에는 출발점 안내. 순환 코스는 출발점 옆이 코스 끝과도 가깝다).
        val guideTurn = if (courseSource) {
            courseNext?.takeIf { offCourseDetector.joined }?.let { (e, after) ->
                val m = e.maneuver
                val lead = leadFor(m)
                GuideTurn(
                    key = m.index,
                    kind = e.kind,
                    distanceM = m.distanceFromStartM - (progressM ?: 0.0),
                    following = after?.kind,
                    followingGapM = after?.let { it.maneuver.distanceFromStartM - m.distanceFromStartM },
                    lead = lead,
                    followingLead = after?.let { leadFor(it.maneuver) },
                    signalOn = signalOn(RouteGuide.turnKind(e.kind)),
                    leadNamesTurn = leadNamesTurn(m),
                )
            }
        } else {
            turn?.let { t ->
                RouteGuide.of(t.kind)?.let { kind ->
                    // 내비 회전이 코스 회전과 같으면 코스가 아는 다음 회전으로 묶을 수 있다(내비 TBT는 다음 회전 하나만 준다).
                    val after = matched?.second
                    GuideTurn(
                        key = guideKey(t, matched),
                        kind = kind,
                        distanceM = t.distanceM,
                        following = after?.kind,
                        followingGapM = after?.let { it.maneuver.distanceFromStartM - matched.first.maneuver.distanceFromStartM },
                        lead = matched?.let { leadFor(it.first.maneuver) },
                        followingLead = after?.let { leadFor(it.maneuver) },
                        signalOn = signalOn(t.kind),
                        leadNamesTurn = matched?.let { leadNamesTurn(it.first.maneuver) } ?: false,
                    )
                }
            }
        }
        val remain = when {
            courseSource -> if (courseNext == null && progressM != null && offCourseDetector.joined) coursePath.lengthM - progressM else null
            nextTurn?.kind == TurnKind.ARRIVE -> nextTurn.distanceM
            else -> null
        }
        // 코스 이탈·출발점 안내는 내비가 없을 때만: 내비가 있으면 경로 재탐색과 출발점까지의 길은 내비 몫이다.
        return GuideInput(
            nowMs = nowMs,
            turn = guideTurn,
            speedKmh = speed,
            joined = !courseSource || offCourseDetector.joined,
            offCourse = courseSource && offCourseDetector.offCourse,
            toStartM = if (!courseSource || offCourseDetector.joined || position == null) null else Geo.distanceM(course.startPoint, position),
            remainToEndM = remain,
        )
    }

    /**
     * 내비 회전의 길 안내 열쇠. 코스 회전 지점과 맞으면(한 번이라도) 그 지점 번호를 써서, 입력이 코스 선 ↔ 내비로 바뀌어도
     * 같은 회전을 두 번 안내하지 않는다. 처음 맞는 순간 내비 열쇠로 이미 한 안내를 지점 번호에 옮겨 둔다.
     */
    private fun guideKey(t: TrackedTurn, matched: Pair<CourseTurns.Entry, CourseTurns.Entry?>?): Int {
        val naviKey = t.id + NAVI_KEY_OFFSET
        val index = matched?.first?.maneuver?.index
        if (index != null && naviCourseKey.put(t.id, index) == null) guide.alias(naviKey, index)
        return naviCourseKey[t.id] ?: naviKey
    }

    /** [leadFor] 문장이 회전 이름을 말하는가. 연습 기술 예고는 기술(회전) 이름으로 시작한다. */
    private fun leadNamesTurn(m: Maneuver): Boolean =
        spotByManeuver[m.index]?.let { FeedbackMessages.knownSpotNamesTurn(it.kind, it.maneuver) } ?: true

    /** 이 회전 지점에 대해 따로 하려던 예고(내 길 지점 > 연습 기술). 없으면 null. */
    private fun leadFor(m: Maneuver): String? =
        spotByManeuver[m.index]?.let { FeedbackMessages.knownSpot(it.kind, it.maneuver, it.label) }
            ?: m.takeIf(isPractice)?.let(FeedbackMessages::skillPreview)

    /**
     * 판정한 회전과 맞는 코스 회전 지점이 없을 때 기록을 붙일 지점: 같은 종류 중 진행 거리 + 남은 거리와 [FeedbackConfig.guidanceMatchM] 안인
     * 가장 가까운 지점. 진행 거리가 없으면(코스 선 없음) 같은 종류 중 직선거리로 가장 가까운 지점([FeedbackConfig.maneuverMatchM] 안).
     */
    private fun turnIndexByProgress(turn: TrackedTurn, progressM: Double?, position: com.taraang.app.core.LatLng?): Int? {
        val kind = RouteGuide.of(turn.kind) ?: return null
        if (progressM == null) return maneuverTracker.nearestIndex(position) { RouteGuide.of(it.skill) == kind }
        val target = progressM + turn.distanceM
        return course.maneuvers.sortedBy { it.index }
            .filter { RouteGuide.of(it.skill) == kind && kotlin.math.abs(it.distanceFromStartM - target) <= config.guidanceMatchM }
            .minByOrNull { kotlin.math.abs(it.distanceFromStartM - target) }?.index
    }

    /** 보호구역 과속 기록을 붙일 보호구역 지점: 진행 거리가 그 지점(입구) 뒤 [FeedbackConfig.schoolZoneAttachM] 안인 가장 가까운 것. */
    private fun zoneEntryIndex(progressM: Double?): Int? {
        val p = progressM ?: return null
        return course.maneuvers
            .filter { it.skill == Skill.SCHOOL_ZONE && p - it.distanceFromStartM in 0.0..config.schoolZoneAttachM }
            .maxByOrNull { it.distanceFromStartM }?.index
    }

    /** 내비가 말하는 회전과 같은 코스 회전 지점: 다음 코스 회전이 같은 종류이고 남은 거리가 [FeedbackConfig.guidanceMatchM] 안. */
    private fun matchCourseTurn(turn: TrackedTurn?, progressM: Double?): Pair<CourseTurns.Entry, CourseTurns.Entry?>? {
        val t = turn ?: return null
        val kind = RouteGuide.of(t.kind) ?: return null
        val next = courseTurns.next(progressM) ?: return null
        val entry = next.first
        if (entry.kind != kind) return null
        val along = entry.maneuver.distanceFromStartM - (progressM ?: return null)
        return next.takeIf { kotlin.math.abs(along - t.distanceM) <= config.guidanceMatchM }
    }

    /**
     * NewWarningRule과 같은 기준: 직전 틱 대비 새로 켜진 경고를 더하고, 꺼진 경고는 뺀다. 첫 값은 기준선이다.
     * 경고 신호가 끊기면 모르는 상태라 비우고, 다시 붙으면 그때 값을 새 기준선으로 삼는다.
     */
    private fun trackNewWarnings(vehicle: VehicleSnapshot, availability: SignalAvailability) {
        if (!availability.isAvailable(SignalKey.WARNINGS)) {
            previousWarnings = null
            newWarnings = emptySet()
            return
        }
        val active = vehicle.activeWarnings
        val previous = previousWarnings
        previousWarnings = active
        if (previous == null) return
        val next = (newWarnings + (active - previous)).intersect(active)
        if (next != newWarnings) newWarnings = next
    }

    /**
     * 코스 경로를 따라 진행한 거리(단계 진행·"일부만 주행" 판정용). 코스 선이 있는데 한 번도 못 올라왔으면 0
     * (출발점에서 먼 곳에서 켠 주행), 코스 선이 없으면 null(판단 불가).
     */
    val drivenAlongCourseM: Double? get() = pathProgress.progressM ?: 0.0.takeIf { coursePath.isUsable }

    /**
     * 주행 종료 때 한 번: 짝 내비를 기다리며 보류한 시설 결과를 낸다(목적지에서 멈춰 내비가 판정하지 못한 경우 등). 컨트롤러가 세션을 닫기 전에 저장한다.
     * 다시 불러도 이미 낸 것은 내지 않는다.
     */
    fun finishFacilities(nowMs: Long): List<FacilityPass> =
        facilityJudge.finish().map { FacilityPass(sessionId, it.seq, it.kind, nowMs, it.speedKmh, it.limitKmh, it.slowed, it.source) }

    /** 주차 연습 복기 숫자(주차 연습 코스만). 주행이 끝난 뒤 컨트롤러가 저장한다. */
    fun parkingResult(): com.taraang.app.domain.model.ParkingResult? = parkingCoach?.result(sessionId)

    /** 이번 주행에서 말한 코칭 횟수(길 안내 제외). */
    val spokenCount: Int get() = arbiter.spokenCount

    private companion object {
        /** 내비 TBT 회전 열쇠를 코스 회전 지점 번호와 겹치지 않게 띄우는 값. */
        const val NAVI_KEY_OFFSET = 1_000_000
        const val COURSE_END_M = 30.0

        /** 후보 목록에서 길 안내 후보 자리를 표시한다(규칙이 아니다). */
        val PARKING_MARKER = object : FeedbackRule {
            override val type = FeedbackType.PARKING_GUIDANCE
            override val requires = emptySet<SignalKey>()
            override fun evaluate(ctx: TickContext, events: MutableList<RuleEvent>): FeedbackCandidate? = null
            override fun onSpoken(ctx: TickContext) = Unit
            override fun reset() = Unit
        }

        val LEAVE_MARKER = object : FeedbackRule {
            override val type = FeedbackType.ROUTE_GUIDANCE
            override val requires = emptySet<SignalKey>()
            override fun evaluate(ctx: TickContext, events: MutableList<RuleEvent>): FeedbackCandidate? = null
            override fun onSpoken(ctx: TickContext) = Unit
            override fun reset() = Unit
        }

        val GUIDE_MARKER = object : FeedbackRule {
            override val type = FeedbackType.ROUTE_GUIDANCE
            override val requires = emptySet<SignalKey>()
            override fun evaluate(ctx: TickContext, events: MutableList<RuleEvent>): FeedbackCandidate? = null
            override fun onSpoken(ctx: TickContext) = Unit
            override fun reset() = Unit
        }
    }
}
