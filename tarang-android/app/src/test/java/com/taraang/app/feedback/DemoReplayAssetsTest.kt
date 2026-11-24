package com.taraang.app.feedback

import com.taraang.app.core.AppResult
import com.taraang.app.core.Geo
import com.taraang.app.data.course.CourseJson
import com.taraang.app.domain.model.Course
import com.taraang.app.domain.model.CourseMemory
import com.taraang.app.domain.model.CourseSource
import com.taraang.app.domain.model.DemoGoal
import com.taraang.app.domain.model.DriveEvent
import com.taraang.app.domain.model.DriveEventType
import com.taraang.app.domain.model.FeedbackSettings
import com.taraang.app.domain.model.FeedbackType
import com.taraang.app.domain.model.LevelProgress
import com.taraang.app.domain.model.PastMistake
import com.taraang.app.domain.model.snapToPath
import com.taraang.app.domain.model.usesCourseMemory
import com.taraang.app.domain.signal.SignalAvailability
import com.taraang.app.domain.signal.SignalKey
import com.taraang.app.domain.signal.SignalStatus
import com.taraang.app.domain.signal.WarningType
import com.taraang.app.vehicle.ReplayLogParser
import com.taraang.app.vehicle.SafetyWarnings
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/**
 * 번들 시연 로그(assets/replay/X.json)를 번들 코스와 함께 엔진에 돌려, 같은 이름의 X.expected.json(서버 담당이 시뮬레이터로
 * 만든 기대 결과)과 정확히 같은지 본다. 시연 자산은 제출물의 일부라 없거나 짝이 안 맞으면 건너뛰지 않고 실패한다.
 * 4단계 코스는 앱(DriveControllerImpl.loadMemory)처럼 시연 목표의 어려운 지점을 넣고, 기대 파일에 historyFrom이 있으면
 * 그 로그를 먼저 돌려 남은 기록을 [PastMistake.from]으로 바꿔 "지난 주행"으로 넣는다.
 */
class DemoReplayAssetsTest {

    private val assets = File("src/main/assets")
    private val json = Json { ignoreUnknownKeys = true }

    @Serializable
    private data class Expected(
        val replay: String,
        val courseId: String,
        val spoken: List<String>,
        val events: Map<String, Int>,
        val historyFrom: String? = null,
    )

    private data class Outcome(val spoken: List<FeedbackType>, val events: List<DriveEventType>, val texts: List<String>, val records: List<DriveEvent>)

    private fun replays(): List<File> =
        assets.resolve("replay").listFiles { f -> f.name.endsWith(".json") && !f.name.endsWith(".expected.json") }
            .orEmpty().sortedBy { it.name }

    /** 1~3단계 번들과 4단계 시연 목표 번들. 둘 다 제출물이라 없으면 실패한다. */
    private fun bundledCourses(): List<Course> = COURSE_FILES.flatMap { name ->
        val courseFile = File(assets, "courses/$name")
        assertTrue("번들 코스 없음: $courseFile", courseFile.exists())
        (CourseJson.parse(courseFile.readText(), CourseSource.BUNDLED) as AppResult.Ok).value.courses
    }

    private fun demoGoal(): DemoGoal =
        CourseJson.parseDemoGoal(File(assets, "courses/demo_goal.json").readText()) ?: throw AssertionError("demo_goal.json의 demoGoal이 계약에 안 맞음")

    private fun expectedFor(replay: File): Expected =
        json.decodeFromString(Expected.serializer(), File(replay.parentFile, replay.name.removeSuffix(".json") + ".expected.json").readText())

    /** 앱 loadMemory와 같다: 4단계 코스만 목표 지점 + [history] 로그를 먼저 돌려 남은 기록의 실수. */
    private fun memoryFor(course: Course, history: File?): CourseMemory {
        if (!course.usesCourseMemory()) return CourseMemory.EMPTY
        val mistakes = history?.let { file -> play(file).second.records.mapNotNull(PastMistake::from) }.orEmpty()
        return CourseMemory(demoGoal().hardSpots, mistakes)
    }

