package com.taraang.app.data.db

import org.junit.Assert.assertEquals
import org.junit.Test

/** 내 단지를 지울 때 지난 내 단지 세션의 좌표(코스 스냅샷·기록 위치)를 비우는 SQL을 실제 SQLite(v5 스키마)로 돌린다(독립 리뷰 L1). */
class HomeAreaForgetSqlTest {
    @Test
    fun `forgetting the home area clears only home sessions' snapshots and event positions`() {
        SqliteTestDb.fromSchema(5).use { db ->
            fun session(id: String, courseId: String) = db.exec(
                "INSERT INTO sessions (id, courseId, courseLevel, mode, startedAtMs, endedAtMs, interrupted, courseJson) " +
                    "VALUES ('$id', '$courseId', 1, 'LIVE', 100, 200, 0, '{\"x\":1}')",
            )
            fun event(sessionId: String) = db.exec(
                "INSERT INTO events (sessionId, type, timestampMs, lat, lon, maneuverIndex, detail) VALUES ('$sessionId', 'HARD_BRAKE', 150, 35.2, 129.0, NULL, 'd')",
            )
            session("home", "P-home")
            session("homePark", "P-home~park-PARALLEL-LEFT")
            session("lot", "P-pp-1")
            session("road", "L1-x")
            listOf("home", "homePark", "lot", "road").forEach(::event)
            db.exec(HomeAreaQueries.CLEAR_SNAPSHOTS)
            db.exec(HomeAreaQueries.CLEAR_EVENT_POSITIONS)
            fun snapshots(id: String) = db.queryLong("SELECT COUNT(*) FROM sessions WHERE id = :id AND courseJson IS NOT NULL", mapOf("id" to id))
            fun positions(id: String) = db.queryLong("SELECT COUNT(*) FROM events WHERE sessionId = :id AND lat IS NOT NULL AND lon IS NOT NULL", mapOf("id" to id))
            assertEquals(listOf(0L, 0L, 1L, 1L), listOf("home", "homePark", "lot", "road").map(::snapshots))
            assertEquals(listOf(0L, 0L, 1L, 1L), listOf("home", "homePark", "lot", "road").map(::positions))
            // 기록 자체는 지우지 않는다(사용자 기록은 남긴다).
            assertEquals(4L, db.queryLong("SELECT COUNT(*) FROM events"))
        }
    }
}
