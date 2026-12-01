package com.taraang.app.data

import com.taraang.app.core.AppError
import com.taraang.app.core.AppResult
import com.taraang.app.core.LatLng
import com.taraang.app.core.Logger
import com.taraang.app.data.db.CourseSnapshot
import com.taraang.app.data.db.HomeAreaDao
import com.taraang.app.data.db.HomeAreaEntity
import com.taraang.app.domain.model.HOME_AREA_COURSE_ID
import com.taraang.app.domain.model.HomeArea
import com.taraang.app.domain.model.PlaceKind
import com.taraang.app.domain.model.PracticeAreaKind
import com.taraang.app.domain.model.PracticePlace
import com.taraang.app.domain.model.SignalMode
import com.taraang.app.domain.model.toPracticeCourse
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** 장소 연습 세션의 기록(스냅샷·최고 속도·단계 진행 제외)과 내 단지 저장소. */
class PlaceSessionRepositoryTest {

    private val db = FakeDriveDb()
    private val place = PracticePlace(
        "pp-1", "OO공영주차장", PlaceKind.SURFACE_LOT, LatLng(35.23, 129.08), LatLng(35.2305, 129.0805),
        capacity = 120, free = true, openNow = true, hours = null, distanceM = 850, approach = null,
    )

    @Test
    fun `a place session keeps its own snapshot even though the course repository does not know it`() = runBlocking {
        val r = db.repo()
        val course = place.toPracticeCourse()
        val s = (r.startSession(course, SignalMode.LIVE) as AppResult.Ok).value
        assertEquals("P-pp-1", s.courseId)
        assertEquals(0, db.sessions.single().courseDistanceM)
        db.now += 10 * 60_000
        r.finishSession(s.id, null, false, 18.4)
        val summary = (r.summary(s.id) as AppResult.Ok).value
        assertEquals(course, summary.course)
        // 지난 주행 목록은 코스 저장소 대신 세션 스냅샷으로 장소 이름을 찾는다.
        assertEquals(course, r.sessionCourse(s.id))
        assertNull(r.sessionCourse("nope"))
        assertEquals(18.4, summary.session.maxSpeedKmh!!, 0.0)
        assertFalse(summary.partial)
    }

    @Test
    fun `place sessions never count toward level progress however long`() = runBlocking {
        val r = db.repo()
        repeat(5) {
            val s = (r.startSession(place.toPracticeCourse(), SignalMode.LIVE) as AppResult.Ok).value
            db.now += 30 * 60_000
            r.finishSession(s.id, null, false, 12.0)
        }
        val progress = r.levelProgress()
        assertEquals(1, progress.currentLevel)
        assertEquals(0, progress.completedCoursesAtLevel)
    }

    @Test
    fun `comparison is with the previous drive in the same place`() = runBlocking {
        val r = db.repo()
        val home = HomeArea(LatLng(35.24, 129.09), 200, 0).toPracticeCourse("내 단지")
        val first = (r.startSession(home, SignalMode.LIVE) as AppResult.Ok).value
        db.now += 60_000
        r.finishSession(first.id, null, false, 15.0)
        db.now += 60_000
        val second = (r.startSession(home, SignalMode.LIVE) as AppResult.Ok).value
        db.now += 60_000
        r.finishSession(second.id, null, false, 11.0)
        val summary = (r.summary(second.id) as AppResult.Ok).value
        assertEquals(HOME_AREA_COURSE_ID, summary.session.courseId)
        assertEquals(15.0, summary.previous?.session?.maxSpeedKmh!!, 0.0)
    }

    @Test
    fun `impossible max speeds are dropped, the session still closes`() = runBlocking {
        val r = db.repo()
        listOf(Double.NaN, -1.0, 500.0, Double.POSITIVE_INFINITY).forEach { bad ->
            val s = (r.startSession(place.toPracticeCourse(), SignalMode.LIVE) as AppResult.Ok).value
            val done = (r.finishSession(s.id, null, false, bad) as AppResult.Ok).value
            assertNull("$bad", done.maxSpeedKmh)
            assertTrue(done.endedAtMs != null)
        }
        // 세 인자 종료는 최고 속도를 모른다(기존 호출).
        val s = (r.startSession(place.toPracticeCourse(), SignalMode.LIVE) as AppResult.Ok).value
        assertNull((r.finishSession(s.id, null, false) as AppResult.Ok).value.maxSpeedKmh)
    }

