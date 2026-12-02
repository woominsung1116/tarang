package com.taraang.app.feedback

import com.taraang.app.core.Geo
import com.taraang.app.core.LatLng
import com.taraang.app.domain.model.Course
import com.taraang.app.domain.model.CourseMemory
import com.taraang.app.domain.model.DataConfidence
import com.taraang.app.domain.model.DriveEventType
import com.taraang.app.domain.model.FeedbackMessage
import com.taraang.app.domain.model.FeedbackSettings
import com.taraang.app.domain.model.FeedbackType
import com.taraang.app.domain.model.GuidanceInput
import com.taraang.app.domain.model.ShownSpeedLimit
import com.taraang.app.domain.model.HardSpot
import com.taraang.app.domain.model.Skill
import com.taraang.app.domain.model.SpeedLimitSource
import com.taraang.app.domain.model.SpeedLimitSpan
import com.taraang.app.domain.model.farFromStartM
import com.taraang.app.domain.model.startPoint
import com.taraang.app.domain.signal.NaviSnapshot
import com.taraang.app.domain.signal.NextTurn
import com.taraang.app.domain.signal.RouteStatus
import com.taraang.app.domain.signal.SignalAvailability
import com.taraang.app.domain.signal.SignalKey
import com.taraang.app.domain.signal.SignalStatus
import com.taraang.app.domain.signal.TurnKind
import com.taraang.app.domain.signal.TurnSignalState
import com.taraang.app.domain.signal.VehicleSnapshot
import com.taraang.app.domain.signal.WarningType
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** 길 안내(ARCHITECTURE.md 5장 "길 안내"): 코스 선 기준 회전 안내와 코칭의 합침·중재. */
class GuidanceTest {

    private class Drive(
        course: Course,
        guidance: Boolean = true,
        memory: CourseMemory = CourseMemory.EMPTY,
        val availability: SignalAvailability = SignalAvailability(SignalKey.entries.associateWith { SignalStatus.AVAILABLE }),
        guidanceInput: GuidanceInput = GuidanceInput.NAVI,
    ) {
        val engine = FeedbackEngine("s1", course, FeedbackSettings(), memory = memory, guidance = guidance, guidanceInput = guidanceInput)
        var now = 10_000L
        var position: LatLng = START
        var kmh = 30.0
        var vehicle = VehicleSnapshot(turnSignal = TurnSignalState.OFF, brakePressed = false)
        var navi = NaviSnapshot()
        var speaking = false
        /** 내비 TBT 콜백이 틱마다 온다(nextTurn이 있으면 그 틱에 받은 것). false면 [navi]의 nextTurnAtMs를 그대로 둔다(내비가 멈춤). */
        var tbtCallbacks = true
        /** true면 말한 문장마다 [modeledSpeechMs] 동안 스피커가 말하는 중이다(앱 재생과 같은 speaking 입력). */
        var speechModel = false
        private var speakingUntil = 0L
        var traveledM = 0.0
        val heard = mutableListOf<Pair<Double, FeedbackMessage>>() // (주행 거리, 문장)
        val events = mutableListOf<DriveEventType>()
        val records = mutableListOf<com.taraang.app.domain.model.DriveEvent>()
        var last: TickResult? = null

        fun run(untilM: Double, tickMs: Long = 250, each: Drive.() -> Unit = {}) {
            while (traveledM < untilM) {
                now += tickMs
                val step = kmh / 3.6 * tickMs / 1000.0
                traveledM += step
                position = position.north(step)
                each()
                if (tbtCallbacks && navi.nextTurn != null) navi = navi.copy(nextTurnAtMs = now)
                val busy = speaking || (speechModel && now < speakingUntil)
                val r = engine.tick(vehicle, navi.copy(timestampMs = now, position = position), availability, now, busy)
                r.message?.let {
                    heard += traveledM to it
                    speakingUntil = now + modeledSpeechMs(it.text)
                }
                events += r.events.map { it.type }
                records += r.events
                last = r
            }
        }

        fun texts() = heard.map { it.second.text }
        fun of(type: FeedbackType) = heard.filter { it.second.type == type }
    }

    private val rightAt300 = maneuver(0, Skill.RIGHT_TURN, 300.0)

    /** 코스에 다른 기술이 있으면 우회전은 연습 기술이 아니라 예고를 합치지 않는다(SkillPreviewRule.practiceSkills). 시험 범위 밖에 둔다. */
    private val farMerge = maneuver(9, Skill.MERGE, 4_900.0)

    @Test
    fun `a turn gets a far notice and one near sentence with the turn signal, before the turn`() {
        val d = Drive(testCourse(listOf(maneuver(0, Skill.RIGHT_TURN, 600.0), farMerge)))
        d.kmh = 50.0
        d.run(620.0)
        val guidance = d.heard.filter { it.second.type.isGuidance && it.first < 600.0 }
        assertEquals(guidance.toString(), 2, guidance.size)
        val (farAt, far) = guidance[0]
        assertEquals(FeedbackType.ROUTE_GUIDANCE, far.type)
        assertEquals("300미터 앞에서 우회전이에요.", far.text)
        assertTrue("먼 예고 거리 ${600 - farAt}", 600 - farAt in 250.0..310.0)
        val (nearAt, near) = guidance[1]
        assertEquals(FeedbackType.TURN_GUIDANCE, near.type)
        assertEquals("곧 우회전이에요. 깜빡이를 켜 주세요.", near.text)
        // 깜빡이 안내 거리 50m + 50km/h × 6.5초 ≈ 140m 전.
        assertTrue("임박 안내 거리 ${600 - nearAt}", 600 - nearAt in 130.0..145.0)
        // 그래도 깜빡이를 안 켠 채 다가가면 깜빡이 안내가 한 번 더 따로, 기존 시점(50m 안)에 나온다. 회전당 최대 3문장.
        val (nagAt, nag) = d.of(FeedbackType.TURN_SIGNAL_MISSING).single()
        assertEquals(FeedbackMessages.TURN_SIGNAL, nag.text)
        // 임박 안내가 이미 깜빡이를 말했는데 안 켰다: 경고음.
        assertTrue(nag.alert)
        assertTrue("깜빡이 안내 거리 ${600 - nagAt}", 600 - nagAt in 40.0..50.0)
        // 기록 판정(40m)은 그대로 한다.
        assertEquals(listOf(DriveEventType.TURN_SIGNAL_MISSED), d.events.filter { it.name.startsWith("TURN_SIGNAL") })
    }

    @Test
    fun `slow driving announces nearer, but never closer than the floor`() {
        val d = Drive(testCourse(listOf(maneuver(0, Skill.RIGHT_TURN, 400.0)), lengthM = 1_000.0))
        d.kmh = 20.0
        d.run(410.0)
        val (nearAt, _) = d.of(FeedbackType.TURN_GUIDANCE).single()
        assertTrue("임박 안내 거리 ${400 - nearAt}", 400 - nearAt in 83.0..88.0)
        val (farAt, _) = d.of(FeedbackType.ROUTE_GUIDANCE).single()
        assertTrue("먼 예고 거리 ${400 - farAt}", 400 - farAt in 195.0..201.0)
    }

