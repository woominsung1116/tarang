package com.taraang.app.ui.drive

import com.taraang.app.domain.model.FeedbackMessage
import com.taraang.app.domain.model.FeedbackType
import com.taraang.app.domain.repository.LiveDriveState
import com.taraang.app.domain.signal.WarningType
import com.taraang.app.ui.MainDispatcherRule
import com.taraang.app.ui.ScriptedDriveController
import com.taraang.app.ui.TestContainer
import com.taraang.app.ui.preview.PreviewData
import kotlinx.coroutines.flow.MutableStateFlow
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import kotlinx.coroutines.launch
import org.junit.Test

class DriveViewModelTest {
    @get:Rule val main = MainDispatcherRule()

    private val controller = ScriptedDriveController(live = MutableStateFlow(LiveDriveState(session = PreviewData.session.copy(endedAtMs = null))))
    // 규칙(MainDispatcherRule)이 Main을 바꾼 뒤에 만든다.
    private val vm by lazy { DriveViewModel(TestContainer(driveController = controller)) }

    private fun emit(type: FeedbackType, text: String, at: Long, warnings: Set<WarningType>) {
        controller.live.value = controller.live.value.copy(lastFeedback = FeedbackMessage(type, text, at), newWarnings = warnings)
    }

    @Test
    fun `an active new warning owns the message slot until it turns off`() {
        vm.state.value
        emit(FeedbackType.NEW_WARNING, "타이어 공기압 경고가 켜졌어요.", 1, setOf(WarningType.TIRE_PRESSURE))
        assertEquals("타이어 공기압 경고가 켜졌어요.", vm.state.value.message)
        assertTrue(vm.state.value.messageIsWarning)

        // 경고가 켜진 동안 들어온 코칭은 음성으로만 나가고 화면은 경고를 유지한다.
        emit(FeedbackType.SKILL_PREVIEW, "곧 좌회전이에요.", 2, setOf(WarningType.TIRE_PRESSURE))
        assertEquals("타이어 공기압 경고가 켜졌어요.", vm.state.value.message)

        // 경고가 꺼지면 내린다.
        controller.live.value = controller.live.value.copy(newWarnings = emptySet())
        assertFalse(vm.state.value.messageIsWarning)
        assertEquals("곧 좌회전이에요.", vm.state.value.message)
    }

    @Test
    fun `before joining the course the start notice fills the empty slot, below warnings and feedback`() {
        controller.live.value = controller.live.value.copy(farFromStartM = 374_049.0, naviUnconfirmed = true)
        assertEquals(StartNotice.FarFromStart(374_000), vm.state.value.startNotice) // 거리가 먼저
        assertEquals(null, vm.state.value.message)

        controller.live.value = controller.live.value.copy(farFromStartM = null)
        assertEquals(StartNotice.NaviUnconfirmed, vm.state.value.startNotice)

        emit(FeedbackType.NEW_WARNING, "엔진 경고가 켜졌어요.", 1, setOf(WarningType.ENGINE))
        assertEquals("엔진 경고가 켜졌어요.", vm.state.value.message) // 화면은 message를 먼저 그린다

        controller.live.value = controller.live.value.copy(joinedCourse = true)
        assertEquals(null, vm.state.value.startNotice)
    }

    @Test
    fun `a warning that is already off when spoken is not shown`() {
        vm.state.value
        emit(FeedbackType.NEW_WARNING, "엔진 경고가 켜졌어요.", 1, emptySet())
        assertFalse(vm.state.value.messageIsWarning)
    }

    @Test
    fun `the map pose follows position, heading and progress without touching the screen state`() {
        val vmState = vm.state.value
        val job = kotlinx.coroutines.CoroutineScope(main.dispatcher).launch { vm.mapPose.collect {} }
        val p = com.taraang.app.core.LatLng(35.231, 129.084)
        controller.live.value = controller.live.value.copy(
            navi = controller.live.value.navi.copy(position = p, headingDeg = 90.0),
            progressAlongM = 120.0,
        )
        assertEquals(MapPose(p, 90.0, 120.0), vm.mapPose.value)
        assertEquals(vmState, vm.state.value)
        job.cancel()
    }

