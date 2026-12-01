package com.taraang.app.drive

import com.taraang.app.audio.FeedbackSpeaker
import com.taraang.app.core.AppError
import com.taraang.app.core.AppResult
import com.taraang.app.core.Clock
import com.taraang.app.core.Logger
import com.taraang.app.data.course.CourseJson
import com.taraang.app.domain.model.DriveEvent
import com.taraang.app.domain.model.DriveEventType
import com.taraang.app.domain.model.DriveSession
import com.taraang.app.domain.model.CourseSource
import com.taraang.app.domain.model.DriveSummary
import com.taraang.app.domain.model.FeedbackMessage
import com.taraang.app.domain.model.FeedbackSettings
import com.taraang.app.domain.model.FeedbackType
import com.taraang.app.domain.model.GoalRoute
import com.taraang.app.domain.model.HardSpot
import com.taraang.app.domain.model.LevelProgress
import com.taraang.app.domain.model.SegmentFeeling
import com.taraang.app.domain.model.PastMistake
import com.taraang.app.domain.model.PastMistakeKind
import com.taraang.app.domain.model.SignalMode
import com.taraang.app.domain.repository.DriveRepository
import com.taraang.app.domain.repository.GoalRepository
import com.taraang.app.domain.repository.LiveStart
import com.taraang.app.domain.repository.SettingsRepository
import com.taraang.app.domain.signal.NaviSnapshot
import com.taraang.app.domain.signal.SignalAvailability
import com.taraang.app.domain.signal.SignalSource
import com.taraang.app.domain.signal.SignalKey
import com.taraang.app.domain.signal.SignalStatus
import com.taraang.app.domain.signal.VehicleSnapshot
import com.taraang.app.feedback.START
import com.taraang.app.feedback.north
import com.taraang.app.feedback.testCourse
import com.taraang.app.domain.model.toPracticeCourse
import com.taraang.app.domain.model.withParking
import com.taraang.app.vehicle.AssetReplayAssets
import com.taraang.app.vehicle.MemoryReplayAssets
import com.taraang.app.vehicle.ReplayAssets
import com.taraang.app.vehicle.ReplaySignalSource
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.async
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

private class FakeDriveRepository : DriveRepository {
    val started = mutableListOf<DriveSession>()
    val events = mutableListOf<DriveEvent>()
    val facilityPasses = mutableListOf<com.taraang.app.domain.model.FacilityPass>()
    val finished = mutableListOf<String>()
    var failStart = false
    var failAppend = false

    override val sessions: Flow<List<DriveSession>> = flowOf(emptyList())
    override suspend fun startSession(courseId: String, mode: SignalMode): AppResult<DriveSession> {
        if (failStart) return AppResult.Err(AppError.Storage("full"))
        return AppResult.Ok(DriveSession("sess-${started.size}", courseId, mode, 0, null, false).also { started += it })
    }

    override suspend fun appendEvent(event: DriveEvent): AppResult<Unit> {
        if (failAppend) return AppResult.Err(AppError.Storage("io"))
        events += event
        return AppResult.Ok(Unit)
    }

    override suspend fun appendFacilityPass(pass: com.taraang.app.domain.model.FacilityPass): AppResult<Unit> {
        // 세션을 닫기 전에 써야 한다(닫힌 뒤 쓴 판정은 순서가 뒤바뀐 것).
        check(pass.sessionId !in finished) { "세션을 닫은 뒤 시설 판정을 썼다" }
        facilityPasses += pass
        return AppResult.Ok(Unit)
    }

    val parkingResults = mutableListOf<com.taraang.app.domain.model.ParkingResult>()
    var parkingCount = 0
    override suspend fun saveParkingResult(result: com.taraang.app.domain.model.ParkingResult): AppResult<Unit> {
        check(result.sessionId !in finished) { "세션을 닫은 뒤 주차 결과를 썼다" }
        parkingResults += result
        return AppResult.Ok(Unit)
    }
    override suspend fun parkingPracticeCount(): Int = parkingCount

    override suspend fun finishSession(sessionId: String, drivenAlongCourseM: Double?, interrupted: Boolean): AppResult<DriveSession> {
        finished += sessionId
        return AppResult.Ok(started.first { it.id == sessionId }.copy(endedAtMs = 1))
    }

