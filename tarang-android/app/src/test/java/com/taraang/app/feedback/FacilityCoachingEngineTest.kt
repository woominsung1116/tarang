package com.taraang.app.feedback

import com.taraang.app.domain.model.Facility
import com.taraang.app.domain.model.FacilityKind
import com.taraang.app.domain.model.FacilityPass
import com.taraang.app.domain.model.FacilitySource
import com.taraang.app.domain.model.FeedbackSettings
import com.taraang.app.domain.signal.Caution
import com.taraang.app.domain.signal.CautionType
import com.taraang.app.domain.signal.NaviSnapshot
import com.taraang.app.domain.signal.SignalAvailability
import com.taraang.app.domain.signal.SignalKey
import com.taraang.app.domain.signal.SignalStatus
import com.taraang.app.domain.signal.VehicleSnapshot
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** 엔진이 위치로 잰 속도·진행 거리로 시설 앞 감속을 판정해 [TickResult.facilityPasses]로 내는지(말하지는 않는다). */
class FacilityCoachingEngineTest {

    private val availability = SignalAvailability(mapOf(SignalKey.POSITION to SignalStatus.AVAILABLE, SignalKey.CAUTIONS to SignalStatus.AVAILABLE))

    private fun run(facilities: List<Facility>, kmh: (Double) -> Double, toM: Double, cautionAt: Double? = null): Pair<List<FacilityPass>, Int> {
        val course = testCourse(lengthM = 2_000.0).copy(facilities = facilities)
        val engine = FeedbackEngine("s", course, FeedbackSettings(), guidance = false)
        val passes = mutableListOf<FacilityPass>()
        var spoken = 0
        var m = 0.0
        var now = 0L
        var cautions = emptyList<Caution>()
        var tick = 0
        while (m <= toM) {
            if (cautionAt != null && tick % 4 == 0) {
                cautions = if (m in cautionAt - 300..cautionAt + 20) listOf(Caution(CautionType.SPEED_BUMP, (cautionAt - m).toInt(), "c1")) else emptyList()
            }
            val r = engine.tick(VehicleSnapshot(timestampMs = now), NaviSnapshot(timestampMs = now, position = START.north(m), cautions = cautions), availability, now)
            passes += r.facilityPasses
            if (r.message != null) spoken++
            m += kmh(m) / 3.6 * 0.25
            now += 250
            tick++
        }
        return passes to spoken
    }

    @Test
    fun `course facilities are judged from the estimated speed and only recorded`() {
        val facilities = listOf(
            Facility(FacilityKind.SPEED_BUMP, START.north(300.0), 300.0),
            Facility(FacilityKind.UNSIGNALIZED_CROSSING, START.north(700.0), 700.0),
        )
        // 25km/h 일정: 과속방지턱(30 이하)은 줄임, 신호 없는 횡단보도(20 이하)는 아님.
        val (passes, spoken) = run(facilities, { 25.0 }, 900.0)
        assertEquals(listOf(FacilityKind.SPEED_BUMP to true, FacilityKind.UNSIGNALIZED_CROSSING to false), passes.map { it.kind to it.slowed })
        assertTrue(passes.all { it.source == FacilitySource.COURSE && it.sessionId == "s" && kotlin.math.abs(it.speedKmh - 25.0) < 2.0 })
        assertEquals("시설 판정은 말하지 않는다", 0, spoken)
    }

    @Test
    fun `navi speed bump and the same course bump are one pass`() {
        val (passes, _) = run(listOf(Facility(FacilityKind.SPEED_BUMP, START.north(300.0), 300.0)), { m -> if (m in 250.0..320.0) 20.0 else 45.0 }, 500.0, cautionAt = 302.0)
        assertEquals(1, passes.size)
        assertEquals(FacilitySource.NAVI, passes.single().source)
        assertTrue(passes.single().slowed)
    }

    @Test
    fun `a course without facilities and without bump cautions records nothing`() {
        val (passes, _) = run(emptyList(), { 40.0 }, 900.0)
        assertTrue(passes.isEmpty())
    }

    @Test
    fun `finishing the drive records a course result held for its paired navi bump`() {
        val course = testCourse(lengthM = 2_000.0).copy(facilities = listOf(Facility(FacilityKind.SPEED_BUMP, START.north(100.0), 100.0)))
        val engine = FeedbackEngine("s", course, FeedbackSettings(), guidance = false)
        val passes = mutableListOf<FacilityPass>()
        var m = 0.0
        var now = 0L
        while (m <= 110.0) {
            val cautions = listOf(Caution(CautionType.SPEED_BUMP, (112.0 - m).toInt(), "a"))
            passes += engine.tick(VehicleSnapshot(timestampMs = now), NaviSnapshot(timestampMs = now, position = START.north(m), cautions = cautions), availability, now).facilityPasses
            m += 20.0 / 3.6 * 0.25
            now += 250
        }
        assertTrue(passes.isEmpty())
        val flushed = engine.finishFacilities(now)
        assertEquals(listOf(FacilitySource.COURSE), flushed.map { it.source })
        assertEquals("s", flushed.single().sessionId)
        assertTrue(engine.finishFacilities(now).isEmpty())
    }
}
