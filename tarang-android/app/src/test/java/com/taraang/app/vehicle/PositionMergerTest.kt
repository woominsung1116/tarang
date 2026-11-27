package com.taraang.app.vehicle

import com.taraang.app.core.LatLng
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PositionMergerTest {
    private val a = LatLng(35.2300, 129.0800)
    private val northOfA = LatLng(35.2301, 129.0800) // 약 11m 북
    private val eastOfA = LatLng(35.2300, 129.0801) // 약 9m 동

    @Test
    fun `fused positions are used when the navi is silent, with a heading from the movement`() {
        val m = PositionMerger()
        assertTrue(m.onFused(a, 0)!!.isNaN()) // 첫 위치는 방위를 모른다
        assertEquals(0.0, m.onFused(northOfA, 1_000)!!, 1.0)
        val m2 = PositionMerger()
        m2.onFused(a, 0)
        assertEquals(90.0, m2.onFused(eastOfA, 1_000)!!, 1.0)
    }

    @Test
    fun `a recent navi position wins, and fused takes over once the navi goes quiet`() {
        val m = PositionMerger()
        m.onNavi(0)
        assertNull(m.onFused(a, 1_000))
        assertNull(m.onFused(northOfA, PositionMerger.NAVI_FRESH_MS - 1))
        assertEquals(0.0, m.onFused(LatLng(35.2302, 129.08), PositionMerger.NAVI_FRESH_MS + 1)!!, 1.0)
    }

    @Test
    fun `standing still keeps the last heading unknown instead of spinning`() {
        val m = PositionMerger()
        m.onFused(a, 0)
        assertTrue(m.onFused(LatLng(35.23001, 129.08), 1_000)!!.isNaN()) // 약 1m: 떨림
    }
}
