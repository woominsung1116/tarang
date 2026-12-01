package com.taraang.app.feedback

import com.taraang.app.core.AppError
import com.taraang.app.core.AppResult
import com.taraang.app.core.LatLng
import com.taraang.app.data.FakeDriveDb
import com.taraang.app.data.db.CourseSnapshot
import com.taraang.app.domain.model.DriveSession
import com.taraang.app.domain.model.DriveSummary
import com.taraang.app.domain.model.HomeArea
import com.taraang.app.domain.model.ParkingManeuver
import com.taraang.app.domain.model.ParkingResult
import com.taraang.app.domain.model.ParkingSetup
import com.taraang.app.domain.model.ParkingSide
import com.taraang.app.domain.model.SignalMode
import com.taraang.app.domain.model.toPracticeCourse
import com.taraang.app.domain.model.withParking
import com.taraang.app.domain.signal.Gear
import com.taraang.app.ui.review.ReviewSummary
import com.taraang.app.vehicle.CarPropertySignals
import com.taraang.app.vehicle.ReplayLogParser
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/** 주차 연습 연결부: 기어 값 변환, 리플레이 선택 필드, 코스 id·스냅샷, 저장소, 복기 요약. */
class ParkingWiringTest {

    private val setup = ParkingSetup(ParkingManeuver.PARALLEL, ParkingSide.LEFT)
    private val place = HomeArea(LatLng(35.23, 129.08), 200, 0).toPracticeCourse("내 단지")

    @Test
    fun `android gear values map to the app gear, unknown is null`() {
        assertEquals(Gear.NEUTRAL, CarPropertySignals.gearOf(1))
        assertEquals(Gear.REVERSE, CarPropertySignals.gearOf(2))
        assertEquals(Gear.PARK, CarPropertySignals.gearOf(4))
        assertEquals(Gear.DRIVE, CarPropertySignals.gearOf(8))
        assertEquals(Gear.DRIVE, CarPropertySignals.gearOf(16)) // 수동 1단
        assertEquals(Gear.DRIVE, CarPropertySignals.gearOf(4096))
        assertNull(CarPropertySignals.gearOf(0))
        assertNull(CarPropertySignals.gearOf(3))
    }

    @Test
    fun `steering limit is the larger absolute bound, broken bounds are unknown`() {
        assertEquals(36.5, com.taraang.app.vehicle.PleosSignalSource.steeringMax(-36.5f, 35f)!!, 1e-6)
        assertNull(com.taraang.app.vehicle.PleosSignalSource.steeringMax(0f, 0f))
        assertNull(com.taraang.app.vehicle.PleosSignalSource.steeringMax(Float.NaN, 30f))
    }

    @Test
    fun `replay frames read gear and steering, old logs stay readable without them`() {
        val log = (ReplayLogParser.parse(File("src/test/resources/place/place_parking_replay.json").readText()) as AppResult.Ok).value
        assertTrue(log.hasGear && log.hasSteering)
        assertEquals(Gear.PARK, log.frames.first().vehicle.gear)
        assertEquals(34.0, log.frames.first().vehicle.steeringMaxDeg!!, 0.0)
        val odd = """{"courseId":"x","frames":[{"t":0,"lat":35.2,"lon":129.0,"gear":"X","steeringDeg":400},{"t":500,"gear":"R","steeringDeg":-12.5}]}"""
        val parsed = (ReplayLogParser.parse(odd) as AppResult.Ok).value
        assertNull(parsed.frames[0].vehicle.gear)
        assertNull(parsed.frames[0].vehicle.steeringDeg)
        assertEquals(Gear.REVERSE, parsed.frames[1].vehicle.gear)
        assertEquals(-12.5, parsed.frames[1].vehicle.steeringDeg!!, 0.0)
        // 번들 시연 로그 5개는 기어·조향이 없어 그대로 읽히고 그 신호를 "없음"으로 둔다.
        File("src/main/assets/replay").listFiles { f -> f.name.endsWith(".json") && !f.name.endsWith(".expected.json") }!!.forEach { f ->
            val old = (ReplayLogParser.parse(f.readText()) as AppResult.Ok).value
            assertFalse(f.name, old.hasGear || old.hasSteering)
        }
    }

    @Test
    fun `parking course id and title carry the setup, plain courses are unchanged`() {
        val c = place.withParking(setup)
        assertEquals("P-home~park-PARALLEL-LEFT", c.id)
        assertEquals("내 단지 · 평행주차", c.title)
        assertEquals(setup, c.parking)
        assertEquals(c, CourseSnapshot.decode(CourseSnapshot.encode(c)))
        assertNull(CourseSnapshot.decode(CourseSnapshot.encode(c).replace("PARALLEL", "DIAGONAL")))
        val road = testCourse()
        assertEquals(road, road.withParking(setup)) // 장소가 없으면 주차 연습이 아니다
    }

