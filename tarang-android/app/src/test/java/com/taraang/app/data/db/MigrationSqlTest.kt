package com.taraang.app.data.db

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 스키마 마이그레이션 검사(TaraangDatabase KDoc 규칙). 기기 없이 sqlite-jdbc로:
 * 동결된 1.json으로 만든 DB에 실제 행을 넣고 → 앱이 쓰는 [MIGRATION_1_2_SQL]을 돌린 뒤 →
 * (1) 행이 그대로 남는지 (2) 표 구조가 Room이 내보낸 2.json과 같은지 본다. v2 → v3([MIGRATION_2_3_SQL])도 같은 방식이다.
 */
class MigrationSqlTest {

    private val tables = listOf("sessions", "events", "feelings", "goals")

    @Test
    fun `v1 to v2 keeps every row and matches the exported v2 schema`() {
        SqliteTestDb.fromSchema(1).use { db ->
            db.exec("INSERT INTO sessions (id, courseId, courseLevel, mode, startedAtMs, endedAtMs, interrupted) VALUES ('s1', 'L2-x', 2, 'LIVE', 100, 400000, 0)")
            db.exec("INSERT INTO events (sessionId, type, timestampMs, lat, lon, maneuverIndex, detail) VALUES ('s1', 'HARD_BRAKE', 150, 35.231, 129.084, 3, 'd')")
            db.exec("INSERT INTO feelings (sessionId, maneuverIndex, feeling) VALUES ('s1', 3, 'OK')")
            db.exec(
                "INSERT INTO goals (id, name, originLat, originLon, destinationLat, destinationLon, skillsJson, hardSpotsJson, createdAtMs) " +
                    "VALUES ('g1', '출근', 35.2, 129.0, 35.3, 129.1, '{}', '[]', 1)",
            )

            MIGRATION_1_2_SQL.forEach(db::exec)

            assertEquals(1L, db.queryLong("SELECT COUNT(*) FROM sessions WHERE id = 's1' AND courseLevel = 2 AND endedAtMs = 400000"))
            assertEquals(1L, db.queryLong("SELECT COUNT(*) FROM sessions WHERE courseJson IS NULL AND courseDistanceM IS NULL AND drivenM IS NULL"))
            assertEquals(1L, db.queryLong("SELECT COUNT(*) FROM events WHERE sessionId = 's1' AND maneuverIndex = 3"))
            assertEquals(1L, db.queryLong("SELECT COUNT(*) FROM feelings"))
            assertEquals(1L, db.queryLong("SELECT COUNT(*) FROM goals"))
            // 외래키·CASCADE가 마이그레이션 뒤에도 산다.
            db.exec("DELETE FROM sessions WHERE id = 's1'")
            assertEquals(0L, db.queryLong("SELECT COUNT(*) FROM events"))

            SqliteTestDb.fromSchema(2).use { fresh ->
                tables.forEach { t ->
                    assertEquals("$t columns", fresh.columns(t), db.columns(t))
                    assertEquals("$t indices", fresh.indices(t), db.indices(t))
                }
            }
        }
    }

    @Test
    fun `old v1 rows still count by duration after migration, new rows by distance too`() {
        SqliteTestDb.fromSchema(1).use { db ->
            val min = com.taraang.app.data.DriveRepositoryImpl.MIN_COUNTED_DURATION_MS
            db.exec("INSERT INTO sessions (id, courseId, courseLevel, mode, startedAtMs, endedAtMs, interrupted) VALUES ('old', 'L2-x', 2, 'LIVE', 0, $min, 0)")
            MIGRATION_1_2_SQL.forEach(db::exec)
            // 짧지만 코스를 70% 이상 돈 v2 행.
            db.exec(
                "INSERT INTO sessions (id, courseId, courseLevel, mode, startedAtMs, endedAtMs, interrupted, courseDistanceM, drivenM) " +
                    "VALUES ('new', 'L3-x', 3, 'LIVE', 0, 60000, 0, 1000, 700.0)",
            )
            db.exec(
                "INSERT INTO sessions (id, courseId, courseLevel, mode, startedAtMs, endedAtMs, interrupted, courseDistanceM, drivenM) " +
                    "VALUES ('short', 'L4-x', 4, 'LIVE', 0, 60000, 0, 1000, 699.0)",
            )
            assertEquals(3L, db.queryLong(SessionQueries.MAX_COUNTED_LEVEL, mapOf("minDurationMs" to min)))
            assertEquals(1L, db.queryLong(SessionQueries.COUNT_COUNTED_AT_LEVEL, mapOf("level" to 2, "minDurationMs" to min)))
            assertEquals(0L, db.queryLong(SessionQueries.COUNT_COUNTED_AT_LEVEL, mapOf("level" to 4, "minDurationMs" to min)))
        }
    }

