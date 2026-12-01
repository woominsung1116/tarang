package com.taraang.app.feedback

import com.taraang.app.core.AppResult
import com.taraang.app.core.LatLng
import com.taraang.app.domain.model.FeedbackSettings
import com.taraang.app.domain.model.FeedbackType
import com.taraang.app.domain.model.GuidanceInput
import com.taraang.app.domain.model.HomeArea
import com.taraang.app.domain.model.ParkingManeuver
import com.taraang.app.domain.model.ParkingSetup
import com.taraang.app.domain.model.ParkingSide
import com.taraang.app.domain.model.PracticeArea
import com.taraang.app.domain.model.PracticeAreaKind
import com.taraang.app.domain.model.toPracticeCourse
import com.taraang.app.domain.model.withParking
import com.taraang.app.domain.signal.SignalAvailability
import com.taraang.app.domain.signal.SignalKey
import com.taraang.app.domain.signal.SignalStatus
import com.taraang.app.vehicle.ReplayLogParser
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.boolean
import kotlinx.serialization.json.double
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.long
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import kotlin.math.abs

/**
 * 주차 연습 두 구현 맞춤(course-engine tests/test_place_session.py와 같은 기대 파일 `place_parking_replay.expected.json`).
 * 시뮬레이터는 말한 것을 열쇠로 낸다. 앱 문장으로 바꿔 견주고, 시각은 한 프레임(0.5초)까지 허용한다.
 */
class ParkingFixtureTest {
    private val dir = File("src/test/resources/place")
    private val expected = Json.parseToJsonElement(File(dir, "place_parking_replay.expected.json").readText()).jsonObject
    private val area = expected.getValue("area").jsonObject.let {
        PracticeArea(LatLng(it.getValue("lat").jsonPrimitive.double, it.getValue("lon").jsonPrimitive.double), it.getValue("radiusM").jsonPrimitive.double, PracticeAreaKind.PARKING_LOT)
    }
    private val setup = ParkingSetup(ParkingManeuver.REVERSE_BAY, ParkingSide.RIGHT)
    private val course = HomeArea(area.center, 100, 0).toPracticeCourse("시험").copy(id = "P-fixture", area = area).withParking(setup)

    /** 시뮬레이터 열쇠 → 앱 문장(FeedbackMessages가 단일 출처). */
    private fun text(key: List<String>, setup: ParkingSetup = this.setup): String = when (key[0]) {
        "step" -> FeedbackMessages.parkingStep(setup.maneuver, ParkingStep.valueOf(key[1]), setup.side)!!
        "intro" -> FeedbackMessages.PARKING_INTRO_REVERSE
        "wrong" -> FeedbackMessages.parkingWrongWay(ParkingSide.valueOf(key[1]))
        "center" -> FeedbackMessages.PARKING_CENTER
        "wheels" -> FeedbackMessages.PARKING_WHEELS_STRAIGHT
        "retry" -> FeedbackMessages.parkingRetry(setup.maneuver)
        "done" -> FeedbackMessages.PARKING_DONE
        "done_center" -> FeedbackMessages.PARKING_DONE_CENTER
        else -> error(key.toString())
    }

    private fun run(availability: SignalAvailability, dropPosition: Boolean = false): Triple<List<Pair<Long, String>>, List<Pair<Long, FeedbackType>>, FeedbackEngine> {
        val log = (ReplayLogParser.parse(File(dir, "place_parking_replay.json").readText()) as AppResult.Ok).value
        assertTrue(log.hasGear && log.hasSteering)
        val reverseCorrections = expected.getValue("parking").jsonObject.getValue("reverseCorrections").jsonPrimitive.boolean
        val engine = FeedbackEngine("fixture", course, FeedbackSettings(), FeedbackConfig(parkingReverseCorrections = reverseCorrections), guidanceInput = GuidanceInput.COURSE_LINE)
        val said = mutableListOf<Pair<Long, String>>()
        val spoken = mutableListOf<Pair<Long, FeedbackType>>()
        var i = 0
        var now = 0L
        val end = log.frames.last().offsetMs + 250
        while (now <= end) {
            while (i + 1 < log.frames.size && log.frames[i + 1].offsetMs <= now) i++
            val f = log.frames[i]
            val navi = f.naviAt(f.offsetMs).let { if (dropPosition) it.copy(position = null) else it }
            val r = engine.tick(f.vehicle.copy(timestampMs = f.offsetMs), navi, availability, now)
            r.message?.let {
                spoken += now to it.type
                if (it.type == FeedbackType.PARKING_GUIDANCE) said += now to it.text
            }
            now += 250
        }
        return Triple(said, spoken, engine)
    }

    private val all = SignalAvailability(SignalKey.entries.associateWith { SignalStatus.AVAILABLE })