    @Test
    fun `with the right signal already on the near sentence drops the advice and no reminder follows`() {
        val d = Drive(testCourse(listOf(rightAt300, farMerge)))
        d.vehicle = d.vehicle.copy(turnSignal = TurnSignalState.RIGHT)
        d.run(310.0)
        assertEquals("곧 우회전이에요.", d.of(FeedbackType.TURN_GUIDANCE).single().second.text)
        assertTrue(d.of(FeedbackType.TURN_SIGNAL_MISSING).isEmpty())
    }

    @Test
    fun `the near sentence ends and the driver gets at least two seconds before the reminder, at 20 30 and 50 km per h`() {
        // 임박 문장: 사전 무음 0.4초 + "곧 우회전이에요. 깜빡이를 켜 주세요." 재생 실측 약 3.8초. 그 뒤 2초 이상 숨을 고른 다음 깜빡이 안내 시점이 와야 한다.
        for (kmh in listOf(20.0, 30.0, 50.0)) {
            val d = Drive(testCourse(listOf(maneuver(0, Skill.RIGHT_TURN, 400.0), farMerge)))
            d.kmh = kmh
            d.run(410.0)
            val nearAt = d.of(FeedbackType.TURN_GUIDANCE).single().first
            val nagAt = d.of(FeedbackType.TURN_SIGNAL_MISSING).single().first
            val gapS = (nagAt - nearAt) / (kmh / 3.6) - (0.4 + 3.8)
            assertTrue("$kmh km/h: 임박 ${400 - nearAt}m, 깜빡이 ${400 - nagAt}m, 숨 고르기 ${gapS}초", gapS >= 2.0)
        }
    }

    @Test
    fun `turning the signal on after the near sentence means no reminder`() {
        val d = Drive(testCourse(listOf(maneuver(0, Skill.RIGHT_TURN, 400.0), farMerge)))
        d.kmh = 30.0
        d.run(410.0) { if (heard.any { it.second.type == FeedbackType.TURN_GUIDANCE }) vehicle = vehicle.copy(turnSignal = TurnSignalState.RIGHT) }
        assertEquals("곧 우회전이에요. 깜빡이를 켜 주세요.", d.of(FeedbackType.TURN_GUIDANCE).single().second.text)
        assertTrue(d.of(FeedbackType.TURN_SIGNAL_MISSING).isEmpty())
        assertTrue(d.events.contains(DriveEventType.TURN_SIGNAL_OK))
    }

    /** 우회전 [turnsAtM]마다 60m 전에 켜고 지난 뒤 10m에서 끈다. [missed] 번째 회전은 끝까지 안 켠다. */
    private fun Drive.signalTurns(turnsAtM: List<Double>, missed: Set<Int>) {
        val k = turnsAtM.indexOfFirst { traveledM < it + 10 }
        val on = k >= 0 && k !in missed && turnsAtM[k] - traveledM <= 60
        vehicle = vehicle.copy(turnSignal = if (on) TurnSignalState.RIGHT else TurnSignalState.OFF)
    }

    private val fourRights = listOf(400.0, 800.0, 1_200.0, 1_600.0)

    private fun fourRightsDrive(missed: Set<Int>): Drive {
        val d = Drive(testCourse(fourRights.mapIndexed { i, at -> maneuver(i, Skill.RIGHT_TURN, at) } + farMerge))
        d.kmh = 40.0
        d.run(1_620.0) { signalTurns(fourRights, missed) }
        return d
    }

    @Test
    fun `after two turns signalled in time the next near sentence drops the signal advice`() {
        val d = fourRightsDrive(missed = emptySet())
        assertEquals(List(4) { DriveEventType.TURN_SIGNAL_OK }, d.events.filter { it.name.startsWith("TURN_SIGNAL") })
        val near = d.of(FeedbackType.TURN_GUIDANCE).map { it.second.text }
        assertEquals(near.toString(), 4, near.size)
        // OK 2번 뒤: 3·4번째 임박 문장에 "깜빡이를 켜 주세요"가 없다.
        assertTrue(near[0].endsWith(FeedbackMessages.TURN_SIGNAL))
        assertTrue(near[1].endsWith(FeedbackMessages.TURN_SIGNAL))
        assertEquals("곧 우회전이에요.", near[2])
        assertEquals("곧 우회전이에요.", near[3])
        assertTrue(d.of(FeedbackType.TURN_SIGNAL_MISSING).isEmpty())
    }

    @Test
    fun `a quiet turn left unsignalled still gets the reminder, and the next turn gets the advice back`() {
        val d = fourRightsDrive(missed = setOf(2))
        assertEquals(
            listOf(DriveEventType.TURN_SIGNAL_OK, DriveEventType.TURN_SIGNAL_OK, DriveEventType.TURN_SIGNAL_MISSED, DriveEventType.TURN_SIGNAL_OK),
            d.events.filter { it.name.startsWith("TURN_SIGNAL") },
        )
        val texts = d.texts()
        val third = texts.indexOfFirst { it == "곧 우회전이에요." }
        assertTrue(texts.toString(), third >= 0)
        // 깜빡이 말을 뺀 회전에서도 안 켠 채 다가가면 바로 다음 문장이 재안내다.
        assertEquals(FeedbackMessages.TURN_SIGNAL, texts[third + 1])
        assertEquals(FeedbackType.TURN_SIGNAL_MISSING, d.heard[third + 1].second.type)
        // 이 회전에서는 깜빡이를 처음 말하는 것이라 경고음이 아니다.
        assertFalse(d.heard[third + 1].second.alert)
        assertTrue("재안내는 그 회전 전", d.heard[third + 1].first < fourRights[2])
        // 놓친 뒤 다음 회전은 다시 붙인다.
        val near = d.of(FeedbackType.TURN_GUIDANCE).map { it.second.text }
        assertEquals(near.toString(), "곧 우회전이에요. 깜빡이를 켜 주세요.", near[3])
    }

    @Test
    fun `the streak counts only turns in a row - ok, missed, ok keeps the advice`() {
        val d = fourRightsDrive(missed = setOf(1))
        val near = d.of(FeedbackType.TURN_GUIDANCE).map { it.second.text }
        assertEquals(near.toString(), 4, near.size)
        assertTrue(near.toString(), near.all { it.endsWith(FeedbackMessages.TURN_SIGNAL) })
    }

    @Test
    fun `turns close together are said in one sentence and the second gets nothing more`() {
        val d = Drive(testCourse(listOf(maneuver(0, Skill.RIGHT_TURN, 400.0), maneuver(1, Skill.RIGHT_TURN, 480.0), farMerge)))
        d.kmh = 50.0
        d.run(500.0)
        val guidance = d.heard.filter { it.second.type.isGuidance }.map { it.second.text }
        assertEquals(listOf("300미터 앞에서 우회전이에요.", "곧 우회전한 뒤 바로 우회전이에요. 깜빡이를 켜 주세요."), guidance.take(2))
        assertEquals(guidance.toString(), 2, guidance.size)
    }