    @Test
    fun `snapshot keeps the area, and an unknown area kind drops the snapshot`() {
        val course = place.toPracticeCourse()
        val back = CourseSnapshot.decode(CourseSnapshot.encode(course))
        assertEquals(course, back)
        assertEquals(PracticeAreaKind.PARKING_LOT, back?.area?.kind)
        val future = CourseSnapshot.encode(course).replace("PARKING_LOT", "ROOFTOP")
        assertNull(CourseSnapshot.decode(future))
        // 보통 코스 스냅샷에는 area가 없다(옛 스냅샷과 같은 모양).
        assertFalse(CourseSnapshot.encode(com.taraang.app.feedback.testCourse()).contains("area"))
    }

    // --- 내 단지 저장소 ---

    private class FakeHomeAreaDao : HomeAreaDao {
        val row = MutableStateFlow<HomeAreaEntity?>(null)
        override fun observe() = row
        override suspend fun upsert(area: HomeAreaEntity) {
            row.value = area
        }
        override suspend fun deleteAll(): Int = (if (row.value == null) 0 else 1).also { row.value = null }
        val calls = mutableListOf<String>()
        override suspend fun forgetHomeSessionSnapshots(): Int = 0.also { calls += "snapshots" }
        override suspend fun forgetHomeSessionEventPositions(): Int = 0.also { calls += "events" }
    }

    @Test
    fun `home area saves one row, validates the input and deletes`() = runBlocking {
        val dao = FakeHomeAreaDao()
        val repo = HomeAreaRepositoryImpl(dao, Logger.Noop)
        assertNull(repo.area.first())
        val area = HomeArea(LatLng(35.24, 129.09), 200, 7)
        assertTrue(repo.save(area) is AppResult.Ok)
        assertEquals(area, repo.area.first())
        assertTrue(repo.save(area.copy(radiusM = 300)) is AppResult.Ok)
        assertEquals(300, repo.area.first()?.radiusM)
        listOf(
            area.copy(center = LatLng(48.85, 2.35)),
            area.copy(center = LatLng(Double.NaN, 129.0)),
            area.copy(radiusM = 150),
            area.copy(radiusM = 5_000),
        ).forEach { bad ->
            assertTrue("$bad", (repo.save(bad) as AppResult.Err).error is AppError.InvalidInput)
        }
        assertEquals(300, repo.area.first()?.radiusM)
        assertTrue(repo.delete() is AppResult.Ok)
        assertNull(repo.area.first())
        // 지우면 지난 내 단지 세션에 남은 좌표(스냅샷 중심·기록 위치)도 비운다.
        assertEquals(listOf("snapshots", "events"), dao.calls)
    }
}

/** 기록 전체 삭제는 코스·장소 캐시(받은 출발지 좌표가 든 파일)도 지운다(보안 점검 L4). 주행 중이면 아무것도 지우지 않는다. */
class DeleteHistoryCachesTest {
    @Test
    fun `deleting all history also clears the course and place caches`() = runBlocking {
        val db = FakeDriveDb()
        var cleared = 0
        val r = DriveRepositoryImpl(
            db.sessionDao, db.eventDao, db.feelingDao, db.facilityPassDao, db.courses, com.taraang.app.core.Clock { db.now }, Logger.Noop,
            db.tx, clearCaches = { cleared++ },
        )
        assertTrue(r.deleteAllHistory() is AppResult.Ok)
        assertEquals(1, cleared)
        // 주행 중(이번 프로세스의 열린 세션)이면 거절하고 캐시도 그대로.
        r.startSession("L1-x", SignalMode.LIVE)
        assertTrue(r.deleteAllHistory() is AppResult.Err)
        assertEquals(1, cleared)
    }

    @Test
    fun `file cache clear removes every cache file`() = runBlocking {
        val dir = java.nio.file.Files.createTempDirectory("cc").toFile()
        val cache = com.taraang.app.data.course.FileCourseCache(dir)
        cache.write(1, com.taraang.app.data.course.CachedCourses("{}", 1))
        cache.places.write(com.taraang.app.data.course.CachedCourses("{}", 1))
        cache.clear()
        assertNull(cache.read(1))
        assertNull(cache.places.read())
        assertTrue(dir.listFiles().isNullOrEmpty())
    }
}
