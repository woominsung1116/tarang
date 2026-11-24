package com.taraang.app.ui.components

import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import org.junit.Assert.assertTrue
import org.junit.Test

class MarkerPositionTest {
    @Test
    fun `nearby markers are moved apart instead of overlapping`() {
        val r = 24f
        val bounds = Size(800f, 800f)
        val placed = mutableListOf<Offset>()
        // 복기 3번·4번처럼 거의 같은 자리의 지점 셋.
        listOf(Offset(400f, 400f), Offset(405f, 402f), Offset(398f, 396f)).forEach { p ->
            placed += markerPosition(p, placed, r, bounds)
        }
        for (i in placed.indices) for (j in i + 1 until placed.size) {
            assertTrue("겹침: ${placed[i]} ${placed[j]}", (placed[i] - placed[j]).getDistance() >= r * 2)
        }
        assertTrue(placed.all { it.x in r..(bounds.width - r) && it.y in r..(bounds.height - r) })
    }
}