    @Test
    fun `a practice skill preview is merged into the near sentence instead of a separate one`() {
        val d = Drive(testCourse(listOf(maneuver(0, Skill.LEFT_TURN_UNKNOWN, 400.0)), lengthM = 1_000.0))
        d.run(410.0)
        assertTrue(d.of(FeedbackType.SKILL_PREVIEW).isEmpty())
        assertEquals("곧 신호가 확인되지 않은 좌회전이에요. 천천히 살피고 도세요. 깜빡이를 켜 주세요.", d.of(FeedbackType.TURN_GUIDANCE).single().second.text)
    }

    @Test
    fun `a known spot on the turn is merged into the near sentence`() {
        val course = testCourse(listOf(maneuver(0, Skill.RIGHT_TURN, 400.0)), lengthM = 1_000.0).copy(level = 4)
        val memory = CourseMemory(hardSpots = emptyList(), lastMistakes = listOf(com.taraang.app.domain.model.PastMistake(com.taraang.app.domain.model.PastMistakeKind.SIGNAL_MISSED, null, 0)))
        val d = Drive(course, memory = memory)
        d.run(410.0)
        assertTrue(d.of(FeedbackType.KNOWN_SPOT_PREVIEW).isEmpty())
        // 지난 기록 기반 예고라 "미리 켜 주세요"는 그대로 둔다(지금 신호를 보고 하는 말이 아니다).
        assertEquals("곧 지난번 깜빡이를 놓친 우회전 구간이에요. 미리 켜 주세요.", d.of(FeedbackType.TURN_GUIDANCE).single().second.text)
    }

    @Test
    fun `guidance is a separate lane - it does not use up coaching gaps or the per-drive cap`() {
        val turns = (0 until 14).map { maneuver(it, Skill.RIGHT_TURN, 300.0 + it * 400.0) }
        val d = Drive(testCourse(turns, lengthM = 6_000.0))
        d.run(5_900.0)
        assertEquals(14, d.of(FeedbackType.TURN_GUIDANCE).size) // 상한 12회와 무관하게 회전마다
        // 코칭으로 센 것은 깜빡이 안내뿐(전용 상한 6)이다. 길 안내는 세지 않는다.
        assertEquals(6, d.of(FeedbackType.TURN_SIGNAL_MISSING).size)
        assertEquals(6, d.engine.spokenCount)
    }

    @Test
    fun `a near sentence may be chosen while speaking, a far notice waits`() {
        val d = Drive(testCourse(listOf(rightAt300), lengthM = 800.0))
        d.speaking = true
        d.run(310.0)
        assertTrue(d.of(FeedbackType.ROUTE_GUIDANCE).isEmpty())
        assertEquals(1, d.of(FeedbackType.TURN_GUIDANCE).size)
    }

    @Test
    fun `a new warning wins over the near sentence in the same tick, which follows on a later tick`() {
        val d = Drive(testCourse(listOf(rightAt300), lengthM = 800.0))
        var raised = false
        d.run(310.0) {
            if (!raised && traveledM >= 300 - 80) {
                raised = true
                vehicle = vehicle.copy(activeWarnings = setOf(WarningType.ENGINE))
            }
        }
        val types = d.heard.map { it.second.type }
        assertTrue(types.toString(), types.indexOf(FeedbackType.NEW_WARNING) >= 0)
        assertEquals(1, d.of(FeedbackType.TURN_GUIDANCE).size)
    }

    @Test
    fun `no guidance after the turn when the window was missed`() {
        // 임박 창을 다른 경고로 계속 막은 경우: 회전 30m 안부터는 말하지 않는다.
        val blocked = Drive(testCourse(listOf(rightAt300), lengthM = 800.0))
        blocked.vehicle = blocked.vehicle.copy(activeWarnings = setOf(WarningType.ENGINE))
        blocked.run(400.0) {
            // 매 틱 새 경고가 켜졌다 꺼졌다 해서 임박 창 내내 경고가 이긴다.
            vehicle = if (traveledM in 200.0..272.0) vehicle.copy(activeWarnings = if (vehicle.activeWarnings.isEmpty()) setOf(WarningType.ENGINE) else emptySet()) else vehicle
        }
        val late = blocked.of(FeedbackType.TURN_GUIDANCE).filter { it.first > 300 - 30 }
        assertTrue(late.toString(), late.isEmpty())
    }

    @Test
    fun `off course gets one sentence, repeated only after a minute, and a short note on return`() {
        val d = Drive(testCourse(emptyList(), lengthM = 3_000.0))
        d.run(100.0)
        // 동쪽으로 120m 벗어나 머문다.
        d.position = d.position.east(120.0)
        d.kmh = 0.0
        val heard = mutableListOf<String>()
        repeat(70 * 4) {
            d.now += 250
            val r = d.engine.tick(d.vehicle, d.navi.copy(timestampMs = d.now, position = d.position), d.availability, d.now, false)
            r.message?.let { heard += it.text }
        }
        assertEquals(heard.toString(), 2, heard.count { it == FeedbackMessages.GUIDANCE_OFF_COURSE })
        d.position = d.position.east(-120.0)
        var back: String? = null
        repeat(8) {
            d.now += 250
            d.engine.tick(d.vehicle, d.navi.copy(timestampMs = d.now, position = d.position), d.availability, d.now, false).message?.let { back = it.text }
        }
        assertEquals(FeedbackMessages.GUIDANCE_BACK_ON_COURSE, back)
    }

    @Test
    fun `before joining the course the driver hears the distance to the start once`() {
        val course = testCourse(listOf(maneuver(0, Skill.RIGHT_TURN, 900.0)), lengthM = 2_000.0)
        val d = Drive(course)
        d.position = START.east(320.0)
        d.kmh = 0.0
        repeat(20) {
            d.now += 250
            val r = d.engine.tick(d.vehicle, d.navi.copy(timestampMs = d.now, position = d.position), d.availability, d.now, false)
            r.message?.let { d.heard += 0.0 to it }
            d.last = r
        }
        assertEquals(listOf("출발점까지 약 300미터예요. 지도에 표시된 출발점으로 가 주세요."), d.texts())
        assertEquals(320.0, d.last!!.farFromStartM!!, 1.0)
    }

    @Test
    fun `the end of the course is announced once and closes a course-guided drive`() {
        val d = Drive(testCourse(listOf(rightAt300), lengthM = 700.0))
        d.run(700.0)
        assertEquals(1, d.texts().count { it == FeedbackMessages.GUIDANCE_ARRIVE })
        assertTrue(d.last!!.courseFinished)
    }

    @Test
    fun `a long straight is mentioned once after the turn`() {
        val d = Drive(testCourse(listOf(maneuver(0, Skill.RIGHT_TURN, 200.0), maneuver(1, Skill.LEFT_TURN_SIGNALIZED, 1_600.0)), lengthM = 2_000.0))
        d.run(600.0)
        assertEquals(1, d.texts().count { it == FeedbackMessages.GUIDANCE_STRAIGHT })
    }

    @Test
    fun `the screen arrow follows the course turn the voice talks about`() {
        val d = Drive(testCourse(listOf(rightAt300), lengthM = 800.0))
        d.run(100.0)
        val turn = d.last!!.guidanceTurn
        assertNotNull(turn)
        assertEquals(TurnKind.RIGHT, turn!!.kind)
        assertEquals(200.0, turn.distanceM, 10.0)
    }