    override suspend fun saveFeelings(feelings: List<SegmentFeeling>) = AppResult.Ok(Unit)
    override suspend fun summary(sessionId: String): AppResult<DriveSummary> = AppResult.Err(AppError.Storage("n/a"))
    override suspend fun eventCounts(): AppResult<Map<String, Map<DriveEventType, Int>>> = AppResult.Ok(emptyMap())
    var mistakes: AppResult<List<PastMistake>> = AppResult.Ok(emptyList())
    val mistakeReads = mutableListOf<Pair<String, SignalMode>>()
    override suspend fun lastDriveMistakes(courseId: String, mode: SignalMode): AppResult<List<PastMistake>> {
        mistakeReads += courseId to mode
        return mistakes
    }
    override suspend fun levelProgress() = LevelProgress(1, 0, 3)
    override suspend fun closeInterruptedSessions() = 0
    override suspend fun deleteAllHistory(): AppResult<Unit> = AppResult.Ok(Unit)
}

private class FakeSettings(settings: FeedbackSettings = FeedbackSettings()) : SettingsRepository {
    override val settings = MutableStateFlow(settings)
    override suspend fun update(transform: (FeedbackSettings) -> FeedbackSettings) {
        settings.value = transform(settings.value)
    }
}

/** 목표 하나(어려운 지점 [spots]). [fail]이면 읽을 때 예외. 몇 번 읽었는지 센다. */
private class FakeGoals(private val spots: List<HardSpot> = emptyList(), private val fail: Boolean = false) : GoalRepository {
    var reads = 0
    override val goals: Flow<List<GoalRoute>> = flow {
        reads++
        if (fail) throw IllegalStateException("db")
        emit(listOf(GoalRoute("g1", "집", START, START.north(3_000.0), emptyMap(), spots, 0)))
    }
    override suspend fun save(goal: GoalRoute): AppResult<Unit> = AppResult.Ok(Unit)
    override suspend fun delete(goalId: String): AppResult<Unit> = AppResult.Ok(Unit)
}

private class RecordingSpeaker : FeedbackSpeaker {
    var speakingNow = false
    override val isSpeaking: Boolean get() = speakingNow
    val spoken = mutableListOf<Pair<FeedbackMessage, Boolean>>()
    override fun speak(message: FeedbackMessage, voiceEnabled: Boolean) {
        spoken += message to voiceEnabled
    }

    var releases = 0
    var prepares = 0
    override fun prepare() { prepares++ }
    override fun release() { releases++ }
}

/** start가 실패하는 LIVE 소스 대역. stop 호출 여부를 본다. */
private class FailingSource : SignalSource {
    var stopped = false
    override val mode = SignalMode.LIVE
    override val vehicle: StateFlow<VehicleSnapshot> = MutableStateFlow(VehicleSnapshot())
    override val navi: StateFlow<NaviSnapshot> = MutableStateFlow(NaviSnapshot())
    override val availability: StateFlow<SignalAvailability> = MutableStateFlow(SignalAvailability())
    override val finished: StateFlow<Boolean> = MutableStateFlow(false)
    override suspend fun start(): AppResult<Unit> =
        AppResult.Err(AppError.SignalUnavailable(SignalKey.POSITION, SignalStatus.PERMISSION_DENIED, "denied"))

    override fun stop() {
        stopped = true
    }
}

/** 0.5초마다 북쪽으로 약 5.6m(40km/h), 오른쪽 회전을 방향지시등 없이 지나고 새 경고가 켜지는 로그. */
private fun replayLog(): String {
    val frames = (0..60).joinToString(",") { i ->
        val lat = 35.2300 + i * 5.6 / 111_320.0
        val remain = 200.0 - i * 5.6
        val turn = if (remain > 0) """{"type":"RIGHT","distanceM":$remain}""" else """{"type":"STRAIGHT","distanceM":900}"""
        val warnings = if (i >= 50) """["ENGINE"]""" else "[]"
        """{"t":${i * 500},"lat":$lat,"lon":129.08,"speedLimitKmh":50,"turnSignal":"OFF","brake":false,"warnings":$warnings,"nextTurn":$turn,"caution":[]}"""
    }
    return """{"schemaVersion":1,"courseId":"L1-test","title":"t","tickMs":500,"frames":[$frames]}"""
}

/**
 * 시속 40으로 북쪽으로 가다 [endM]에서 끝나는 로그. 내비는 코스 100m 턱을 12m 멀게(112m) 알린다(짝).
 */
