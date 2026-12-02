package com.taraang.app.feedback

import com.taraang.app.domain.model.FeedbackType
import com.taraang.app.domain.model.Maneuver
import com.taraang.app.domain.model.Skill
import com.taraang.app.domain.signal.NextTurn
import com.taraang.app.domain.signal.TurnKind
import com.taraang.app.feedback.FeedbackMessages.GuidanceTurn

/**
 * 길 안내에 쓰는 다음 회전. 입력만 다르고 규칙은 하나다(ARCHITECTURE.md 5장 "길 안내"):
 * 입력은 단계가 아니라 시작 방식([com.taraang.app.domain.model.GuidanceInput])이 정한다. 코스를 내비에 보내지 않았으면 코스 선 위 회전 지점([CourseTurns]),
 * 보냈으면(시연 재생 포함) 내비 TBT가 1순위이고 내비가 답하지 않을 때만 코스 선 위 회전 지점.
 * [key]가 같으면 같은 회전이다. [following]은 바로 이어지는 회전(알면). [lead]는 이 회전에 대해 따로 하려던 예고 문장.
 */
data class GuideTurn(
    val key: Int,
    val kind: GuidanceTurn,
    val distanceM: Double,
    val following: GuidanceTurn? = null,
    val followingGapM: Double? = null,
    val lead: String? = null,
    /** 이어지는 회전([following])의 예고 문장(묶어 말할 때 함께 말한다). */
    val followingLead: String? = null,
    /** 이 회전에 맞는 방향지시등이 이미 켜져 있으면 true(깜빡이 말을 붙이지 않는다). 모르면 false. */
    val signalOn: Boolean = false,
    /** [lead]가 이 회전 이름을 말하는가(연습 기술 예고 등). false면 임박 문장이 "곧 {회전}이에요."로 시작한다. */
    val leadNamesTurn: Boolean = false,
)

/** 한 틱의 길 안내 입력. */
data class GuideInput(
    val nowMs: Long,
    val turn: GuideTurn?,
    val speedKmh: Double?,
    val joined: Boolean,
    val offCourse: Boolean,
    /** 아직 코스에 오르지 않았을 때 출발점까지 거리. 모르면 null. */
    val toStartM: Double?,
    /** 남은 회전이 없을 때 끝(도착)까지 거리. 모르면 null. */
    val remainToEndM: Double?,
)

/**
 * 길 안내 계열 발화를 고른다(코칭 규칙과 별개). 순수 Kotlin. 한 틱에 후보 하나.
 * 회전 하나당 보통 한 문장(임박 안내), 회전 사이가 멀면 먼 예고까지 두 문장. 이어지는 회전은 한 문장으로 묶는다.
 * 순서: 코스 이탈 > 회전 임박 > 출발점 > 먼 예고 > 도착 > 한동안 직진.
 */
class RouteGuide(private val config: FeedbackConfig = FeedbackConfig()) {

    private sealed interface Pending {
        data class Near(val key: Int, val chained: Boolean, val asksSignal: Boolean) : Pending
        data class Far(val key: Int) : Pending
        data object Straight : Pending
        data object Arrive : Pending
        data object Start : Pending
        data object OffCourse : Pending
        data object BackOnCourse : Pending
    }

    private val nearDone = mutableSetOf<Int>()
    private val farDone = mutableSetOf<Int>()
    private var lastKey: Int? = null
    private var skipNext = false
    private var straightKey: Int? = null
    private var straightDone = false
    private var arriveDone = false
    private var startDone = false
    private var offAnnouncedAtMs: Long? = null
    private var pending: Pending? = null

    /** 이번 주행에서 연속으로 OK인 깜빡이 판정 수. [FeedbackConfig.turnSignalOkStreakToQuiet] 이상이면 임박 문장에 깜빡이 말을 붙이지 않는다. */
    private var signalOkStreak = 0

    /** 깜빡이 기록 판정(TurnSignalJudge, 40m)이 나왔다. 놓치면 연속 횟수를 0으로 돌린다. */
    fun onSignalJudged(ok: Boolean) {
        signalOkStreak = if (ok) signalOkStreak + 1 else 0
    }

