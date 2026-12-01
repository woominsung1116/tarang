package com.taraang.app.domain.model

import com.taraang.app.core.LatLng
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDateTime
import java.time.ZoneId
import kotlin.math.abs

/**
 * 일출·일몰 계산(시간대 안내). 기대값은 독립 구현(astral 3, NOAA 식)으로 구한 한국 시각이고 ±3분 안이면 맞다고 본다.
 * 부산대 2026-12-01 07:13:37 / 17:11:15, 서울시청 2026-06-21 05:11:14 / 19:56:26, 제주 2026-03-20 06:38:26 / 18:44:54.
 */
class DaylightTest {
    private val kst = ZoneId.of("Asia/Seoul")
    private val busan = LatLng(35.231, 129.084)
    private val seoul = LatLng(37.5665, 126.978)
    private val jeju = LatLng(33.4996, 126.5312)

    private fun at(text: String): Long = LocalDateTime.parse(text).atZone(kst).toInstant().toEpochMilli()

    private fun assertNear(expected: String, actualMs: Long) {
        val diffMin = abs(actualMs - at(expected)) / 60_000.0
        assertTrue("$expected vs ${java.time.Instant.ofEpochMilli(actualMs).atZone(kst)} (${diffMin}분)", diffMin <= 3.0)
    }

    @Test
    fun `sunrise and sunset match a reference within three minutes`() {
        listOf(
            Triple(busan, "2026-12-01T12:00:00", "2026-12-01T07:13:37" to "2026-12-01T17:11:15"),
            Triple(seoul, "2026-06-21T12:00:00", "2026-06-21T05:11:14" to "2026-06-21T19:56:26"),
            Triple(jeju, "2026-03-20T12:00:00", "2026-03-20T06:38:26" to "2026-03-20T18:44:54"),
        ).forEach { (place, now, expected) ->
            val sun = Daylight.sunTimes(place, at(now))
            assertNotNull(sun)
            sun!!
            assertNear(expected.first, sun.sunriseMs)
            assertNear(expected.second, sun.sunsetMs)
        }
    }

    @Test
    fun `late night and early morning use the nearest day`() {
        // 밤 11시는 그날 일몰 뒤, 새벽 2시는 그날 일출 전으로 잡혀야 한다(가까운 남중 기준).
        val late = Daylight.sunTimes(busan, at("2026-12-01T23:00:00"))!!
        assertNear("2026-12-01T17:11:15", late.sunsetMs)
        val early = Daylight.sunTimes(busan, at("2026-12-02T02:00:00"))!!
        assertTrue(early.sunriseMs > at("2026-12-02T07:00:00") && early.sunriseMs < at("2026-12-02T07:30:00"))
    }

    @Test
    fun `dark is sunset plus thirty minutes to sunrise minus thirty minutes`() {
        // 부산대 12-01: 일몰 17:11 → 17:41부터 어둡다. 일출 07:14 → 06:44까지 어둡다.
        assertFalse(Daylight.isDark(busan, at("2026-12-01T12:00:00")))
        assertFalse(Daylight.isDark(busan, at("2026-12-01T17:30:00")))
        assertTrue(Daylight.isDark(busan, at("2026-12-01T17:50:00")))
        assertTrue(Daylight.isDark(busan, at("2026-12-01T23:59:00")))
        assertTrue(Daylight.isDark(busan, at("2026-12-02T03:00:00")))
        assertTrue(Daylight.isDark(busan, at("2026-12-02T06:30:00")))
        assertFalse(Daylight.isDark(busan, at("2026-12-02T07:00:00")))
        // 여름 서울 저녁 8시는 아직 밝은 편(일몰 19:56 + 30분 전).
        assertFalse(Daylight.isDark(seoul, at("2026-06-21T20:20:00")))
        assertTrue(Daylight.isDark(seoul, at("2026-06-21T20:30:00")))
    }

    @Test
    fun `no sunrise or broken coordinates never show the notice`() {
        // 극야(북위 80도 12월)는 계산할 수 없어 null, 문장도 띄우지 않는다. NaN도 같다.
        assertNull(Daylight.sunTimes(LatLng(80.0, 20.0), at("2026-12-21T12:00:00")))
        assertFalse(Daylight.isDark(LatLng(80.0, 20.0), at("2026-12-21T12:00:00")))
        assertFalse(Daylight.isDark(LatLng(Double.NaN, 129.0), at("2026-12-01T23:00:00")))
        assertEquals(30 * 60 * 1000L, Daylight.NIGHT_MARGIN_MS)
    }
}