private fun bumpLog(endM: Double = 110.0): String {
    val frames = generateSequence(0) { it + 1 }.map { i -> i * 5.6 }.takeWhile { it <= endM }.mapIndexed { i, m ->
        val lat = 35.2300 + m / 111_320.0
        """{"t":${i * 500},"lat":$lat,"lon":129.08,"speedLimitKmh":50,"turnSignal":"OFF","brake":false,"warnings":[],""" +
            """"nextTurn":{"type":"STRAIGHT","distanceM":900},"caution":[{"type":"SPEED_BUMP","remainM":${(112.0 - m).toInt()},"id":"a"}]}"""
    }.joinToString(",")
    return """{"schemaVersion":1,"courseId":"L1-test","title":"t","tickMs":500,"frames":[$frames]}"""
}

@OptIn(ExperimentalCoroutinesApi::class)
class DriveControllerImplTest {

    private val repo = FakeDriveRepository()
    private val speaker = RecordingSpeaker()

    private fun TestScope.controller(
        // 주행 오케스트레이션만 본다: 길 안내 문장은 GuidanceTest·DemoReplayAssetsTest가 본다.
        settings: FeedbackSettings = FeedbackSettings(guidanceVoice = false),
        factory: ((SignalMode, String?, Boolean) -> SignalSource)? = null,
        scope: CoroutineScope = backgroundScope,
        settingsRepository: SettingsRepository = FakeSettings(settings),
        keepAlive: DriveKeepAlive = DriveKeepAlive.None,
        goals: GoalRepository = FakeGoals(),
        replays: Map<String, String> = mapOf("demo.json" to replayLog()),
        config: com.taraang.app.feedback.FeedbackConfig = com.taraang.app.feedback.FeedbackConfig(),
    ): DriveControllerImpl {
        val clock = Clock { testScheduler.currentTime }
        val assets = MemoryReplayAssets(replays)
        return DriveControllerImpl(
            driveRepository = repo,
            settingsRepository = settingsRepository,
            signalSourceFactory = factory ?: { _, name, _ -> ReplaySignalSource(assets, requireNotNull(name), clock, scope, Logger.Noop) },
            replayLogs = assets,
            speaker = speaker,
            clock = clock,
            logger = Logger.Noop,
            scope = scope,
            keepAlive = keepAlive,
            goalRepository = goals,
            config = config,
        )
    }

    // --- 주차 연습 ---

    private val parkingLog = java.io.File("src/test/resources/place/place_parking_replay.json").readText()
    private val parkingCourse = com.taraang.app.domain.model.HomeArea(com.taraang.app.core.LatLng(35.23, 129.08), 100, 0)
        .toPracticeCourse("시험").copy(id = "P-fixture")
        .withParking(com.taraang.app.domain.model.ParkingSetup(com.taraang.app.domain.model.ParkingManeuver.REVERSE_BAY, com.taraang.app.domain.model.ParkingSide.RIGHT))

    @Test
    fun `only a parking practice asks the signal source for parking signals`() = runTest {
        // 개발 스위치가 꺼진 보통 주행은 조향·기어·차속(10Hz)을 구독하지 않는다(독립 리뷰 M4).
        val asked = mutableListOf<Boolean>()
        val assets = MemoryReplayAssets(mapOf("demo.json" to replayLog(), "park.json" to parkingLog))
        val clock = Clock { testScheduler.currentTime }
        val c = controller(
            replays = mapOf("demo.json" to replayLog(), "park.json" to parkingLog),
            factory = { _, name, parking -> asked += parking; ReplaySignalSource(assets, requireNotNull(name), clock, backgroundScope, Logger.Noop) },
        )
        assertTrue(c.start(testCourse(), SignalMode.REPLAY, "demo.json") is AppResult.Ok)
        c.stop()
        assertTrue(c.start(parkingCourse, SignalMode.REPLAY, "park.json") is AppResult.Ok)
        c.stop()
        assertEquals(listOf(false, true), asked)
    }

    @Test
    fun `a parking practice speaks its steps and saves the result before closing the session`() = runTest {
        val c = controller(replays = mapOf("park.json" to parkingLog))
        assertTrue(c.start(parkingCourse, SignalMode.REPLAY, "park.json") is AppResult.Ok)
        advanceTimeBy(60_000)
        runCurrent()
        val result = repo.parkingResults.single()
        assertTrue(result.completed)
        assertEquals(0, result.shuttles) // D → R 한 번은 후진 직각주차에 필요한 전환
        assertEquals(listOf(repo.started.single().id), repo.finished)
        val texts = speaker.spoken.filter { it.first.type == FeedbackType.PARKING_GUIDANCE }.map { it.first.text }
        assertEquals("칸 옆으로 천천히 가세요.", texts.first())
        assertTrue(texts.contains("뒤가 갈 쪽으로 핸들을 돌려요."))
    }

