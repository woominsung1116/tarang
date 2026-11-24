package com.taraang.app.ui

import com.taraang.app.core.LatLng
import com.taraang.app.domain.model.DataConfidence
import com.taraang.app.domain.model.Maneuver
import com.taraang.app.domain.model.Skill
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class FormatTest {
    @Test
    fun `distance rounds to 1m below 100m and 10m above`() {
        assertEquals("0m", Format.distance(0.0))
        assertEquals("50m", Format.distance(50.4))
        assertEquals("100m", Format.distance(99.6))
        assertEquals("160m", Format.distance(155.0))
        assertEquals("990m", Format.distance(994.0))
    }

    @Test
    fun `distance switches to km after rounding so 995m is not shown as 1000m`() {
        assertEquals("1.0km", Format.distance(995.0))
        assertEquals("1.0km", Format.distance(1000.0))
        assertEquals("1.4km", Format.distance(1356))
    }

    @Test
    fun `distance hides invalid values`() {
        assertEquals("–", Format.distance(-1.0))
        assertEquals("–", Format.distance(Double.NaN))
        assertEquals("–", Format.distance(Double.POSITIVE_INFINITY))
    }

    @Test
    fun `duration needs an end after the start and shows at least one minute`() {
        assertNull(Format.durationMin(1_000, null))
        assertNull(Format.durationMin(1_000, 999))
        assertEquals("1분 미만", Format.durationMin(0, 10_000))
        assertEquals("1분", Format.durationMin(0, 60_000))
        assertEquals("14분", Format.durationMin(0, 14 * 60_000L))
    }

    @Test
    fun `isDrawable rejects NaN and out of range coordinates`() {
        assertTrue(Format.isDrawable(LatLng(35.23, 129.08)))
        assertFalse(Format.isDrawable(LatLng(Double.NaN, 129.0)))
        assertFalse(Format.isDrawable(LatLng(91.0, 129.0)))
        assertFalse(Format.isDrawable(LatLng(35.0, -181.0)))
    }

    @Test
    fun `maneuverLabel puts the action first, splits the tag and names blank streets`() {
        val m = Maneuver(0, Skill.RIGHT_TURN, " ", LatLng(35.0, 129.0), 0.0, DataConfidence.VERIFIED)
        assertEquals(ManeuverLabel(1, "우회전", null, "이름 없는 길"), Format.maneuverLabel(m, "이름 없는 길"))
        val left = m.copy(index = 2, skill = Skill.LEFT_TURN_UNKNOWN, street = "부산대학로64번길")
        assertEquals(ManeuverLabel(3, "좌회전", "신호 미확인", "부산대학로64번길"), Format.maneuverLabel(left, "x"))
        assertEquals("신호 좌회전", Format.maneuverLabel(m.copy(skill = Skill.LEFT_TURN_SIGNALIZED), "x").action)
    }

    @Test
    fun `sortedSkills keeps enum order and drops zero counts`() {
        val sorted = Format.sortedSkills(mapOf(Skill.MERGE to 1, Skill.RIGHT_TURN to 2, Skill.U_TURN to 0))
        assertEquals(listOf(Skill.RIGHT_TURN to 2, Skill.MERGE to 1), sorted)
    }

    @Test
    fun `skillLine joins skills in enum order with counts above one`() {
        val line = Format.skillLine(mapOf(Skill.LEFT_TURN_UNKNOWN to 1, Skill.RIGHT_TURN to 3, Skill.MERGE to 0))
        assertEquals("우회전 3곳 · 좌회전(신호 미확인) 1곳", line)
        assertEquals("", Format.skillLine(emptyMap()))
    }

    @Test
    fun `levelName is empty outside 1 to 4 and assetName strips folder and extension`() {
        assertEquals("출발·정지", Format.levelName(1))
        assertEquals("내 길", Format.levelName(4))
        assertEquals("", Format.levelName(0))
        assertEquals("", Format.levelName(5))
        assertEquals("demo_l1", Format.assetName("replay/demo_l1.json"))
        assertEquals("demo", Format.assetName("demo"))
    }

    @Test
    fun `objectParticle follows the final consonant of the last Hangul syllable`() {
        assertEquals("을", Format.objectParticle("신호 좌회전"))
        assertEquals("를", Format.objectParticle("합류"))
        assertEquals("을", Format.objectParticle("좌회전(신호 미확인)"))
        assertEquals("를", Format.objectParticle("유턴·어린이보호구역 진입·회전교차로"))
        assertEquals("을", Format.objectParticle("abc"))
    }

    @Test
    fun `courseDisplayName drops only the distance that the meta line repeats`() {
        assertEquals("부산대 앞 금강로·부산대학로63번길 좌·우회전 순환", Format.courseDisplayName("부산대 앞 금강로·부산대학로63번길 좌·우회전 순환 1.4km"))
        assertEquals("금강로·금정로 순환 · 신호 좌회전 2곳", Format.courseDisplayName("금강로·금정로 순환 2.7km · 신호 좌회전 2곳"))
        assertEquals("금정로 800m 앞 우회전", Format.courseDisplayName("금정로 800m 앞 우회전"))
        assertEquals("1.4km", Format.courseDisplayName("1.4km"))
    }

    @Test
    fun `time and date are Korean and sameDay compares local dates`() {
        val zone = java.time.ZoneId.of("Asia/Seoul")
        val t = java.time.ZonedDateTime.of(2026, 11, 23, 3, 53, 0, 0, zone).toInstant().toEpochMilli()
        assertEquals("오전 3:53", Format.time(t, zone))
        assertEquals("11월 23일 (월)", Format.date(t, zone))
        assertTrue(Format.sameDay(t, t + 60_000, zone))
        assertFalse(Format.sameDay(t, t - 4 * 3_600_000L, zone))
    }
}
