package com.taraang.app.feedback

import com.taraang.app.domain.model.CourseMemory
import com.taraang.app.domain.model.HardSpot
import com.taraang.app.domain.model.PastMistake
import com.taraang.app.domain.model.PastMistakeKind
import com.taraang.app.domain.model.Skill
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class KnownSpotsTest {

    private val config = FeedbackConfig()
    private val course = testCourse(listOf(maneuver(0, Skill.RIGHT_TURN, 200.0), maneuver(1, Skill.LEFT_TURN_SIGNALIZED, 600.0), maneuver(2, Skill.U_TURN, 1_200.0)))
    private val path = CoursePath(course.path)

    private fun build(memory: CourseMemory) = KnownSpots.build(course, path, memory, config)

    @Test
    fun `maneuver index wins over the recorded position`() {
        // 기록 위치가 코스에서 500m 떨어져 있어도 회전 지점 번호가 있으면 그 지점이다.
        val built = build(CourseMemory(emptyList(), listOf(PastMistake(PastMistakeKind.SIGNAL_MISSED, START.north(600.0).east(500.0), 1))))
        val spot = built.spots.single()
        assertEquals(600.0, spot.alongM, 0.5)
        assertEquals(KnownSpotKind.PAST_SIGNAL_MISS, spot.kind)
        assertEquals(1, spot.maneuver?.index)
        assertEquals(setOf(1), built.claimedManeuverIndices)
    }

    @Test
    fun `positions farther than 40m from the course line are dropped`() {
        val near = HardSpot("a", START.north(900.0).east(35.0), "시장 앞")
        val far = HardSpot("b", START.north(1_500.0).east(45.0), "먼 곳")
        val built = build(CourseMemory(listOf(near, far), listOf(PastMistake(PastMistakeKind.HARD_BRAKE, START.north(2_000.0).east(60.0), null))))
        val spot = built.spots.single()
        assertEquals(900.0, spot.alongM, 2.0) // 선 투영은 평면 근사, 누적 거리는 대권 거리라 1m 남짓 차이 난다
        assertEquals("시장 앞", spot.label)
        assertNull(spot.maneuver)
    }

    @Test
    fun `spots within 30m merge and keep the stronger kind`() {
        val built = build(
            CourseMemory(
                listOf(HardSpot("a", START.north(620.0), "좁은 길")),
                listOf(
                    PastMistake(PastMistakeKind.FELT_TENSE, null, 1), // 600m
                    PastMistake(PastMistakeKind.SIGNAL_MISSED, null, 1),
                    PastMistake(PastMistakeKind.HARD_BRAKE, START.north(660.0), null), // 60m 앞이라 따로
                ),
            ),
        )
        assertEquals(2, built.spots.size)
        val (first, second) = built.spots
        assertEquals(KnownSpotKind.USER_MARKED, first.kind)
        assertEquals("좁은 길", first.label)
        assertEquals(1, first.maneuver?.index) // 합친 지점의 회전을 물려받는다
        assertEquals(KnownSpotKind.PAST_HARD_BRAKE, second.kind)
        assertEquals(listOf(0, 1), built.spots.map { it.id })
        assertEquals(setOf(1), built.claimedManeuverIndices)
    }

    @Test
    fun `a spot without a maneuver claims a practice turn right next to it`() {
        val built = build(CourseMemory(listOf(HardSpot("a", START.north(1_210.0), "유턴 자리")), emptyList()))
        assertEquals(2, built.spots.single().maneuver?.index)
        assertEquals(setOf(2), built.claimedManeuverIndices)
    }

    @Test
    fun `feelings resolve by maneuver index and unknown indices are dropped`() {
        val built = build(CourseMemory(emptyList(), listOf(PastMistake(PastMistakeKind.FELT_MISTAKE, null, 2), PastMistake(PastMistakeKind.FELT_TENSE, null, 99))))
        val spot = built.spots.single()
        assertEquals(KnownSpotKind.PAST_MISTAKE, spot.kind)
        assertEquals(1_200.0, spot.alongM, 0.5)
    }

    @Test
    fun `empty memory builds nothing`() {
        assertEquals(KnownSpots.EMPTY, build(CourseMemory.EMPTY))
    }

    @Test
    fun `tracker skips spots whose window has passed and never goes back`() {
        val spots = listOf(KnownSpot(0, 100.0, KnownSpotKind.USER_MARKED, "a", null), KnownSpot(1, 400.0, KnownSpotKind.PAST_TENSE, null, null))
        val tracker = KnownSpotTracker(spots, config)
        assertNull(tracker.update(null))
        assertEquals(0, tracker.update(0.0)?.spot?.id)
        // 첫 지점 50m 안: 포기하고 다음 지점
        val next = tracker.update(60.0)
        assertEquals(1, next?.spot?.id)
        assertEquals(340.0, next!!.distanceM, 1e-9)
        assertEquals(1, tracker.update(10.0)?.spot?.id)
        assertNull(tracker.update(360.0))
    }

    @Test
    fun `spoken label drops control characters and is cut to 30 characters`() {
        assertEquals("시장앞", FeedbackMessages.cleanLabel("시장\u0000앞\n"))
        assertEquals(30, FeedbackMessages.cleanLabel("가".repeat(40))!!.length)
        assertNull(FeedbackMessages.cleanLabel(" \u0007 "))
        assertEquals("곧 표시해 두신 지점이에요. 천천히 살피세요.", FeedbackMessages.knownSpot(KnownSpotKind.USER_MARKED, null, "​"))
        assertTrue(FeedbackMessages.knownSpot(KnownSpotKind.PAST_SIGNAL_MISS, maneuver(1, Skill.LEFT_TURN_SIGNALIZED, 0.0), null).startsWith("곧 지난번 깜빡이를 놓친 신호 좌회전 구간이에요."))
        assertEquals("곧 지난번 긴장됐던 곳이에요. 천천히요.", FeedbackMessages.knownSpot(KnownSpotKind.PAST_TENSE, null, null))
    }
}