    @Test
    fun `guidance off speaks no guidance and keeps the practice preview separate`() {
        val on = Drive(testCourse(listOf(maneuver(0, Skill.LEFT_TURN_UNKNOWN, 400.0)), lengthM = 1_000.0), guidance = false)
        on.run(410.0)
        assertTrue(on.heard.none { it.second.type.isGuidance })
        assertEquals(1, on.of(FeedbackType.SKILL_PREVIEW).size)
    }

    @Test
    fun `guidance is on by default (demo replays are built with it)`() {
        assertEquals(FeedbackSettings.GUIDANCE_VOICE_DEFAULT, FeedbackSettings().guidanceVoice)
        assertTrue(FeedbackSettings.GUIDANCE_VOICE_DEFAULT)
    }

    @Test
    fun `the navi turn is the first input even when a course is loaded, and the course takes over after the navi goes quiet`() {
        // 코스 회전은 400m(우회전), 내비는 다른 회전(좌회전 500m)을 말한다: 내비를 따른다(타랑이 말하는 길은 내비와 같아야 한다).
        val d = Drive(testCourse(listOf(maneuver(0, Skill.RIGHT_TURN, 400.0), farMerge)))
        d.kmh = 50.0
        d.run(440.0) { navi = navi.copy(nextTurn = NextTurn(TurnKind.LEFT, (500.0 - traveledM).coerceAtLeast(0.0))) }
        val guidance = d.heard.filter { it.second.type.isGuidance }.map { it.second.text }
        assertEquals(listOf("300미터 앞에서 좌회전이에요.", "곧 좌회전이에요. 깜빡이를 켜 주세요."), guidance)
        assertNull(d.last!!.guidanceTurn)

        // 내비가 5초 넘게 아무 회전도 주지 않으면 코스 선으로 이어 간다.
        val quiet = Drive(testCourse(listOf(maneuver(0, Skill.RIGHT_TURN, 600.0), farMerge)))
        quiet.kmh = 50.0
        quiet.run(100.0) { navi = navi.copy(nextTurn = NextTurn(TurnKind.LEFT, 900.0)) }
        quiet.run(620.0) { navi = navi.copy(nextTurn = null) }
        assertTrue(quiet.heard.any { it.second.text == "곧 우회전이에요. 깜빡이를 켜 주세요." })
    }

    @Test
    fun `when the navi turn is the course turn, the practice preview is merged into the near sentence`() {
        val d = Drive(testCourse(listOf(maneuver(0, Skill.LEFT_TURN_UNKNOWN, 400.0))))
        d.kmh = 50.0
        d.run(420.0) { navi = navi.copy(nextTurn = NextTurn(TurnKind.LEFT, (395.0 - traveledM).coerceAtLeast(0.0))) }
        assertTrue(d.of(FeedbackType.SKILL_PREVIEW).isEmpty())
        assertEquals("곧 신호가 확인되지 않은 좌회전이에요. 천천히 살피고 도세요. 깜빡이를 켜 주세요.", d.of(FeedbackType.TURN_GUIDANCE).single().second.text)
    }

    @Test
    fun `with the navi guiding, leaving the course line is the navi's job - no off-course sentence`() {
        val d = Drive(testCourse(emptyList(), lengthM = 3_000.0))
        d.run(100.0) { navi = navi.copy(nextTurn = NextTurn(TurnKind.RIGHT, 2_000.0)) }
        d.position = d.position.east(150.0)
        d.run(400.0) { navi = navi.copy(nextTurn = NextTurn(TurnKind.RIGHT, 2_000.0 - traveledM)) }
        assertTrue(d.texts().none { it == FeedbackMessages.GUIDANCE_OFF_COURSE })
    }

    @Test
    fun `the distance to start is measured from the real start of the path, not the request point`() {
        val course = testCourse(lengthM = 1_000.0).let { c -> c.copy(origin = START.east(800.0)) }
        assertEquals(START, course.startPoint)
        assertNull(course.farFromStartM(START.north(10.0)))
        assertEquals(1_200.0, course.farFromStartM(START.east(1_200.0))!!, 5.0)
        assertEquals(Geo.distanceM(START, START.east(1_200.0)), course.farFromStartM(START.east(1_200.0))!!, 0.1)
    }

    @Test
    fun `numbers in guidance are rounded to 100 meters with a 100 meter floor`() {
        assertEquals(300, FeedbackMessages.roundedMeters(277.0))
        assertEquals(100, FeedbackMessages.roundedMeters(20.0))
        assertEquals("곧 회전교차로를 지난 뒤 바로 우회전이에요.", FeedbackMessages.guidanceNear(FeedbackMessages.GuidanceTurn.ROUNDABOUT, FeedbackMessages.GuidanceTurn.RIGHT, null, signal = false))
    }

    @Test
    fun `the near sentence is said once when the navi starts talking about a turn the course already announced`() {
        // 코스 선 입력으로 임박 안내를 한 뒤 회전 80m 전에 내비 TBT가 오기 시작한다: 같은 회전이라 다시 말하지 않는다.
        val d = Drive(testCourse(listOf(maneuver(0, Skill.RIGHT_TURN, 600.0), farMerge)))
        d.kmh = 50.0
        d.run(620.0) { navi = navi.copy(nextTurn = if (traveledM >= 520) NextTurn(TurnKind.RIGHT, (600.0 - traveledM).coerceAtLeast(0.0)) else null) }
        assertEquals(d.texts().toString(), 1, d.of(FeedbackType.TURN_GUIDANCE).size)
    }

    @Test
    fun `the near sentence is said once when the navi goes quiet after announcing the turn and the course takes over`() {
        val d = Drive(testCourse(listOf(maneuver(0, Skill.RIGHT_TURN, 600.0), farMerge)))
        d.run(620.0) { navi = navi.copy(nextTurn = if (traveledM < 510) NextTurn(TurnKind.RIGHT, 600.0 - traveledM) else null) }
        assertEquals(d.texts().toString(), 1, d.of(FeedbackType.TURN_GUIDANCE).size)
    }

    @Test
    fun `a one tick gap in the navi turn does not make it a new turn`() {
        val d = Drive(testCourse(emptyList(), lengthM = 3_000.0))
        d.kmh = 50.0
        var gapped = false
        d.run(620.0) {
            val gap = !gapped && traveledM >= 530
            if (gap) gapped = true
            navi = navi.copy(nextTurn = if (gap) null else NextTurn(TurnKind.RIGHT, (600.0 - traveledM).coerceAtLeast(0.0)))
        }
        assertEquals(d.texts().toString(), 1, d.of(FeedbackType.TURN_GUIDANCE).size)
        assertTrue(d.texts().toString(), d.of(FeedbackType.TURN_SIGNAL_MISSING).size <= 1)
    }

