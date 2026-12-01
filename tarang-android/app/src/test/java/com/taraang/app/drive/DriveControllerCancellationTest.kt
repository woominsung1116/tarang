package com.taraang.app.drive

import com.taraang.app.audio.FeedbackSpeaker
import com.taraang.app.core.AppError
import com.taraang.app.core.AppResult
import com.taraang.app.core.Clock
import com.taraang.app.core.Logger
import com.taraang.app.domain.model.DriveEvent
import com.taraang.app.domain.model.DriveEventType
import com.taraang.app.domain.model.DriveSession
import com.taraang.app.domain.model.DriveSummary
import com.taraang.app.domain.model.FeedbackMessage
import com.taraang.app.domain.model.FeedbackSettings
import com.taraang.app.domain.model.LevelProgress
import com.taraang.app.domain.model.SegmentFeeling
import com.taraang.app.domain.model.PastMistake
import com.taraang.app.domain.model.SignalMode
import com.taraang.app.domain.repository.DriveRepository
import com.taraang.app.domain.repository.SettingsRepository
import com.taraang.app.domain.signal.NaviSnapshot
import com.taraang.app.domain.signal.RouteStatus
import com.taraang.app.domain.model.GuidanceInput
import com.taraang.app.domain.repository.LiveStart
import com.taraang.app.domain.signal.SignalAvailability
import com.taraang.app.domain.signal.SignalKey
import com.taraang.app.domain.signal.SignalSource
import com.taraang.app.domain.signal.SignalStatus
import com.taraang.app.domain.signal.TurnSignalState
import com.taraang.app.domain.signal.VehicleSnapshot
import com.taraang.app.domain.signal.WarningType
import com.taraang.app.feedback.START
import com.taraang.app.feedback.east
import com.taraang.app.feedback.north
import com.taraang.app.feedback.testCourse
import com.taraang.app.vehicle.MemoryReplayAssets
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** 코드 리뷰 M1·M2(취소 중 자원 누수)와 M4(시계 분리) 회귀 테스트. */
@OptIn(ExperimentalCoroutinesApi::class)
class DriveControllerCancellationTest {

    private class Repo(val startDelayMs: Long = 0) : DriveRepository {
        val started = mutableListOf<DriveSession>()
        val finished = mutableListOf<String>()
        val interrupted = mutableListOf<Boolean>()
        val events = mutableListOf<DriveEvent>()
        override val sessions: Flow<List<DriveSession>> = flowOf(emptyList())
        override suspend fun startSession(courseId: String, mode: SignalMode): AppResult<DriveSession> {
            val s = DriveSession("sess-${started.size}", courseId, mode, 0, null, false).also { started += it }
            delay(startDelayMs) // Room insert가 커밋된 뒤 재개 전
            return AppResult.Ok(s)
        }
        override suspend fun appendEvent(event: DriveEvent): AppResult<Unit> { events += event; return AppResult.Ok(Unit) }
        override suspend fun finishSession(sessionId: String, drivenAlongCourseM: Double?, interrupted: Boolean): AppResult<DriveSession> {
            finished += sessionId
            this.interrupted += interrupted
            return AppResult.Ok(started.first { it.id == sessionId }.copy(endedAtMs = 1))
        }
        override suspend fun saveFeelings(feelings: List<SegmentFeeling>) = AppResult.Ok(Unit)
        override suspend fun summary(sessionId: String): AppResult<DriveSummary> = AppResult.Err(AppError.Storage("n/a"))
        override suspend fun eventCounts(): AppResult<Map<String, Map<DriveEventType, Int>>> = AppResult.Ok(emptyMap())
        override suspend fun lastDriveMistakes(courseId: String, mode: SignalMode): AppResult<List<PastMistake>> = AppResult.Ok(emptyList())
        override suspend fun levelProgress() = LevelProgress(1, 0, 3)
        override suspend fun closeInterruptedSessions() = 0
        override suspend fun deleteAllHistory(): AppResult<Unit> = AppResult.Ok(Unit)
    }