    @Test
    fun `app coaches the shared parking scene like the simulator`() {
        val (said, spoken, engine) = run(all)
        val want = expected.getValue("said").jsonArray.map { e -> e.jsonArray.let { it[0].jsonPrimitive.long to text(it.drop(1).map { k -> k.jsonPrimitive.content }) } }
        assertEquals("문장: $said", want.map { it.second }, said.map { it.second })
        want.zip(said).forEach { (w, g) -> assertTrue("$w / $g", abs(w.first - g.first) <= 500) }
        assertEquals(expected.getValue("spoken").jsonArray.map { FeedbackType.valueOf(it.jsonArray[1].jsonPrimitive.content) }, spoken.map { it.second })

        val r = engine.parkingResult()!!
        val w = expected.getValue("result").jsonObject
        assertEquals(w.getValue("completed").jsonPrimitive.boolean, r.completed)
        assertEquals(w.getValue("shuttles").jsonPrimitive.int, r.shuttles)
        assertEquals(w.getValue("reverseStops").jsonPrimitive.int, r.reverseStops)
        assertEquals(w.getValue("stoppedSteers").jsonPrimitive.int, r.stoppedSteers)
        assertEquals(w.getValue("wrongWay").jsonPrimitive.int, r.wrongWay)
        assertEquals(w.getValue("endStraight").jsonPrimitive.boolean, r.endStraight)
        assertTrue(abs(w.getValue("durationMs").jsonPrimitive.long - r.durationMs!!) <= 500)
    }

    @Test
    fun `no position (underground) changes nothing in the parking coach`() {
        val (with, _, a) = run(all)
        val (without, _, b) = run(all, dropPosition = true)
        assertEquals(with.map { it.second }, without.map { it.second })
        assertEquals(a.parkingResult()!!.copy(durationMs = 0), b.parkingResult()!!.copy(durationMs = 0))
    }

    @Test
    fun `without gear or steering the parking coach stays silent`() {
        listOf(SignalKey.GEAR, SignalKey.STEERING, SignalKey.BRAKE).forEach { missing ->
            val (said, _, engine) = run(SignalAvailability(all.status + (missing to SignalStatus.UNSUPPORTED)))
            assertTrue("$missing: $said", said.isEmpty())
            assertNull(engine.parkingResult()!!.durationMs)
            // 시작하지 못한 결과는 잰 것이 없다: 신호 없음으로 표시해 "첫 기록"(0회)이 되지 않게 한다.
            assertTrue(engine.parkingResult()!!.signalLost)
            assertTrue(engine.parkingResult()!!.noSignal)
        }
        // 주차 설정이 없는 장소 연습은 결과가 없다.
        assertNull(FeedbackEngine("s", course.copy(parking = null), FeedbackSettings()).parkingResult())
        assertTrue(expected.getValue("result").jsonObject.getValue("endStraight") != JsonNull)
    }

    private class SceneRun(val name: String, val setup: ParkingSetup, val frames: List<kotlinx.serialization.json.JsonObject>, val said: List<Pair<Long, String>>, val result: com.taraang.app.domain.model.ParkingResult)

    /** 공용 장면을 앱 엔진으로 돌린다. 장면의 R단 교정 설정과 프레임의 "말하는 중"(tick speaking)을 그대로 넘긴다. */
    private fun scenes(): Pair<List<kotlinx.serialization.json.JsonObject>, List<SceneRun>> {
        val data = Json.parseToJsonElement(File(dir, "place_parking_scenes.expected.json").readText()).jsonObject
        val scenes = data.getValue("scenes").jsonArray.map { it.jsonObject }
        return scenes to scenes.map { sc ->
            val name = sc.getValue("name").jsonPrimitive.content
            val p = sc.getValue("parking").jsonObject
            val setup = ParkingSetup(ParkingManeuver.valueOf(p.getValue("maneuver").jsonPrimitive.content), ParkingSide.valueOf(p.getValue("side").jsonPrimitive.content))
            val config = FeedbackConfig(parkingReverseCorrections = p.getValue("reverseCorrections").jsonPrimitive.boolean)
            val frames = sc.getValue("frames").jsonArray.map { it.jsonObject }
            val speakingAt = frames.associate { it.getValue("t").jsonPrimitive.long to (it["speaking"]?.jsonPrimitive?.boolean == true) }
            val logText = """{"courseId":"x","steeringMaxDeg":${sc.getValue("steeringMaxDeg")},"frames":${sc.getValue("frames")}}"""
            val log = (ReplayLogParser.parse(logText) as AppResult.Ok).value
            val c = HomeArea(area.center, 100, 0).toPracticeCourse("시험").copy(id = "P-fixture", area = area).withParking(setup)
            val engine = FeedbackEngine("fixture", c, FeedbackSettings(), config, guidanceInput = GuidanceInput.COURSE_LINE)
            val said = mutableListOf<Pair<Long, String>>()
            var i = 0
            var now = 0L
            val end = log.frames.last().offsetMs + 250
            while (now <= end) {
                while (i + 1 < log.frames.size && log.frames[i + 1].offsetMs <= now) i++
                val f = log.frames[i]
                engine.tick(f.vehicle.copy(timestampMs = f.offsetMs), f.naviAt(f.offsetMs), all, now, speaking = speakingAt[f.offsetMs] == true).message
                    ?.takeIf { it.type == FeedbackType.PARKING_GUIDANCE }?.let { said += now to it.text }
                now += 250
            }
            SceneRun(name, setup, frames, said, engine.parkingResult()!!)
        }
    }

