package com.taraang.app.feedback

import com.taraang.app.core.AppResult
import com.taraang.app.core.LatLng
import com.taraang.app.domain.model.Course
import com.taraang.app.domain.model.FeedbackSettings
import com.taraang.app.domain.model.FeedbackType
import com.taraang.app.domain.model.GuidanceInput
import com.taraang.app.domain.model.HomeArea
import com.taraang.app.domain.model.PlaceKind
import com.taraang.app.domain.model.PracticeArea
import com.taraang.app.domain.model.PracticeAreaKind
import com.taraang.app.domain.model.PracticePlace
import com.taraang.app.domain.model.ShownSpeedLimit
import com.taraang.app.domain.model.isPracticeArea
import com.taraang.app.domain.model.toPracticeCourse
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
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import kotlin.math.abs

/**
 * 장소 연습 세션 두 구현 맞춤(course-engine tests/test_place_session.py와 같은 기대 파일). 자산 `src/test/resources/place`는
 * `course-engine/scripts/build_place_fixture.py`가 만든다. 시뮬레이터는 로그 프레임(0.5초)마다, 앱은 0.25초마다 판정하므로 시각은 한 프레임까지 허용한다.
 */
class PlaceSessionFixtureTest {

    private val dir = File("src/test/resources/place")
    private val expected = Json.parseToJsonElement(File(dir, "place_replay.expected.json").readText()).jsonObject
    private val area = expected.getValue("area").jsonObject.let {
        PracticeArea(
            LatLng(it.getValue("lat").jsonPrimitive.double, it.getValue("lon").jsonPrimitive.double),
            it.getValue("radiusM").jsonPrimitive.double,
            PracticeAreaKind.valueOf(it.getValue("kind").jsonPrimitive.content),
        )
    }
    private val course = HomeArea(area.center, 150, 0).toPracticeCourse("시험").copy(id = "P-fixture", area = area)

    private class Run(
        val events: List<Pair<Long, String>>,
        val spoken: List<Pair<Long, FeedbackType>>,
        val outside: List<Pair<Long, Boolean>>,
        val shown: Set<ShownSpeedLimit?>,
        val texts: List<String>,
    )

    private fun run(course: Course, guidance: Boolean = true): Run {
        val log = (ReplayLogParser.parse(File(dir, "place_replay.json").readText()) as AppResult.Ok).value
        val engine = FeedbackEngine("fixture", course, FeedbackSettings(), guidance = guidance, guidanceInput = GuidanceInput.COURSE_LINE)
        val availability = SignalAvailability(SignalKey.entries.associateWith { SignalStatus.AVAILABLE })
        val events = mutableListOf<Pair<Long, String>>()
        val spoken = mutableListOf<Pair<Long, FeedbackType>>()
        val outside = mutableListOf<Pair<Long, Boolean>>()
        val shown = mutableSetOf<ShownSpeedLimit?>()
        val texts = mutableListOf<String>()
        var frameIdx = 0
        var now = 0L
        var wasOutside = false
        val end = log.frames.last().offsetMs + 250
        while (now <= end) {
            while (frameIdx + 1 < log.frames.size && log.frames[frameIdx + 1].offsetMs <= now) frameIdx++
            val f = log.frames[frameIdx]
            val r = engine.tick(f.vehicle.copy(timestampMs = f.offsetMs), f.naviAt(f.offsetMs), availability, now)
            events += r.events.map { now to it.type.name }
            r.message?.let { spoken += now to it.type; texts += it.text }
            if (r.outsideArea != wasOutside) outside += now to r.outsideArea
            wasOutside = r.outsideArea
            shown += r.shownSpeedLimit
            assertNull(r.guidanceTurn)
            assertFalse(r.courseFinished)
            now += 250
        }
        return Run(events, spoken, outside, shown, texts)
    }

    private fun <T> assertSameTimed(label: String, want: List<Pair<Long, T>>, got: List<Pair<Long, T>>) {
        assertEquals("$label 수: $got", want.size, got.size)
        want.zip(got).forEach { (w, g) ->
            assertEquals("$label $w / $g", w.second, g.second)
            assertTrue("$label 시각 $w / $g", abs(w.first - g.first) <= 500)
        }
    }

    @Test
    fun `app judges the shared place scenario like the simulator`() {
        val r = run(course)
        assertSameTimed("기록", expected.getValue("events").jsonArray.map { it.jsonArray[0].jsonPrimitive.long to it.jsonArray[1].jsonPrimitive.content }, r.events)
        assertSameTimed(
            "발화",
            expected.getValue("spoken").jsonArray.map { it.jsonArray[0].jsonPrimitive.long to FeedbackType.valueOf(it.jsonArray[1].jsonPrimitive.content) },
            r.spoken,
        )
        assertSameTimed("장소 밖", expected.getValue("outside").jsonArray.map { it.jsonArray[0].jsonPrimitive.long to it.jsonArray[1].jsonPrimitive.boolean }, r.outside)
        // 화면 표지는 장소 권장 상한(옅게), 내비 도로 제한속도 50이 아니다.
        assertEquals(setOf(ShownSpeedLimit(10, estimated = true)), r.shown)
        // 권장 상한 안내는 세션당 한 번(기록은 구간마다).
        assertEquals(listOf(FeedbackMessages.placeSpeed(10), FeedbackMessages.PLACE_LEFT), r.texts)
    }

    @Test
    fun `guidance setting does not matter for a place session`() {
        val on = run(course, guidance = true)
        val off = run(course, guidance = false)
        assertEquals(on.events, off.events)
        assertEquals(on.spoken, off.spoken)
    }

    @Test
    fun `home complex cap is twenty`() {
        val r = run(course.copy(area = area.copy(kind = PracticeAreaKind.HOME_COMPLEX)))
        assertEquals(0, r.events.count { it.second == "SPEEDING" }) // 기준 20+3: 시속 25 구간 6초로는 5초 지속을 넘지 못한다
        assertEquals(setOf(ShownSpeedLimit(20, estimated = true)), r.shown)
    }

    @Test
    fun `practice place becomes a level one place course that sends the entrance to navi`() {
        val place = PracticePlace(
            "pp-1", "OO공영주차장", PlaceKind.SURFACE_LOT, LatLng(35.23, 129.08), LatLng(35.2305, 129.0805),
            capacity = 120, free = true, openNow = true, hours = null, distanceM = 850, approach = null,
        )
        val c = place.toPracticeCourse()
        assertEquals("P-pp-1", c.id)
        assertEquals(1, c.level)
        assertEquals(0, c.distanceM)
        assertTrue(c.isPracticeArea && c.path.isEmpty() && c.maneuvers.isEmpty())
        assertEquals(LatLng(35.2305, 129.0805), c.destination)
        assertEquals(PracticeAreaKind.PARKING_LOT, c.area?.kind)
        assertEquals(place.position, place.copy(entrance = null).toPracticeCourse().destination)
    }
}