    fun evaluate(input: GuideInput): FeedbackCandidate? {
        pending = null
        val turn = input.turn
        onTurnChanged(turn)

        if (input.offCourse) {
            val at = offAnnouncedAtMs
            if (at == null || input.nowMs - at >= config.offCourseRepeatMs) return candidate(Pending.OffCourse, FeedbackType.ROUTE_GUIDANCE, FeedbackMessages.GUIDANCE_OFF_COURSE)
            return null
        }
        val nearM = nearM(input.speedKmh)
        if (turn != null && turn.key !in nearDone) {
            if (turn.distanceM < config.guidanceNearEndM) {
                nearDone += turn.key // 놓쳤다: 회전 직전·지난 뒤에는 말하지 않는다
            } else if (turn.distanceM <= nearM) {
                val chained = turn.following != null && (turn.followingGapM ?: Double.MAX_VALUE) <= config.guidanceChainM
                val asksSignal = !turn.signalOn && turn.kind != GuidanceTurn.ROUNDABOUT && signalOkStreak < config.turnSignalOkStreakToQuiet
                val text = FeedbackMessages.guidanceNear(
                    turn.kind,
                    if (chained) turn.following else null,
                    turn.lead,
                    signal = asksSignal,
                    thenLead = if (chained) turn.followingLead else null,
                    leadNamesTurn = turn.leadNamesTurn,
                )
                return candidate(Pending.Near(turn.key, chained, asksSignal), FeedbackType.TURN_GUIDANCE, text)
            }
        }
        // 복귀 안내는 회전 임박 안내 다음: 기다리는 복귀 안내(말하는 중이면 못 나감)가 임박 안내를 막지 않게 한다.
        if (offAnnouncedAtMs != null) return candidate(Pending.BackOnCourse, FeedbackType.ROUTE_GUIDANCE, FeedbackMessages.GUIDANCE_BACK_ON_COURSE)
        if (!input.joined && !startDone) {
            val toStart = input.toStartM
            if (toStart != null && toStart > config.guidanceToStartM) {
                return candidate(Pending.Start, FeedbackType.ROUTE_GUIDANCE, FeedbackMessages.guidanceToStart(toStart))
            }
        }
        if (input.joined) startDone = true
        if (turn != null && turn.key !in farDone && turn.key !in nearDone) {
            if (turn.distanceM <= nearM + config.guidanceFarNearGapM) {
                farDone += turn.key // 임박 안내와 너무 붙으면 먼 예고는 건너뛴다
            } else if (turn.distanceM <= farM(input.speedKmh)) {
                return candidate(Pending.Far(turn.key), FeedbackType.ROUTE_GUIDANCE, FeedbackMessages.guidanceFar(turn.kind, turn.distanceM))
            }
        }
        val remain = input.remainToEndM
        if (turn == null && remain != null && !arriveDone) {
            if (remain < config.guidanceNearEndM) {
                arriveDone = true
            } else if (remain <= nearM) {
                return candidate(Pending.Arrive, FeedbackType.ROUTE_GUIDANCE, FeedbackMessages.GUIDANCE_ARRIVE)
            }
        }
        if (input.joined && !straightDone) {
            val ahead = turn?.distanceM ?: remain
            if (ahead != null && ahead >= config.guidanceStraightM) {
                return candidate(Pending.Straight, FeedbackType.ROUTE_GUIDANCE, FeedbackMessages.GUIDANCE_STRAIGHT)
            }
        }
        return null
    }

    /** 방금 [evaluate]가 낸 후보가 깜빡이를 켜 달라는 임박 안내인가. [onSpoken] 전에 읽는다. */
    val pendingAsksSignal: Boolean get() = (pending as? Pending.Near)?.asksSignal == true

    /** [evaluate]가 낸 후보가 실제로 발화됐다. */
    fun onSpoken(nowMs: Long) {
        when (val p = pending) {
            is Pending.Near -> {
                nearDone += p.key
                farDone += p.key
                if (p.chained) skipNext = true
                offAnnouncedAtMs = null // 회전 안내가 나갔으면 늦은 복귀 안내는 하지 않는다
            }
            is Pending.Far -> farDone += p.key
            Pending.Straight -> straightDone = true
            Pending.Arrive -> arriveDone = true
            Pending.Start -> startDone = true
            Pending.OffCourse -> offAnnouncedAtMs = nowMs
            Pending.BackOnCourse -> offAnnouncedAtMs = null
            null -> Unit
        }
        pending = null
    }

    /** 같은 회전의 열쇠가 [from]에서 [to]로 바뀌었다(내비 회전이 코스 회전 지점과 맞음). [from]으로 한 안내를 [to]에도 남긴다. */
    fun alias(from: Int, to: Int) {
        if (from in nearDone) nearDone += to
        if (from in farDone) farDone += to
        if (lastKey == from) lastKey = to
        if (straightKey == from) straightKey = to
    }