    @Test
    fun `after a few parking practices the reverse introduction is not repeated`() = runTest {
        repo.parkingCount = 3
        // R단 교정은 실차 확인 전 기본 끔이라 여기서는 켠다: 소개만 빠지고 교정은 남는지 본다.
        val c = controller(replays = mapOf("park.json" to parkingLog), config = com.taraang.app.feedback.FeedbackConfig(parkingReverseCorrections = true))
        assertTrue(c.start(parkingCourse, SignalMode.REPLAY, "park.json") is AppResult.Ok)
        advanceTimeBy(60_000)
        runCurrent()
        assertFalse(speaker.spoken.any { it.first.text == "뒤가 갈 쪽으로 핸들을 돌려요." })
        assertTrue(speaker.spoken.any { it.first.text == "반대예요, 오른쪽." })
    }

    // --- 내 길 지점 예고 입력(4단계) ---

    private val levelFour = testCourse().copy(level = LevelProgress.MAX_LEVEL)

    private fun spokenTypes() = speaker.spoken.map { it.first.type }

    @Test
    fun `a level 4 drive reads the goal's hard spots and speaks them`() = runTest {
        val goals = FakeGoals(listOf(HardSpot("h1", START.north(250.0), "시장 앞")))
        val c = controller(goals = goals)
        assertTrue(c.start(levelFour, SignalMode.REPLAY, "demo.json") is AppResult.Ok)
        advanceTimeBy(40_000)
        runCurrent()
        assertEquals(1, goals.reads)
        assertEquals(listOf("L1-test" to SignalMode.REPLAY), repo.mistakeReads)
        assertTrue(speaker.spoken.map { it.first.text }.toString(), speaker.spoken.any { it.first.text == "곧 표시해 두신 시장 앞 지점이에요. 천천히 살피세요." })
    }

    @Test
    fun `a level 4 drive speaks the last drive's mistakes even when the goal cannot be read`() = runTest {
        repo.mistakes = AppResult.Ok(listOf(PastMistake(PastMistakeKind.HARD_BRAKE, START.north(250.0), null)))
        val c = controller(goals = FakeGoals(fail = true))
        assertTrue(c.start(levelFour, SignalMode.REPLAY, "demo.json") is AppResult.Ok)
        advanceTimeBy(40_000)
        runCurrent()
        assertTrue(speaker.spoken.any { it.first.text == "곧 지난번 급하게 멈춘 곳이에요. 미리 천천히 줄여 주세요." })
    }

    @Test
    fun `a level 4 drive still starts when both memory reads fail`() = runTest {
        repo.mistakes = AppResult.Err(AppError.Storage("io"))
        val c = controller(goals = FakeGoals(fail = true))
        assertTrue(c.start(levelFour, SignalMode.REPLAY, "demo.json") is AppResult.Ok)
        advanceTimeBy(40_000)
        runCurrent()
        assertEquals(1, repo.finished.size)
        assertTrue(FeedbackType.KNOWN_SPOT_PREVIEW !in spokenTypes())
        assertTrue(FeedbackType.TURN_SIGNAL_MISSING in spokenTypes())
    }

    @Test
    fun `levels 1 to 3 do not read the goal or past mistakes`() = runTest {
        val goals = FakeGoals(listOf(HardSpot("h1", START.north(250.0), "시장 앞")))
        repo.mistakes = AppResult.Ok(listOf(PastMistake(PastMistakeKind.HARD_BRAKE, START.north(250.0), null)))
        val c = controller(goals = goals)
        c.start(testCourse(), SignalMode.REPLAY, "demo.json")
        advanceTimeBy(40_000)
        runCurrent()
        assertEquals(0, goals.reads)
        assertTrue(repo.mistakeReads.isEmpty())
        assertTrue(FeedbackType.KNOWN_SPOT_PREVIEW !in spokenTypes())
    }

    @Test
    fun `while the speaker is talking only new warnings are handed to it`() = runTest {
        speaker.speakingNow = true
        val c = controller()
        c.start(testCourse(), SignalMode.REPLAY, "demo.json")
        advanceTimeBy(40_000)
        runCurrent()
        assertEquals(listOf(FeedbackType.NEW_WARNING), spokenTypes())
    }

