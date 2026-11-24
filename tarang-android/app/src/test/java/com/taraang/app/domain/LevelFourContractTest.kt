package com.taraang.app.domain

import com.taraang.app.domain.model.CourseMemory
import com.taraang.app.domain.model.DriveEvent
import com.taraang.app.domain.model.DriveEventType
import com.taraang.app.domain.model.Feeling
import com.taraang.app.domain.model.FeedbackSettings
import com.taraang.app.domain.model.FeedbackType
import com.taraang.app.domain.model.GoalRoute
import com.taraang.app.domain.model.GoalStage
import com.taraang.app.domain.model.PastMistake
import com.taraang.app.domain.model.PastMistakeKind
import com.taraang.app.domain.model.SegmentFeeling
import com.taraang.app.domain.model.stage
import com.taraang.app.domain.model.usesCourseMemory
import com.taraang.app.feedback.START
import com.taraang.app.feedback.north
import com.taraang.app.feedback.testCourse
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** 4단계(내 길) 계약: 도메인 타입의 규칙(ARCHITECTURE.md 4.1·5·6장). */
class LevelFourContractTest {

    private fun event(type: DriveEventType, hasPosition: Boolean = true, index: Int? = 2) =
        DriveEvent("s", type, 0, if (hasPosition) START.north(300.0) else null, index, "")

    @Test
    fun `only missed signals and hard brakes become past mistakes`() {
        assertEquals(PastMistake(PastMistakeKind.SIGNAL_MISSED, START.north(300.0), 2), PastMistake.from(event(DriveEventType.TURN_SIGNAL_MISSED)))
        assertEquals(PastMistake(PastMistakeKind.HARD_BRAKE, START.north(300.0), 2), PastMistake.from(event(DriveEventType.HARD_BRAKE)))
        val others = DriveEventType.entries - setOf(DriveEventType.TURN_SIGNAL_MISSED, DriveEventType.HARD_BRAKE)
        others.forEach { assertNull(it.name, PastMistake.from(event(it))) }
    }

    @Test
    fun `a past mistake needs a position or a maneuver number`() {
        assertEquals(PastMistake(PastMistakeKind.HARD_BRAKE, START.north(300.0), null), PastMistake.from(event(DriveEventType.HARD_BRAKE, index = null)))
        assertEquals(PastMistake(PastMistakeKind.SIGNAL_MISSED, null, 0), PastMistake.from(event(DriveEventType.TURN_SIGNAL_MISSED, hasPosition = false, index = 0)))
        assertNull(PastMistake.from(event(DriveEventType.HARD_BRAKE, hasPosition = false, index = null)))
        // 음수 번호는 번호로 쓰지 않는다. 위치가 있으면 위치로만 남는다.
        assertEquals(PastMistake(PastMistakeKind.HARD_BRAKE, START.north(300.0), null), PastMistake.from(event(DriveEventType.HARD_BRAKE, index = -1)))
        assertNull(PastMistake.from(event(DriveEventType.HARD_BRAKE, hasPosition = false, index = -1)))
    }

    @Test
    fun `mistake and tense feelings become past mistakes by maneuver number`() {
        assertEquals(PastMistake(PastMistakeKind.FELT_MISTAKE, null, 3), PastMistake.from(SegmentFeeling("s", 3, Feeling.MISTAKE)))
        assertEquals(PastMistake(PastMistakeKind.FELT_TENSE, null, 0), PastMistake.from(SegmentFeeling("s", 0, Feeling.TENSE)))
        assertNull(PastMistake.from(SegmentFeeling("s", 3, Feeling.OK)))
        assertNull(PastMistake.from(SegmentFeeling("s", -1, Feeling.MISTAKE)))
    }

    @Test
    fun `goal stage is no goal, needs course, or ready`() {
        val goal = GoalRoute("g", "회사", START, START.north(2_000.0), emptyMap(), emptyList(), 0)
        val course = testCourse().copy(id = "L4-G-x", level = 4, destination = goal.destination)
        assertEquals(GoalStage.NoGoal, (null as GoalRoute?).stage())
        assertEquals(GoalStage.NeedsCourse(goal), goal.stage())
        assertEquals(GoalStage.Ready(goal.copy(course = course), course), goal.copy(course = course).stage())
    }

    @Test
    fun `round trip courses default their destination to the origin, and only level 4 uses course memory`() {
        val loop = testCourse()
        assertEquals(loop.origin, loop.destination)
        assertFalse(loop.usesCourseMemory())
        (1..3).forEach { assertFalse(loop.copy(level = it).usesCourseMemory()) }
        assertTrue(loop.copy(level = 4).usesCourseMemory())
        assertEquals(CourseMemory(emptyList(), emptyList()), CourseMemory.EMPTY)
    }

    @Test
    fun `known spot preview shares the skill preview priority, comes first, and is on by default`() {
        assertEquals(FeedbackType.SKILL_PREVIEW.priority, FeedbackType.KNOWN_SPOT_PREVIEW.priority)
        assertTrue(FeedbackType.KNOWN_SPOT_PREVIEW.ordinal < FeedbackType.SKILL_PREVIEW.ordinal)
        assertTrue(FeedbackType.KNOWN_SPOT_PREVIEW.userToggleable)
        assertTrue(FeedbackSettings().isEnabled(FeedbackType.KNOWN_SPOT_PREVIEW))
    }
}
