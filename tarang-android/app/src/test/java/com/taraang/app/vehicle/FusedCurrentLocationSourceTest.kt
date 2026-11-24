package com.taraang.app.vehicle

import com.taraang.app.core.LatLng
import com.taraang.app.core.Logger
import com.taraang.app.domain.signal.CurrentLocationSource
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class FusedCurrentLocationSourceTest {

    private class FakePort(
        var supported: Boolean = true,
        var permitted: Boolean = true,
        var last: LatLng? = SEOUL,
        var update: LatLng? = null,
        var throwOnInit: Exception? = null,
        var lastError: Exception? = null,
    ) : FusedLocationPort {
        var released = false
        var subscribed = false
        var unsubscribed = false
        override fun isSupported() = supported
        override fun hasPermission() = permitted
        override fun initialize() { throwOnInit?.let { throw it } }
        override fun lastKnown(onLocation: (LatLng?) -> Unit, onError: (Exception) -> Unit) {
            lastError?.let { onError(it); return }
            onLocation(last)
        }
        override fun subscribe(onLocation: (LatLng?) -> Unit, onError: (Exception) -> Unit): () -> Unit {
            subscribed = true
            update?.let(onLocation)
            return { unsubscribed = true }
        }
        override fun release() { released = true }
    }

    private fun source(port: FakePort) = FusedCurrentLocationSource({ port }, Logger.Noop, timeoutMs = 200)

    @Test
    fun `last known location comes first and the sdk is released`() = runBlocking {
        val port = FakePort()
        assertEquals(SEOUL, source(port).current())
        assertFalse(port.subscribed)
        assertTrue(port.released)
    }

    @Test
    fun `no last location waits for the first update, then unsubscribes`() = runBlocking {
        val port = FakePort(last = null, update = SEOUL)
        assertEquals(SEOUL, source(port).current())
        assertTrue(port.subscribed)
        assertTrue(port.unsubscribed)
    }

    @Test
    fun `a last known error also falls back to updates`() = runBlocking {
        val port = FakePort(lastError = IllegalStateException("x"), update = SEOUL)
        assertEquals(SEOUL, source(port).current())
    }

    @Test
    fun `unsupported and no permission are unknown without touching the sdk`() = runBlocking {
        val unsupported = FakePort(supported = false)
        assertNull(source(unsupported).current())
        assertFalse(unsupported.released)
        val denied = FakePort(permitted = false)
        assertNull(source(denied).current())
        assertFalse(denied.released)
    }

    @Test
    fun `security exception, timeout and outside korea are unknown`() = runBlocking {
        assertNull(source(FakePort(throwOnInit = SecurityException("need Permission"))).current())
        val silent = FakePort(last = null, update = null)
        assertNull(source(silent).current())
        assertTrue(silent.unsubscribed)
        assertTrue(silent.released)
        // 에뮬레이터 기본 위치(미국)와 (0,0)은 쓰지 않고, 기다리지도 않는다(바로 다음 공급원으로).
        val abroad = FakePort(last = LatLng(37.422, -122.084), update = SEOUL)
        assertNull(source(abroad).current())
        assertFalse(abroad.subscribed)
        assertNull(source(FakePort(last = null, update = LatLng(0.0, 0.0))).current())
    }

    @Test
    fun `a failing port factory is unknown`() = runBlocking {
        assertNull(FusedCurrentLocationSource({ throw IllegalStateException("no sdk") }, Logger.Noop).current())
    }

    @Test
    fun `first location source asks in order and skips unknowns and failures`() = runBlocking {
        val asked = mutableListOf<String>()
        fun src(name: String, answer: () -> LatLng?) = name to CurrentLocationSource { asked += name; answer() }
        val chain = FirstLocationSource(
            listOf(src("fused") { null }, src("broken") { throw IllegalStateException() }, src("navi") { BUSAN }, src("never") { SEOUL }),
            Logger.Noop,
        )
        assertEquals(BUSAN, chain.current())
        assertEquals(listOf("fused", "broken", "navi"), asked)

        val first = FirstLocationSource(listOf(src("fused") { SEOUL }, src("navi") { BUSAN }), Logger.Noop)
        asked.clear()
        assertEquals(SEOUL, first.current())
        assertEquals(listOf("fused"), asked)

        assertNull(FirstLocationSource(listOf(src("fused") { LatLng(0.0, 0.0) }), Logger.Noop).current())
    }

    private companion object {
        val SEOUL = LatLng(37.5665, 126.978)
        val BUSAN = LatLng(35.231, 129.084)
    }
}