    @Test
    fun `repository saves one parking result per session, counts them and shows them in the summary`() = runBlocking {
        val db = FakeDriveDb()
        val r = db.repo()
        assertEquals(0, r.parkingPracticeCount())
        val course = place.withParking(setup)
        val s = (r.startSession(course, SignalMode.LIVE) as AppResult.Ok).value
        val result = ParkingResult(s.id, setup.maneuver, setup.side, true, 2, 65_000, 3, 1, 0, true)
        assertTrue(r.saveParkingResult(result) is AppResult.Ok)
        assertTrue(r.saveParkingResult(result.copy(shuttles = 3)) is AppResult.Ok) // 덮어쓴다
        assertTrue((r.saveParkingResult(result.copy(shuttles = -1)) as AppResult.Err).error is AppError.InvalidInput)
        r.finishSession(s.id, null, false)
        assertEquals(1, r.parkingPracticeCount())
        assertEquals(result.copy(shuttles = 3), (r.summary(s.id) as AppResult.Ok).value.parking)
        r.deleteAllHistory()
        assertEquals(0, r.parkingPracticeCount())
    }

    private fun summary(result: ParkingResult, previous: DriveSummary? = null) = DriveSummary(
        DriveSession("s", "P-home~park-PARALLEL-LEFT", SignalMode.LIVE, 0, 1, false), place.withParking(setup), emptyList(), emptyList(), 0, 0, previous,
        parking = result,
    )

    @Test
    fun `parking review shows four numbers and only the biggest change`() {
        val before = ParkingResult("a", setup.maneuver, setup.side, true, 4, 90_000, 5, 2, 1, true)
        val now = before.copy(shuttles = 2, durationMs = 80_400, reverseStops = 5, stoppedSteers = 1)
        val first = ReviewSummary.parking(summary(before))!!
        assertFalse(first.hasBefore)
        assertNull(first.change)
        assertEquals(listOf(4, 90, 5, 2), first.cells.map { it.now })

        val review = ReviewSummary.parking(summary(now, previous = summary(before)))!!
        assertTrue(review.hasBefore)
        // 전후진 4→2(50%), 멈춘 채 핸들 2→1(50%)은 같은 비율이라 순서가 앞선 전후진, 시간 90→80(11%)보다 크다.
        assertEquals(ReviewSummary.ParkingMetric.SHUTTLES, review.change?.metric)
        assertEquals(4, review.change?.before)
        assertEquals(2, review.change?.now)
        assertNull(ReviewSummary.parking(summary(before, previous = summary(before)))!!.change)
        assertEquals(false, ReviewSummary.parking(summary(before.copy(endStraight = false)))!!.endStraight)
        // 주차 연습이 아니면 없다.
        assertNull(ReviewSummary.parking(summary(before).copy(parking = null)))
    }

    @Test
    fun `biggest change only when both drives finished cleanly, brake taps are never the headline`() {
        val before = ParkingResult("a", setup.maneuver, setup.side, true, 4, 90_000, 5, 2, 1, true)
        // 후진 중 정지(나눠 밟기)는 좋고 나쁨이 없어 가장 크게 바뀌어도 결론이 되지 않는다.
        val onlyBrakes = ReviewSummary.parking(summary(before.copy(reverseStops = 1), previous = summary(before)))!!
        assertNull(onlyBrakes.change)
        // 이번이나 지난번이 마지막 단계까지 오지 않았으면 결론을 내지 않는다.
        assertNull(ReviewSummary.parking(summary(before.copy(completed = false, shuttles = 1), previous = summary(before)))!!.change)
        assertNull(ReviewSummary.parking(summary(before.copy(shuttles = 1), previous = summary(before.copy(completed = false))))!!.change)
        // 신호가 끊긴 기록은 표시하고 비교에서 뺀다(지난번 값도 보이지 않는다).
        val lost = ReviewSummary.parking(summary(before.copy(shuttles = 1, signalLost = true), previous = summary(before)))!!
        assertTrue(lost.signalLost)
        assertFalse(lost.hasBefore)
        assertNull(lost.change)
        assertFalse(ReviewSummary.parking(summary(before.copy(shuttles = 1), previous = summary(before.copy(signalLost = true))))!!.hasBefore)
    }
}
