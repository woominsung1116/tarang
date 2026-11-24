package com.taraang.app.data

import com.taraang.app.core.AppResult
import com.taraang.app.core.LatLng
import com.taraang.app.data.db.EventEntity
import com.taraang.app.data.db.FeelingEntity
import com.taraang.app.domain.model.PastMistake
import com.taraang.app.domain.model.PastMistakeKind
import com.taraang.app.domain.model.SignalMode
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** 내 길 지점 예고의 "지난 실수"(ARCHITECTURE.md 5·6장): 같은 코스·같은 방식의 직전 정상 종료 주행 1회. */
class DriveRepositoryMistakesTest {

    private val db = FakeDriveDb()
    private val course = "L4-x"

    private fun event(session: String, type: String, t: Long, index: Int? = 1, lat: Double? = 35.23) =
        EventEntity(sessionId = session, type = type, timestampMs = t, lat = lat, lon = lat?.let { 129.08 }, maneuverIndex = index, detail = "")

    private suspend fun mistakes(mode: SignalMode = SignalMode.LIVE) = (db.repo().lastDriveMistakes(course, mode) as AppResult.Ok).value

    @Test
    fun `no previous drive means no mistakes`() = runBlocking {
        assertTrue(mistakes().isEmpty())
    }

    @Test
    fun `only the latest finished drive of the same course and mode is read`() = runBlocking {
        db.sessions += db.session("older", 0, 10, level = 4)
        db.sessions += db.session("last", 100, 110, level = 4)
        db.sessions += db.session("replay", 200, 210, mode = "REPLAY", level = 4)
        db.sessions += db.session("broken", 300, 310, level = 4, interrupted = true)
        db.sessions += db.session("open", 400, null, level = 4)
        db.sessions += db.session("other-course", 500, 510, level = 3)
        listOf("older", "replay", "broken", "open", "other-course").forEach { db.events += event(it, "HARD_BRAKE", 1) }
        db.events += event("last", "TURN_SIGNAL_MISSED", 105, index = 2)

        assertEquals(listOf(PastMistake(PastMistakeKind.SIGNAL_MISSED, LatLng(35.23, 129.08), 2)), mistakes())
        // 시연끼리는 시연 기록만 본다.
        assertEquals(listOf(PastMistakeKind.HARD_BRAKE), mistakes(SignalMode.REPLAY).map { it.kind })
    }

    @Test
    fun `events and feelings are converted, records that cannot be placed or are unknown are dropped`() = runBlocking {
        db.sessions += db.session("last", 100, 110, level = 4)
        db.events += event("last", "TURN_SIGNAL_MISSED", 101, index = 0)
        db.events += event("last", "HARD_BRAKE", 102, index = null)
        db.events += event("last", "HARD_BRAKE", 103, index = null, lat = null) // 놓을 곳이 없다
        db.events += event("last", "TURN_SIGNAL_OK", 104)
        db.events += event("last", "SPEEDING", 105)
        db.events += event("last", "REMOVED_TYPE", 106)
        db.feelings += FeelingEntity("last", 3, "MISTAKE")
        db.feelings += FeelingEntity("last", 4, "TENSE")
        db.feelings += FeelingEntity("last", 5, "OK")
        db.feelings += FeelingEntity("last", 6, "REMOVED_FEELING")

        assertEquals(
            listOf(
                PastMistake(PastMistakeKind.SIGNAL_MISSED, LatLng(35.23, 129.08), 0),
                PastMistake(PastMistakeKind.HARD_BRAKE, LatLng(35.23, 129.08), null),
                PastMistake(PastMistakeKind.FELT_MISTAKE, null, 3),
                PastMistake(PastMistakeKind.FELT_TENSE, null, 4),
            ),
            mistakes(),
        )
    }

    @Test
    fun `a drive that just started does not hide the previous one`() = runBlocking {
        db.sessions += db.session("last", 100, 110, level = 4)
        db.events += event("last", "HARD_BRAKE", 105)
        db.now = 200
        db.repo().startSession(course, SignalMode.LIVE)
        assertEquals(1, mistakes().size)
    }

    @Test
    fun `sessions carry the course distance stored when the drive started`() = runBlocking {
        db.sessions += db.session("s", 0, 10, level = 4, courseDistanceM = 1_000, drivenM = 300.0)
        val session = (db.repo().summary("s") as AppResult.Ok).value.session
        assertEquals(1_000, session.courseDistanceM)
        assertTrue(session.isPartial())
    }
}