    @Test
    fun `progress along the course is exposed for the map and grows as the replay drives`() = runTest {
        val c = controller()
        assertEquals(null, c.state.value.progressAlongM)
        c.start(testCourse(), SignalMode.REPLAY, "demo.json")
        advanceTimeBy(5_000)
        runCurrent()
        val early = c.state.value.progressAlongM
        advanceTimeBy(15_000)
        runCurrent()
        val later = c.state.value.progressAlongM
        assertTrue("early=$early later=$later", early != null && later != null && later >= early)
    }

    @Test
    fun `before joining the course no progress is exposed, so the map does not paint the start as driven`() = runTest {
        val c = controller()
        // 코스 선을 주행 로그에서 멀리 옮겨 한 번도 코스에 오르지 못하게 한다(엔진은 이때 0을 준다).
        val base = testCourse()
        val away = base.copy(path = base.path.map { com.taraang.app.core.LatLng(it.lat + 0.05, it.lon) })
        c.start(away, SignalMode.REPLAY, "demo.json")
        advanceTimeBy(10_000)
        runCurrent()
        assertFalse(c.state.value.joinedCourse)
        assertEquals(null, c.state.value.progressAlongM)
        c.stop()
    }

    private class CountingKeepAlive : DriveKeepAlive {
        val calls = mutableListOf<String>()
        override fun start() { calls += "start" }
        override fun stop() { calls += "stop" }
    }

    @Test
    fun `foreground keep-alive runs exactly while the drive runs`() = runTest {
        val keep = CountingKeepAlive()
        val c = controller(keepAlive = keep)
        c.start(testCourse(), SignalMode.REPLAY, "demo.json")
        assertEquals(listOf("start"), keep.calls)
        advanceTimeBy(1_000)
        c.stop()
        assertEquals(listOf("start", "stop"), keep.calls)
        // 리플레이가 스스로 끝나도 끈다.
        c.start(testCourse(), SignalMode.REPLAY, "demo.json")
        advanceTimeBy(40_000)
        runCurrent()
        assertEquals(listOf("start", "stop", "start", "stop"), keep.calls)
    }

    @Test
    fun `keep-alive held before the navi hand-off is not started twice and is released with the drive`() = runTest {
        val keep = CountingKeepAlive()
        val c = controller(keepAlive = keep)
        c.prepareLiveStart()
        c.prepareLiveStart()
        assertEquals(listOf("start"), keep.calls)
        c.start(testCourse(), SignalMode.REPLAY, "demo.json")
        c.cancelPreparedStart() // 주행이 시작됐으면 아무 일도 안 한다
        assertEquals(listOf("start"), keep.calls)
        advanceTimeBy(1_000)
        c.stop()
        assertEquals(listOf("start", "stop"), keep.calls)
    }

    @Test
    fun `prepared keep-alive is released when no drive follows`() = runTest {
        val keep = CountingKeepAlive()
        val c = controller(keepAlive = keep)
        c.prepareLiveStart()
        c.cancelPreparedStart()
        c.cancelPreparedStart()
        assertEquals(listOf("start", "stop"), keep.calls)
        // 미리 켠 뒤 시작이 실패해도 내린다.
        val failing = controller(factory = { _, _, _ -> FailingSource() }, keepAlive = keep)
        failing.prepareLiveStart()
        assertTrue(failing.start(testCourse(), SignalMode.LIVE, null) is AppResult.Err)
        assertEquals(listOf("start", "stop", "start", "stop"), keep.calls)
    }

    @Test
    fun `live start info reaches the drive state, the hint gives the far-start distance until positions arrive`() = runTest {
        val c = controller()
        val far = testCourse().origin.let { com.taraang.app.core.LatLng(it.lat + 0.05, it.lon) }
        c.start(testCourse(), SignalMode.REPLAY, "demo.json", LiveStart(naviUnconfirmed = true, positionHint = far))
        assertTrue(c.state.value.naviUnconfirmed)
        assertTrue(c.state.value.farFromStartM!! > 5_000.0)
        advanceTimeBy(2_000)
        // 로그는 출발점에서 시작하므로 코스에 오르고 안내가 내려간다.
        assertTrue(c.state.value.joinedCourse)
        assertEquals(null, c.state.value.farFromStartM)
        c.stop()
    }

    @Test
    fun `failed start never starts the keep-alive`() = runTest {
        val keep = CountingKeepAlive()
        val c = controller(factory = { _, _, _ -> FailingSource() }, keepAlive = keep)
        assertTrue(c.start(testCourse(), SignalMode.LIVE, null) is AppResult.Err)
        assertTrue("start" !in keep.calls)
    }