    /**
     * [courseId]가 null이면 로그의 courseId 코스로 돌린다. [settings]는 기본 설정(기대 결과 파일의 기준).
     * 지난 주행은 기대 파일의 historyFrom(없으면 지난 주행 없음). [withHistory]가 false면 지난 주행 없이 돌린다.
     */
    private fun play(replayFile: File, courseId: String? = null, settings: FeedbackSettings = FeedbackSettings(), withHistory: Boolean = true): Pair<String, Outcome> {
        val log = (ReplayLogParser.parse(replayFile.readText()) as AppResult.Ok).value
        val wanted = courseId ?: log.courseId
        // 다른 코스로 대신 돌리면 경로·지점이 안 맞아도 신호 기반 단언은 통과해 버린다. 없으면 실패시킨다.
        val course = bundledCourses().firstOrNull { it.id == wanted }
            ?: throw AssertionError("${replayFile.name}: courseId ${wanted}가 번들 코스($COURSE_FILES)에 없음")
        val history = expectedFor(replayFile).historyFrom?.takeIf { withHistory }?.let { File(replayFile.parentFile, it) }
        val engine = FeedbackEngine("demo", course, settings, memory = memoryFor(course, history))
        val availability = SignalAvailability(SignalKey.entries.associateWith { SignalStatus.AVAILABLE })

        val spoken = mutableListOf<FeedbackType>()
        val texts = mutableListOf<String>()
        val records = mutableListOf<DriveEvent>()
        val tickMs = 250L
        var frameIdx = 0
        var now = 0L
        val end = log.frames.last().offsetMs + tickMs
        while (now <= end) {
            while (frameIdx + 1 < log.frames.size && log.frames[frameIdx + 1].offsetMs <= now) frameIdx++
            val f = log.frames[frameIdx]
            val r = engine.tick(f.vehicle.copy(timestampMs = f.offsetMs), f.navi.copy(timestampMs = f.offsetMs), availability, now)
            r.message?.let {
                spoken += it.type
                texts += it.text
            }
            records += r.events
            now += tickMs
        }
        val events = records.map { it.type }
        println("${replayFile.name} → spoken=$spoken events=$events")
        return log.courseId to Outcome(spoken, events, texts, records)
    }

    @Test
    fun `every demo replay matches its expected outcome`() {
        val files = replays()
        assertTrue("assets/replay에 시연 로그가 없음", files.isNotEmpty())
        for (replay in files) {
            val expectedFile = File(replay.parentFile, replay.name.removeSuffix(".json") + ".expected.json")
            assertTrue("기대 결과 없음: ${expectedFile.name}", expectedFile.exists())
            val expected = expectedFor(replay)
            assertEquals("${expectedFile.name}의 replay", replay.name, expected.replay)
            expected.historyFrom?.let { assertTrue("${expectedFile.name}: historyFrom $it 없음", File(replay.parentFile, it).exists()) }

            val (courseId, out) = play(replay)
            assertEquals("${replay.name} courseId", expected.courseId, courseId)
            assertEquals("${replay.name} 발화", expected.spoken, out.spoken.map { it.name })
            expected.events.forEach { (type, count) ->
                val known = DriveEventType.entries.firstOrNull { it.name == type } ?: throw AssertionError("${expectedFile.name}: 모르는 이벤트 $type")
                assertEquals("${replay.name} $type 횟수", count, out.events.count { it == known })
            }
        }
    }

    /** 기대 결과는 기본 설정 기준이다. 보호구역 진입 예고를 켜면 그것이 먼저 나가고 기록은 같다(course-engine test_replays와 같은 약속). */
    @Test
    fun `level 1 demo speaks the school zone preview only when the user turns it on`() {
        val file = File(assets, "replay/demo_l1_signal_miss.json")
        val on = FeedbackSettings().let { it.copy(enabled = it.enabled + (FeedbackType.SCHOOL_ZONE_AHEAD to true)) }
        val (_, withPreview) = play(file, settings = on)
        val (_, byDefault) = play(file)
        assertEquals(
            listOf(FeedbackType.SCHOOL_ZONE_AHEAD, FeedbackType.SCHOOL_ZONE_SPEED, FeedbackType.TURN_SIGNAL_MISSING, FeedbackType.SPEED_LIMIT_SUSTAINED),
            withPreview.spoken,
        )
        assertTrue(FeedbackType.SCHOOL_ZONE_AHEAD !in byDefault.spoken)
        assertEquals(byDefault.events.groupingBy { it }.eachCount(), withPreview.events.groupingBy { it }.eachCount())
    }

    @Test
    fun `level 1 demo misses a turn signal`() {
        val (_, out) = play(File(assets, "replay/demo_l1_signal_miss.json"))
        assertTrue(out.toString(), DriveEventType.TURN_SIGNAL_MISSED in out.events)
        assertTrue(out.toString(), FeedbackType.TURN_SIGNAL_MISSING in out.spoken)
    }

    @Test
    fun `level 2 demo raises a new warning and hard brakes`() {
        val (_, out) = play(File(assets, "replay/demo_l2_warning_brake.json"))
        assertTrue(out.toString(), FeedbackType.NEW_WARNING in out.spoken)
        assertTrue(out.toString(), DriveEventType.HARD_BRAKE in out.events)
    }

