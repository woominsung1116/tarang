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
        assertEquals(0, r.events.count { it.second == "PLACE_SPEEDING" }) // 기준 20+3: 시속 25 구간 6초로는 5초 지속을 넘지 못한다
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

    // --- 독립 리뷰 M5·M6 ---

    @Test
    fun `a place records the recommended cap as its own event, not road speeding`() {
        val r = run(course)
        assertTrue(r.events.toString(), r.events.any { it.second == "PLACE_SPEEDING" })
        assertTrue(r.events.none { it.second == "SPEEDING" })
        assertEquals("권장 속도 초과", com.taraang.app.domain.model.DriveEventType.PLACE_SPEEDING.label)
    }

    /** 장소 안 2초 → (밖 15초 → 안 5초)를 [cycles]번. 0.5초 간격 위치. 말한 (시각, 문장)과 장소 밖 상태 바뀜 수를 돌려준다. */
    private fun inOut(area: PracticeArea, cycles: Int): Pair<List<Pair<Long, String>>, Int> {
        val mPerDegLon = com.taraang.app.core.Geo.distanceM(area.center, LatLng(area.center.lat, area.center.lon + 1.0))
        val xs = List(4) { 0.0 } + List(cycles) { List(30) { 80.0 } + List(10) { 0.0 } }.flatten()
        val engine = FeedbackEngine("s", course.copy(area = area), FeedbackSettings(), guidanceInput = GuidanceInput.COURSE_LINE)
        val all = SignalAvailability(SignalKey.entries.associateWith { SignalStatus.AVAILABLE })
        val said = mutableListOf<Pair<Long, String>>()
        var changes = 0
        var was = false
        var now = 0L
        while (now < xs.size * 500L) {
            val p = LatLng(area.center.lat, area.center.lon + xs[(now / 500).toInt()] / mPerDegLon)
            val r = engine.tick(com.taraang.app.domain.signal.VehicleSnapshot(timestampMs = now), com.taraang.app.domain.signal.NaviSnapshot(timestampMs = now, position = p), all, now)
            r.message?.let { if (it.type == FeedbackType.ROUTE_GUIDANCE) said += now to it.text }
            if (r.outsideArea != was) changes++
            was = r.outsideArea
            now += 250
        }
        return said to changes
    }

    @Test
    fun `leaving is said at most twice a minute apart, short, and the screen keeps the end hint`() {
        val (said, changes) = inOut(area.copy(radiusM = 50.0), cycles = 6)
        assertEquals(listOf(FeedbackMessages.PLACE_LEFT, FeedbackMessages.PLACE_LEFT), said.map { it.second })
        assertTrue(said.toString(), said[1].first - said[0].first >= FeedbackConfig().placeLeaveVoiceCooldownMs)
        assertEquals(12, changes) // 화면 상태는 나갈 때마다 바뀐다
        assertEquals("장소 밖으로 나온 것 같아요.", FeedbackMessages.PLACE_LEFT)
    }

    @Test
    fun `an underground lot does not say leaving`() {
        val (said, changes) = inOut(area.copy(radiusM = 50.0, underground = true), cycles = 1)
        assertEquals(emptyList<Pair<Long, String>>(), said)
        assertEquals(2, changes)
        val place = PracticePlace("u1", "지하", PlaceKind.UNDERGROUND_LOT, area.center, null, null, null, null, null, 100, null)
        assertTrue(place.toPracticeCourse().area!!.underground)
    }
}
