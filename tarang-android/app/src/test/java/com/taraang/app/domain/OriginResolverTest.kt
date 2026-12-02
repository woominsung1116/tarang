package com.taraang.app.domain

import com.taraang.app.core.LatLng
import com.taraang.app.domain.model.GoalRoute
import com.taraang.app.domain.model.OriginResolver
import com.taraang.app.domain.model.OriginSource
import com.taraang.app.domain.model.ResolvedOrigin
import com.taraang.app.domain.model.isUsableFix
import com.taraang.app.domain.signal.CurrentLocationSource
import kotlinx.coroutines.flow.toList
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** 출발지 규칙: 현재 위치 → 목표 출발지 → 시연 출발지. */
class OriginResolverTest {
    private val seoul = LatLng(37.41, 127.09)
    private val busanGoal = LatLng(35.24, 129.09)
    private val demo = LatLng(35.2310, 129.0840)
    private val goal = GoalRoute("g", "회사", busanGoal, LatLng(35.25, 129.10), emptyMap(), emptyList(), 0)

    private fun resolve(here: LatLng?, goal: GoalRoute? = this.goal) =
        runBlocking { OriginResolver({ here }) { demo }.resolve(goal) }

    @Test
    fun `current position wins over the goal and the demo origin`() {
        assertEquals(ResolvedOrigin(seoul, OriginSource.CURRENT), resolve(seoul))
        assertEquals(ResolvedOrigin(seoul, OriginSource.CURRENT), resolve(seoul, goal = null))
    }

    @Test
    fun `unknown or unusable current position falls back to the goal, then the demo origin`() {
        listOf(null, LatLng(0.0, 0.0), LatLng(48.85, 2.35), LatLng(Double.NaN, 127.0)).forEach { bad ->
            assertEquals("$bad", ResolvedOrigin(busanGoal, OriginSource.GOAL), resolve(bad))
            assertEquals("$bad", ResolvedOrigin(demo, OriginSource.DEMO), resolve(bad, goal = null))
        }
    }

    @Test
    fun `a location source that times out reads as unknown`() {
        // 구현이 시간 제한 안에 null을 돌려주는 계약. Unknown은 위치를 쓰지 않는 빌드의 기본값.
        assertEquals(OriginSource.DEMO, runBlocking { OriginResolver(CurrentLocationSource.Unknown) { demo }.resolve(null) }.source)
    }

    @Test
    fun `usable fix rule`() {
        assertTrue(seoul.isUsableFix())
        assertFalse(LatLng(0.0, 0.0).isUsableFix())
        assertFalse(LatLng(32.9, 127.0).isUsableFix())
        assertFalse(LatLng(37.0, Double.NaN).isUsableFix())
    }
}

/** 첫 화면을 기다리게 하지 않는 출발지: peek(즉시) → updates(확인 후 달라지면 한 번 더). */
class OriginResolverPeekTest {
    private val seoul = LatLng(37.41, 127.09)
    private val demo = LatLng(35.2310, 129.0840)
    private var now = 1_000_000L
    private var here: LatLng? = seoul
    private var asks = 0
    private val resolver = OriginResolver({ asks++; here }, clock = com.taraang.app.core.Clock { now }) { demo }

    @Test
    fun `peek never asks for the location and uses a fix from the last minute`() = runBlocking {
        assertEquals(ResolvedOrigin(demo, OriginSource.DEMO), resolver.peek(null))
        assertEquals(0, asks)
        resolver.warmUp()
        assertEquals(ResolvedOrigin(seoul, OriginSource.CURRENT), resolver.peek(null))
        now += com.taraang.app.domain.model.LOCATION_FRESH_MS + 1
        assertEquals(ResolvedOrigin(demo, OriginSource.DEMO), resolver.peek(null))
        assertEquals(1, asks)
    }

    @Test
    fun `updates emits the quick origin first, then the checked one only if it differs`() = runBlocking {
        assertEquals(listOf(ResolvedOrigin(demo, OriginSource.DEMO), ResolvedOrigin(seoul, OriginSource.CURRENT)), resolver.updates(null).toList())
        // 이제 최근 위치가 있어 첫 값과 확인 값이 같으면 한 번만.
        assertEquals(listOf(ResolvedOrigin(seoul, OriginSource.CURRENT)), resolver.updates(null).toList())
        here = null
        now += com.taraang.app.domain.model.LOCATION_FRESH_MS + 1
        assertEquals(listOf(ResolvedOrigin(demo, OriginSource.DEMO)), resolver.updates(null).toList())
    }

    @Test
    fun `resolveFresh forgets the remembered fix and asks the source to forget too`() = runBlocking {
        var forgot = 0
        val source = object : com.taraang.app.domain.signal.CurrentLocationSource {
            override suspend fun current(): LatLng? = here
            override fun forgetRecent() { forgot++ }
        }
        val r = OriginResolver(source, clock = com.taraang.app.core.Clock { now }) { demo }
        r.warmUp()
        here = null
        assertEquals(ResolvedOrigin(demo, OriginSource.DEMO), r.resolveFresh(null))
        assertEquals(1, forgot)
        // 기억한 서울 위치도 지웠으니 기다리지 않는 값도 시연 출발지다.
        assertEquals(ResolvedOrigin(demo, OriginSource.DEMO), r.peek(null))
    }
}