    @Test
    fun `replay drive runs to the end, persists events, speaks and closes the session`() = runTest {
        val c = controller()
        val session = (c.start(testCourse(), SignalMode.REPLAY, null) as AppResult.Ok).value
        assertEquals(session, c.state.value.session)
        advanceTimeBy(40_000)
        runCurrent()

        assertTrue(c.state.value.finished)
        assertEquals(listOf(session.id), repo.finished)
        assertEquals(1, repo.events.count { it.type == DriveEventType.TURN_SIGNAL_MISSED })
        assertEquals(1, repo.events.count { it.type == DriveEventType.NEW_WARNING })
        assertTrue(repo.events.all { it.sessionId == session.id })
        val texts = speaker.spoken.map { it.first.text }
        assertTrue(texts.toString(), texts.any { it.contains("깜빡이") })
        assertTrue(texts.toString(), texts.any { it.contains("엔진 경고") })
        assertEquals(repo.events.size, c.state.value.eventCount)
        assertNotNull(c.state.value.estimatedSpeedKmh)
    }

    @Test
    fun `a drive that ends by itself finishes at once but lets the last sentence finish before releasing the voice`() = runTest {
        // 리뷰 M3: 재생 로그 끝·내비 도착으로 끝날 때 마지막 문장이 잘렸다.
        val c = controller()
        c.start(testCourse(), SignalMode.REPLAY, "demo.json")
        speaker.speakingNow = true
        while (!c.state.value.finished) advanceTimeBy(250)
        runCurrent()
        assertEquals(0, speaker.releases) // 복기 전환(finished)은 바로, 해제는 뒤로
        advanceTimeBy(1_000)
        assertEquals(0, speaker.releases)
        speaker.speakingNow = false
        advanceTimeBy(DriveControllerImpl.SPEAKER_DRAIN_POLL_MS + 1)
        assertEquals(1, speaker.releases)
    }

    @Test
    fun `the voice is released after the drain limit even if it never stops speaking`() = runTest {
        val c = controller()
        c.start(testCourse(), SignalMode.REPLAY, "demo.json")
        speaker.speakingNow = true
        while (!c.state.value.finished) advanceTimeBy(250)
        runCurrent()
        advanceTimeBy(DriveControllerImpl.SPEAKER_DRAIN_MAX_MS + DriveControllerImpl.SPEAKER_DRAIN_POLL_MS)
        assertEquals(1, speaker.releases)
    }

    @Test
    fun `a stop pressed by the user releases the voice at once`() = runTest {
        val c = controller()
        c.start(testCourse(), SignalMode.REPLAY, "demo.json")
        advanceTimeBy(2_000)
        speaker.speakingNow = true
        c.stop()
        assertEquals(1, speaker.releases)
    }

    @Test
    fun `a new drive started while draining keeps the voice`() = runTest {
        val c = controller()
        c.start(testCourse(), SignalMode.REPLAY, "demo.json")
        speaker.speakingNow = true
        while (!c.state.value.finished) advanceTimeBy(250)
        runCurrent()
        assertTrue(c.start(testCourse(), SignalMode.REPLAY, "demo.json") is AppResult.Ok)
        speaker.speakingNow = false
        advanceTimeBy(DriveControllerImpl.SPEAKER_DRAIN_MAX_MS)
        assertEquals(0, speaker.releases)
        c.stop()
        assertEquals(1, speaker.releases)
    }

    @Test
    fun `voice setting is passed to the speaker`() = runTest {
        val c = controller(settings = FeedbackSettings(voiceEnabled = false))
        c.start(testCourse(), SignalMode.REPLAY, "demo.json")
        advanceTimeBy(40_000)
        runCurrent()
        assertTrue(speaker.spoken.isNotEmpty())
        assertTrue(speaker.spoken.none { it.second })
    }

    @Test
    fun `turning voice off during a drive applies to the next message`() = runTest {
        val settings = FakeSettings(FeedbackSettings(voiceEnabled = true))
        val c = controller(settingsRepository = settings)
        c.start(testCourse(), SignalMode.REPLAY, "demo.json")
        while (speaker.spoken.isEmpty()) advanceTimeBy(250)
        assertTrue(speaker.spoken.single().second)
        settings.update { it.copy(voiceEnabled = false) }
        advanceTimeBy(40_000)
        runCurrent()
        assertTrue(speaker.spoken.size > 1)
        assertTrue(speaker.spoken.drop(1).none { it.second })
    }