    private class Source : SignalSource {
        var stopped = 0
        override val mode = SignalMode.LIVE
        override val vehicle = MutableStateFlow(VehicleSnapshot(turnSignal = TurnSignalState.OFF, brakePressed = false))
        override val navi = MutableStateFlow(NaviSnapshot())
        override val availability: StateFlow<SignalAvailability> =
            MutableStateFlow(SignalAvailability(SignalKey.entries.associateWith { SignalStatus.AVAILABLE }))
        override val finished: StateFlow<Boolean> = MutableStateFlow(false)
        override suspend fun start(): AppResult<Unit> = AppResult.Ok(Unit)
        override fun stop() { stopped++ }
    }

    private val spoken = mutableListOf<FeedbackMessage>()

    private fun TestScope.controller(repo: DriveRepository, src: SignalSource, wall: Clock = Clock { testScheduler.currentTime }) = DriveControllerImpl(
        driveRepository = repo,
        settingsRepository = object : SettingsRepository {
            override val settings = MutableStateFlow(FeedbackSettings())
            override suspend fun update(transform: (FeedbackSettings) -> FeedbackSettings) {}
        },
        signalSourceFactory = { _, _, _ -> src },
        replayLogs = MemoryReplayAssets(emptyMap()),
        speaker = object : FeedbackSpeaker {
            override fun speak(message: FeedbackMessage, voiceEnabled: Boolean) { spoken += message }
            override fun release() {}
        },
        clock = wall,
        logger = Logger.Noop,
        scope = backgroundScope,
        tickClock = Clock { testScheduler.currentTime },
    )

    @Test
    fun `stop cancelled by its caller still stops the source and finishes the session`() = runTest {
        val repo = Repo()
        val src = Source()
        val c = controller(repo, src)
        c.start(testCourse(), SignalMode.LIVE, null)
        advanceTimeBy(1_000)
        val stopping = launch(start = CoroutineStart.UNDISPATCHED) { c.stop() }
        stopping.cancel()
        advanceTimeBy(1_000)
        runCurrent()
        assertEquals(DrivePhase.FINISHED, c.phase.value)
        assertEquals(1, src.stopped)
        assertEquals(listOf("sess-0"), repo.finished)
        assertEquals(listOf(false), repo.interrupted)
        assertTrue(c.start(testCourse(), SignalMode.LIVE, null) is AppResult.Ok)
    }

    @Test
    fun `start cancelled during session creation releases the source and closes the session`() = runTest {
        val repo = Repo(startDelayMs = 50)
        val src = Source()
        val c = controller(repo, src)
        val starting = launch { c.start(testCourse(), SignalMode.LIVE, null) }
        advanceTimeBy(10)
        runCurrent()
        starting.cancel()
        advanceTimeBy(1_000)
        runCurrent()
        assertEquals(DrivePhase.FAILED, c.phase.value)
        assertEquals(1, src.stopped)
        assertEquals(1, repo.started.size)
        assertEquals(listOf("sess-0"), repo.finished)
        // 실패로 닫은 주행은 중단으로 저장한다(단계 진행·"지난 주행" 비교에서 빠진다).
        assertEquals(listOf(true), repo.interrupted)
        // 다시 시작할 수 있다.
        assertTrue(c.start(testCourse(), SignalMode.LIVE, null) is AppResult.Ok)
    }

    @Test
    fun `closing the route in the navi ends the drive cleanly without recording anything after it`() = runTest {
        val repo = Repo()
        val src = Source()
        val c = controller(repo, src)
        val course = testCourse()
        c.start(course, SignalMode.LIVE, null, LiveStart(guidanceInput = GuidanceInput.NAVI, naviStarted = true))
        src.navi.value = NaviSnapshot(timestampMs = 1, position = START, route = RouteStatus.ACTIVE)
        advanceTimeBy(1_000)
        // 경로를 닫은 뒤 위치는 코스에서 한참 벗어나도 이탈로 기록하지 않는다.
        src.navi.value = NaviSnapshot(timestampMs = 2, position = START.east(500.0), route = RouteStatus.CANCELLED)
        advanceTimeBy(30_000)
        runCurrent()
        assertEquals(DrivePhase.FINISHED, c.phase.value)
        assertTrue(c.state.value.finished)
        assertEquals(listOf("sess-0"), repo.finished)
        assertEquals(listOf(false), repo.interrupted)
        assertTrue(repo.events.none { it.type == DriveEventType.OFF_COURSE })
        assertEquals(1, src.stopped)
    }