    @Test
    fun `a pending back-on-course note does not hold back the near sentence`() {
        val d = Drive(testCourse(listOf(maneuver(0, Skill.RIGHT_TURN, 400.0), farMerge)))
        d.run(150.0)
        d.position = d.position.east(120.0)
        repeat(8 * 4) {
            d.now += 250
            d.engine.tick(d.vehicle, d.navi.copy(timestampMs = d.now, position = d.position), d.availability, d.now, false).message?.let { d.heard += d.traveledM to it }
        }
        assertTrue(d.texts().toString(), FeedbackMessages.GUIDANCE_OFF_COURSE in d.texts())
        d.position = d.position.east(-120.0)
        d.speaking = true // 다른 문장을 말하는 중이라 복귀 안내(일반 길 안내)는 기다린다
        d.run(390.0)
        assertEquals(d.texts().toString(), 1, d.of(FeedbackType.TURN_GUIDANCE).size)
    }

    @Test
    fun `a known spot on the turn keeps the turn direction first in the near sentence`() {
        val turnAt = START.north(400.0)
        val course = testCourse(listOf(maneuver(0, Skill.RIGHT_TURN, 400.0), farMerge), lengthM = 1_000.0).copy(level = 4)
        val marked = Drive(course, memory = CourseMemory(listOf(HardSpot("h1", turnAt, "시장 앞")), emptyList()))
        marked.run(410.0)
        assertEquals(
            "곧 우회전이에요. 표시해 두신 시장 앞 지점이에요. 천천히 살피세요. 깜빡이를 켜 주세요.",
            marked.of(FeedbackType.TURN_GUIDANCE).single().second.text,
        )
        val braked = Drive(course, memory = CourseMemory(emptyList(), listOf(com.taraang.app.domain.model.PastMistake(com.taraang.app.domain.model.PastMistakeKind.HARD_BRAKE, turnAt, null))))
        braked.run(410.0)
        assertEquals(
            // 51자라 길이 상한(50자)에 걸려 예고의 뒷문장이 빠진다
            "곧 우회전이에요. 지난번 급하게 멈춘 곳이에요. 깜빡이를 켜 주세요.",
            braked.of(FeedbackType.TURN_GUIDANCE).single().second.text,
        )
    }

    @Test
    fun `a turn left in the snapshot after the navi stopped calling back is not fresh - the course takes over`() {
        // 스냅샷의 nextTurn은 취소·도착 때만 지워진다. 콜백이 멈추면 남은 값으로 내비 입력을 붙들지 않는다.
        val d = Drive(testCourse(listOf(maneuver(0, Skill.RIGHT_TURN, 600.0), farMerge)))
        d.kmh = 50.0
        d.run(50.0) { navi = navi.copy(nextTurn = NextTurn(TurnKind.LEFT, 900.0)) }
        d.tbtCallbacks = false
        d.run(620.0)
        assertEquals(listOf("곧 우회전이에요. 깜빡이를 켜 주세요."), d.of(FeedbackType.TURN_GUIDANCE).map { it.second.text })
    }

    @Test
    fun `while the navi route is active an empty turn on a long straight keeps the navi as the input`() {
        // 직진만 남은 TBT는 다음 회전 없음(null)으로 온다. 경로가 살아 있으면 코스 선 입력(회전·이탈·출발점 안내)으로 넘어가지 않는다.
        val d = Drive(testCourse(listOf(maneuver(0, Skill.RIGHT_TURN, 600.0), farMerge)))
        d.kmh = 50.0
        d.navi = d.navi.copy(route = RouteStatus.ACTIVE)
        d.run(620.0)
        assertTrue(d.texts().toString(), d.heard.none { it.second.type.isGuidance })
        assertNull(d.last!!.guidanceTurn)
        // 경로가 끝나면(상태를 모름) 코스 선이 이어받는다.
        val after = Drive(testCourse(listOf(maneuver(0, Skill.RIGHT_TURN, 600.0), farMerge)))
        after.kmh = 50.0
        after.run(620.0)
        assertEquals(1, after.of(FeedbackType.TURN_GUIDANCE).size)
    }

    @Test
    fun `every near sentence fits the length cap and names the turn`() {
        val label = "가".repeat(FeedbackMessages.KNOWN_SPOT_LABEL_MAX)
        // 회전 이름을 말하는 예고는 그 회전 지점의 기술로 만든다(연습 기술·지난 기록 예고는 그 지점에만 붙는다).
        val skillsFor = mapOf(
            FeedbackMessages.GuidanceTurn.RIGHT to listOf(Skill.RIGHT_TURN),
            FeedbackMessages.GuidanceTurn.LEFT to listOf(Skill.LEFT_TURN_SIGNALIZED, Skill.LEFT_TURN_UNKNOWN),
            FeedbackMessages.GuidanceTurn.UTURN to listOf(Skill.U_TURN),
            FeedbackMessages.GuidanceTurn.ROUNDABOUT to listOf(Skill.ROUNDABOUT),
        )
        fun leads(kind: FeedbackMessages.GuidanceTurn): List<Pair<String, Boolean>?> = buildList {
            add(null)
            for (sk in skillsFor.getValue(kind)) for (c in DataConfidence.entries) {
                val m = maneuver(0, sk, 100.0, c)
                add(FeedbackMessages.skillPreview(m) to true)
                KnownSpotKind.entries.forEach { k ->
                    listOf(null, m).forEach { mm -> add(FeedbackMessages.knownSpot(k, mm, label) to FeedbackMessages.knownSpotNamesTurn(k, mm)) }
                }
            }
        }
        for (kind in FeedbackMessages.GuidanceTurn.entries) {
            for (then in listOf(null) + FeedbackMessages.GuidanceTurn.entries) {
                for (lead in leads(kind)) for (thenLead in then?.let(::leads) ?: listOf(null)) for (signal in listOf(true, false)) {
                    val text = FeedbackMessages.guidanceNear(kind, then, lead?.first, signal, thenLead?.first, lead?.second ?: false)
                    assertTrue("${text.length}자: $text", text.length <= FeedbackMessages.GUIDANCE_NEAR_MAX_CHARS)
                    assertTrue(text, text.startsWith("곧 ") && text.contains(kind.noun) || (lead?.second == true && text == lead.first))
                    assertCopula(text)
                }
            }
        }
    }

    /** "…이에요/…예요"가 앞말 받침에 맞는가(받침 있으면 "이에요", 없으면 "예요"). "회전교차로이에요" 같은 조사 오류를 잡는다. */
    private fun assertCopula(text: String) {
        for (m in Regex("([가-힣]+)(이에요|예요)").findAll(text)) {
            val last = m.groupValues[1].last()
            val batchim = (last - '가') % 28 != 0
            assertEquals("$text: ${m.value}", if (batchim) "이에요" else "예요", m.groupValues[2])
        }
    }

    @Test
    fun `every guidance sentence uses the copula that fits the turn name`() {
        for (kind in FeedbackMessages.GuidanceTurn.entries) {
            assertCopula(FeedbackMessages.guidanceFar(kind, 300.0))
            for (then in listOf(null) + FeedbackMessages.GuidanceTurn.entries) for (signal in listOf(true, false)) {
                assertCopula(FeedbackMessages.guidanceNear(kind, then, null, signal))
            }
        }
        assertEquals("곧 회전교차로예요.", FeedbackMessages.guidanceNear(FeedbackMessages.GuidanceTurn.ROUNDABOUT, null, null, signal = false))
        assertEquals("300미터 앞에서 회전교차로예요.", FeedbackMessages.guidanceFar(FeedbackMessages.GuidanceTurn.ROUNDABOUT, 300.0))
        assertEquals("곧 우회전한 뒤 바로 회전교차로예요.", FeedbackMessages.guidanceNear(FeedbackMessages.GuidanceTurn.RIGHT, FeedbackMessages.GuidanceTurn.ROUNDABOUT, null, signal = false))
    }

