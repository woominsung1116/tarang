package com.taraang.app.ui.map

import com.taraang.app.core.LatLng
import com.taraang.app.domain.model.DataConfidence
import com.taraang.app.domain.model.Maneuver
import com.taraang.app.domain.model.Skill
import kotlinx.coroutines.test.runTest
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

/** 지도 소스 고르기(ARCHITECTURE.md 8.1): 내장 상세 → 서버 → 내장 저해상도, 서버 확인 결과 기억. */
class MapTilesTest {
    private val busan = listOf(LatLng(35.231, 129.084), LatLng(35.235, 129.086))
    private val seongnam = listOf(LatLng(37.413, 127.095), LatLng(37.402, 127.108))
    private val server = "https://tiles.example.kr"
    private val remote = "pmtiles://https://tiles.example.kr/tiles/korea.pmtiles"

    private var now = 1_000_000L
    private var probes = 0
    private var serverUp = true

    @Before
    fun setUp() {
        MapTiles.resetForTest()
        MapTiles.clock = { now }
        MapTiles.prober = { probes++; serverUp }
    }

    @After
    fun tearDown() = MapTiles.resetForTest()

    @Test
    fun `busan course uses the embedded detail map without touching the network`() = runTest {
        MapTiles.setServer(server)
        assertEquals(MapTiles.DETAIL_URL, MapTiles.sourceFor(busan))
        assertEquals(0, probes)
    }

    @Test
    fun `no server means the embedded low-zoom map, decided without probing`() = runTest {
        assertEquals(MapTiles.LOW_ZOOM_URL, MapTiles.knownSourceFor(seongnam))
        assertEquals(MapTiles.LOW_ZOOM_URL, MapTiles.sourceFor(seongnam))
        assertEquals(0, probes)
    }

    @Test
    fun `without a cached probe the source is unknown until the server answers`() = runTest {
        MapTiles.setServer("$server/")
        assertNull(MapTiles.knownSourceFor(seongnam))
        assertEquals(remote, MapTiles.sourceFor(seongnam))
        assertEquals(1, probes)
    }

    @Test
    fun `a successful probe is remembered, so a new path starts on the remote map at once`() = runTest {
        MapTiles.setServer(server)
        MapTiles.sourceFor(seongnam)
        now += 24 * 60 * 60 * 1000L
        assertEquals(remote, MapTiles.knownSourceFor(listOf(LatLng(37.5, 127.0))))
        assertEquals(remote, MapTiles.sourceFor(seongnam))
        assertEquals(1, probes)
    }

    @Test
    fun `a failed probe is remembered only for the failure window`() = runTest {
        serverUp = false
        MapTiles.setServer(server)
        assertEquals(MapTiles.LOW_ZOOM_URL, MapTiles.sourceFor(seongnam))
        now += MapTiles.FAILURE_MEMORY_MS - 1
        assertEquals(MapTiles.LOW_ZOOM_URL, MapTiles.knownSourceFor(seongnam))
        now += 1
        assertNull(MapTiles.knownSourceFor(seongnam))
        serverUp = true
        assertEquals(remote, MapTiles.sourceFor(seongnam))
        assertEquals(2, probes)
    }

    @Test
    fun `a remote map that fails to load steps down to low-zoom and is remembered as a failure`() = runTest {
        MapTiles.setServer(server)
        assertEquals(remote, MapTiles.sourceFor(seongnam))
        assertEquals(MapTiles.LOW_ZOOM_URL, MapTiles.stepDown(remote))
        assertEquals(MapTiles.LOW_ZOOM_URL, MapTiles.knownSourceFor(seongnam))
        now += MapTiles.FAILURE_MEMORY_MS
        assertNull(MapTiles.knownSourceFor(seongnam))
    }

    @Test
    fun `embedded maps have nothing to step down to`() {
        assertNull(MapTiles.stepDown(MapTiles.LOW_ZOOM_URL))
        assertNull(MapTiles.stepDown(MapTiles.DETAIL_URL))
        assertTrue(MapTiles.isRemote(remote))
        assertFalse(MapTiles.isRemote(MapTiles.DETAIL_URL))
    }

    @Test
    fun `changing the server forgets the previous probe`() = runTest {
        serverUp = false
        MapTiles.setServer(server)
        MapTiles.sourceFor(seongnam)
        MapTiles.setServer("https://other.example.kr")
        assertNull(MapTiles.knownSourceFor(seongnam))
        MapTiles.setServer("")
        assertEquals(MapTiles.LOW_ZOOM_URL, MapTiles.knownSourceFor(seongnam))
    }

    @Test
    fun `turns ahead keeps a turn at distance zero before the car joins the course`() {
        fun m(i: Int, d: Double) = Maneuver(i, Skill.RIGHT_TURN, "", LatLng(35.23, 129.08), d, DataConfidence.UNKNOWN)
        val turns = listOf(m(1, 300.0), m(0, 0.0), m(2, 600.0))
        assertEquals(listOf(0, 1, 2), turnsAhead(turns, null).map { it.index })
        assertEquals(listOf(0, 1, 2), turnsAhead(turns, 0.0).map { it.index })
        assertEquals(listOf(1, 2), turnsAhead(turns, 10.0).map { it.index })
        assertEquals(listOf(2), turnsAhead(turns, 300.0).map { it.index })
    }
}
