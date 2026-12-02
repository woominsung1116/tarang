package com.taraang.app.vehicle

import com.taraang.app.core.Clock
import com.taraang.app.core.LatLng
import com.taraang.app.core.Logger
import com.taraang.app.domain.signal.CurrentLocationSource
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class RecentLocationSourceTest {
    private var now = 1_000_000L
    private var answer: () -> LatLng? = { LatLng(37.41, 127.09) }
    private var asks = 0
    private val delegate = CurrentLocationSource { asks++; answer() }
    private val source = RecentLocationSource(delegate, Clock { now }, Logger.Noop)

    @Test
    fun `a fresh fix is reused for a minute, then asked again`() = runBlocking {
        assertEquals(LatLng(37.41, 127.09), source.current())
        now += com.taraang.app.domain.model.LOCATION_FRESH_MS
        assertEquals(LatLng(37.41, 127.09), source.current())
        assertEquals(1, asks)
        now += 1
        answer = { LatLng(37.50, 127.00) }
        assertEquals(LatLng(37.50, 127.00), source.current())
        assertEquals(2, asks)
    }

    @Test
    fun `an old fix is not used when the new ask fails`() = runBlocking {
        source.current()
        now += com.taraang.app.domain.model.LOCATION_FRESH_MS + 1
        answer = { null }
        assertNull(source.current())
    }

    @Test
    fun `unusable fixes and failures are unknown`() = runBlocking {
        val miss = com.taraang.app.domain.model.LOCATION_MISS_MS
        answer = { LatLng(0.0, 0.0) }
        assertNull(source.current())
        now += miss
        answer = { LatLng(48.85, 2.35) }
        assertNull(source.current())
        now += miss
        answer = { error("SDK") }
        assertNull(source.current())
        assertEquals(3, asks)
    }

    @Test
    fun `a miss is remembered briefly so redraws do not wait again, and a permission grant clears it`() = runBlocking {
        answer = { null }
        assertNull(source.current())
        now += com.taraang.app.domain.model.LOCATION_MISS_MS - 1
        assertNull(source.current())
        assertEquals(1, asks)
        // 권한을 막 허용했다: 기억을 지우고 바로 다시 묻는다.
        answer = { LatLng(37.41, 127.09) }
        source.forgetMiss()
        assertEquals(LatLng(37.41, 127.09), source.current())
        assertEquals(2, asks)
        // 기억 시간이 지나면 다시 묻는다.
        answer = { null }
        now += com.taraang.app.domain.model.LOCATION_FRESH_MS + 1
        assertNull(source.current())
        now += com.taraang.app.domain.model.LOCATION_MISS_MS
        assertNull(source.current())
        assertEquals(4, asks)
    }

    @Test
    fun `forgetting recent drops a fresh fix and a miss so the next ask is new`() = runBlocking {
        assertEquals(LatLng(37.41, 127.09), source.current())
        answer = { LatLng(35.23, 129.08) }
        source.forgetRecent()
        assertEquals(LatLng(35.23, 129.08), source.current())
        answer = { null }
        source.forgetRecent()
        assertNull(source.current())
        answer = { LatLng(37.41, 127.09) }
        source.forgetRecent()
        assertEquals(LatLng(37.41, 127.09), source.current())
        assertEquals(4, asks)
    }
}