    /**
     * 시연 로그는 자기 courseId 코스의 지점·경로로 만들어졌다. 같은 출발지의 다른 코스로 재생하면 신호 기반 발화(깜빡이·과속)는
     * 그대로 나오지만 기록(회전 판정·코스 이탈)은 엉뚱해진다. 그래서 앱은 코스에 맞는 로그만 고르게 해야 한다.
     */
    @Test
    fun `level 1 demo on another bundled course records wrong turn and off course results`() {
        val replay = File(assets, "replay/demo_l1_signal_miss.json")
        val other = bundledCourses().first { it.level == 1 && it.id != ReplayLogParser.parse(replay.readText()).let { r -> (r as AppResult.Ok).value.courseId } }
        val (_, out) = play(replay, other.id)
        assertTrue(out.toString(), FeedbackType.TURN_SIGNAL_MISSING in out.spoken)
        assertTrue(out.toString(), DriveEventType.OFF_COURSE in out.events)
    }

    /** 발표에서 "이 경고가 실차에서 됩니까?"에 "예"가 되도록, 시연 로그의 경고는 실차 입력이 주는 종류만 쓴다. */
    @Test
    fun `demo replays only use warnings a real car can deliver`() {
        for (replay in replays()) {
            val log = (ReplayLogParser.parse(replay.readText()) as AppResult.Ok).value
            val used = log.frames.flatMap { it.vehicle.activeWarnings }.toSet()
            assertTrue("${replay.name}: $used", (used - SafetyWarnings.LIVE_TYPES).isEmpty())
        }
        val l2 = (ReplayLogParser.parse(File(assets, "replay/demo_l2_warning_brake.json").readText()) as AppResult.Ok).value
        assertEquals(setOf(WarningType.ENGINE), l2.frames.flatMap { it.vehicle.activeWarnings }.toSet())
    }

    // --- 4단계 시연(내 길) ---

    private val goalRun1 = File(assets, "replay/demo_l4_goal_run1.json")
    private val goalRun2 = File(assets, "replay/demo_l4_goal_run2.json")

    private fun goalCourse(): Course = bundledCourses().single { it.level == LevelProgress.MAX_LEVEL }

    @Test
    fun `the demo goal sits on its level 4 course`() {
        val course = goalCourse()
        val goal = demoGoal()
        assertTrue("목적지 ${Geo.distanceM(goal.destination, course.destination)}m", Geo.distanceM(goal.destination, course.destination) <= 200.0)
        assertTrue(goal.hardSpots.isNotEmpty())
        goal.hardSpots.forEach { assertNotNull("${it.label}이 코스 선 40m 밖", course.snapToPath(it.position)) }
    }

    @Test
    fun `level 4 run 2 warns about the turn missed in run 1 by sentence`() {
        val course = goalCourse()
        val (_, first) = play(goalRun1)
        val missed = first.records.filter { it.type == DriveEventType.TURN_SIGNAL_MISSED }.mapNotNull(PastMistake::from).single()
        val turn = course.maneuvers.single { it.index == missed.maneuverIndex }
        val (_, second) = play(goalRun2)
        val sentence = FeedbackMessages.knownSpot(KnownSpotKind.PAST_SIGNAL_MISS, turn, null)
        assertTrue(second.texts.toString(), sentence in second.texts)
        // 사용자가 찍은 지점 문장도 두 회차 모두 나온다.
        demoGoal().hardSpots.forEach { spot ->
            val marked = FeedbackMessages.knownSpot(KnownSpotKind.USER_MARKED, null, spot.label)
            assertTrue(first.texts.toString(), marked in first.texts)
            assertTrue(second.texts.toString(), marked in second.texts)
        }
        assertEquals(0, second.events.count { it == DriveEventType.TURN_SIGNAL_MISSED })
        assertEquals(first.events.count { it == DriveEventType.TURN_SIGNAL_OK } + 1, second.events.count { it == DriveEventType.TURN_SIGNAL_OK })
    }

    @Test
    fun `level 4 run 2 played first has no past mistake preview`() {
        val (_, out) = play(goalRun2, withHistory = false)
        assertTrue(out.texts.toString(), out.texts.none { it.contains("지난번") })
        assertEquals(demoGoal().hardSpots.size, out.spoken.count { it == FeedbackType.KNOWN_SPOT_PREVIEW })
    }

    private companion object {
        val COURSE_FILES = listOf("demo_pnu.json", "demo_goal.json")
    }
}
