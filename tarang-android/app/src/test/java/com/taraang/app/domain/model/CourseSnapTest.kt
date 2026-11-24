package com.taraang.app.domain.model

import com.taraang.app.core.Geo
import com.taraang.app.core.LatLng
import com.taraang.app.ui.preview.PreviewData
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CourseSnapTest {
    // 동서로 곧은 약 180m 선.
    private val course = PreviewData.course.copy(path = listOf(LatLng(35.2300, 129.0800), LatLng(35.2300, 129.0820)))

    @Test
    fun `a tap near the line snaps onto it`() {
        val tap = LatLng(35.2302, 129.0810) // 선에서 북쪽으로 약 22m
        val snapped = assertNotNullAnd(course.snapToPath(tap))
        assertEquals(35.2300, snapped.lat, 1e-6)
        assertEquals(129.0810, snapped.lon, 1e-6)
        assertTrue(Geo.distanceM(snapped, tap) < 25)
    }

    @Test
    fun `a tap farther than the limit is refused`() {
        assertNull(course.snapToPath(LatLng(35.2306, 129.0810))) // 약 67m
        assertNull(course.snapToPath(LatLng(35.2302, 129.0810), maxM = 10.0))
    }

    @Test
    fun `past the line end it snaps to the end point, and empty or invalid input is refused`() {
        val end = assertNotNullAnd(course.snapToPath(LatLng(35.2300, 129.0823)))
        assertEquals(129.0820, end.lon, 1e-9)
        assertNull(course.copy(path = emptyList()).snapToPath(LatLng(35.23, 129.08)))
        assertNull(course.snapToPath(LatLng(Double.NaN, 129.08)))
    }

    @Test
    fun `hardSpotsOnPath keeps only spots near the course`() {
        val near = HardSpot("a", LatLng(35.2301, 129.0805), "가까움")
        val far = HardSpot("b", LatLng(35.2400, 129.0805), "멂")
        assertEquals(listOf(near), course.hardSpotsOnPath(listOf(near, far)))
    }

    private fun assertNotNullAnd(p: LatLng?): LatLng {
        assertNotNull(p)
        return p!!
    }
}
