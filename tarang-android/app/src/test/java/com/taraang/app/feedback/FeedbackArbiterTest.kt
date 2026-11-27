package com.taraang.app.feedback

import com.taraang.app.domain.model.FeedbackType
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class FeedbackArbiterTest {

    private val config = FeedbackConfig()
    private val arbiter = FeedbackArbiter(config)

    private fun c(type: FeedbackType) = FeedbackCandidate(type, type.name)

    @Test
    fun `highest priority wins when several fire together`() {
        val chosen = arbiter.select(listOf(c(FeedbackType.SKILL_PREVIEW), c(FeedbackType.SPEED_LIMIT_SUSTAINED)), 0, nearTurn = false)
        assertEquals(FeedbackType.SPEED_LIMIT_SUSTAINED, chosen?.type)
    }

    @Test
    fun `min gap blocks non urgent messages`() {
        arbiter.select(listOf(c(FeedbackType.SKILL_PREVIEW)), 0, false)
        assertNull(arbiter.select(listOf(c(FeedbackType.SPEED_LIMIT_SUSTAINED)), config.minGapMs - 1, false))
        assertEquals(FeedbackType.SPEED_LIMIT_SUSTAINED, arbiter.select(listOf(c(FeedbackType.SPEED_LIMIT_SUSTAINED)), config.minGapMs, false)?.type)
    }

    @Test
    fun `new warning ignores gap, cooldown and cap`() {
        arbiter.select(listOf(c(FeedbackType.SKILL_PREVIEW)), 0, false)
        assertEquals(FeedbackType.NEW_WARNING, arbiter.select(listOf(c(FeedbackType.NEW_WARNING)), 1_000, false)?.type)
        assertEquals(FeedbackType.NEW_WARNING, arbiter.select(listOf(c(FeedbackType.NEW_WARNING)), 2_000, false)?.type)
    }

    @Test
    fun `same type cooldown lets a different type through`() {
        arbiter.select(listOf(c(FeedbackType.SPEED_LIMIT_SUSTAINED)), 0, false)
        val t = config.minGapMs + 1
        val chosen = arbiter.select(listOf(c(FeedbackType.SPEED_LIMIT_SUSTAINED), c(FeedbackType.SKILL_PREVIEW)), t, false)
        assertEquals(FeedbackType.SKILL_PREVIEW, chosen?.type)
        assertNull(arbiter.select(listOf(c(FeedbackType.SPEED_LIMIT_SUSTAINED)), config.sameTypeCooldownMs - 1, false))
        assertEquals(
            FeedbackType.SPEED_LIMIT_SUSTAINED,
            arbiter.select(listOf(c(FeedbackType.SPEED_LIMIT_SUSTAINED)), config.sameTypeCooldownMs + config.minGapMs, false)?.type,
        )
    }

    @Test
    fun `silent near a turn even for warnings`() {
        assertNull(arbiter.select(listOf(c(FeedbackType.NEW_WARNING)), 0, nearTurn = true))
    }

    @Test
    fun `turn signal nag is judged per turn, not by min gap or same type cooldown`() {
        // 예고 직후라도, 앞 회전 안내 직후라도 새 회전의 깜빡이 안내는 나간다(규칙이 회전당 한 번만 낸다).
        arbiter.select(listOf(c(FeedbackType.SKILL_PREVIEW)), 0, false)
        assertEquals(FeedbackType.TURN_SIGNAL_MISSING, arbiter.select(listOf(c(FeedbackType.TURN_SIGNAL_MISSING)), 5_000, false)?.type)
        assertEquals(FeedbackType.TURN_SIGNAL_MISSING, arbiter.select(listOf(c(FeedbackType.TURN_SIGNAL_MISSING)), 10_000, false)?.type)
        // 회전 중 침묵은 그대로다.
        assertNull(arbiter.select(listOf(c(FeedbackType.TURN_SIGNAL_MISSING)), 11_000, nearTurn = true))
    }

    @Test
    fun `a turn signal nag does not open the gate for lower priority messages`() {
        arbiter.select(listOf(c(FeedbackType.TURN_SIGNAL_MISSING)), 0, false)
        val lower = listOf(FeedbackType.SKILL_PREVIEW, FeedbackType.HARD_BRAKE_REPEAT)
        lower.forEach { assertNull("$it", arbiter.select(listOf(c(it)), config.minGapMs - 1, false)) }
        // 깜빡이 안내가 섞여 나와도 다른 후보는 마지막 발화 기준 최소 간격을 지킨다.
        assertEquals(FeedbackType.TURN_SIGNAL_MISSING, arbiter.select(listOf(c(FeedbackType.SKILL_PREVIEW), c(FeedbackType.TURN_SIGNAL_MISSING)), 15_000, false)?.type)
        assertNull(arbiter.select(listOf(c(FeedbackType.SKILL_PREVIEW)), 15_000 + config.minGapMs - 1, false))
        assertEquals(FeedbackType.SKILL_PREVIEW, arbiter.select(listOf(c(FeedbackType.SKILL_PREVIEW)), 15_000 + config.minGapMs, false)?.type)
    }

    @Test
    fun `turn signal nags do not hold back higher priority messages`() {
        // 리뷰 H: 20초 안쪽 간격으로 이어지는 깜빡이 안내가 보호구역 과속(2)·과속(3)의 최소 간격을 계속 다시 시작하면 안 된다.
        val higher = listOf(FeedbackType.SCHOOL_ZONE_SPEED, FeedbackType.SPEED_LIMIT_SUSTAINED)
        higher.forEach { type ->
            val a = FeedbackArbiter(config)
            a.select(listOf(c(FeedbackType.TURN_SIGNAL_MISSING)), 0, false)
            // 깜빡이 직후 곧바로 붙지는 않는다(숨 고르기).
            assertNull("$type", a.select(listOf(c(type)), config.afterNagBreathMs - 1, false))
            assertEquals("$type", type, a.select(listOf(c(type)), config.afterNagBreathMs, false)?.type)
        }
        // 같은 틱에 둘 다 후보면 높은 우선순위가 먼저다.
        val a = FeedbackArbiter(config)
        a.select(listOf(c(FeedbackType.TURN_SIGNAL_MISSING)), 0, false)
        val chosen = a.select(listOf(c(FeedbackType.TURN_SIGNAL_MISSING), c(FeedbackType.SCHOOL_ZONE_SPEED)), 13_500, false)
        assertEquals(FeedbackType.SCHOOL_ZONE_SPEED, chosen?.type)
    }

    @Test
    fun `higher priority messages still keep the min gap among themselves`() {
        arbiter.select(listOf(c(FeedbackType.SCHOOL_ZONE_SPEED)), 0, false)
        arbiter.select(listOf(c(FeedbackType.TURN_SIGNAL_MISSING)), 5_000, false)
        assertNull(arbiter.select(listOf(c(FeedbackType.SPEED_LIMIT_SUSTAINED)), config.minGapMs - 1, false))
        assertEquals(FeedbackType.SPEED_LIMIT_SUSTAINED, arbiter.select(listOf(c(FeedbackType.SPEED_LIMIT_SUSTAINED)), config.minGapMs, false)?.type)
    }

    @Test
    fun `turn signal nags have their own budget and leave room under the per drive cap`() {
        var t = 0L
        repeat(config.maxTurnSignalNagsPerDrive) {
            assertEquals(FeedbackType.TURN_SIGNAL_MISSING, arbiter.select(listOf(c(FeedbackType.TURN_SIGNAL_MISSING)), t, false)?.type)
            t += 10_000
        }
        assertNull(arbiter.select(listOf(c(FeedbackType.TURN_SIGNAL_MISSING)), t, false))
        assertTrue(config.maxTurnSignalNagsPerDrive < config.maxMessagesPerDrive)
        assertEquals(FeedbackType.SCHOOL_ZONE_SPEED, arbiter.select(listOf(c(FeedbackType.SCHOOL_ZONE_SPEED)), t, false)?.type)
        assertEquals(FeedbackType.NEW_WARNING, arbiter.select(listOf(c(FeedbackType.NEW_WARNING)), t, false)?.type)
    }

    @Test
    fun `a nag right after a priority 2 message waits until the speaker is done and is not recorded meanwhile`() {
        // 리뷰 M(3차): 우선순위 2 문장 바로 다음 틱에 깜빡이 안내가 골라져 알림음이 앞 문장 위에 겹치고 문장은 대기열 뒤로 밀렸다.
        assertEquals(FeedbackType.SCHOOL_ZONE_SPEED, arbiter.select(listOf(c(FeedbackType.SCHOOL_ZONE_SPEED)), 0, false)?.type)
        assertNull(arbiter.select(listOf(c(FeedbackType.TURN_SIGNAL_MISSING)), 250, nearTurn = false, speaking = true))
        assertEquals(1, arbiter.spokenCount)
        assertEquals(FeedbackType.TURN_SIGNAL_MISSING, arbiter.select(listOf(c(FeedbackType.TURN_SIGNAL_MISSING)), 2_500, nearTurn = false, speaking = false)?.type)
    }

    @Test
    fun `a new warning still goes out while the speaker is talking`() {
        arbiter.select(listOf(c(FeedbackType.SKILL_PREVIEW)), 0, false)
        assertEquals(FeedbackType.NEW_WARNING, arbiter.select(listOf(c(FeedbackType.NEW_WARNING), c(FeedbackType.TURN_SIGNAL_MISSING)), 250, false, speaking = true)?.type)
    }

    @Test
    fun `known spot previews skip the same type cooldown but keep the min gap and their own cap`() {
        var t = 0L
        repeat(config.maxKnownSpotPreviewsPerDrive) {
            assertEquals(FeedbackType.KNOWN_SPOT_PREVIEW, arbiter.select(listOf(c(FeedbackType.KNOWN_SPOT_PREVIEW)), t, false)?.type)
            assertNull(arbiter.select(listOf(c(FeedbackType.KNOWN_SPOT_PREVIEW)), t + config.minGapMs - 1, false))
            t += config.minGapMs
        }
        assertNull(arbiter.select(listOf(c(FeedbackType.KNOWN_SPOT_PREVIEW)), t, false))
        assertTrue(config.maxKnownSpotPreviewsPerDrive < config.maxMessagesPerDrive)
        assertEquals(FeedbackType.SKILL_PREVIEW, arbiter.select(listOf(c(FeedbackType.SKILL_PREVIEW)), t, false)?.type)
    }

    @Test
    fun `known spot previews wait out the breath after a nag`() {
        arbiter.select(listOf(c(FeedbackType.TURN_SIGNAL_MISSING)), 0, false)
        assertNull(arbiter.select(listOf(c(FeedbackType.KNOWN_SPOT_PREVIEW)), config.minGapMs - 1, false))
        assertEquals(FeedbackType.KNOWN_SPOT_PREVIEW, arbiter.select(listOf(c(FeedbackType.KNOWN_SPOT_PREVIEW)), config.minGapMs, false)?.type)
    }

    @Test
    fun `at the same priority the earlier candidate wins`() {
        val a = FeedbackArbiter(config)
        assertEquals(FeedbackType.KNOWN_SPOT_PREVIEW, a.select(listOf(c(FeedbackType.KNOWN_SPOT_PREVIEW), c(FeedbackType.SKILL_PREVIEW)), 0, false)?.type)
        val b = FeedbackArbiter(config)
        assertEquals(FeedbackType.SKILL_PREVIEW, b.select(listOf(c(FeedbackType.SKILL_PREVIEW), c(FeedbackType.KNOWN_SPOT_PREVIEW)), 0, false)?.type)
    }

    @Test
    fun `cap per drive stops non urgent messages`() {
        val types = FeedbackType.entries.filter { it.priority > 1 && !it.isGuidance } // 길 안내는 상한에 들지 않는다(별개 계열)
        var t = 0L
        repeat(config.maxMessagesPerDrive) { i ->
            assertEquals(types[i % types.size], arbiter.select(listOf(c(types[i % types.size])), t, false)?.type)
            t += config.sameTypeCooldownMs
        }
        assertNull(arbiter.select(listOf(c(FeedbackType.SKILL_PREVIEW)), t, false))
        assertEquals(FeedbackType.NEW_WARNING, arbiter.select(listOf(c(FeedbackType.NEW_WARNING)), t, false)?.type)
    }
}