    @Test
    fun `app handles the shared boundary scenes like the simulator`() {
        val (data, runs) = scenes()
        assertEquals(16, data.size)
        for ((sc, run) in data.zip(runs)) {
            val name = run.name
            val said = run.said
            val want = sc.getValue("said").jsonArray.map { e -> e.jsonArray.let { it[0].jsonPrimitive.long to text(it.drop(1).map { k -> k.jsonPrimitive.content }, run.setup) } }
            assertEquals("$name: $said", want.map { it.second }, said.map { it.second })
            want.zip(said).forEach { (w, g) -> assertTrue("$name $w / $g", abs(w.first - g.first) <= 500) }
            val r = run.result
            val w = sc.getValue("result").jsonObject
            assertEquals(name, w.getValue("completed").jsonPrimitive.boolean, r.completed)
            assertEquals(name, w.getValue("shuttles").jsonPrimitive.int, r.shuttles)
            assertEquals(name, w.getValue("reverseStops").jsonPrimitive.int, r.reverseStops)
            assertEquals(name, w.getValue("stoppedSteers").jsonPrimitive.int, r.stoppedSteers)
            assertEquals(name, w.getValue("wrongWay").jsonPrimitive.int, r.wrongWay)
            assertEquals(name, w.getValue("signalLost").jsonPrimitive.boolean, r.signalLost)
        }
    }

    /** 기대 파일 값과 별개로 손으로 쓴 불변식: 두 구현에 같은 설계 결함이 있으면 기대 파일 맞춤만으로는 못 잡는다. */
    @Test
    fun `shared scenes keep the hand-written invariants in the app`() {
        val (_, runs) = scenes()
        val by = runs.associateBy { it.name }
        val corrections = { t: String -> t.startsWith("반대예요") || t == FeedbackMessages.PARKING_CENTER || t == FeedbackMessages.PARKING_WHEELS_STRAIGHT }
        // 멈추지 않고 이어서 한 올바른 조작(종류 6개): 반대 조향 교정·세기가 없고, 끝까지 가고, 같은 단계 문장을 되풀이하지 않는다.
        val continuous = runs.filter { it.name.startsWith("continuous_") }
        assertEquals(ParkingManeuver.entries.toSet(), continuous.map { it.setup.maneuver }.toSet())
        for (run in continuous) {
            assertTrue("${run.name}: ${run.said}", run.said.none { it.second.startsWith("반대예요") })
            assertEquals(run.name, 0, run.result.wrongWay)
            assertTrue("${run.name}: ${run.said}", run.result.completed)
            val steps = run.said.map { it.second }.filterNot(corrections)
            assertEquals("${run.name}: ${run.said}", steps.size, steps.toSet().size)
        }
        // 모든 장면: 단계 문장은 차가 서 있을 때만(차속이 있으면 |v| < 0.3m/s, 없으면 브레이크·P·N). N단에서 굴러가는 중은 멈춤이 아니다.
        for (run in runs) {
            for ((t, text) in run.said.filterNot { corrections(it.second) }) {
                val f = run.frames.last { it.getValue("t").jsonPrimitive.long <= t }
                val gear = f["gear"]?.jsonPrimitive?.content
                val speed = f["speedMps"]?.jsonPrimitive?.double
                if (speed != null) assertTrue("${run.name} $t $text", abs(speed) < FeedbackConfig().parkingStillMps || gear == "P")
                else assertTrue("${run.name} $t $text", f.getValue("brake").jsonPrimitive.boolean || gear == "P" || gear == "N")
            }
        }
        // 말하는 중이라 버려진 교정은 조건이 이어지면 말이 끝난 뒤 한 번 다시.
        val speaking = by.getValue("wrong_while_speaking")
        val speakingEnd = speaking.frames.filter { it["speaking"]?.jsonPrimitive?.boolean == true }.maxOf { it.getValue("t").jsonPrimitive.long } + 500
        val wrong = speaking.said.filter { it.second.startsWith("반대예요") }
        assertEquals(1, wrong.size)
        assertTrue(wrong.single().first >= speakingEnd)
        // 기본(실차 확인 전): R단 교정을 말하지 않고 세기만 한다.
        val off = by.getValue("reverse_corrections_off")
        assertTrue(off.said.toString(), off.said.none { corrections(it.second) })
        assertEquals(1, off.result.wrongWay)
    }
}
