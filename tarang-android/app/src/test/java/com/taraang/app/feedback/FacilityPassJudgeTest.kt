package com.taraang.app.feedback

import com.taraang.app.core.Geo
import com.taraang.app.core.LatLng
import com.taraang.app.domain.model.Facility
import com.taraang.app.domain.model.FacilityKind
import com.taraang.app.domain.model.FacilitySource
import com.taraang.app.domain.signal.Caution
import com.taraang.app.domain.signal.CautionType
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 시설 앞 감속 판정(ARCHITECTURE.md 5장). 북쪽으로 곧게 가는 길에서 진행 거리 = 북쪽 거리로 둔다.
 * 내비 주의 지점은 실차처럼 1초에 한 번만 목록이 바뀌고(그 사이 틱은 같은 목록이 남는다) 남은 거리는 정수 m다.
 */
class FacilityPassJudgeTest {

    private val start = LatLng(35.2300, 129.0840)
    private val mPerDegLat = Geo.distanceM(start, LatLng(start.lat + 1.0, start.lon))
    private fun north(m: Double) = LatLng(start.lat + m / mPerDegLat, start.lon)
    private val config = FeedbackConfig()

    private fun bump(m: Double, kind: FacilityKind = FacilityKind.SPEED_BUMP) = Facility(kind, north(m), m)

    /** 내비 주의 지점 하나(위치 [atM]의 과속방지턱)를 [fromM]부터 보이게 한다. */
    private data class NaviBump(val atM: Double, val id: String = "b", val fromM: Double = atM - 300, val untilM: Double = atM + 30)

    /**
     * 0.25초 틱으로 [speedAt] 속도로 [toM]까지 달린다. 내비 목록은 4틱(1초)마다 새로 만든다.
     * [onCourseAt]이 false인 곳은 이탈(진행 거리를 쓰지 않음).
     */
    private fun drive(
        judge: FacilityPassJudge,
        toM: Double,
        speedAt: (Double) -> Double,
        navi: List<NaviBump> = emptyList(),
        fromM: Double = 0.0,
        startMs: Long = 0,
        onCourseAt: (Double) -> Boolean = { true },
    ): List<Pair<Long, FacilityPassDraft>> {
        val out = mutableListOf<Pair<Long, FacilityPassDraft>>()
        var m = fromM
        var now = startMs
        var tick = 0
        var cautions = emptyList<Caution>()
        while (m <= toM) {
            if (tick % 4 == 0) {
                cautions = navi.filter { m in it.fromM..it.untilM }.map { Caution(CautionType.SPEED_BUMP, (it.atM - m).toInt(), it.id) }
            }
            val kmh = speedAt(m)
            judge.update(now, north(m), m, onCourseAt(m), kmh, cautions).forEach { out += now to it }
            m += kmh / 3.6 * 0.25
            now += 250
            tick++
        }
        return out
    }

    @Test
    fun `course facility only - judged by the highest speed around the bump`() {
        val slow = drive(FacilityPassJudge(listOf(bump(100.0)), config), 200.0, { m -> if (m in 80.0..115.0) 25.0 else 45.0 })
        assertEquals(1, slow.size)
        val pass = slow.single().second
        assertEquals(FacilityKind.SPEED_BUMP, pass.kind)
        assertEquals(FacilitySource.COURSE, pass.source)
        assertTrue(pass.slowed)
        assertEquals(25.0, pass.speedKmh, 0.01)
        assertEquals(north(100.0), pass.position)

        // 시설 바로 앞(10m 안)까지 줄이지 않으면 충분히 줄이지 않은 것이다.
        val late = drive(FacilityPassJudge(listOf(bump(100.0)), config), 200.0, { m -> if (m in 96.0..115.0) 25.0 else 45.0 })
        assertFalse(late.single().second.slowed)
        assertEquals(45.0, late.single().second.speedKmh, 0.01)
    }

    @Test
    fun `crossings use the stricter crossing threshold, raised crossings too`() {
        val speed = { _: Double -> 25.0 }
        val judged = drive(
            FacilityPassJudge(listOf(bump(100.0, FacilityKind.UNSIGNALIZED_CROSSING), bump(300.0, FacilityKind.RAISED_CROSSING), bump(500.0)), config),
            600.0, speed,
        ).map { it.second }
        assertEquals(listOf(FacilityKind.UNSIGNALIZED_CROSSING, FacilityKind.RAISED_CROSSING, FacilityKind.SPEED_BUMP), judged.map { it.kind })
        assertEquals(listOf(false, false, true), judged.map { it.slowed })
        assertEquals(config.facilityCrossingSlowKmh, 20.0, 0.0)
        assertEquals(config.facilityBumpSlowKmh, 30.0, 0.0)
    }