    private fun SqliteTestDb.insertV2Rows() {
        exec(
            "INSERT INTO sessions (id, courseId, courseLevel, mode, startedAtMs, endedAtMs, interrupted, courseJson, courseDistanceM, drivenM) " +
                "VALUES ('s1', 'L4-x', 4, 'LIVE', 100, 400000, 0, '{}', 1000, 800.0)",
        )
        exec("INSERT INTO events (sessionId, type, timestampMs, lat, lon, maneuverIndex, detail) VALUES ('s1', 'TURN_SIGNAL_MISSED', 150, 35.231, 129.084, 3, 'd')")
        exec("INSERT INTO feelings (sessionId, maneuverIndex, feeling) VALUES ('s1', 3, 'TENSE')")
        exec(
            "INSERT INTO goals (id, name, originLat, originLon, destinationLat, destinationLon, skillsJson, hardSpotsJson, createdAtMs) " +
                "VALUES ('g1', '출근', 35.2, 129.0, 35.3, 129.1, '{}', '[{\"id\":\"h\",\"lat\":35.25,\"lon\":129.05,\"label\":\"x\"}]', 1)",
        )
    }

    private fun SqliteTestDb.assertMatchesSchema(version: Int) {
        SqliteTestDb.fromSchema(version).use { fresh ->
            (tables + listOfNotNull("facility_passes".takeIf { version >= 4 }, "home_area".takeIf { version >= 5 }, "parking_results".takeIf { version >= 5 })).forEach { t ->
                assertEquals("$t columns", fresh.columns(t), columns(t))
                assertEquals("$t indices", fresh.indices(t), indices(t))
            }
        }
    }

    @Test
    fun `v2 to v3 keeps every row and matches the exported v3 schema`() {
        SqliteTestDb.fromSchema(2).use { db ->
            db.insertV2Rows()

            MIGRATION_2_3_SQL.forEach(db::exec)

            assertEquals(1L, db.queryLong("SELECT COUNT(*) FROM sessions WHERE id = 's1' AND courseDistanceM = 1000 AND drivenM = 800.0"))
            assertEquals(1L, db.queryLong("SELECT COUNT(*) FROM events WHERE type = 'TURN_SIGNAL_MISSED'"))
            assertEquals(1L, db.queryLong("SELECT COUNT(*) FROM feelings WHERE feeling = 'TENSE'"))
            // 옛 목표는 코스가 없다("코스 필요"). 어려운 지점은 그대로.
            assertEquals(1L, db.queryLong("SELECT COUNT(*) FROM goals WHERE id = 'g1' AND courseJson IS NULL AND hardSpotsJson LIKE '%35.25%'"))
            db.exec("UPDATE goals SET courseJson = '{}' WHERE id = 'g1'")
            assertEquals(1L, db.queryLong("SELECT COUNT(*) FROM goals WHERE courseJson IS NOT NULL"))
            // 목표를 지우면 코스도 같은 행이라 함께 사라진다.
            db.exec("DELETE FROM goals WHERE id = 'g1'")
            assertEquals(0L, db.queryLong("SELECT COUNT(*) FROM goals WHERE courseJson IS NOT NULL"))

            db.assertMatchesSchema(3)
        }
    }

    @Test
    fun `v1 to v3 chain keeps rows and matches the exported v3 schema`() {
        SqliteTestDb.fromSchema(1).use { db ->
            db.exec("INSERT INTO sessions (id, courseId, courseLevel, mode, startedAtMs, endedAtMs, interrupted) VALUES ('s1', 'L2-x', 2, 'LIVE', 100, 400000, 0)")
            db.exec(
                "INSERT INTO goals (id, name, originLat, originLon, destinationLat, destinationLon, skillsJson, hardSpotsJson, createdAtMs) " +
                    "VALUES ('g1', '출근', 35.2, 129.0, 35.3, 129.1, '{}', '[]', 1)",
            )
            (MIGRATION_1_2_SQL + MIGRATION_2_3_SQL).forEach(db::exec)
            assertEquals(1L, db.queryLong("SELECT COUNT(*) FROM sessions WHERE courseJson IS NULL AND courseDistanceM IS NULL"))
            assertEquals(1L, db.queryLong("SELECT COUNT(*) FROM goals WHERE courseJson IS NULL"))
            db.assertMatchesSchema(3)
        }
    }

