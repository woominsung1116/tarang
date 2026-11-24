package com.taraang.app.audio

import org.junit.Assert.assertEquals
import org.junit.Test

class SpokenNumbersTest {
    @Test
    fun `sino korean numerals skip the leading one`() {
        val cases = mapOf(
            0L to "영", 3L to "삼", 10L to "십", 11L to "십일", 20L to "이십", 30L to "삼십", 50L to "오십",
            100L to "백", 150L to "백오십", 300L to "삼백", 1_000L to "천", 1_200L to "천이백", 2_024L to "이천이십사",
            10_000L to "만", 15_000L to "만오천", 120_000L to "십이만", 99_999_999L to "구천구백구십구만구천구백구십구",
        )
        cases.forEach { (n, expected) -> assertEquals("$n", expected, SpokenNumbers.sinoKorean(n)) }
    }

    @Test
    fun `numbers, decimals and units in sentences`() {
        assertEquals("어린이보호구역이에요. 시속 삼십 이하로 천천히요.", SpokenNumbers.normalize("어린이보호구역이에요. 시속 30 이하로 천천히요."))
        assertEquals("일 점 이 킬로미터 앞이에요", SpokenNumbers.normalize("1.2km 앞이에요"))
        assertEquals("삼백 미터 앞에서 우회전", SpokenNumbers.normalize("300m 앞에서 우회전"))
        assertEquals("오십 킬로미터 구간", SpokenNumbers.normalize("50 km/h 구간"))
        assertEquals("천이백 미터", SpokenNumbers.normalize("1,200m"))
        assertEquals("영 점 오 킬로미터", SpokenNumbers.normalize("0.5km"))
    }

    @Test
    fun `text without numbers, letters after a unit, and huge numbers are left alone`() {
        assertEquals("곧 신호가 확인되지 않은 좌회전이에요.", SpokenNumbers.normalize("곧 신호가 확인되지 않은 좌회전이에요."))
        assertEquals("삼십mph", SpokenNumbers.normalize("30mph"))
        assertEquals("123456789", SpokenNumbers.normalize("123456789"))
        assertEquals("시속 이십.", SpokenNumbers.normalize("시속 20."))
    }
}
