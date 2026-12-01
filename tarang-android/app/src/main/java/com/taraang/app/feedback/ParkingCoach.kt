package com.taraang.app.feedback

import com.taraang.app.domain.model.ParkingManeuver
import com.taraang.app.domain.model.ParkingResult
import com.taraang.app.domain.model.ParkingSetup
import com.taraang.app.domain.model.ParkingSide
import com.taraang.app.domain.signal.Gear
import kotlin.math.abs

/** 주차 연습 단계(조사 문서 PARKING_PRACTICE_20261201 5.2의 A0~A5, B0~B3, C0~C5, D1·D2를 이름으로). */
enum class ParkingStep {
    READY, APPROACH, PULL_FORWARD, REVERSE_TURN, ALIGN, STRAIGHT_BACK,
    ENTER, FINISH, ALIGN_FORWARD, STRAIGHT, COUNTER,
    STRAIGHT_OUT, TURN_OUT, DONE,
}

/**
 * 주차 연습 상태기계와 후진 핸들 방향 도움(ARCHITECTURE.md 5장 "주차 연습"). Android 의존성이 없고 시간은 인자로만 받는다.
 *
 * 앱은 차 밖(주차선·옆 차·각도)을 볼 수 없으므로 단계의 경계는 "운전자가 멈춘 순간"이다. 기준점에 왔는지는 운전자가 판단하고,
 * 코치는 멈춤과 기어·앞바퀴 방향으로 다음 단계를 안다. 위치·GPS는 쓰지 않아 지하에서도 같다.
 * - 차속(안드로이드 PERF_VEHICLE_SPEED, m/s)을 받으면: |v| < [FeedbackConfig.parkingStillMps]가 [FeedbackConfig.parkingStoppedMs] 이어지면 멈춤,
 *   넘는 것이 [FeedbackConfig.parkingMovingMs] 이어지면 움직이는 중(나눠 밟기·원페달·오토홀드·경사에서도 맞다).
 * - 차속을 모르면(권한 거절·미지원) 기어·브레이크로 어림한다: R·D에서 브레이크를 [FeedbackConfig.parkingMovingMs] 떼면 움직이는 중,
 *   [FeedbackConfig.parkingStoppedMs] 밟았거나 P·N이면 멈춰 있음(말해도 되는 상태). 단계 경계(멈춘 순간)는 더 엄격하게
 *   [FeedbackConfig.parkingSettledFallbackMs] 밟고 그 사이 핸들이 [FeedbackConfig.parkingStopSteerDeg]보다 덜 움직였을 때다(나눠 밟기를 멈춤으로
 *   보지 않게). 원페달·크리프 끔은 브레이크 없이 서므로 이때는 P·N에서만 멈춤을 안다(실차 확인 목록).
 *
 * 말하기: 단계 문장은 멈춰 있을 때만, 단계마다 [FeedbackConfig.parkingMaxRepeats]번까지. 움직이는 중에는 교정 한 마디만
 * ("반대예요, 오른쪽", "핸들 가운데로", "바퀴 정렬"). RSPA·서라운드 뷰가 켜졌는지 알 수 없어 교정은 보수적으로 둔다("멈추세요"는 하지 않는다).
 * 교정은 [FeedbackConfig.parkingCorrectionStaleMs]가 지나면 버린다. 처음 [FeedbackConfig.parkingIntroSessions]번의 연습만 후진 소개·
 * "핸들 가운데로"를 말한다. 시작한 뒤 기어·조향·브레이크가 끊기면 결과에 표시한다([ParkingResult.signalLost]).
 *
 * 한 코루틴에서만 부른다. [update]가 낸 문장을 실제로 말했으면 [onSpoken]을 부른다.
 */