    @Test
    fun `the session's course is loaded for the map, and an unknown course means no map`() {
        assertEquals(PreviewData.course.id, vm.mapCourse.value?.id)
        val other = DriveViewModel(
            TestContainer(
                driveController = ScriptedDriveController(
                    live = MutableStateFlow(LiveDriveState(session = PreviewData.session.copy(courseId = "nope", endedAtMs = null))),
                ),
            ),
        )
        assertEquals(null, other.mapCourse.value)
    }

    @Test
    fun `the earcon-only notice shows only when no voice engine works`() {
        val voice = MutableStateFlow(com.taraang.app.domain.model.VoiceOutput.PLEOS_TTS)
        val v = DriveViewModel(TestContainer(driveController = controller, voiceOutput = voice))
        assertFalse(v.earconOnly.value)
        voice.value = com.taraang.app.domain.model.VoiceOutput.EARCON_ONLY
        assertTrue(v.earconOnly.value)
        voice.value = com.taraang.app.domain.model.VoiceOutput.ANDROID_TTS
        assertFalse(v.earconOnly.value)
    }

    private fun turn(kind: com.taraang.app.domain.signal.TurnKind, m: Double) {
        controller.live.value = controller.live.value.copy(
            navi = controller.live.value.navi.copy(nextTurn = com.taraang.app.domain.signal.NextTurn(kind, m)),
        )
    }

    @Test
    fun `a far turn shows a straight arrow with the turn on a small line, a near one shows the turn`() {
        val right = com.taraang.app.domain.signal.TurnKind.RIGHT
        val straight = com.taraang.app.domain.signal.TurnKind.STRAIGHT
        turn(right, 970.0)
        assertEquals(straight, vm.state.value.bigTurnKind)
        assertEquals(right, vm.state.value.thenTurnKind)
        assertEquals(970, vm.state.value.turnDistanceM)

        turn(right, 290.0)
        assertEquals(right, vm.state.value.bigTurnKind)
        assertEquals(null, vm.state.value.thenTurnKind)
    }

    @Test
    fun `once near, the turn arrow stays until that turn is passed, then the next far turn is straight again`() {
        val left = com.taraang.app.domain.signal.TurnKind.LEFT
        val right = com.taraang.app.domain.signal.TurnKind.RIGHT
        turn(left, 295.0)
        assertEquals(left, vm.state.value.bigTurnKind)
        turn(left, 310.0) // 기준 근처 흔들림: 깜빡이지 않는다
        assertEquals(left, vm.state.value.bigTurnKind)
        turn(right, 600.0) // 지나고 다음 회전
        assertEquals(com.taraang.app.domain.signal.TurnKind.STRAIGHT, vm.state.value.bigTurnKind)
        assertEquals(right, vm.state.value.thenTurnKind)
        turn(right, 40.0)
        turn(right, 500.0) // 같은 종류의 다음 회전: 거리가 크게 늘면 새 회전
        assertEquals(com.taraang.app.domain.signal.TurnKind.STRAIGHT, vm.state.value.bigTurnKind)
    }

    @Test
    fun `straight, unknown and arrival follow the same grammar`() {
        turn(com.taraang.app.domain.signal.TurnKind.STRAIGHT, 900.0)
        assertEquals(com.taraang.app.domain.signal.TurnKind.STRAIGHT, vm.state.value.bigTurnKind)
        assertEquals(null, vm.state.value.thenTurnKind)
        turn(com.taraang.app.domain.signal.TurnKind.ARRIVE, 800.0)
        assertEquals(com.taraang.app.domain.signal.TurnKind.STRAIGHT, vm.state.value.bigTurnKind)
        assertEquals(com.taraang.app.domain.signal.TurnKind.ARRIVE, vm.state.value.thenTurnKind)
        turn(com.taraang.app.domain.signal.TurnKind.OTHER, 800.0)
        assertEquals(com.taraang.app.domain.signal.TurnKind.OTHER, vm.state.value.bigTurnKind)
        assertEquals(null, vm.state.value.thenTurnKind)
        controller.live.value = controller.live.value.copy(navi = controller.live.value.navi.copy(nextTurn = null))
        assertEquals(null, vm.state.value.bigTurnKind)
        assertEquals(null, vm.state.value.thenTurnKind)
    }
}