    @Test
    fun `a drive not sent to the navi ignores the navi route - cancel or arrival does not end it, the course end does`() = runTest {
        val repo = Repo()
        val src = Source()
        val c = controller(repo, src)
        c.start(testCourse(lengthM = 300.0), SignalMode.LIVE, null, LiveStart(guidanceInput = GuidanceInput.COURSE_LINE))
        // 차량 내비에 남아 있던 다른 경로가 취소·도착해도 이 주행과 무관하다. 그 경로의 다음 회전은 화면에 넘기지 않는다.
        src.navi.value = NaviSnapshot(timestampMs = 1, position = START, route = RouteStatus.ACTIVE, nextTurn = com.taraang.app.domain.signal.NextTurn(com.taraang.app.domain.signal.TurnKind.LEFT, 80.0), nextTurnAtMs = 1)
        advanceTimeBy(1_000)
        assertEquals(null, c.state.value.navi.nextTurn)
        src.navi.value = NaviSnapshot(timestampMs = 2, position = START.north(10.0), route = RouteStatus.CANCELLED)
        advanceTimeBy(1_000)
        src.navi.value = NaviSnapshot(timestampMs = 3, position = START.north(20.0), route = RouteStatus.ARRIVED)
        advanceTimeBy(1_000)
        runCurrent()
        assertEquals(DrivePhase.RUNNING, c.phase.value)
        // 코스 끝(남은 회전 없음, 끝 30m 안)에 닿으면 내비 경로 상태와 무관하게 끝난다(살아 있는 다른 경로가 ACTIVE여도).
        var m = 20.0
        while (m < 295.0) {
            m += 5.0
            src.navi.value = NaviSnapshot(timestampMs = 4 + m.toLong(), position = START.north(m), route = RouteStatus.ACTIVE)
            advanceTimeBy(500)
        }
        advanceTimeBy(1_000)
        runCurrent()
        assertEquals(DrivePhase.FINISHED, c.phase.value)
    }

    @Test
    fun `a navi that answered the route request counts as an active route until the source says otherwise`() = runTest {
        // 시작 콜백은 런처 리스너가 받아 신호 소스는 모른다(UNKNOWN). 그동안 ACTIVE로 보아 코스 끝 근처에서 스스로 끝내지 않는다(도착은 내비 몫).
        val repo = Repo()
        val src = Source()
        val c = controller(repo, src)
        c.start(testCourse(lengthM = 300.0), SignalMode.LIVE, null, LiveStart(guidanceInput = GuidanceInput.NAVI, naviStarted = true))
        var m = 0.0
        while (m < 295.0) {
            m += 5.0
            src.navi.value = NaviSnapshot(timestampMs = 1 + m.toLong(), position = START.north(m))
            advanceTimeBy(500)
        }
        advanceTimeBy(1_000)
        runCurrent()
        assertEquals(RouteStatus.ACTIVE, c.state.value.navi.route)
        assertEquals(DrivePhase.RUNNING, c.phase.value)
        src.navi.value = NaviSnapshot(timestampMs = 999, position = START.north(300.0), route = RouteStatus.ARRIVED)
        advanceTimeBy(1_000)
        runCurrent()
        assertEquals(DrivePhase.FINISHED, c.phase.value)
    }

    @Test
    fun `stored event and message times come from the wall clock, not the tick clock`() = runTest {
        val repo = Repo()
        val src = Source()
        val wallBase = 1_700_000_000_000L
        val c = controller(repo, src, wall = Clock { wallBase + testScheduler.currentTime })
        c.start(testCourse(), SignalMode.LIVE, null)
        src.navi.value = NaviSnapshot(timestampMs = testScheduler.currentTime, position = START)
        advanceTimeBy(1_000)
        src.vehicle.value = src.vehicle.value.copy(activeWarnings = setOf(WarningType.ENGINE))
        advanceTimeBy(1_000)
        // 실차는 길 안내가 켜져 있어(코스 회전 판정·안내 문장) 경고 하나만 골라 본다.
        val event = repo.events.single { it.type == DriveEventType.NEW_WARNING }
        assertTrue("event at ${event.timestampMs}", event.timestampMs >= wallBase)
        assertTrue(spoken.isNotEmpty() && spoken.all { it.timestampMs >= wallBase })
        c.stop()
    }
}