class ParkingCoach(
    private val setup: ParkingSetup,
    private val config: FeedbackConfig = FeedbackConfig(),
    /** 이번 전에 마친 주차 연습 수(저장소). 처음 몇 번만 말하는 안내를 정한다. */
    previousSessions: Int = 0,
) {
    private val maneuver = setup.maneuver
    private val side = setup.side
    private val introPhase = previousSessions < config.parkingIntroSessions

    var step: ParkingStep = ParkingStep.READY
        private set
    private var started = false

    // 움직임 판정
    private var lastGear: Gear? = null
    private var lastDriveGear: Gear? = null
    private var lastBrake: Boolean? = null
    private var releasedSince: Long? = null
    private var pressedSince: Long? = null
    private var stillSince: Long? = null
    private var stopped = false
    private var settled = false
    private var moving = false
    private var signalLost = false

    // 단계 안 상태
    private var movedInStep = false
    private var repeats = 0
    private var deferred = false
    private var turnedInStep = false
    private var wasOffCenter = false
    private var alignCued = false
    private var wrongSince: Long? = null
    private var wrongCounted = false
    private var wrongSaidAt: Long? = null
    private var offCenterSince: Long? = null
    private var centerSaid = false
    private var introSaid = false

    // 복기
    private var firstDriveAt: Long? = null
    private var endAt: Long? = null
    private var lastTickAt: Long? = null
    private var shuttles = 0
    private var firstDriveGear: Gear? = null
    private var reverseStops = 0
    private var stoppedSteers = 0
    private var wrongWay = 0
    private var completed = false
    private var endStraight: Boolean? = null
    private val steerWindow = ArrayDeque<Pair<Long, Double>>()
    private var stopSteerCounted = false
    /** 브레이크를 밟은 동안의 조향(단계 경계 "핸들 가만"을 본다, 차속을 모를 때). */
    private val holdSteer = ArrayDeque<Pair<Long, Double>>()

    private class Pending(val text: String, val stepSentence: Boolean, val atMs: Long)

    private val pending = ArrayDeque<Pending>()
    private var offered: Pending? = null

    /**
     * 한 틱. 지금 말할 문장(없으면 null)을 돌려준다. 기어·조향·브레이크 중 하나라도 모르면(조향 |값| > 90°·NaN 포함) 상태를 바꾸지 않고,
     * 시작한 뒤라면 신호가 끊긴 것으로 기록한다. [steeringMaxDeg]가 10~60° 밖이거나 없으면 [FeedbackConfig.parkingSteerMaxDefaultDeg].
     * [speedMps]: 차속(부호 무관, m/s). 없으면 기어·브레이크로 어림한다.
     */
    fun update(nowMs: Long, gear: Gear?, steeringDeg: Double?, brake: Boolean?, steeringMaxDeg: Double?, speedMps: Double? = null): String? {
        val a = steeringDeg?.takeIf { it.isFinite() && abs(it) <= MAX_STEERING_DEG }
        if (gear == null || a == null || brake == null) {
            if (started && step != ParkingStep.DONE) signalLost = true
            return candidate(nowMs)
        }
        val aMax = steeringMaxDeg?.takeIf { it.isFinite() && it in MIN_PLAUSIBLE_MAX_DEG..MAX_PLAUSIBLE_MAX_DEG } ?: config.parkingSteerMaxDefaultDeg
        val driveGear = gear == Gear.REVERSE || gear == Gear.DRIVE
        val speed = speedMps?.takeIf { it.isFinite() }?.let(::abs)
        pressedSince = if (brake) pressedSince ?: nowMs else null
        if (brake) holdSteer.addLast(nowMs to a) else holdSteer.clear()
        while (holdSteer.isNotEmpty() && nowMs - holdSteer.first().first > config.parkingSettledFallbackMs) holdSteer.removeFirst()
        val nowSettled: Boolean
        if (speed != null) {
            val rolling = driveGear && speed >= config.parkingStillMps
            releasedSince = if (rolling) releasedSince ?: nowMs else null
            stillSince = if (!rolling) stillSince ?: nowMs else null
            moving = releasedSince?.let { nowMs - it >= config.parkingMovingMs } == true
            stopped = !driveGear || stillSince?.let { nowMs - it >= config.parkingStoppedMs } == true
            nowSettled = stopped
        } else {
            releasedSince = if (driveGear && !brake) releasedSince ?: nowMs else null
            stillSince = null
            moving = releasedSince?.let { nowMs - it >= config.parkingMovingMs } == true
            stopped = !driveGear || pressedSince?.let { nowMs - it >= config.parkingStoppedMs } == true
            val steady = holdSteer.isNotEmpty() && holdSteer.maxOf { it.second } - holdSteer.minOf { it.second } < config.parkingStopSteerDeg
            nowSettled = !driveGear || (pressedSince?.let { nowMs - it >= config.parkingSettledFallbackMs } == true && steady)
        }
        val stopEdge = nowSettled && !settled
        settled = nowSettled
        val gearChanged = started && gear != lastGear
        lastTickAt = nowMs

        if (step != ParkingStep.DONE) tally(nowMs, gear, a, brake, driveGear)
        if (moving) movedInStep = true

        if (!started) {
            started = true
            start(gear)
        } else if (step != ParkingStep.DONE) {
            advance(nowMs, gear, a, aMax, gearChanged, stopEdge)
        }
        if (gear == Gear.REVERSE && gearChanged && introPhase && !introSaid && step != ParkingStep.DONE) {
            introSaid = true
            say(FeedbackMessages.PARKING_INTRO_REVERSE, stepSentence = true, nowMs)
        }
        lastGear = gear
        lastBrake = brake
        return candidate(nowMs)
    }

    /** [update]가 마지막으로 낸 문장을 말했다. */
    fun onSpoken() {
        offered?.let { pending.remove(it) }
        offered = null
    }

    /** 복기 숫자. 마치지 않았으면(P 전에 주행 종료) 마지막 틱까지의 시간. */
    fun result(sessionId: String): ParkingResult = ParkingResult(
        sessionId = sessionId,
        maneuver = maneuver,
        side = side,
        completed = completed,
        shuttles = (shuttles - plannedShuttles()).coerceAtLeast(0),
        durationMs = firstDriveAt?.let { first -> ((endAt ?: lastTickAt ?: first) - first).coerceAtLeast(0) },
        reverseStops = reverseStops,
        stoppedSteers = stoppedSteers,
        wrongWay = wrongWay,
        endStraight = endStraight,
        signalLost = signalLost,
    )

    /**
     * 이 연습에 원래 필요한 전후진 전환 수. 결과의 전환 수는 이것을 뺀 "다시 넣은" 횟수다(DVSA "unnecessary shunting").
     * 후진 직각·평행은 D로 시작했으면 D→R 한 번, 뒤로·평행 자리 출차는 R→D 한 번, 전면·앞으로 출차는 없음.
     */
    private fun plannedShuttles(): Int = when (maneuver) {
        ParkingManeuver.REVERSE_BAY, ParkingManeuver.PARALLEL -> if (firstDriveGear == Gear.DRIVE) 1 else 0
        ParkingManeuver.EXIT_REVERSE, ParkingManeuver.EXIT_PARALLEL -> 1
        ParkingManeuver.FORWARD_BAY, ParkingManeuver.EXIT_FORWARD -> 0
    }

    // --- 단계 ---

    private fun start(gear: Gear) {
        if (gear == Gear.PARK || gear == Gear.NEUTRAL) {
            enter(ParkingStep.READY, say = true)
        } else {
            // P단이 아닌 채 시작했으면 지금 기어에 맞는 단계로 바로 간다.
            gearEntry(gear)?.let { (next, say) -> enter(next, say) } ?: enter(ParkingStep.READY, say = true)
        }
    }

    /** 준비 단계에서 R·D를 넣었을 때 갈 단계와 그 문장을 말할지(준비 문장이 대신하면 말하지 않는다). 그 기어로 시작하지 않는 연습이면 null. */
    private fun gearEntry(gear: Gear): Pair<ParkingStep, Boolean>? = when (maneuver) {
        ParkingManeuver.REVERSE_BAY -> if (gear == Gear.DRIVE) ParkingStep.APPROACH to true else ParkingStep.REVERSE_TURN to true
        ParkingManeuver.FORWARD_BAY -> if (gear == Gear.DRIVE) ParkingStep.APPROACH to true else null
        ParkingManeuver.PARALLEL -> if (gear == Gear.DRIVE) ParkingStep.ALIGN_FORWARD to true else ParkingStep.ENTER to true
        ParkingManeuver.EXIT_FORWARD -> if (gear == Gear.DRIVE) ParkingStep.STRAIGHT_OUT to false else null
        ParkingManeuver.EXIT_REVERSE, ParkingManeuver.EXIT_PARALLEL -> if (gear == Gear.REVERSE) ParkingStep.STRAIGHT_OUT to false else null
    }

    private fun advance(nowMs: Long, gear: Gear, a: Double, aMax: Double, gearChanged: Boolean, stopEdge: Boolean) {
        if (gear == Gear.PARK && step != ParkingStep.READY) {
            finish(nowMs, a)
            return
        }
        val center = abs(a) <= config.parkingCenterDeg
        fun toward(x: ParkingSide, deg: Double) = x.sign * a >= deg
        val turnedDeg = config.parkingTurnedRatio * aMax
        if (gearChanged && (gear == Gear.DRIVE || gear == Gear.REVERSE)) onGear(gear)
        if (step == ParkingStep.DONE) return
        if (abs(a) > config.parkingAlignFromDeg) wasOffCenter = true
        turnTarget()?.let { if (toward(it, turnedDeg)) turnedInStep = true }

        // 움직이는 중: 단계 건너뛰기, 바퀴 정렬, 출차 끝
        if (moving) {
            when {
                step == ParkingStep.APPROACH && maneuver == ParkingManeuver.FORWARD_BAY && toward(side, config.parkingFullRatio * aMax) ->
                    enter(ParkingStep.ENTER, say = false)
                step == ParkingStep.STRAIGHT_OUT && maneuver != ParkingManeuver.EXIT_PARALLEL && toward(exitSteer(), turnedDeg) ->
                    enter(ParkingStep.TURN_OUT, say = false)
                step == ParkingStep.TURN_OUT && exitDone(gear, center) -> exitFinished(nowMs)
                wheelCueStep() && wasOffCenter && center && !alignCued -> {
                    alignCued = true
                    say(FeedbackMessages.PARKING_WHEELS_STRAIGHT, stepSentence = false, nowMs)
                    nextAfterAlign()?.let { enter(it, say = true) }
                }
            }
        }
        if (step == ParkingStep.DONE) return

        if (stopEdge) {
            if (deferred) {
                deferred = false
                sayStep(nowMs)
            }
            if (movedInStep) onStop(nowMs, gear, center, ::toward, aMax)
        }
        corrections(nowMs, gear, a, center)
    }

    /** 단계를 끝내는 멈춤. 맞으면 다음 단계(문장 한 번), 아니면 같은 단계 문장을 되풀이(상한까지). */
    private fun onStop(nowMs: Long, gear: Gear, center: Boolean, toward: (ParkingSide, Double) -> Boolean, aMax: Double) {
        val sideDeg = config.parkingSideDeg
        val turnedDeg = config.parkingTurnedRatio * aMax
        val next: ParkingStep? = when (maneuver) {
            ParkingManeuver.REVERSE_BAY -> when (step) {
                ParkingStep.APPROACH -> ParkingStep.PULL_FORWARD.takeIf { gear == Gear.DRIVE && center }
                ParkingStep.PULL_FORWARD -> ParkingStep.REVERSE_TURN.takeIf { gear == Gear.DRIVE && toward(side.opposite, turnedDeg) }
                ParkingStep.REVERSE_TURN -> ParkingStep.ALIGN.takeIf { gear == Gear.REVERSE && toward(side, sideDeg) }
                ParkingStep.ALIGN -> ParkingStep.STRAIGHT_BACK.takeIf { center }
                else -> return
            }
            ParkingManeuver.FORWARD_BAY -> when (step) {
                ParkingStep.APPROACH -> ParkingStep.ENTER.takeIf { gear == Gear.DRIVE && center }
                ParkingStep.ENTER -> ParkingStep.FINISH.takeIf { turnedInStep }
                else -> return
            }
            ParkingManeuver.PARALLEL -> when (step) {
                ParkingStep.ENTER -> ParkingStep.STRAIGHT.takeIf { gear == Gear.REVERSE && toward(side, sideDeg) }
                ParkingStep.STRAIGHT -> ParkingStep.COUNTER.takeIf { gear == Gear.REVERSE }
                ParkingStep.COUNTER -> ParkingStep.FINISH.takeIf { gear == Gear.REVERSE && toward(side.opposite, sideDeg) }
                else -> return
            }
            ParkingManeuver.EXIT_FORWARD, ParkingManeuver.EXIT_REVERSE -> when (step) {
                ParkingStep.STRAIGHT_OUT -> ParkingStep.TURN_OUT.takeIf { center }
                else -> return
            }
            ParkingManeuver.EXIT_PARALLEL -> when (step) {
                ParkingStep.STRAIGHT_OUT -> ParkingStep.TURN_OUT.takeIf { gear == Gear.REVERSE }
                else -> return
            }
        }
        if (next != null) enter(next, say = true) else sayStep(nowMs)
        movedInStep = false
    }

    /** 기어를 R·D로 바꿨다: 준비에서 출발, 정해진 기어 전환, 진입 중 반대 기어(재조정)면 되돌아간다. */
    private fun onGear(gear: Gear) {
        if (step == ParkingStep.READY) {
            gearEntry(gear)?.let { (next, say) -> enter(next, say) }
            return
        }
        val forward = gear == Gear.DRIVE
        when (maneuver) {
            ParkingManeuver.REVERSE_BAY -> when {
                !forward && step in setOf(ParkingStep.APPROACH, ParkingStep.PULL_FORWARD) -> enter(ParkingStep.REVERSE_TURN, say = true)
                forward && step in setOf(ParkingStep.REVERSE_TURN, ParkingStep.ALIGN, ParkingStep.STRAIGHT_BACK) ->
                    retry(ParkingStep.PULL_FORWARD)
            }
            ParkingManeuver.FORWARD_BAY ->
                if (!forward && step in setOf(ParkingStep.ENTER, ParkingStep.FINISH)) retry(ParkingStep.APPROACH)
            ParkingManeuver.PARALLEL -> when {
                !forward && step == ParkingStep.ALIGN_FORWARD -> enter(ParkingStep.ENTER, say = true)
                forward && step in setOf(ParkingStep.ENTER, ParkingStep.STRAIGHT, ParkingStep.COUNTER) -> retry(ParkingStep.ALIGN_FORWARD)
            }
            ParkingManeuver.EXIT_REVERSE -> if (forward && step == ParkingStep.TURN_OUT) exitFinished(lastTickAt ?: 0)
            ParkingManeuver.EXIT_FORWARD, ParkingManeuver.EXIT_PARALLEL -> Unit
        }
    }

    /** 출차 끝: 앞·평행 출차는 목표 쪽으로 돌렸다가 가운데로 돌아오며 움직일 때, 뒤로 출차는 D를 넣을 때([onGear]). */
    private fun exitDone(gear: Gear, center: Boolean): Boolean = when (maneuver) {
        ParkingManeuver.EXIT_FORWARD -> gear == Gear.DRIVE && turnedInStep && center
        ParkingManeuver.EXIT_PARALLEL -> gear == Gear.DRIVE && turnedInStep && center
        else -> false
    }

    private fun exitFinished(nowMs: Long) {
        step = ParkingStep.DONE
        completed = true
        endAt = nowMs
        pending.removeAll { it.stepSentence }
    }

    /** P: 끝. 마지막 단계까지 왔으면 칭찬, 바퀴가 돌아가 있으면 "핸들 가운데로 두세요"(조사 문서 1.3④). */
    private fun finish(nowMs: Long, a: Double) {
        val center = abs(a) <= config.parkingCenterDeg
        completed = step in FINAL_STEPS
        endStraight = if (maneuver.exit) null else center
        endAt = nowMs
        step = ParkingStep.DONE
        pending.clear()
        val text = when {
            !center && !maneuver.exit -> FeedbackMessages.PARKING_DONE_CENTER
            completed -> FeedbackMessages.PARKING_DONE
            else -> null
        }
        text?.let { pending += Pending(it, stepSentence = true, nowMs) }
    }

    private fun retry(back: ParkingStep) {
        enter(back, say = false)
        pending += Pending(FeedbackMessages.parkingRetry(maneuver), stepSentence = true, lastTickAt ?: 0)
        repeats = 1
    }

    private fun enter(next: ParkingStep, say: Boolean) {
        step = next
        movedInStep = false
        repeats = 0
        deferred = false
        turnedInStep = false
        wasOffCenter = false
        alignCued = false
        wrongSince = null
        wrongCounted = false
        wrongSaidAt = null
        offCenterSince = null
        centerSaid = false
        // 단계가 바뀌면 앞 단계의 밀린 문장은 이미 지난 말이다.
        pending.removeAll { it.stepSentence }
        if (!say) return
        if (stopped) sayStep(lastTickAt ?: 0) else deferred = true
    }

    private fun sayStep(nowMs: Long) {
        val text = FeedbackMessages.parkingStep(maneuver, step, side) ?: return
        if (repeats >= config.parkingMaxRepeats) return
        repeats++
        say(text, stepSentence = true, nowMs)
    }

    // --- 실시간 교정(조사 문서 5.4) ---

    private fun corrections(nowMs: Long, gear: Gear, a: Double, center: Boolean) {
        val target = reverseTarget()
        if (target != null && gear == Gear.REVERSE && moving && target.sign * a <= -config.parkingSideDeg) {
            val since = wrongSince ?: nowMs.also { wrongSince = it }
            if (!wrongCounted && nowMs - since >= config.parkingWrongWayMs) {
                wrongCounted = true
                wrongWay++
                if (wrongSaidAt == null) {
                    wrongSaidAt = nowMs
                    say(FeedbackMessages.parkingWrongWay(target), stepSentence = false, nowMs)
                }
            }
        } else {
            wrongSince = null
            wrongCounted = false
        }
        if (introPhase && step in centerSteps() && moving && abs(a) > config.parkingOffCenterDeg && !center) {
            val since = offCenterSince ?: nowMs.also { offCenterSince = it }
            if (!centerSaid && nowMs - since >= config.parkingOffCenterMs) {
                centerSaid = true
                say(FeedbackMessages.PARKING_CENTER, stepSentence = false, nowMs)
            }
        } else {
            offCenterSince = null
        }
    }

    /** 후진 중 바퀴를 돌려야 할 쪽(반대 방향 교정 대상). 없으면 null. */
    private fun reverseTarget(): ParkingSide? = when (maneuver) {
        ParkingManeuver.REVERSE_BAY -> side.takeIf { step == ParkingStep.REVERSE_TURN }
        ParkingManeuver.PARALLEL -> when (step) {
            ParkingStep.ENTER -> side
            ParkingStep.COUNTER -> side.opposite
            else -> null
        }
        ParkingManeuver.EXIT_REVERSE -> exitSteer().takeIf { step == ParkingStep.TURN_OUT }
        else -> null
    }

    /**
     * 출차에서 [side]는 "나갈 쪽"(차가 향할 쪽)이다. 앞으로 나가거나 평행 자리에서 앞으로 빠질 때는 그쪽으로 핸들을 돌리고,
     * 뒤로 출차는 차 뒤를 반대로 보내야 앞이 그쪽을 향하므로 핸들을 반대로 돌린다(조사 문서 1.6 "뒤를 보내고 싶은 쪽으로").
     */
    private fun exitSteer(): ParkingSide = if (maneuver == ParkingManeuver.EXIT_REVERSE) side.opposite else side

    /** 회전 단계에서 돌릴 쪽(완료 판정 "그쪽으로 한계의 절반 넘게 돌렸다"용). */
    private fun turnTarget(): ParkingSide? = when {
        maneuver == ParkingManeuver.FORWARD_BAY && step == ParkingStep.ENTER -> side
        maneuver == ParkingManeuver.EXIT_FORWARD && step == ParkingStep.TURN_OUT -> side
        maneuver == ParkingManeuver.EXIT_PARALLEL && step == ParkingStep.TURN_OUT -> side
        else -> null
    }

    /** 곧게 가야 하는 단계("핸들 가운데로" 교정). */
    private fun centerSteps(): Set<ParkingStep> = when (maneuver) {
        ParkingManeuver.REVERSE_BAY -> setOf(ParkingStep.STRAIGHT_BACK)
        ParkingManeuver.FORWARD_BAY -> setOf(ParkingStep.FINISH)
        ParkingManeuver.PARALLEL -> setOf(ParkingStep.STRAIGHT)
        else -> setOf(ParkingStep.STRAIGHT_OUT)
    }

    /** 돌린 바퀴를 푸는 단계("바퀴 정렬" 알림). */
    private fun wheelCueStep(): Boolean = when (maneuver) {
        ParkingManeuver.REVERSE_BAY -> step == ParkingStep.ALIGN
        ParkingManeuver.FORWARD_BAY -> step == ParkingStep.ENTER && turnedInStep
        ParkingManeuver.PARALLEL -> step == ParkingStep.STRAIGHT || step == ParkingStep.FINISH
        else -> false
    }

    /** 움직이며 바퀴를 맞춘 뒤 넘어갈 단계(문장은 다음 멈춤에). 없으면 그 단계에 머문다. */
    private fun nextAfterAlign(): ParkingStep? = when (maneuver) {
        ParkingManeuver.REVERSE_BAY -> ParkingStep.STRAIGHT_BACK
        ParkingManeuver.FORWARD_BAY -> ParkingStep.FINISH
        else -> null
    }

    // --- 복기 숫자 ---

    private fun tally(nowMs: Long, gear: Gear, a: Double, brake: Boolean, driveGear: Boolean) {
        if (driveGear) {
            if (firstDriveAt == null) {
                firstDriveAt = nowMs
                firstDriveGear = gear
            }
            if (lastDriveGear != null && lastDriveGear != gear) shuttles++
            lastDriveGear = gear
        }
        if (gear == Gear.REVERSE && brake && lastBrake == false && lastGear == Gear.REVERSE) reverseStops++
        if (stopped && driveGear) {
            steerWindow.addLast(nowMs to a)
            while (steerWindow.isNotEmpty() && nowMs - steerWindow.first().first > config.parkingStopSteerWindowMs) steerWindow.removeFirst()
            val range = steerWindow.maxOf { it.second } - steerWindow.minOf { it.second }
            if (!stopSteerCounted && range >= config.parkingStopSteerDeg) {
                stopSteerCounted = true
                stoppedSteers++
            }
        } else {
            steerWindow.clear()
            stopSteerCounted = false
        }
    }

    // --- 말하기 ---

    private fun say(text: String, stepSentence: Boolean, nowMs: Long) {
        pending += Pending(text, stepSentence, nowMs)
    }

    /**
     * 지금 말할 수 있는 첫 문장. 단계 문장은 멈춰 있을 때만(움직이기 시작하면 버린다), 교정은 생긴 지 얼마 안 됐을 때만(지나면 버린다).
     * 맨 앞 단계 문장이 아직 기다리는 중이면 그 뒤의 유효한 교정을 먼저 준다(교정은 기다리면 지난 말이 된다).
     */
    private fun candidate(nowMs: Long): String? {
        pending.removeAll { p ->
            if (p.stepSentence) moving && !stopped && step != ParkingStep.DONE else nowMs - p.atMs > config.parkingCorrectionStaleMs
        }
        val ready = pending.firstOrNull { p -> if (p.stepSentence) stopped || step == ParkingStep.DONE else true }
        offered = ready
        return ready?.text
    }

    private companion object {
        /** capability 한계가 이 범위 밖이면 값이 이상한 것으로 보고 기본값을 쓴다. */
        const val MIN_PLAUSIBLE_MAX_DEG = 10.0
        const val MAX_PLAUSIBLE_MAX_DEG = 60.0

        /** 앞바퀴 각도가 이보다 크면 잘못된 값(모름)이다. */
        const val MAX_STEERING_DEG = 90.0
        val FINAL_STEPS = setOf(ParkingStep.STRAIGHT_BACK, ParkingStep.FINISH)
    }
}