    @Test
    fun `the longest near sentence still leaves the signal reminder before the turn at 30 and 50 km per h`() {
        // 표시해 둔 지점(이름 최대 길이)이 있는 회전: 가장 긴 임박 문장. 말하는 시간을 모형으로 넣어도 재안내가 회전 20m 전보다 먼저 나온다.
        val label = "가".repeat(FeedbackMessages.KNOWN_SPOT_LABEL_MAX)
        for (kmh in listOf(30.0, 50.0)) {
            val course = testCourse(listOf(maneuver(0, Skill.RIGHT_TURN, 600.0), farMerge), lengthM = 1_000.0).copy(level = 4)
            val d = Drive(course, memory = CourseMemory(listOf(HardSpot("h", START.north(600.0), label)), emptyList()))
            d.kmh = kmh
            d.speechModel = true
            d.run(620.0)
            val nag = d.of(FeedbackType.TURN_SIGNAL_MISSING).singleOrNull()
            assertNotNull("$kmh km/h: 재안내 없음 ${d.texts()}", nag)
            assertTrue("$kmh km/h 재안내 ${600 - nag!!.first}m 전", 600 - nag.first > 20.0)
            val near = d.of(FeedbackType.TURN_GUIDANCE).single().second.text
            // 이름이 길면 길이 상한에 걸려 지점 예고가 빠지고 회전 방향·깜빡이 권고만 남는다(짧은 이름은 붙는다: 위 시험).
            assertTrue(near, near.startsWith("곧 우회전이에요.") && near.length <= FeedbackMessages.GUIDANCE_NEAR_MAX_CHARS)
        }
    }

    @Test
    fun `without a navi route there is no speed limit or caution - speed and school zone judging stay silent, guidance still runs`() {
        // 내비 경로 없이 시작하면(설정 "차량 내비에도 코스 보내기" 끔) 에뮬레이터 실측으로 도로 제한속도가 0(→ null)이고 주의 지점도 없다.
        // 그때 과속·보호구역 속도 판정은 기준이 없어 하지 않는다(잘못된 기본값으로 판정하지 않는다). 길 안내·깜빡이 판정은 코스 선으로 돈다.
        val d = Drive(testCourse(listOf(maneuver(0, Skill.SCHOOL_ZONE, 200.0), maneuver(1, Skill.RIGHT_TURN, 600.0), farMerge)))
        d.kmh = 80.0
        d.navi = d.navi.copy(speedLimitKmh = null, cautions = emptyList())
        d.run(620.0)
        val coaching = d.heard.map { it.second.type }.filterNot { it.isGuidance }
        assertTrue(coaching.toString(), coaching.none { it == FeedbackType.SPEED_LIMIT_SUSTAINED || it == FeedbackType.SCHOOL_ZONE_SPEED || it == FeedbackType.SCHOOL_ZONE_AHEAD })
        assertTrue(d.events.toString(), DriveEventType.SPEEDING !in d.events && DriveEventType.SCHOOL_ZONE_SPEEDING !in d.events)
        assertEquals(1, d.of(FeedbackType.TURN_GUIDANCE).size)
        assertTrue(DriveEventType.TURN_SIGNAL_MISSED in d.events)
    }

    @Test
    fun `a drive started without the navi ends at the course end even with the guidance voice off`() {
        val d = Drive(testCourse(listOf(rightAt300), lengthM = 800.0), guidance = false)
        var finished = false
        d.run(795.0) { if (last?.courseFinished == true) finished = true }
        assertTrue(finished || d.last!!.courseFinished)
        assertTrue(d.heard.none { it.second.type.isGuidance })
    }

    @Test
    fun `a turn signal record goes to the turn it judged, not to a nearer school zone point`() {
        // s1002처럼 보호구역 지점(570m)이 우회전(590m)보다 판정 위치(회전 40m 전)에 가깝다: 기록은 회전 지점에 붙는다.
        val d = Drive(testCourse(listOf(maneuver(0, Skill.SCHOOL_ZONE, 570.0), maneuver(1, Skill.RIGHT_TURN, 590.0), farMerge)))
        val records = mutableListOf<com.taraang.app.domain.model.DriveEvent>()
        d.run(610.0) { last?.events?.let { records += it } }
        val judged = records.filter { it.type == DriveEventType.TURN_SIGNAL_MISSED || it.type == DriveEventType.TURN_SIGNAL_OK }
        assertEquals(records.toString(), listOf(1), judged.map { it.maneuverIndex })
    }

    @Test
    fun `without a navi limit only observed course limits judge speed, zone estimates only speak, estimates only show`() {
        fun drive(source: SpeedLimitSource, kmh: Double, naviLimit: Int? = null): Drive {
            val course = testCourse(listOf(farMerge)).copy(speedLimits = listOf(SpeedLimitSpan(100.0, 600.0, 30, source)))
            return Drive(course).also {
                it.kmh = kmh
                it.navi = it.navi.copy(speedLimitKmh = naviLimit)
                it.run(650.0)
            }
        }
        val observed = drive(SpeedLimitSource.OBSERVED, 50.0)
        assertTrue(DriveEventType.SPEEDING in observed.events)
        assertEquals(1, observed.of(FeedbackType.SPEED_LIMIT_SUSTAINED).size)

        val zone = drive(SpeedLimitSource.ZONE_ESTIMATED, 40.0)
        assertEquals(1, zone.of(FeedbackType.SCHOOL_ZONE_SPEED).size)
        assertTrue(zone.events.toString(), DriveEventType.SCHOOL_ZONE_SPEEDING !in zone.events && DriveEventType.SPEEDING !in zone.events)

        val estimated = drive(SpeedLimitSource.ESTIMATED, 50.0)
        assertTrue(estimated.heard.none { !it.second.type.isGuidance })
        assertTrue(estimated.events.none { it == DriveEventType.SPEEDING || it == DriveEventType.SCHOOL_ZONE_SPEEDING })

        // 내비 제한속도가 있으면 그것이 먼저: 내비 60이면 관측 30 구간에서 50km/h는 과속이 아니다.
        val navi = drive(SpeedLimitSource.OBSERVED, 50.0, naviLimit = 60)
        assertTrue(DriveEventType.SPEEDING !in navi.events)
    }

    @Test
    fun `the tick reports the course speed limit span for the screen`() {
        val span = SpeedLimitSpan(0.0, 600.0, 30, SpeedLimitSource.ESTIMATED)
        val d = Drive(testCourse(listOf(farMerge)).copy(speedLimits = listOf(span)))
        d.run(100.0)
        assertEquals(span, d.last!!.speedLimitSpan)
    }