    @Test
    fun `v3 to v4 keeps every row, adds facility passes and matches the exported v4 schema`() {
        SqliteTestDb.fromSchema(3).use { db ->
            db.insertV2Rows()
            db.exec("UPDATE goals SET courseJson = '{}' WHERE id = 'g1'")

            MIGRATION_3_4_SQL.forEach(db::exec)

            assertEquals(1L, db.queryLong("SELECT COUNT(*) FROM sessions WHERE id = 's1' AND courseDistanceM = 1000 AND drivenM = 800.0"))
            assertEquals(1L, db.queryLong("SELECT COUNT(*) FROM events WHERE type = 'TURN_SIGNAL_MISSED'"))
            assertEquals(1L, db.queryLong("SELECT COUNT(*) FROM feelings WHERE feeling = 'TENSE'"))
            assertEquals(1L, db.queryLong("SELECT COUNT(*) FROM goals WHERE courseJson IS NOT NULL"))
            assertEquals(0L, db.queryLong("SELECT COUNT(*) FROM facility_passes"))
            db.exec(
                "INSERT INTO facility_passes (sessionId, seq, kind, timestampMs, speedKmh, limitKmh, slowed, source) " +
                    "VALUES ('s1', 0, 'SPEED_BUMP', 200, 22.5, 30, 1, 'NAVI')",
            )
            // 같은 판정(세션·순번)은 한 줄, 같은 틱·같은 종류라도 순번이 다르면 둘 다 남는다. 세션을 지우면 함께 사라진다(CASCADE).
            db.exec(
                "INSERT OR IGNORE INTO facility_passes (sessionId, seq, kind, timestampMs, speedKmh, limitKmh, slowed, source) " +
                    "VALUES ('s1', 0, 'SPEED_BUMP', 200, 22.5, 30, 1, 'NAVI')",
            )
            db.exec(
                "INSERT OR IGNORE INTO facility_passes (sessionId, seq, kind, timestampMs, speedKmh, limitKmh, slowed, source) " +
                    "VALUES ('s1', 1, 'SPEED_BUMP', 200, 35.0, 30, 0, 'COURSE')",
            )
            assertEquals(2L, db.queryLong("SELECT COUNT(*) FROM facility_passes"))
            // 위치 열이 없다(복기가 쓰지 않아 저장하지 않는다).
            assertTrue(db.columns("facility_passes").none { it.contains("lat") || it.contains("lon") })
            db.exec("DELETE FROM sessions WHERE id = 's1'")
            assertEquals(0L, db.queryLong("SELECT COUNT(*) FROM facility_passes"))

            db.assertMatchesSchema(4)
        }
    }

    @Test
    fun `v1 to v4 chain matches the exported v4 schema`() {
        SqliteTestDb.fromSchema(1).use { db ->
            db.exec("INSERT INTO sessions (id, courseId, courseLevel, mode, startedAtMs, endedAtMs, interrupted) VALUES ('s1', 'L2-x', 2, 'LIVE', 100, 400000, 0)")
            (MIGRATION_1_2_SQL + MIGRATION_2_3_SQL + MIGRATION_3_4_SQL).forEach(db::exec)
            assertEquals(1L, db.queryLong("SELECT COUNT(*) FROM sessions"))
            db.assertMatchesSchema(4)
        }
    }