    /** 새 회전으로 넘어가면 직진 안내를 그 구간에서 한 번 더 할 수 있고, 묶어 말한 다음 회전은 건너뛴다. */
    private fun onTurnChanged(turn: GuideTurn?) {
        val key = turn?.key
        if (key == lastKey) return
        lastKey = key
        if (key != null && skipNext) {
            nearDone += key
            farDone += key
        }
        skipNext = false
        if (key != straightKey) {
            straightKey = key
            straightDone = false
        }
    }

    private fun candidate(p: Pending, type: FeedbackType, text: String): FeedbackCandidate {
        pending = p
        return FeedbackCandidate(type, text)
    }

    private fun mps(speedKmh: Double?): Double = (speedKmh?.takeIf { it > 0 } ?: config.guidanceFallbackKmh) / 3.6

    /**
     * 임박 안내 거리: 깜빡이 안내 거리([FeedbackConfig.turnSignalNagDistanceM]) + 속도 × [FeedbackConfig.guidanceNearLeadS], [80, 180]m.
     * 임박 문장(사전 무음 0.4초 + 재생 실측 약 3.8초)이 끝나고 약 2.3초 숨 고른 뒤에 깜빡이 재안내 시점이 오게 한다.
     */
    fun nearM(speedKmh: Double?): Double =
        (config.turnSignalNagDistanceM + mps(speedKmh) * config.guidanceNearLeadS).coerceIn(config.guidanceNearMinM, config.guidanceNearMaxM)

    /** 먼 예고 거리: 속도 × [FeedbackConfig.guidanceFarLeadS], [200, 500]m. */
    fun farM(speedKmh: Double?): Double = (mps(speedKmh) * config.guidanceFarLeadS).coerceIn(config.guidanceFarMinM, config.guidanceFarMaxM)

    companion object {
        fun of(kind: TurnKind): GuidanceTurn? = when (kind) {
            TurnKind.LEFT -> GuidanceTurn.LEFT
            TurnKind.RIGHT -> GuidanceTurn.RIGHT
            TurnKind.UTURN -> GuidanceTurn.UTURN
            TurnKind.ROUNDABOUT -> GuidanceTurn.ROUNDABOUT
            else -> null
        }

        fun of(skill: Skill): GuidanceTurn? = when (skill) {
            Skill.RIGHT_TURN -> GuidanceTurn.RIGHT
            Skill.LEFT_TURN_SIGNALIZED, Skill.LEFT_TURN_UNKNOWN -> GuidanceTurn.LEFT
            Skill.U_TURN -> GuidanceTurn.UTURN
            Skill.ROUNDABOUT -> GuidanceTurn.ROUNDABOUT
            else -> null
        }

        fun turnKind(kind: GuidanceTurn): TurnKind = when (kind) {
            GuidanceTurn.LEFT -> TurnKind.LEFT
            GuidanceTurn.RIGHT -> TurnKind.RIGHT
            GuidanceTurn.UTURN -> TurnKind.UTURN
            GuidanceTurn.ROUNDABOUT -> TurnKind.ROUNDABOUT
        }
    }
}

/**
 * 코스 선 위 회전 지점(길 안내용). 선 위에 제자리가 있는 회전 지점([ManeuverTracker.isOnPathAt])만, 선을 따라 간 거리 순.
 * 진행 거리가 회전 지점을 넘으면 다음 회전으로 넘어간다. 진행 거리가 없으면(아직 코스 밖) 다음 회전도 모른다.
 */
class CourseTurns(maneuvers: List<Maneuver>, path: CoursePath, config: FeedbackConfig = FeedbackConfig()) {

    data class Entry(val maneuver: Maneuver, val kind: GuidanceTurn)

    val turns: List<Entry> = if (!path.isUsable) {
        emptyList()
    } else {
        maneuvers.sortedBy { it.distanceFromStartM }
            .filter { ManeuverTracker.isOnPathAt(path, it, config) }
            .mapNotNull { m -> RouteGuide.of(m.skill)?.let { Entry(m, it) } }
    }

    val indices: Set<Int> = turns.map { it.maneuver.index }.toSet()

    /** 다음 회전과 그 뒤 회전. 지난 회전(진행 거리가 지점을 넘음)은 건너뛴다. */
    fun next(progressM: Double?): Pair<Entry, Entry?>? {
        if (progressM == null) return null
        val i = turns.indexOfFirst { it.maneuver.distanceFromStartM > progressM }
        if (i < 0) return null
        return turns[i] to turns.getOrNull(i + 1)
    }

    /** TurnTracker에 넣는 다음 회전(내비 TBT 대신). */
    fun nextTurn(progressM: Double?): NextTurn? = next(progressM)?.let { (e, _) ->
        NextTurn(RouteGuide.turnKind(e.kind), e.maneuver.distanceFromStartM - progressM!!)
    }
}