    @Test
    fun `a school zone speeding record goes to the school zone point, else to the nearest point`() {
        // 보호구역 지점(570m) 뒤 우회전(590m)에 더 가까운 곳에서 과속이 기록돼도 보호구역 행에 붙는다.
        fun record(maneuvers: List<com.taraang.app.domain.model.Maneuver>, zoneFromM: Double = 460.0): List<Int?> {
            val d = Drive(testCourse(maneuvers))
            d.kmh = 45.0
            d.navi = d.navi.copy(speedLimitKmh = 30)
            val records = mutableListOf<com.taraang.app.domain.model.DriveEvent>()
            d.run(640.0) {
                navi = navi.copy(cautions = if (traveledM in zoneFromM..640.0) listOf(com.taraang.app.domain.signal.Caution(com.taraang.app.domain.signal.CautionType.SCHOOL_ZONE, 0)) else emptyList())
                last?.events?.let { records += it }
            }
            return records.filter { it.type == DriveEventType.SCHOOL_ZONE_SPEEDING }.map { it.maneuverIndex }
        }
        // 보호구역은 구역(지점은 입구)이라 기록 위치가 입구에서 80m 넘게 떨어져도 그 지점에 붙는다(s1002: 입구 570m, 기록은 그 뒤).
        assertEquals(listOf<Int?>(0), record(listOf(maneuver(0, Skill.SCHOOL_ZONE, 450.0), maneuver(1, Skill.RIGHT_TURN, 600.0), farMerge)))
        // 보호구역 지점이 없으면 지금처럼 가장 가까운 지점(80m 안)
        assertEquals(listOf<Int?>(1), record(listOf(maneuver(1, Skill.RIGHT_TURN, 600.0), farMerge), zoneFromM = 560.0))
    }

    // ---- 코드 리뷰 지적(2026-11). feedback_sim 시험(test_feedback_sim.py)과 같은 장면 ----

    /** 코스(북쪽) 위를 [alongM]까지 [kmhOn]으로 간 뒤 선에서 offCourseM 밖으로 튀어(위치 튐) 동쪽으로 [kmhOff]로 벗어난다. */
    private fun Drive.leaveEast(alongM: Double, kmhOn: Double, kmhOff: Double, offM: Double = 400.0) {
        kmh = kmhOn
        run(alongM)
        position = START.north(alongM).east(FeedbackConfig().offCourseM + 5.0)
        kmh = kmhOff
        var e = 0.0
        while (e < offM) {
            now += 250
            val step = kmh / 3.6 * 0.25
            e += step
            position = position.east(step)
            val r = engine.tick(vehicle, navi.copy(timestampMs = now, position = position), availability, now, speaking)
            r.message?.let { heard += traveledM to it }
            events += r.events.map { it.type }
            last = r
        }
    }

    @Test
    fun `off the course the frozen progress does not keep the course speed limit - no false speeding, no zone sentence, no sign`() {
        for (source in listOf(SpeedLimitSource.OBSERVED, SpeedLimitSource.ZONE_ESTIMATED)) {
            val course = testCourse(listOf(farMerge)).copy(speedLimits = listOf(SpeedLimitSpan(300.0, 900.0, 30, source)))
            val d = Drive(course)
            d.navi = d.navi.copy(speedLimitKmh = null, cautions = emptyList())
            d.leaveEast(310.0, 20.0, 50.0)
            assertTrue("$source ${d.events}", DriveEventType.SPEEDING !in d.events)
            val coaching = d.heard.map { it.second.type }
            assertTrue("$source $coaching", FeedbackType.SPEED_LIMIT_SUSTAINED !in coaching && FeedbackType.SCHOOL_ZONE_SPEED !in coaching)
            assertNull(d.last!!.speedLimitSpan)
            assertNull(d.last!!.shownSpeedLimit)
        }
    }

    @Test
    fun `the shown speed limit is the one the engine judges with - navi first, else the course span marked estimated unless observed`() {
        val span = SpeedLimitSpan(0.0, 600.0, 30, SpeedLimitSource.ESTIMATED)
        val d = Drive(testCourse(listOf(farMerge)).copy(speedLimits = listOf(span)))
        d.navi = d.navi.copy(speedLimitKmh = null)
        d.run(100.0)
        assertEquals(ShownSpeedLimit(30, estimated = true), d.last!!.shownSpeedLimit)
        d.navi = d.navi.copy(speedLimitKmh = 50)
        d.run(150.0)
        assertEquals(ShownSpeedLimit(50, estimated = false), d.last!!.shownSpeedLimit)
        val observed = Drive(testCourse(listOf(farMerge)).copy(speedLimits = listOf(span.copy(source = SpeedLimitSource.OBSERVED))))
        observed.navi = observed.navi.copy(speedLimitKmh = null)
        observed.run(100.0)
        assertEquals(ShownSpeedLimit(30, estimated = false), observed.last!!.shownSpeedLimit)
    }

    @Test
    fun `started without sending to the navi, a different live navi route does not guide or judge`() {
        // 내비에 다른 경로(좌회전 500m)가 살아 있다(ACTIVE). 코스 선 입력이면 코스 우회전(400m)으로 안내·판정하고 화면 화살표도 코스 회전.
        val course = testCourse(listOf(maneuver(0, Skill.RIGHT_TURN, 400.0), farMerge))
        val d = Drive(course, guidanceInput = GuidanceInput.COURSE_LINE)
        d.kmh = 50.0
        d.navi = d.navi.copy(route = RouteStatus.ACTIVE)
        d.run(440.0) { navi = navi.copy(nextTurn = NextTurn(TurnKind.LEFT, (500.0 - traveledM).coerceAtLeast(0.0))) }
        val near = d.of(FeedbackType.TURN_GUIDANCE).single()
        assertEquals("곧 우회전이에요. 깜빡이를 켜 주세요.", near.second.text)
        assertTrue("${400 - near.first}m 전", 400 - near.first in 130.0..145.0)
        assertEquals(listOf<Int?>(0), d.records.filter { it.type == DriveEventType.TURN_SIGNAL_MISSED }.map { it.maneuverIndex })
        // 화면 화살표는 길 안내 음성을 꺼도 코스 회전(내비의 다른 회전이 아니다)
        val silent = Drive(course, guidance = false, guidanceInput = GuidanceInput.COURSE_LINE)
        silent.navi = silent.navi.copy(route = RouteStatus.ACTIVE)
        silent.run(200.0) { navi = navi.copy(nextTurn = NextTurn(TurnKind.LEFT, 500.0 - traveledM)) }
        assertEquals(TurnKind.RIGHT, silent.last!!.guidanceTurn?.kind)
        // 코스 끝 판정은 내비 경로 상태와 무관하다
        val end = Drive(testCourse(listOf(rightAt300), lengthM = 800.0), guidanceInput = GuidanceInput.COURSE_LINE)
        end.navi = end.navi.copy(route = RouteStatus.ACTIVE)
        var finished = false
        end.run(795.0) { if (last?.courseFinished == true) finished = true }
        assertTrue(finished || end.last!!.courseFinished)
    }