    @Test
    fun `v4 to v5 keeps every row, adds the home area and max speed, and matches the exported v5 schema`() {
        SqliteTestDb.fromSchema(4).use { db ->
            db.insertV2Rows()
            db.exec(
                "INSERT INTO facility_passes (sessionId, seq, kind, timestampMs, speedKmh, limitKmh, slowed, source) " +
                    "VALUES ('s1', 0, 'SPEED_BUMP', 200, 22.5, 30, 1, 'NAVI')",
            )

            MIGRATION_4_5_SQL.forEach(db::exec)

            // 옛 주행은 최고 속도를 모른다(null). 다른 값·표는 그대로다.
            assertEquals(1L, db.queryLong("SELECT COUNT(*) FROM sessions WHERE id = 's1' AND courseDistanceM = 1000 AND drivenM = 800.0 AND maxSpeedKmh IS NULL"))
            assertEquals(1L, db.queryLong("SELECT COUNT(*) FROM events WHERE type = 'TURN_SIGNAL_MISSED'"))
            assertEquals(1L, db.queryLong("SELECT COUNT(*) FROM feelings WHERE feeling = 'TENSE'"))
            assertEquals(1L, db.queryLong("SELECT COUNT(*) FROM goals WHERE id = 'g1'"))
            assertEquals(1L, db.queryLong("SELECT COUNT(*) FROM facility_passes"))
            assertEquals(0L, db.queryLong("SELECT COUNT(*) FROM home_area"))
            // 내 단지는 한 행(id 고정): 다시 저장하면 덮어쓴다.
            db.exec("INSERT OR REPLACE INTO home_area (id, centerLat, centerLon, radiusM, createdAtMs) VALUES (1, 35.23, 129.08, 200, 5)")
            db.exec("INSERT OR REPLACE INTO home_area (id, centerLat, centerLon, radiusM, createdAtMs) VALUES (1, 35.24, 129.09, 300, 6)")
            assertEquals(1L, db.queryLong("SELECT COUNT(*) FROM home_area WHERE radiusM = 300"))
            db.exec("UPDATE sessions SET maxSpeedKmh = 18.5 WHERE id = 's1'")
            // 주차 결과는 세션당 한 줄이고 세션을 지우면 함께 지워진다(CASCADE).
            db.exec(
                "INSERT INTO parking_results (sessionId, maneuver, side, completed, shuttles, durationMs, reverseStops, stoppedSteers, wrongWay, endStraight, signalLost) " +
                    "VALUES ('s1', 'REVERSE_BAY', 'RIGHT', 1, 2, 65000, 3, 1, 0, 1, 0)",
            )
            assertEquals(1L, db.queryLong("SELECT COUNT(*) FROM parking_results WHERE sessionId = 's1' AND endStraight = 1"))
            assertEquals(1L, db.queryLong("SELECT COUNT(*) FROM sessions WHERE maxSpeedKmh = 18.5"))

            db.assertMatchesSchema(5)
            db.exec("PRAGMA foreign_keys = ON")
            db.exec("DELETE FROM sessions WHERE id = 's1'")
            assertEquals(0L, db.queryLong("SELECT COUNT(*) FROM parking_results"))
        }
    }

    @Test
    fun `v1 to v5 chain matches the exported v5 schema`() {
        SqliteTestDb.fromSchema(1).use { db ->
            db.exec("INSERT INTO sessions (id, courseId, courseLevel, mode, startedAtMs, endedAtMs, interrupted) VALUES ('s1', 'L2-x', 2, 'LIVE', 100, 400000, 0)")
            (MIGRATION_1_2_SQL + MIGRATION_2_3_SQL + MIGRATION_3_4_SQL + MIGRATION_4_5_SQL).forEach(db::exec)
            assertEquals(1L, db.queryLong("SELECT COUNT(*) FROM sessions WHERE maxSpeedKmh IS NULL"))
            db.assertMatchesSchema(5)
        }
    }

    @Test
    fun `v4 schema file is frozen`() {
        val text = SqliteTestDb.schemaFile(4).readText()
        assertTrue(text.contains("\"version\": 4"))
        assertTrue(text.contains("ac83c6fc0fc3008c208a5a7f54064262"))
    }

    @Test
    fun `v3 schema file is frozen`() {
        val text = SqliteTestDb.schemaFile(3).readText()
        assertTrue(text.contains("\"version\": 3"))
        assertTrue(text.contains("2f0d7a4367658a802796f1103e0b2a31"))
    }

    @Test
    fun `v2 schema file is frozen`() {
        // 2.json은 이미 나간 v2의 근거다. 바꿔야 한다면 버전을 올린다.
        val text = SqliteTestDb.schemaFile(2).readText()
        assertTrue(text.contains("\"version\": 2"))
        assertTrue(text.contains("015ef1d1d966ffd8176fbf5efb84303f"))
    }

    @Test
    fun `v1 schema file is frozen`() {
        // 1.json이 바뀌면 이미 설치된 v1 DB를 검증할 근거가 사라진다. 바꿔야 한다면 버전을 올린다.
        val text = SqliteTestDb.schemaFile(1).readText()
        assertTrue(text.contains("\"version\": 1"))
        assertTrue(text.contains("c4cd87cdd44adb1c00543ccbf15289ef"))
    }
}
