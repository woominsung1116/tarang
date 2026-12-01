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
        speedAt: (Double) -> Double?,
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
            m += (kmh ?: 30.0) / 3.6 * 0.25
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

    // 독립 리뷰(H1·H2·M3·L4) 재현 시나리오. 수정 전에는 실패한다.

    @Test
    fun `H1 - distinct course facilities closer than the old dedup radius are all judged`() {
        val twoBumps = drive(FacilityPassJudge(listOf(bump(100.0), bump(125.0)), config), 250.0, { 25.0 })
        assertEquals(2, twoBumps.size)
        val bumpThenRaised = drive(FacilityPassJudge(listOf(bump(100.0), bump(120.0, FacilityKind.RAISED_CROSSING)), config), 250.0, { 25.0 })
        assertEquals(listOf(FacilityKind.SPEED_BUMP, FacilityKind.RAISED_CROSSING), bumpThenRaised.map { it.second.kind })
    }

    @Test
    fun `H2 - a course bump and a different navi bump 20m later are both judged`() {
        val judged = drive(FacilityPassJudge(listOf(bump(100.0)), config), 300.0, { 25.0 }, navi = listOf(NaviBump(120.0))).map { it.second }
        assertEquals(listOf(FacilitySource.COURSE to 25.0, FacilitySource.NAVI to 25.0), judged.map { it.source to Math.round(it.speedKmh).toDouble() })
    }

    @Test
    fun `H2 - when the paired navi bump ends without a speed the course result is kept`() {
        // 내비가 같은 턱을 12m 뒤로 알린다(짝). 101m부터 속도가 끊겨 내비 쪽 구간(102~117m)은 속도가 없다.
        val judged = drive(
            FacilityPassJudge(listOf(bump(100.0)), config), 300.0, { m -> if (m > 101.0 && m < 130.0) null else 25.0 }, navi = listOf(NaviBump(112.0)),
        ).map { it.second }
        assertEquals(listOf(FacilitySource.COURSE), judged.map { it.source })
    }

    /** 위치가 1초에 한 번(4틱마다) 바뀐다. 속도는 위치가 바뀌는 틱에만 새로 잰다고 보고 일정하게 준다. */
    private fun driveOneHz(judge: FacilityPassJudge, toM: Double, kmh: Double, navi: List<NaviBump> = emptyList()): List<FacilityPassDraft> {
        val out = mutableListOf<FacilityPassDraft>()
        var m = 0.0
        var now = 0L
        var tick = 0
        var cautions = emptyList<Caution>()
        while (m <= toM) {
            if (tick % 4 == 0) {
                if (tick > 0) m += kmh / 3.6
                cautions = navi.filter { m in it.fromM..it.untilM }.map { Caution(CautionType.SPEED_BUMP, (it.atM - m).toInt(), it.id) }
            }
            out += judge.update(now, north(m), m, true, kmh, cautions)
            now += 250
            tick++
        }
        return out
    }

    @Test
    fun `M3 - 1 Hz positions at 60 kmh still judge every bump`() {
        // 60km/h면 1초에 16.7m라 위치는 100, 116.7, …, 300, 316.7, …에 찍힌다. 100은 구간 안, 나머지 넷은 판정 구간(15m)이 두 위치 사이에 낀다.
        val bumps = listOf(100.0, 311.0, 511.0, 711.0, 911.0).map { bump(it) }
        val judged = driveOneHz(FacilityPassJudge(bumps, config), 1_000.0, 60.0)
        assertEquals(5, judged.size)
        assertTrue(judged.none { it.slowed })
        val navi = driveOneHz(FacilityPassJudge(emptyList(), config), 600.0, 60.0, navi = listOf(NaviBump(311.0, untilM = 600.0)))
        assertEquals(1, navi.size)
        assertFalse(navi.single().slowed)
    }

    @Test
    fun `M3 - a 40m step over the window uses the two ticks around it, a 60m step is a gap`() {
        val judge = FacilityPassJudge(listOf(bump(100.0)), config)
        val out = judge.update(0, north(80.0), 80.0, true, 50.0, emptyList()) + judge.update(1_000, north(120.0), 120.0, true, 40.0, emptyList())
        assertEquals(50.0, out.single().speedKmh, 0.0)
        assertFalse(out.single().slowed)
    }

    @Test
    fun `L4 - a navi bump paired with a raised crossing uses the crossing kind and threshold`() {
        val judged = drive(
            FacilityPassJudge(listOf(bump(200.0, FacilityKind.RAISED_CROSSING)), config), 400.0, { 25.0 }, navi = listOf(NaviBump(203.0)),
        ).map { it.second }
        assertEquals(1, judged.size)
        assertEquals(FacilitySource.NAVI, judged.single().source)
        assertEquals(FacilityKind.RAISED_CROSSING, judged.single().kind)
        assertFalse(judged.single().slowed)
    }

    // 재점검 A1: 짝지어 보류한 코스 결과가 주행 끝에 사라지지 않는다.

    @Test
    fun `A1 - a held course result is recorded when the drive ends before the paired navi judges`() {
        // 코스 턱 100m, 내비는 같은 턱을 12m 멀게 알린다(짝). 시속 20으로 지나 110m 목적지에서 멈춘다.
        val judge = FacilityPassJudge(listOf(bump(100.0)), config)
        val during = drive(judge, 110.0, { 20.0 }, navi = listOf(NaviBump(112.0)))
        assertTrue("주행 중에는 짝 내비를 기다린다", during.isEmpty())
        val atEnd = judge.finish()
        assertEquals(listOf(FacilitySource.COURSE), atEnd.map { it.source })
        assertTrue(atEnd.single().slowed)
        assertTrue("두 번 부르면 다시 내지 않는다", judge.finish().isEmpty())
    }

    @Test
    fun `A1 - a held course result is recorded once the paired navi is facilityPairM past without a verdict`() {
        // 내비가 같은 남은 거리(12m)를 계속 다시 알려(목록은 바뀐다) 어림이 시설을 지나지 못한다.
        val judge = FacilityPassJudge(listOf(bump(100.0)), config)
        val out = mutableListOf<Pair<Double, FacilityPassDraft>>()
        var m = 0.0
        var now = 0L
        var tick = 0
        var cautions = emptyList<Caution>()
        while (m <= 300.0) {
            if (tick % 4 == 0 && m >= 50.0) {
                val remain = if (m < 100.0) (112.0 - m).toInt() else 12
                cautions = listOf(Caution(CautionType.SPEED_BUMP, remain, "stuck")) + if (tick % 8 == 0) listOf(Caution(CautionType.OTHER, 500)) else emptyList()
            }
            judge.update(now, north(m), m, true, 20.0, cautions).forEach { out += m to it }
            m += 20.0 / 3.6 * 0.25
            now += 250
            tick++
        }
        assertEquals(listOf(FacilitySource.COURSE), out.map { it.second.source })
        // 보류(105m 지나서) 뒤 facilityPairM(15m) 안팎에서 기록한다.
        assertTrue("기록 위치 ${out.single().first}", out.single().first in 115.0..130.0)
        assertTrue(judge.finish().isEmpty())
    }

    // --- 독립 리뷰 M2: 정차 중 위치 떨림(course-engine test_facility_judge.py와 같은 장면) ---

    private val mPerDegLon = Geo.distanceM(start, LatLng(start.lat, start.lon + 1.0))

    private class StopAndGo(val out: List<Triple<Long, Double, FacilityPassDraft>>, val resumedAt: Long)

    /**
     * 북쪽으로 시속 30으로 [stopAt]까지 → [stopS]초 정차(위치가 동서로 ±1m 떨림, 평활 속도 [stoppedKmh]) → 시속 20으로 [bumpAt]+60까지.
     * 내비 과속방지턱(id "b")은 [bumpAt]에 있고 목록은 1초에 한 번 온다. 정차 중 남은 거리는 그대로다.
     */
    private fun stopAndGo(judge: FacilityPassJudge, stopAt: Double, stopS: Int, stoppedKmh: Double?, bumpAt: Double): StopAndGo {
        val out = mutableListOf<Triple<Long, Double, FacilityPassDraft>>()
        var m = 0.0
        var now = 0L
        var tick = 0
        var cautions = emptyList<Caution>()
        fun step(kmh: Double?, east: Double) {
            if (tick % 4 == 0) cautions = if (m <= bumpAt + 30) listOf(Caution(CautionType.SPEED_BUMP, (bumpAt - m).toInt(), "b")) else emptyList()
            val pos = LatLng(start.lat + m / mPerDegLat, start.lon + east / mPerDegLon)
            judge.update(now, pos, m, true, kmh, cautions).forEach { out += Triple(now, m, it) }
            now += 250
            tick++
        }
        while (m < stopAt) {
            step(30.0, 0.0)
            m += 30.0 / 3.6 * 0.25
        }
        repeat(stopS * 4) { i -> step(stoppedKmh, if ((i / 4) % 2 == 1) 1.0 else -1.0) }
        val resumedAt = now
        while (m <= bumpAt + 60) {
            step(20.0, 0.0)
            m += 20.0 / 3.6 * 0.25
        }
        return StopAndGo(out, resumedAt)
    }

    @Test
    fun `jitter while stopped does not pass a navi bump`() {
        // 턱 30m 앞 정차, 위치 ±1m 떨림(평활 속도 0): 정차 중에는 판정이 없고, 다시 출발해 지날 때 한 번 판정한다.
        val r = stopAndGo(FacilityPassJudge(emptyList(), config), 100.0, 60, 0.0, 130.0)
        assertTrue(r.out.toString(), r.out.all { it.first >= r.resumedAt })
        assertEquals(listOf(Triple(FacilitySource.NAVI, 20.0, true)), r.out.map { Triple(it.third.source, it.third.speedKmh, it.third.slowed) })
        assertTrue(r.out.single().second in 125.0..140.0)
    }

    @Test
    fun `a paired navi bump follows course progress even without speed`() {
        // 코스 과속방지턱과 짝지은 내비 지점은 움직인 거리를 코스 진행 거리로 잰다: 속도를 모르는 정차 떨림에도 일찍 지나지 않고 내비로 판정한다.
        val r = stopAndGo(FacilityPassJudge(listOf(bump(130.0)), config), 100.0, 60, null, 130.0)
        assertTrue(r.out.toString(), r.out.all { it.first >= r.resumedAt })
        assertEquals(listOf(FacilitySource.NAVI), r.out.map { it.third.source })
    }
}
