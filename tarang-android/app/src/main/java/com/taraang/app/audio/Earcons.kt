package com.taraang.app.audio

import com.taraang.app.domain.model.FeedbackType
import kotlin.math.PI
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sin

/** 알림음 한 마디. [hz]가 0이면 쉼. */
data class ToneSegment(val hz: Int, val ms: Int)

/** 코드로 합성하는 알림음(파일 없음). [level]은 최대 진폭 대비 크기(0..1). */
data class Earcon(val segments: List<ToneSegment>, val level: Float, val harmonics: Boolean = false) {
    val durationMs: Long get() = segments.sumOf { it.ms }.toLong()
}

/**
 * 타입별 알림음(단일 출처). 타입마다 다른 소리로, 익숙해지면 소리만 듣고도 무슨 피드백인지 알게 한다.
 * 두 음성 경로(Pleos TTS, 대체 안드로이드 TTS)가 같은 소리([ToneEarconPlayer])와 같은 길이([leadMs])를 쓴다. 순수 Kotlin.
 */
object Earcons {
    /** 기본 알림음 길이. 길 안내처럼 알림음이 없는 타입도 문장 앞에 이만큼 둔다(지금 타이밍 유지). */
    const val DEFAULT_MS = 250L

    /**
     * 깜빡이 경고음: 높은 3연타, 배음을 더해 또렷하게. 총 470ms(문장 시작이 기본보다 220ms 늦다).
     * 임박 안내가 깜빡이를 말했는데도 안 켰을 때만 낸다([com.taraang.app.domain.model.FeedbackMessage.alert]).
     */
    val TURN_SIGNAL_ALERT = Earcon(
        listOf(ToneSegment(1_400, 110), ToneSegment(0, 70), ToneSegment(1_400, 110), ToneSegment(0, 70), ToneSegment(1_400, 110)),
        level = 0.9f,
        harmonics = true,
    )

    /** 깜빡이를 처음 말할 때(임박 안내가 깜빡이 말을 줄인 회전): 경고가 아니라 낮은 한 음. 길이는 기본과 같다. */
    private val TURN_SIGNAL_FIRST = Earcon(listOf(ToneSegment(587, DEFAULT_MS.toInt())), 0.6f)

    /**
     * 길 안내는 알림음 없이 말한다(내비 안내처럼 자주 나오므로). null이면 알림음을 내지 않는다.
     * [alert]는 [com.taraang.app.domain.model.FeedbackMessage.alert]. 깜빡이 안내만 소리가 달라진다.
     */
    fun forType(type: FeedbackType, alert: Boolean = false): Earcon? = when (type) {
        FeedbackType.NEW_WARNING -> Earcon(listOf(ToneSegment(1_200, 100), ToneSegment(0, 50), ToneSegment(1_200, 100)), 0.8f)
        // 오르는 두 음: 보호구역.
        FeedbackType.SCHOOL_ZONE_AHEAD, FeedbackType.SCHOOL_ZONE_SPEED ->
            Earcon(listOf(ToneSegment(880, 120), ToneSegment(1_175, 130)), 0.7f)
        FeedbackType.SPEED_LIMIT_SUSTAINED -> Earcon(listOf(ToneSegment(660, 250)), 0.7f)
        FeedbackType.TURN_SIGNAL_MISSING -> if (alert) TURN_SIGNAL_ALERT else TURN_SIGNAL_FIRST
        // 둘 다 "곧 연습할 곳"을 알리는 예고라 같은 소리를 쓴다. 부드럽게 오르는 두 음.
        FeedbackType.KNOWN_SPOT_PREVIEW, FeedbackType.SKILL_PREVIEW ->
            Earcon(listOf(ToneSegment(523, 120), ToneSegment(784, 130)), 0.6f)
        // 짧은 4연타: 급제동.
        FeedbackType.HARD_BRAKE_REPEAT -> Earcon(
            listOf(
                ToneSegment(900, 40), ToneSegment(0, 30), ToneSegment(900, 40), ToneSegment(0, 30),
                ToneSegment(900, 40), ToneSegment(0, 30), ToneSegment(900, 40),
            ),
            0.7f,
        )
        FeedbackType.TURN_GUIDANCE, FeedbackType.ROUTE_GUIDANCE -> null
    }

    /** 이 문장 앞에 기다리는 알림음 자리 길이(실제로 내는 소리의 길이). 알림음이 없는 타입은 [DEFAULT_MS](지금 타이밍 그대로). */
    fun leadMs(type: FeedbackType, alert: Boolean = false): Long = forType(type, alert)?.durationMs ?: DEFAULT_MS

    const val SAMPLE_RATE = 24_000

    /** 마디 앞뒤를 이만큼 부드럽게 켜고 꺼 딸깍 소리를 막는다. */
    private const val RAMP_MS = 5

    /** 16비트 모노 PCM. 길이는 [Earcon.durationMs]와 같다. */
    fun pcm(earcon: Earcon, sampleRate: Int = SAMPLE_RATE): ShortArray {
        val out = ShortArray(earcon.segments.sumOf { it.ms * sampleRate / 1_000 })
        val peak = earcon.level.coerceIn(0f, 1f) * Short.MAX_VALUE
        val ramp = RAMP_MS * sampleRate / 1_000
        var at = 0
        for (seg in earcon.segments) {
            val n = seg.ms * sampleRate / 1_000
            if (seg.hz > 0) {
                for (i in 0 until n) {
                    val t = i.toDouble() / sampleRate
                    val w = 2 * PI * seg.hz * t
                    // 배음: 작은 차 스피커에서도 또렷하게(2·3배음을 조금 섞는다). 합이 1을 넘지 않게 나눈다.
                    val v = if (earcon.harmonics) (sin(w) + 0.35 * sin(2 * w) + 0.2 * sin(3 * w)) / 1.55 else sin(w)
                    val env = min(1.0, min(i, n - 1 - i).toDouble() / ramp)
                    out[at + i] = (v * env * peak).roundToInt().toShort()
                }
            }
            at += n
        }
        return out
    }
}
