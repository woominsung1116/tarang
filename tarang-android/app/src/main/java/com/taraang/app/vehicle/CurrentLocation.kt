package com.taraang.app.vehicle

import ai.pleos.playground.navi.data.CurrentLocationInfo
import ai.pleos.playground.navi.helper.listener.NaviHelperEventListener
import android.content.Context
import com.taraang.app.core.Clock
import com.taraang.app.core.LatLng
import com.taraang.app.core.Logger
import com.taraang.app.domain.model.LOCATION_FRESH_MS
import com.taraang.app.domain.model.LOCATION_MISS_MS
import com.taraang.app.domain.model.isUsableFix
import com.taraang.app.domain.signal.CurrentLocationSource
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull

/**
 * 내비 SDK(NaviHelper)의 현재 위치를 한 번 받는다. 연결 [connectTimeoutMs], 응답 [answerTimeoutMs] 안에 못 받으면 null.
 * 내비가 없거나(차량 밖·SDK 미설치) 권한이 없으면 null. 쓸 수 없는 좌표([isUsableFix] 아님)도 null.
 * 앱은 위치 SDK([FusedCurrentLocationSource])를 먼저 묻고, 모를 때만 이것을 묻는다([FirstLocationSource]).
 */
class PleosCurrentLocationSource(
    context: Context,
    private val logger: Logger,
    private val connectTimeoutMs: Long = 3_000,
    private val answerTimeoutMs: Long = 1_500,
) : CurrentLocationSource {

    private val appContext = context.applicationContext

    override suspend fun current(): LatLng? = withContext(Dispatchers.Main.immediate) {
        val helper = when (val connected = connectNaviHelper(appContext, connectTimeoutMs)) {
            is SdkOutcome.Ok -> connected.value
            is SdkOutcome.Failed -> {
                logger.w(TAG, "내비 연결 실패: ${connected.error.javaClass.simpleName}")
                return@withContext null
            }
            SdkOutcome.TimedOut -> {
                logger.w(TAG, "내비 연결 시간 초과(${connectTimeoutMs}ms)")
                return@withContext null
            }
        }
        val here = CompletableDeferred<LatLng>()
        val listener = object : NaviHelperEventListener {
            override fun onCurrentLocationInfo(currentLocationInfo: CurrentLocationInfo) {
                LatLng(currentLocationInfo.latitude, currentLocationInfo.longitude).takeIf { it.isUsableFix() }?.let(here::complete)
            }
        }
        try {
            helper.addListener(listener)
            helper.getCurrentLocationInfo()
            withTimeoutOrNull(answerTimeoutMs) { here.await() }
                .also { if (it == null) logger.w(TAG, "현재 위치 응답 없음(${answerTimeoutMs}ms)") }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            logger.w(TAG, "현재 위치 요청 실패: ${e.javaClass.simpleName}")
            null
        } finally {
            runCatching { helper.removeListener(listener) }
            releaseQuietly(helper)
        }
    }

    private companion object {
        const val TAG = "CurrentLocation"
    }
}

/**
 * 받은 위치를 [freshMs] 동안 다시 쓴다(홈을 다시 그릴 때마다 내비에 붙지 않게). 그보다 오래된 값은 쓰지 않고 다시 묻는다.
 * 다시 물어 모르면 null이다(오래된 위치로 엉뚱한 지역 코스를 고르지 않게). 모름도 [missMs] 동안 기억해 그동안은 묻지 않고 바로
 * null을 준다([forgetMiss]로 지운다. [forgetRecent]는 위치까지 지운다). 동시에 불려도 한 번만 묻는다.
 */
class RecentLocationSource(
    private val delegate: CurrentLocationSource,
    private val clock: Clock,
    private val logger: Logger,
    private val freshMs: Long = LOCATION_FRESH_MS,
    private val missMs: Long = LOCATION_MISS_MS,
) : CurrentLocationSource {
    private val mutex = Mutex()

    @Volatile
    private var last: Pair<LatLng, Long>? = null

    @Volatile
    private var missAt: Long? = null

    override fun forgetMiss() {
        missAt = null
    }

    override fun forgetRecent() {
        last = null
        missAt = null
    }

    override suspend fun current(): LatLng? = mutex.withLock {
        val now = clock.nowMs()
        last?.takeIf { (_, at) -> now - at in 0..freshMs }?.let { return@withLock it.first }
        if (missAt?.let { now - it in 0 until missMs } == true) return@withLock null
        val fix = try {
            delegate.current()?.takeIf { it.isUsableFix() }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            logger.w(TAG, "현재 위치 공급원 오류: ${e.javaClass.simpleName}")
            null
        }
        last = fix?.let { it to now }
        missAt = if (fix == null) now else null
        logger.d(TAG, "현재 위치 ${fix?.redact() ?: "모름"}")
        fix
    }

    companion object {
        private const val TAG = "CurrentLocation"
    }
}

/**
 * 앞에서부터 물어 처음으로 쓸 수 있는 위치([isUsableFix])를 준다. 모두 모르면 null. 하나의 실패(예외)는 다음 공급원으로 넘어간다.
 * 앱 구성: 위치 SDK(FusedLocation) → 내비 SDK(NaviHelper) → 모름.
 */
class FirstLocationSource(
    private val sources: List<Pair<String, CurrentLocationSource>>,
    private val logger: Logger,
) : CurrentLocationSource {

    override suspend fun current(): LatLng? {
        for ((name, source) in sources) {
            val fix = try {
                source.current()?.takeIf { it.isUsableFix() }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                logger.w(TAG, "$name 위치 오류: ${e.javaClass.simpleName}")
                null
            }
            if (fix != null) {
                logger.d(TAG, "현재 위치 출처: $name")
                return fix
            }
        }
        return null
    }

    private companion object {
        const val TAG = "CurrentLocation"
    }
}