    @Test
    fun `navi event only - the bump is placed by remaining distance and counted once`() {
        val judged = drive(FacilityPassJudge(emptyList(), config), 400.0, { m -> if (m in 180.0..220.0) 20.0 else 40.0 }, navi = listOf(NaviBump(200.0, untilM = 400.0)))
        assertEquals(1, judged.size)
        val pass = judged.single().second
        assertEquals(FacilitySource.NAVI, pass.source)
        assertEquals(FacilityKind.SPEED_BUMP, pass.kind)
        assertTrue(pass.slowed)
        // 남은 거리 정수·1초 간격이라 몇 m 안에서 맞는다.
        assertTrue(Geo.distanceM(pass.position!!, north(200.0)) < 8.0)
    }

    @Test
    fun `navi event without an id is followed by remaining distance`() {
        val judged = drive(FacilityPassJudge(emptyList(), config), 400.0, { 40.0 }, navi = listOf(NaviBump(200.0, id = "")))
        assertEquals(1, judged.size)
        assertFalse(judged.single().second.slowed)
    }

    @Test
    fun `navi bump that leaves the list while still far away is dropped as a route change`() {
        val judged = drive(FacilityPassJudge(emptyList(), config), 400.0, { 40.0 }, navi = listOf(NaviBump(300.0, untilM = 200.0)))
        assertTrue(judged.isEmpty())
    }

    @Test
    fun `same bump from both sources counts once and navi wins`() {
        val judged = drive(FacilityPassJudge(listOf(bump(200.0)), config), 400.0, { m -> if (m in 180.0..220.0) 20.0 else 40.0 }, navi = listOf(NaviBump(203.0)))
        assertEquals(1, judged.size)
        assertEquals(FacilitySource.NAVI, judged.single().second.source)
    }

    @Test
    fun `raised crossing that the navi calls a speed bump also counts once`() {
        val judged = drive(
            FacilityPassJudge(listOf(bump(200.0, FacilityKind.RAISED_CROSSING)), config), 400.0, { 18.0 }, navi = listOf(NaviBump(198.0)),
        )
        assertEquals(1, judged.size)
    }

    @Test
    fun `different bumps from the two sources are both counted`() {
        val judged = drive(FacilityPassJudge(listOf(bump(100.0)), config), 500.0, { 25.0 }, navi = listOf(NaviBump(350.0))).map { it.second }
        assertEquals(listOf(FacilitySource.COURSE, FacilitySource.NAVI), judged.map { it.source })
    }

    @Test
    fun `a loop course passing the same bump again counts both passes`() {
        // 같은 시설을 두 번 지나는 코스는 항목이 둘이다(4.1). 두 번째는 1km 뒤라 시간이 지나 다른 통과다.
        val judge = FacilityPassJudge(listOf(bump(100.0), Facility(FacilityKind.SPEED_BUMP, north(100.0), 1100.0)), config)
        val first = drive(judge, 300.0, { 30.0 })
        // 같은 자리로 돌아와(진행 거리 1100) 다시 지난다.
        var now = first.last().first + 120_000
        var m = 1000.0
        val second = mutableListOf<FacilityPassDraft>()
        while (m <= 1200.0) {
            judge.update(now, north(m - 1000.0), m, true, 30.0, emptyList()).forEach { second += it }
            m += 30.0 / 3.6 * 0.25
            now += 250
        }
        assertEquals(1, first.size)
        assertEquals(1, second.size)
    }

    @Test
    fun `no judgement while off course or without speed`() {
        val offCourse = drive(FacilityPassJudge(listOf(bump(100.0)), config), 200.0, { 25.0 }, onCourseAt = { it !in 80.0..130.0 })
        assertTrue(offCourse.isEmpty())

        val judge = FacilityPassJudge(listOf(bump(100.0)), config)
        var m = 0.0
        var now = 0L
        val out = mutableListOf<FacilityPassDraft>()
        while (m <= 200.0) {
            out += judge.update(now, north(m), m, true, null, emptyList())
            m += 2.0
            now += 250
        }
        assertTrue(out.isEmpty())
    }

    @Test
    fun `a progress jump over the bump is not judged`() {
        val judge = FacilityPassJudge(listOf(bump(100.0)), config)
        val out = judge.update(0, north(80.0), 80.0, true, 30.0, emptyList()) + judge.update(250, north(140.0), 140.0, true, 30.0, emptyList())
        assertTrue(out.isEmpty())
    }
}
