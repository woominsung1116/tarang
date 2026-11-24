package com.taraang.app.ui.course

import com.taraang.app.domain.model.PastMistake
import com.taraang.app.domain.model.PastMistakeKind
import com.taraang.app.domain.model.Skill
import com.taraang.app.ui.preview.PreviewData
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class PreDriveTipTest {
    private val course = PreviewData.course
    private fun m(kind: PastMistakeKind) = PastMistake(kind, null, 0)

    @Test
    fun `missed signals come first, then hard brakes, then felt segments`() {
        val all = listOf(m(PastMistakeKind.HARD_BRAKE), m(PastMistakeKind.SIGNAL_MISSED), m(PastMistakeKind.SIGNAL_MISSED), m(PastMistakeKind.FELT_TENSE))
        assertEquals(PreDriveTip.MissedSignals(2), PreDriveTip.of(all, course))
        assertEquals(PreDriveTip.HardBrakes(1), PreDriveTip.of(listOf(m(PastMistakeKind.HARD_BRAKE), m(PastMistakeKind.FELT_MISTAKE)), course))
        assertEquals(PreDriveTip.FeltHard(2), PreDriveTip.of(listOf(m(PastMistakeKind.FELT_MISTAKE), m(PastMistakeKind.FELT_TENSE)), course))
    }

    @Test
    fun `without records it names the most practised skill, and nothing when the course has none`() {
        // PreviewData.course: 신호 좌회전 2, 우회전 1, 어린이보호구역 1
        assertEquals(PreDriveTip.Practice(Skill.LEFT_TURN_SIGNALIZED), PreDriveTip.of(emptyList(), course))
        assertNull(PreDriveTip.of(emptyList(), course.copy(skillCounts = emptyMap())))
    }
}
