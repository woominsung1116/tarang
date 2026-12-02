package com.taraang.app.domain.model

import com.taraang.app.core.Clock
import com.taraang.app.core.Geo
import com.taraang.app.core.LatLng
import com.taraang.app.domain.signal.CurrentLocationSource
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow

/** 코스 추천 출발지가 어디서 왔는지. 화면이 "현재 위치 기준" / "목표 출발지 기준" / "시연 위치(부산대) 기준"을 표시한다. */
enum class OriginSource { CURRENT, GOAL, DEMO }

data class ResolvedOrigin(val position: LatLng, val source: OriginSource)

/**
 * 출발지로 쓸 수 있는 현재 위치인가: 숫자이고, (0,0)이 아니고, 한국 범위(서버 입력 검증과 같은 범위, ARCHITECTURE.md 4.2).
 * 위치 공급원 구현이 모두 이 규칙 하나를 쓴다.
 */
fun LatLng.isUsableFix(): Boolean = !lat.isNaN() && !lon.isNaN() && !(lat == 0.0 && lon == 0.0) && Geo.isInKorea(this)

/**
 * 출발지 규칙(단일 출처): 현재 위치(쓸 수 있으면) → 목표의 출발지 → 시연 출발지(번들, 부산대).
 * [demoOrigin]은 `CourseRepository.demoOrigin`을 넘긴다.
 *
 * 현재 위치는 묻는 데 몇 초 걸릴 수 있어(내비 연결·응답) 두 가지로 쓴다.
 * - [peek]: 기다리지 않는다. 최근 [freshMs] 안에 [resolve]·[warmUp]으로 받은 현재 위치가 있으면 그것, 없으면 목표 → 시연 출발지.
 * - [updates]: [peek] 값을 먼저 내고, 현재 위치를 물은 결과가 다르면 한 번 더 낸다. 화면은 먼저 그리고 바뀌면 다시 받는다.
 */
class OriginResolver(
    private val location: CurrentLocationSource,
    private val clock: Clock = Clock.System,
    private val freshMs: Long = LOCATION_FRESH_MS,
    private val demoOrigin: () -> LatLng,
) {
    @Volatile
    private var lastFix: Pair<LatLng, Long>? = null

    /** 현재 위치를 묻는다(구현의 시간 제한만큼 걸릴 수 있다). 받은 위치는 [peek]이 [freshMs] 동안 쓴다. */
    suspend fun resolve(goal: GoalRoute?): ResolvedOrigin {
        val fix = location.current()?.takeIf { it.isUsableFix() }
        if (fix != null) {
            lastFix = fix to clock.nowMs()
            return ResolvedOrigin(fix, OriginSource.CURRENT)
        }
        return fallback(goal)
    }

    /**
     * 기억한 위치를 쓰지 않고 현재 위치를 새로 묻는다(홈 지도의 '내 위치' 버튼). 여기와 공급원이 기억한 위치·모름을 지운 뒤
     * [resolve]한다. 못 받으면 [resolve]와 같이 목표 → 시연 출발지.
     */
    suspend fun resolveFresh(goal: GoalRoute?): ResolvedOrigin {
        lastFix = null
        location.forgetRecent()
        return resolve(goal)
    }

    /** 기다리지 않고 지금 쓸 수 있는 출발지. 현재 위치를 묻지 않는다. */
    fun peek(goal: GoalRoute?): ResolvedOrigin {
        val recent = lastFix?.takeIf { (_, at) -> clock.nowMs() - at in 0..freshMs }?.first
        return recent?.let { ResolvedOrigin(it, OriginSource.CURRENT) } ?: fallback(goal)
    }

    /** [peek] → (다르면) [resolve] 결과. 많아야 두 번 내고 끝난다. */
    fun updates(goal: GoalRoute?): Flow<ResolvedOrigin> = flow {
        val first = peek(goal)
        emit(first)
        val checked = resolve(goal)
        if (checked != first) emit(checked)
    }

    /** 위치 권한을 막 허용했다: 공급원이 기억한 "모름"을 지워 다음 [resolve]가 바로 다시 묻게 한다. */
    fun forgetLocationMiss() = location.forgetMiss()

    /** 앱 시작 때 현재 위치를 미리 받아 둔다. 첫 홈 화면의 [peek]이 현재 위치를 쓸 수 있게. 실패해도 조용하다. */
    suspend fun warmUp() {
        resolve(null)
    }

    private fun fallback(goal: GoalRoute?): ResolvedOrigin {
        goal?.origin?.takeIf { Geo.isInKorea(it) }?.let { return ResolvedOrigin(it, OriginSource.GOAL) }
        return ResolvedOrigin(demoOrigin(), OriginSource.DEMO)
    }

}

/**
 * 서버를 못 쓸 때 캐시·번들 코스를 "가까운 코스"로 내놓는 출발지 거리 한도. 코스는 순환 1~6km(단계 1~4)라 출발지에서
 * 이보다 멀면 출발점까지 가는 길이 코스 자체보다 길어 "내 주변 연습 코스"가 아니다. 1km([FAR_FROM_START_M])는 출발 안내 기준이고,
 * 이 값은 같은 동네(구 하나 정도)로 보는 코칭 가설값이다.
 */
const val NEARBY_COURSE_M = 5_000.0

/** 받은 현재 위치를 다시 쓰는 시간(단일 출처). 코스 추천은 동네 단위(5km)라 1분 사이 차가 움직인 거리는 결과를 바꾸지 않는다. */
const val LOCATION_FRESH_MS = 60_000L

/**
 * 현재 위치를 못 받았을 때(모름) 다시 묻지 않는 시간. 홈을 다시 그릴 때마다 연결·응답 제한(최대 수 초)을 기다리지 않게 한다.
 * 위치 권한을 막 허용하면 [OriginResolver.forgetLocationMiss]로 지운다.
 */
const val LOCATION_MISS_MS = 10_000L