    @Test
    fun `only one drive at a time and stop ends it`() = runTest {
        val c = controller()
        assertTrue(c.start(testCourse(), SignalMode.REPLAY, "demo.json") is AppResult.Ok)
        assertTrue(c.start(testCourse(), SignalMode.REPLAY, "demo.json") is AppResult.Err)
        advanceTimeBy(2_000)
        val stopped = c.stop()
        assertEquals(repo.started.single().id, (stopped as AppResult.Ok).value?.id)
        assertTrue(c.state.value.finished)
        assertEquals(AppResult.Ok(null), c.stop())
        // 종료 뒤에는 새 주행을 시작할 수 있다.
        assertTrue(c.start(testCourse(), SignalMode.REPLAY, "demo.json") is AppResult.Ok)
        c.stop()
    }

    @Test
    fun `signal source failure is returned and the source is stopped`() = runTest {
        val failing = FailingSource()
        val c = controller(factory = { _, _, _ -> failing })
        val result = c.start(testCourse(), SignalMode.LIVE, null)
        assertTrue((result as AppResult.Err).error is AppError.SignalUnavailable)
        assertTrue(failing.stopped)
        assertTrue(repo.started.isEmpty())
    }

    @Test
    fun `session creation failure stops the source`() = runTest {
        repo.failStart = true
        val c = controller()
        assertTrue((c.start(testCourse(), SignalMode.REPLAY, "demo.json") as AppResult.Err).error is AppError.Storage)
        assertFalse(c.state.value.finished)
        // 소스가 멈췄으니 새 시도가 가능하다.
        repo.failStart = false
        assertTrue(c.start(testCourse(), SignalMode.REPLAY, "demo.json") is AppResult.Ok)
        c.stop()
    }

    @Test
    fun `event write failures do not stop the drive`() = runTest {
        repo.failAppend = true
        val c = controller()
        c.start(testCourse(), SignalMode.REPLAY, "demo.json")
        advanceTimeBy(40_000)
        runCurrent()
        assertTrue(c.state.value.finished)
        assertEquals(1, repo.finished.size)
    }

    @Test
    fun `replay without any asset is rejected`() = runTest {
        val c = DriveControllerImpl(
            repo, FakeSettings(), { _, _, _ -> FailingSource() }, MemoryReplayAssets(emptyMap()), speaker,
            Clock { testScheduler.currentTime }, Logger.Noop, backgroundScope,
        )
        assertTrue((c.start(testCourse(), SignalMode.REPLAY, null) as AppResult.Err).error is AppError.InvalidInput)
        assertEquals(emptyList<String>(), c.replayAssets(testCourse().id))
    }

    private fun TestScope.twoCourseController(): DriveControllerImpl {
        val clock = Clock { testScheduler.currentTime }
        val assets = MemoryReplayAssets(
            mapOf(
                "here.json" to replayLog(),
                "other.json" to replayLog().replace("\"courseId\":\"L1-test\"", "\"courseId\":\"L1-other\""),
                "broken.json" to "{}",
            ),
        )
        return DriveControllerImpl(
            repo, FakeSettings(), { _, name, _ -> ReplaySignalSource(assets, requireNotNull(name), clock, backgroundScope, Logger.Noop) },
            assets, speaker, clock, Logger.Noop, backgroundScope,
        )
    }

    @Test
    fun `replay list offers only logs recorded on that course`() = runTest {
        assertEquals(listOf("here.json"), twoCourseController().replayAssets(testCourse().id))
    }

    @Test
    fun `demo course ids come from the recorded logs and the logs are parsed only once`() = runTest {
        val reads = mutableListOf<String>()
        val files = mapOf(
            "here.json" to replayLog(),
            "here2.json" to replayLog(),
            "other.json" to replayLog().replace("\"courseId\":\"L1-test\"", "\"courseId\":\"L1-other\""),
            "broken.json" to "{}",
        )
        val assets = object : ReplayAssets {
            override fun list() = files.keys.sorted()
            override suspend fun read(name: String): String? = files[name].also { reads += name }
        }
        val c = DriveControllerImpl(
            repo, FakeSettings(), { _, _, _ -> FailingSource() }, assets, speaker, Clock { testScheduler.currentTime }, Logger.Noop, backgroundScope,
        )
        assertEquals(setOf("L1-test", "L1-other"), c.demoCourseIds())
        assertEquals(listOf("here.json", "here2.json"), c.replayAssets("L1-test"))
        assertEquals(listOf("other.json"), c.replayAssets("L1-other"))
        assertEquals(emptyList<String>(), c.replayAssets("L1-none"))
        assertEquals(files.size, reads.size)
    }

