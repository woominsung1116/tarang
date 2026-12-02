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
import com.taraang.app.domain.model.GuidanceInput
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonPrimitive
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
        /** 발화 시각(ms, 로그 시작 기준). 시뮬레이터는 로그 프레임(0.5초)마다, 앱은 0.25초마다 판정해 한 프레임까지 차이를 허용한다. */
        val spokenAt: List<Long> = emptyList(),
        /** 길 안내 종류 순서(near/far/straight/arrive/start/off/back). */
        val guidance: List<String> = emptyList(),
        /** 코스 선 입력으로 코스 끝에 닿은 첫 시각(TickResult.courseFinished). */
        val finishedAt: Long? = null,
        /** 기록마다 붙인 코스 지점 번호 [[타입, 번호 또는 null], ...]. 내비 없음 시험 판에만 있다(시연 자산 5개는 파일을 그대로 둔다). */
        val eventManeuvers: List<kotlinx.serialization.json.JsonArray>? = null,
    )

    private data class Outcome(
        val spoken: List<FeedbackType>,
        val events: List<DriveEventType>,
        val texts: List<String>,
        val records: List<DriveEvent>,
        val times: List<Long> = emptyList(),
        val finishedAt: Long? = null,
        /** 발화마다 경고음으로 냈는가(FeedbackMessage.alert). */
        val alerts: List<Boolean> = emptyList(),
    ) {
        /** 길 안내 문장을 종류로(시뮬레이터 feedback_sim.Result.guidance와 같은 이름). */
        val guidance: List<String>
            get() = spoken.indices.filter { spoken[it].isGuidance }.map { k ->
                val t = texts[k]
                when {
                    spoken[k] == FeedbackType.TURN_GUIDANCE -> "near"
                    t == FeedbackMessages.GUIDANCE_OFF_COURSE -> "off"
                    t == FeedbackMessages.GUIDANCE_BACK_ON_COURSE -> "back"
                    t == FeedbackMessages.GUIDANCE_ARRIVE -> "arrive"
                    t == FeedbackMessages.GUIDANCE_STRAIGHT -> "straight"
                    t.startsWith("출발점") -> "start"
                    t.contains("미터 앞에서") -> "far"
                    else -> "?$t"
                }
            }
    }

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
    private fun play(
        replayFile: File,
        courseId: String? = null,
        settings: FeedbackSettings = FeedbackSettings(),
        withHistory: Boolean = true,
        // 시연 재생은 내비 입력(DriveControllerImpl과 같다). 내비 없음 시험 판은 코스를 내비에 보내지 않은 시작과 같은 코스 선 입력.
        guidanceInput: GuidanceInput = if (replayFile.name == COURSE_ONLY) GuidanceInput.COURSE_LINE else GuidanceInput.NAVI,
    ): Pair<String, Outcome> {
        val log = (ReplayLogParser.parse(replayFile.readText()) as AppResult.Ok).value
        val wanted = courseId ?: log.courseId
        // 다른 코스로 대신 돌리면 경로·지점이 안 맞아도 신호 기반 단언은 통과해 버린다. 없으면 실패시킨다.
        val course = bundledCourses().firstOrNull { it.id == wanted }
            ?: throw AssertionError("${replayFile.name}: courseId ${wanted}가 번들 코스($COURSE_FILES)에 없음")
        val history = expectedFor(replayFile).historyFrom?.takeIf { withHistory }?.let { File(replayFile.parentFile, it) }
        val engine = FeedbackEngine("demo", course, settings, memory = memoryFor(course, history), guidanceInput = guidanceInput)
        val availability = SignalAvailability(SignalKey.entries.associateWith { SignalStatus.AVAILABLE })

        val spoken = mutableListOf<FeedbackType>()
        val texts = mutableListOf<String>()
        val times = mutableListOf<Long>()
        val alerts = mutableListOf<Boolean>()
        var finishedAt: Long? = null
        val records = mutableListOf<DriveEvent>()
        val tickMs = 250L
        var frameIdx = 0
        var now = 0L
        val end = log.frames.last().offsetMs + tickMs
        while (now <= end) {
            while (frameIdx + 1 < log.frames.size && log.frames[frameIdx + 1].offsetMs <= now) frameIdx++
            val f = log.frames[frameIdx]
            val r = engine.tick(f.vehicle.copy(timestampMs = f.offsetMs), f.naviAt(f.offsetMs), availability, now)
            r.message?.let {
                spoken += it.type
                texts += it.text
                times += now
                alerts += it.alert
            }
            if (r.courseFinished && finishedAt == null) finishedAt = now
            records += r.events
            now += tickMs
        }
        val events = records.map { it.type }
        println("${replayFile.name} → spoken=$spoken events=$events")
        return log.courseId to Outcome(spoken, events, texts, records, times, finishedAt, alerts)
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

            assertMatches(replay, expected)
        }
    }

    private fun assertMatches(replay: File, expected: Expected) {
        val (courseId, out) = play(replay)
        assertEquals("${replay.name} courseId", expected.courseId, courseId)
        assertEquals("${replay.name} 발화", expected.spoken, out.spoken.map { it.name })
        assertEquals("${replay.name} 발화 시각 수", expected.spokenAt.size, out.times.size)
        expected.spokenAt.zip(out.times).forEachIndexed { k, (want, got) ->
            assertTrue("${replay.name} ${k}번째 발화 ${expected.spoken[k]}: 시뮬레이터 ${want}ms, 앱 ${got}ms", kotlin.math.abs(want - got) <= FRAME_MS)
        }
        assertEquals("${replay.name} 길 안내 종류", expected.guidance, out.guidance)
        expected.events.forEach { (type, count) ->
            val known = DriveEventType.entries.firstOrNull { it.name == type } ?: throw AssertionError("${replay.name}: 모르는 이벤트 $type")
            assertEquals("${replay.name} $type 횟수", count, out.events.count { it == known })
        }
        assertEquals("${replay.name} 코스 끝", expected.finishedAt == null, out.finishedAt == null)
        expected.finishedAt?.let { assertTrue("${replay.name} 코스 끝 시각 $it / ${out.finishedAt}", kotlin.math.abs(it - out.finishedAt!!) <= FRAME_MS) }
        expected.eventManeuvers?.let { want ->
            val wanted = want.map { it[0].jsonPrimitive.content to it[1].jsonPrimitive.intOrNull }
            assertEquals("${replay.name} 기록 지점", wanted, out.records.map { it.type.name to it.maneuverIndex })
        }
    }

    /**
     * 내비 없음 판(시험 전용 자산 src/test/resources/replay, 앱 시연 목록 밖): 하이라이트에서 내비 회전을 뺀 로그로
     * 코스 선 입력·출발점·이탈/복귀·코스 끝을 두 구현이 같게 내는지 본다(course-engine test_replays와 같은 기대 파일).
     */
    @Test
    fun `without the navi the course line input matches the simulator - start, off and back, turns, end`() {
        val replay = File("src/test/resources/replay/$COURSE_ONLY")
        val expected = json.decodeFromString(Expected.serializer(), File(replay.parentFile, replay.name.removeSuffix(".json") + ".expected.json").readText())
        assertTrue(expected.guidance.containsAll(listOf("start", "off", "back", "near", "arrive")))
        assertNotNull(expected.finishedAt)
        assertNotNull(expected.eventManeuvers)
        // 두 번째 이탈은 observed 구간(810~940m, 30km/h) 안에서 시속 약 48로 벗어난다. 멈춘 진행 거리의 구간 값으로 과속을 판정하지 않는다.
        assertEquals(0, expected.events["SPEEDING"])
        assertEquals(2, expected.events["OFF_COURSE"])
        assertMatches(replay, expected)
    }

    /** 길 안내 음성 설정은 말할지만 정한다: 회전 판정 입력은 같아 기록(이벤트 종류·시각)이 켬·끔에서 같다(course-engine test_replays와 같은 약속). */
    @Test
    fun `the guidance voice setting does not change what is recorded`() {
        for (replay in replays() + File("src/test/resources/replay/$COURSE_ONLY")) {
            val (_, on) = play(replay, settings = FeedbackSettings(guidanceVoice = true))
            val (_, off) = play(replay, settings = FeedbackSettings(guidanceVoice = false))
            assertEquals(replay.name, on.records.map { it.type to it.timestampMs }, off.records.map { it.type to it.timestampMs })
            assertTrue(replay.name, off.spoken.none { it.isGuidance })
        }
    }

    /**
     * 앱 재생은 스피커가 말하는 동안(speaking) 일반 문장을 미루고, 회전 임박 안내는 코칭을 끊으며, 4초 넘게 기다린 길 안내는 버린다.
     * 기대 파일은 speaking 없이 만든다. 모든 문장이 앞 문장이 끝난 뒤(발화 길이 모형 [modeledSpeechMs])에 나오면
     * 이 셋 중 어느 것도 일어나지 않아 실제 재생에서도 같은 문장이 빠짐없이 나온다.
     */
    @Test
    fun `no demo sentence starts while the previous one is still being spoken`() {
        for (replay in replays()) {
            val (_, out) = play(replay)
            for (k in 1 until out.times.size) {
                val ends = out.times[k - 1] + modeledSpeechMs(out.texts[k - 1])
                assertTrue(
                    "${replay.name}: \"${out.texts[k - 1]}\"(${out.times[k - 1]}ms~${ends}ms) 끝나기 전 ${out.times[k]}ms에 \"${out.texts[k]}\"",
                    out.times[k] >= ends,
                )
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
        assertTrue(withPreview.spoken.toString(), FeedbackType.SCHOOL_ZONE_AHEAD in withPreview.spoken)
        assertTrue(FeedbackType.SCHOOL_ZONE_AHEAD !in byDefault.spoken)
        assertEquals(byDefault.events.groupingBy { it }.eachCount(), withPreview.events.groupingBy { it }.eachCount())
    }

    @Test
    fun `level 1 demo misses a turn signal`() {
        val (_, out) = play(File(assets, "replay/demo_l1_signal_miss.json"))
        assertTrue(out.toString(), DriveEventType.TURN_SIGNAL_MISSED in out.events)
        assertSignalContrast(out)
    }

    /**
     * 깜빡이 대비 장면(1단계 시연·발표 하이라이트, 회전 셋): 1·2번째 회전은 "곧 …이에요. 깜빡이를 켜 주세요."를 듣고 켜서 재안내가 없다.
     * 연속 OK 2번이라 3번째 회전 임박 문장은 깜빡이 말 없이 "곧 오늘 연습할 우회전 구간이에요."만 나오고(연습 기술 예고가 합쳐진 임박 문장),
     * 끝까지 안 켜서 바로 다음 문장이 재안내 "깜빡이를 켜 주세요."다.
     */
    private fun assertSignalContrast(out: Outcome) {
        val near = out.texts.withIndex().filter { (k, _) -> out.spoken[k] == FeedbackType.TURN_GUIDANCE }
        assertEquals(out.texts.toString(), 3, near.size)
        assertTrue(near[0].value.endsWith(FeedbackMessages.TURN_SIGNAL))
        assertTrue(near[1].value.endsWith(FeedbackMessages.TURN_SIGNAL))
        assertEquals("곧 오늘 연습할 우회전 구간이에요.", near[2].value)
        val reminders = out.spoken.withIndex().filter { it.value == FeedbackType.TURN_SIGNAL_MISSING }
        assertEquals(out.texts.toString(), 1, reminders.size)
        assertEquals(near[2].index + 1, reminders.single().index)
        assertEquals(FeedbackMessages.TURN_SIGNAL, out.texts[reminders.single().index])
        // 세 번째 임박 문장은 깜빡이 말을 뺐다: 이 재안내가 그 회전의 첫 깜빡이 말이라 경고음 없이 말한다.
        assertEquals(listOf(false), reminders.map { out.alerts[it.index] })
        assertEquals(listOf(DriveEventType.TURN_SIGNAL_OK, DriveEventType.TURN_SIGNAL_OK, DriveEventType.TURN_SIGNAL_MISSED), out.events.filter { it.name.startsWith("TURN_SIGNAL") })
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

    /** 발표 5분 시연(docs/PT_DEMO_5MIN.md): 1단계 시연 코스 한 바퀴에 장면이 한 번씩, 3분 안에, 실차 경고(ENGINE)만. */
    @Test
    fun `presentation highlight shows each scene once on the level 1 demo course`() {
        val file = File(assets, "replay/demo_pt_highlight.json")
        val log = (ReplayLogParser.parse(file.readText()) as AppResult.Ok).value
        val l1 = (ReplayLogParser.parse(File(assets, "replay/demo_l1_signal_miss.json").readText()) as AppResult.Ok).value
        assertEquals("지난 주행 비교가 되도록 1단계 시연과 같은 코스", l1.courseId, log.courseId)
        val (_, out) = play(file)
        assertEquals(
            listOf(FeedbackType.NEW_WARNING, FeedbackType.HARD_BRAKE_REPEAT, FeedbackType.SCHOOL_ZONE_SPEED, FeedbackType.TURN_SIGNAL_MISSING),
            out.spoken.filterNot { it.isGuidance },
        )
        assertSignalContrast(out)
        assertEquals(FeedbackMessages.GUIDANCE_ARRIVE, out.texts.last())
        assertEquals(setOf(WarningType.ENGINE), log.frames.flatMap { it.vehicle.activeWarnings }.toSet())
        assertTrue("3분 안", log.frames.last().offsetMs - log.frames.first().offsetMs <= 180_000)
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
        // 사용자가 찍은 지점 문장도 두 회차 모두 나온다(회전 위 지점은 길 안내 임박 문장 "곧 {회전}이에요." 뒤에 "곧"을 떼고 붙는다.
        // 임박 문장 길이 상한에 걸리면 뒷문장 "천천히 살피세요."는 빠진다: 지점 이름이 든 첫 문장으로 본다).
        demoGoal().hardSpots.forEach { spot ->
            val marked = markedPart(spot.label)
            assertTrue(first.texts.toString(), first.texts.any { it.contains(marked) })
            assertTrue(second.texts.toString(), second.texts.any { it.contains(marked) })
        }
        assertEquals(0, second.events.count { it == DriveEventType.TURN_SIGNAL_MISSED })
        assertEquals(first.events.count { it == DriveEventType.TURN_SIGNAL_OK } + 1, second.events.count { it == DriveEventType.TURN_SIGNAL_OK })
    }

    /** 표시해 둔 지점 예고의 첫 문장에서 "곧"을 뗀 것("표시해 두신 X 지점이에요."). */
    private fun markedPart(label: String): String =
        FeedbackMessages.knownSpot(KnownSpotKind.USER_MARKED, null, label).removePrefix("곧 ").substringBefore(". ") + "."

    @Test
    fun `level 4 run 2 played first has no past mistake preview`() {
        val (_, out) = play(goalRun2, withHistory = false)
        assertTrue(out.texts.toString(), out.texts.none { it.contains("지난번") })
        val marked = demoGoal().hardSpots.map { markedPart(it.label) }
        assertEquals(demoGoal().hardSpots.size, out.texts.count { t -> marked.any { t.contains(it) } })
    }

    private companion object {
        val COURSE_FILES = listOf("demo_pnu.json", "demo_goal.json")
        const val COURSE_ONLY = "demo_pt_highlight_course_only.json"
        const val FRAME_MS = 500L
    }
}
