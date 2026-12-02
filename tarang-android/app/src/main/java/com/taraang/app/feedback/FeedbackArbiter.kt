package com.taraang.app.feedback

import com.taraang.app.domain.model.FeedbackType

/**
 * 규칙이 "지금 말할 만하다"고 낸 후보. 말하지 못하면 다음 틱에 조건이 남아 있을 때 다시 나온다.
 * [alert]: 경고음으로 낸다([com.taraang.app.domain.model.FeedbackMessage.alert]).
 */
data class FeedbackCandidate(val type: FeedbackType, val text: String, val alert: Boolean = false)

/**
 * 발화 제한(ARCHITECTURE.md 5장): 한 번에 하나, 최소 간격, 주행당 상한, 같은 타입 쿨다운, 회전 중 침묵, 말하는 중 대기.
 * 판단 순서는 [isAllowed] 한 곳이다.
 * - 우선순위 1(새 경고)은 간격·상한·쿨다운·말하는 중 대기를 건너뛰지만 회전 중 침묵은 지킨다(몇 초 늦어도 조작 중 말하지 않는다).
 *   주행당 상한 횟수에는 들어간다.
 * - 스피커가 말하는 중이면 다른 후보는 고르지 않는다. 고르지 않았으니 "말했다"로 남지 않고 다음 틱에 다시 판단한다
 *   (알림음이 앞 문장 위에 겹치거나 문장이 대기열 뒤로 밀려 회전 직전에 들리지 않게).
 * - 한 번씩만 나오는 타입(깜빡이 안내는 회전당, 내 길 지점 예고는 지점당)은 같은 타입 쿨다운 대신 타입 전용 상한을 둔다.
 *   깜빡이 안내는 회전 50~20m 사이에서만 나오므로 최소 간격·숨 고르기도 건너뛴다.
 * - 최소 간격은 깜빡이보다 낮은 우선순위(예고·급제동)에게는 깜빡이 안내를 포함한 마지막 발화 기준, 높은 우선순위(보호구역·과속)에게는
 *   깜빡이 안내를 뺀 마지막 발화 기준이다. 이어지는 깜빡이 안내가 높은 우선순위를 계속 밀어내지 않게 한다.
 * - 깜빡이 안내 직후에는 다른 안내(새 경고 제외)를 [FeedbackConfig.afterNagBreathMs] 동안 붙이지 않는다.
 * - 길 안내([FeedbackType.isGuidance])는 코칭과 별개 계열이다: 주행당 상한·최소 간격·같은 타입 쿨다운·숨 고르기에 들지 않고
 *   코칭의 "마지막 발화"도 바꾸지 않는다. 회전 임박 안내(TURN_GUIDANCE)는 말하는 중이어도 고른다(스피커가 코칭 문장을 끊고 말한다).
 *   먼 예고 등(ROUTE_GUIDANCE)은 말하는 중이면 기다린다. 회전 중 침묵은 둘 다 지킨다.
 */
class FeedbackArbiter(private val config: FeedbackConfig = FeedbackConfig()) {

    private var lastSpokenAtMs: Long? = null
    private var lastNonNagSpokenAtMs: Long? = null
    private var lastNagAtMs: Long? = null
    private val lastSpokenByType = mutableMapOf<FeedbackType, Long>()
    private val countByType = mutableMapOf<FeedbackType, Int>()

    /** 코칭 발화 수(길 안내 제외). */
    var spokenCount: Int = 0
        private set

    /** 길 안내 발화 수. */
    var guidanceCount: Int = 0
        private set

    /**
     * 말할 후보 하나를 고르고 발화 기록을 남긴다. 고를 게 없으면 null.
     * 같은 우선순위에서는 [candidates]에서 앞선 후보가 이긴다(엔진 규칙 목록 순서).
     * [speaking]: 스피커가 지금 말하는 중인가([com.taraang.app.audio.FeedbackSpeaker.isSpeaking]).
     */
    fun select(candidates: List<FeedbackCandidate>, nowMs: Long, nearTurn: Boolean, speaking: Boolean = false): FeedbackCandidate? {
        if (nearTurn) return null
        var chosen: FeedbackCandidate? = null
        for (c in candidates) {
            if ((chosen == null || c.type.priority < chosen.type.priority) && isAllowed(c.type, nowMs, speaking)) chosen = c
        }
        if (chosen == null) return null
        if (chosen.type.isGuidance) {
            guidanceCount++
            return chosen
        }
        lastSpokenAtMs = nowMs
        if (chosen.type == NAG) lastNagAtMs = nowMs else lastNonNagSpokenAtMs = nowMs
        lastSpokenByType[chosen.type] = nowMs
        countByType[chosen.type] = (countByType[chosen.type] ?: 0) + 1
        spokenCount++
        return chosen
    }

    private fun isAllowed(type: FeedbackType, nowMs: Long, speaking: Boolean): Boolean {
        if (type.priority == URGENT_PRIORITY) return true
        if (type == FeedbackType.TURN_GUIDANCE) return true
        if (type == FeedbackType.ROUTE_GUIDANCE) return !speaking
        if (speaking) return false
        if (spokenCount >= config.maxMessagesPerDrive) return false
        val ownCap = perTypeCap(type)
        if (ownCap != null && (countByType[type] ?: 0) >= ownCap) return false
        // 깜빡이 안내는 회전 단위: 최소 간격·숨 고르기·쿨다운이 없다.
        if (type == NAG) return true
        if (since(lastNagAtMs, nowMs) < config.afterNagBreathMs) return false
        val gapFrom = if (type.priority < NAG.priority) lastNonNagSpokenAtMs else lastSpokenAtMs
        if (since(gapFrom, nowMs) < config.minGapMs) return false
        // 전용 상한이 있는 타입은 규칙이 한 번씩만 내므로 같은 타입 쿨다운이 없다.
        return ownCap != null || since(lastSpokenByType[type], nowMs) >= config.sameTypeCooldownMs
    }

    /** 같은 타입 쿨다운 대신 쓰는 타입 전용 상한. 없으면 null. */
    private fun perTypeCap(type: FeedbackType): Int? = when (type) {
        FeedbackType.TURN_SIGNAL_MISSING -> config.maxTurnSignalNagsPerDrive
        FeedbackType.KNOWN_SPOT_PREVIEW -> config.maxKnownSpotPreviewsPerDrive
        else -> null
    }

    private fun since(atMs: Long?, nowMs: Long): Long = if (atMs == null) Long.MAX_VALUE else nowMs - atMs

    private companion object {
        const val URGENT_PRIORITY = 1
        val NAG = FeedbackType.TURN_SIGNAL_MISSING
    }
}