    @Test
    fun `concurrent first calls build the replay index once`() = runTest {
        // 앱 시작 warm-up과 홈 화면이 동시에 부를 수 있다. 로그 해석은 한 번만.
        val gate = kotlinx.coroutines.CompletableDeferred<Unit>()
        val reads = java.util.concurrent.atomic.AtomicInteger()
        val assets = object : ReplayAssets {
            override fun list() = listOf("here.json")
            override suspend fun read(name: String): String? {
                reads.incrementAndGet()
                gate.await()
                return replayLog()
            }
        }
        val c = DriveControllerImpl(
            repo, FakeSettings(), { _, _, _ -> FailingSource() }, assets, speaker, Clock { testScheduler.currentTime }, Logger.Noop, backgroundScope,
            io = kotlinx.coroutines.test.StandardTestDispatcher(testScheduler),
        )
        val first = async { c.demoCourseIds() }
        val second = async { c.demoCourseIds() }
        runCurrent()
        gate.complete(Unit)
        assertEquals(setOf("L1-test"), first.await())
        assertEquals(setOf("L1-test"), second.await())
        assertEquals(1, reads.get())
    }

    @Test
    fun `the bundled level 4 course is paired with both goal demo replays`() = runTest {
        // 실제 번들 파일로 재생 색인을 만든다(AssetReplayAssets와 같은 목록 규칙: *.expected.json은 재생 대상이 아니다).
        val dir = java.io.File("src/main/assets/replay")
        val names = AssetReplayAssets.replayFileNames(dir.list())
        val assets = MemoryReplayAssets(names.associateWith { java.io.File(dir, it).readText() })
        val goalCourse = (CourseJson.parse(java.io.File("src/main/assets/courses/demo_goal.json").readText(), CourseSource.BUNDLED) as AppResult.Ok)
            .value.courses.single()
        assertEquals(LevelProgress.MAX_LEVEL, goalCourse.level)
        val c = DriveControllerImpl(
            repo, FakeSettings(), { _, _, _ -> FailingSource() }, assets, speaker, Clock { testScheduler.currentTime }, Logger.Noop, backgroundScope,
        )
        assertTrue(goalCourse.id in c.demoCourseIds())
        assertEquals(listOf("demo_l4_goal_run1.json", "demo_l4_goal_run2.json"), c.replayAssets(goalCourse.id))
    }

    @Test
    fun `replay recorded on another course is rejected before a session starts`() = runTest {
        val c = twoCourseController()
        val result = c.start(testCourse(), SignalMode.REPLAY, "other.json")
        assertTrue(result.toString(), (result as AppResult.Err).error is AppError.InvalidInput)
        assertTrue(repo.started.isEmpty())
        assertTrue((c.start(testCourse(), SignalMode.REPLAY, "here.json")) is AppResult.Ok)
    }

    // 재점검 A1: 짝 내비를 기다리며 보류한 코스 결과를 주행 끝에 기록한다(스스로 끝남·사용자 종료 모두 finishActive를 지난다).

    private val bumpCourse = testCourse().copy(
        facilities = listOf(com.taraang.app.domain.model.Facility(com.taraang.app.domain.model.FacilityKind.SPEED_BUMP, START.north(100.0), 100.0)),
    )

    private fun TestScope.bumpController(endM: Double = 110.0): DriveControllerImpl = controller(replays = mapOf("bump.json" to bumpLog(endM)))

    @Test
    fun `a drive that ends by itself writes the held facility result before closing the session`() = runTest {
        val c = bumpController()
        val session = (c.start(bumpCourse, SignalMode.REPLAY, "bump.json") as AppResult.Ok).value
        while (!c.state.value.finished) advanceTimeBy(250)
        runCurrent()
        assertEquals(listOf(session.id), repo.finished)
        assertEquals(listOf(com.taraang.app.domain.model.FacilitySource.COURSE), repo.facilityPasses.map { it.source })
    }

    @Test
    fun `a drive the user stops writes the held facility result too`() = runTest {
        val c = bumpController(endM = 300.0)
        c.start(bumpCourse, SignalMode.REPLAY, "bump.json")
        advanceTimeBy(9_600) // 약 106m: 턱 판정 구간을 지나 보류 중(짝 내비는 117m에서 판정), 로그는 300m까지 남음
        runCurrent()
        assertTrue(repo.facilityPasses.isEmpty())
        c.stop()
        assertEquals(1, repo.facilityPasses.size)
    }
}