    @Test
    fun `started without sending to the navi, only inside-zone cautions are used`() {
        // 앞쪽 주의 지점 거리는 다른 내비 경로를 따라 잰 값일 수 있다. 지금 구역 안(남은 거리 0 이하)은 위치 사실이라 쓴다.
        val settings = FeedbackSettings(enabled = FeedbackType.entries.associateWith { it.defaultEnabled || it == FeedbackType.SCHOOL_ZONE_AHEAD })
        fun ahead(input: GuidanceInput): Int {
            val engine = FeedbackEngine("s", testCourse(listOf(farMerge)), settings, guidance = false, guidanceInput = input)
            val all = SignalAvailability(SignalKey.entries.associateWith { SignalStatus.AVAILABLE })
            var n = 0
            var p = START
            for (k in 1..80) {
                p = p.north(2.0)
                val navi = NaviSnapshot(timestampMs = k * 250L, position = p, cautions = listOf(com.taraang.app.domain.signal.Caution(com.taraang.app.domain.signal.CautionType.SCHOOL_ZONE, 200)))
                if (engine.tick(VehicleSnapshot(), navi, all, k * 250L).message?.type == FeedbackType.SCHOOL_ZONE_AHEAD) n++
            }
            return n
        }
        assertEquals(1, ahead(GuidanceInput.NAVI))
        assertEquals(0, ahead(GuidanceInput.COURSE_LINE))
    }

    @Test
    fun `an active route with a turn the navi stopped refreshing has no next turn`() {
        // 경로 ACTIVE여도 TBT 콜백이 5초 넘게 없으면 스냅샷에 남은 회전은 지금 회전이 아니다(안내·판정에 쓰지 않는다).
        val d = Drive(testCourse(listOf(farMerge)))
        d.tbtCallbacks = false
        d.now = 60_000L
        // 마지막 콜백(10초 전)이 남긴 회전 35m: 그대로 믿으면 임박 안내·깜빡이 안내가 나온다.
        d.navi = d.navi.copy(route = RouteStatus.ACTIVE, nextTurn = NextTurn(TurnKind.RIGHT, 35.0), nextTurnAtMs = d.now - 10_000)
        d.run(100.0)
        assertTrue(d.texts().toString(), d.of(FeedbackType.TURN_GUIDANCE).isEmpty() && d.of(FeedbackType.TURN_SIGNAL_MISSING).isEmpty())
    }

    @Test
    fun `a turn signal record goes to the turn it judged, not the same kind turn just passed`() {
        // 같은 종류 회전 둘이 60m 간격: 두 번째 판정(40m 전) 위치는 첫 회전에 더 가깝다. 코스 선·내비 입력, 길 안내 켬·끔 모두 판정한 회전에 붙는다.
        val course = testCourse(listOf(maneuver(0, Skill.RIGHT_TURN, 400.0), maneuver(1, Skill.RIGHT_TURN, 460.0), farMerge))
        for (navi in listOf(false, true)) for (guidance in listOf(true, false)) {
            val d = Drive(course, guidance = guidance)
            d.run(480.0) { if (navi) this.navi = this.navi.copy(nextTurn = NextTurn(TurnKind.RIGHT, (if (traveledM < 400.0) 400.0 else 460.0) - traveledM)) }
            val judged = d.records.filter { it.type == DriveEventType.TURN_SIGNAL_MISSED || it.type == DriveEventType.TURN_SIGNAL_OK }
            assertEquals("navi=$navi guidance=$guidance", listOf<Int?>(0, 1), judged.map { it.maneuverIndex })
        }
    }

    @Test
    fun `a school zone speeding record far past the zone entry goes to the nearest point instead`() {
        // 보호구역 지점(100m) 뒤 schoolZoneAttachM(300m)를 넘어 기록되면 기존 규칙(가장 가까운 지점, 80m 안).
        val d = Drive(testCourse(listOf(maneuver(0, Skill.SCHOOL_ZONE, 100.0), maneuver(1, Skill.RIGHT_TURN, 900.0), farMerge)))
        d.kmh = 45.0
        d.navi = d.navi.copy(speedLimitKmh = 30)
        d.run(960.0) {
            navi = navi.copy(cautions = if (traveledM in 860.0..960.0) listOf(com.taraang.app.domain.signal.Caution(com.taraang.app.domain.signal.CautionType.SCHOOL_ZONE, 0)) else emptyList())
        }
        assertEquals(listOf<Int?>(1), d.records.filter { it.type == DriveEventType.SCHOOL_ZONE_SPEEDING }.map { it.maneuverIndex })
    }

    @Test
    fun `a navi distance that drifts at the near tick keeps the match made earlier for that turn - lead and chain stay`() {
        // 내비가 말하는 회전 거리가 임박 안내 즈음 잠깐 45m 어긋난다(같은 회전 id). 그 회전에서 한 번 맞은 결과를 쓴다.
        fun drift(d: Double) = if (d < 150 || d > 345) 0.0 else minOf(45.0, (d - 150) * 0.45)
        val chain = Drive(testCourse(listOf(maneuver(0, Skill.RIGHT_TURN, 400.0), maneuver(1, Skill.RIGHT_TURN, 480.0), farMerge)))
        chain.kmh = 50.0
        chain.run(500.0) {
            val target = if (traveledM < 400.0) 400.0 else 480.0
            navi = navi.copy(nextTurn = NextTurn(TurnKind.RIGHT, target - traveledM + if (target == 400.0) drift(traveledM) else 0.0))
        }
        assertEquals(chain.texts().toString(), listOf("곧 우회전한 뒤 바로 우회전이에요. 깜빡이를 켜 주세요."), chain.of(FeedbackType.TURN_GUIDANCE).map { it.second.text })

        val lead = Drive(testCourse(listOf(maneuver(0, Skill.LEFT_TURN_UNKNOWN, 400.0))))
        lead.kmh = 50.0
        lead.run(420.0) { navi = navi.copy(nextTurn = NextTurn(TurnKind.LEFT, (400.0 - traveledM + drift(traveledM)).coerceAtLeast(0.0))) }
        assertTrue(lead.of(FeedbackType.SKILL_PREVIEW).isEmpty())
        assertEquals("곧 신호가 확인되지 않은 좌회전이에요. 천천히 살피고 도세요. 깜빡이를 켜 주세요.", lead.of(FeedbackType.TURN_GUIDANCE).single().second.text)
    }

    @Test
    fun `a turn announced on the course line is not announced again when the navi takes over with an unmatched distance`() {
        // 코스 선 입력으로 임박 안내를 한 뒤 같은 회전 id로 내비 입력이 되고(거리가 줄어드는 쪽은 같은 회전), 맞춤에 실패해도(45m 차) 다시 말하지 않는다.
        val d = Drive(testCourse(listOf(maneuver(0, Skill.RIGHT_TURN, 600.0), farMerge)))
        d.kmh = 50.0
        d.run(620.0) { navi = navi.copy(nextTurn = if (traveledM >= 515) NextTurn(TurnKind.RIGHT, 600.0 - traveledM - 45.0) else null) }
        assertEquals(d.texts().toString(), 1, d.of(FeedbackType.TURN_GUIDANCE).size)
    }

    @Suppress("unused")
    private val unusedSpot = HardSpot("x", START, "x")
}
