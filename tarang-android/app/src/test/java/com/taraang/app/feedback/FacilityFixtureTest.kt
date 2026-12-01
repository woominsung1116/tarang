package com.taraang.app.feedback

import com.taraang.app.core.AppResult
import com.taraang.app.data.course.CourseJson
import com.taraang.app.domain.model.Course
import com.taraang.app.domain.model.CourseSource
import com.taraang.app.domain.model.FacilityPass
import com.taraang.app.domain.model.FeedbackSettings
import com.taraang.app.domain.model.FeedbackType
import com.taraang.app.domain.signal.SignalAvailability
import com.taraang.app.domain.signal.SignalKey
import com.taraang.app.domain.signal.SignalStatus
import com.taraang.app.vehicle.ReplayLogParser
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.boolean
import kotlinx.serialization.json.double
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.long
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/**
 * 시설 앞 감속 두 구현 맞춤(course-engine tests/test_facility_fixture.py와 같은 기대 파일). 시험 전용 자산 `src/test/resources/facility`는
 * `course-engine/scripts/build_facility_fixture.py`가 하이라이트 로그·코스에 시설과 내비 과속방지턱을 넣어 만든다.
 * 시뮬레이터는 로그 프레임(0.5초)마다, 앱은 0.25초마다 판정하므로 시각은 한 프레임, 속도는 2km/h까지 차이를 허용한다.
 */
class FacilityFixtureTest {

    private val dir = File("src/test/resources/facility")

    private fun run(course: Course): Triple<List<Pair<Long, FacilityPass>>, List<FeedbackType>, List<String>> {
        val log = (ReplayLogParser.parse(File(dir, "facility_replay.json").readText()) as AppResult.Ok).value
        val engine = FeedbackEngine("fixture", course, FeedbackSettings())
        val availability = SignalAvailability(SignalKey.entries.associateWith { SignalStatus.AVAILABLE })
        val passes = mutableListOf<Pair<Long, FacilityPass>>()
        val spoken = mutableListOf<FeedbackType>()
        val events = mutableListOf<String>()
        var frameIdx = 0
        var now = 0L
        val end = log.frames.last().offsetMs + 250
        while (now <= end) {
            while (frameIdx + 1 < log.frames.size && log.frames[frameIdx + 1].offsetMs <= now) frameIdx++
            val f = log.frames[frameIdx]
            val r = engine.tick(f.vehicle.copy(timestampMs = f.offsetMs), f.naviAt(f.offsetMs), availability, now)
            r.facilityPasses.forEach { passes += now to it }
            r.message?.let { spoken += it.type }
            events += r.events.map { it.type.name }
            now += 250
        }
        // 주행 끝(DriveControllerImpl.finishActive): 짝 내비를 기다리며 보류한 결과를 낸다.
        engine.finishFacilities(now - 250).forEach { passes += (now - 250) to it }
        return Triple(passes, spoken, events)
    }

    @Test
    fun `app judges the shared facility scenario like the simulator`() {
        val expected = Json.parseToJsonElement(File(dir, "facility_replay.expected.json").readText()).jsonObject
        val course = (CourseJson.parse(File(dir, "facility_course.json").readText(), CourseSource.SERVER) as AppResult.Ok).value.courses.single()
        assertEquals(8, course.facilities.size)
        val (passes, spoken, events) = run(course)
        val want = expected.getValue("facilityPasses").jsonArray.map { it.jsonArray }
        assertEquals("판정 수 $passes", want.size, passes.size)
        want.zip(passes).forEach { (w, got) ->
            val (t, p) = got
            // [시각, 순번, 종류, 출처, 기준 이하, 속도, 기준]
            assertEquals(w[1].jsonPrimitive.content.toInt(), p.seq)
            assertEquals(w[2].jsonPrimitive.content, p.kind.name)
            assertEquals(w[3].jsonPrimitive.content, p.source.name)
            assertEquals("$w / $p", w[4].jsonPrimitive.boolean, p.slowed)
            assertTrue("$w 시각 / $t", kotlin.math.abs(w[0].jsonPrimitive.long - t) <= 500)
            assertTrue("$w 속도 / ${p.speedKmh}", kotlin.math.abs(w[5].jsonPrimitive.double - p.speedKmh) <= 2.0)
            assertEquals(w[6].jsonPrimitive.content.toInt(), p.limitKmh)
        }
        // 시설 판정은 말하지 않고 다른 기록도 바꾸지 않는다.
        val (none, plainSpoken, plainEvents) = run(course.copy(facilities = emptyList()))
        assertEquals(spoken, plainSpoken)
        assertEquals(events, plainEvents)
        assertEquals(3, none.size) // 내비 과속방지턱(A, G, E)만 남는다
    }
}
