package com.taraang.app.vehicle

import ai.pleos.playground.navi.constants.NaviErrorCode
import ai.pleos.playground.navi.constants.WaypointIndex
import ai.pleos.playground.navi.data.CurrentLocationInfo
import ai.pleos.playground.navi.data.RequestWaypointInfo
import ai.pleos.playground.navi.data.RouteInfo
import ai.pleos.playground.navi.data.RouteStartInfo
import ai.pleos.playground.navi.data.RouteWithWaypointsRequest
import ai.pleos.playground.navi.helper.listener.NaviHelperEventListener
import android.content.Context
import com.taraang.app.core.AppError
import com.taraang.app.core.AppResult
import com.taraang.app.core.Geo
import com.taraang.app.core.LatLng
import com.taraang.app.core.Logger
import com.taraang.app.domain.signal.NaviStart
import com.taraang.app.domain.signal.NavigationLauncher
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull

/**
 * 코스를 차량 내비로 넘긴다(requestRouteWithWaypoints). 목적지는 `Course.destination`(순환 코스는 출발지, 4단계 목표 코스는 도착지).
 *
 * - NaviHelper SDK 3.0.5의 [WaypointIndex]는 FIRST/SECOND뿐이라 경유지는 최대 2개다. 더 많으면 처음과 마지막을 쓴다.
 * - 요청은 응답 없는 IPC다. onRoutingCompleted/onRouteStarted면 성공, onError면 실패로 본다.
 *   [resultTimeoutMs] 안에 둘 다 없으면 [AppError.Navigation.NO_RESPONSE]를 돌려준다. 요청은 전달됐을 수 있어 호출자는
 *   주행을 막지 않고 "내비 화면을 확인하라"고만 알린다. 그 뒤 LIVE 신호 연결이 이어지므로 기다림을 짧게 잡는다.
 */
class PleosNavigationLauncher(
    context: Context,
    private val logger: Logger,
    private val connectTimeoutMs: Long = 10_000,
    private val resultTimeoutMs: Long = 8_000,
    /** 경로 요청 전 현재 위치를 기다리는 시간. 내비는 붙으면 바로 위치를 준다. */
    private val locationWaitMs: Long = 1_500,
) : NavigationLauncher {

    private val appContext = context.applicationContext

    override suspend fun startCourse(destination: LatLng, waypoints: List<LatLng>, title: String): AppResult<NaviStart> {
        if (!Geo.isInKorea(destination) || waypoints.any { !Geo.isInKorea(it) }) {
            return AppResult.Err(AppError.InvalidInput("경로 좌표가 한국 범위 밖"))
        }
        return withContext(Dispatchers.Main.immediate) { send(destination, pickWaypoints(waypoints), title) }
    }

    private suspend fun send(destination: LatLng, waypoints: List<LatLng>, title: String): AppResult<NaviStart> {
        val helper = when (val connected = connectNaviHelper(appContext, connectTimeoutMs)) {
            is SdkOutcome.Ok -> connected.value
            is SdkOutcome.Failed -> return AppResult.Err(AppError.Navigation("CONNECT_FAILED", connected.error.javaClass.simpleName))
            SdkOutcome.TimedOut -> return AppResult.Err(AppError.Navigation("CONNECT_TIMEOUT", "NaviHelper ${connectTimeoutMs}ms 안에 연결 안 됨"))
        }
        val result = CompletableDeferred<AppResult<Unit>>()
        val here = CompletableDeferred<LatLng>()
        val listener = object : NaviHelperEventListener {
            override fun onCurrentLocationInfo(currentLocationInfo: CurrentLocationInfo) {
                val p = LatLng(currentLocationInfo.latitude, currentLocationInfo.longitude)
                if (p.lat != 0.0 || p.lon != 0.0) here.complete(p)
            }

            override fun onRouteStarted(routeStartInfo: RouteStartInfo) {
                result.complete(AppResult.Ok(Unit))
            }

            override fun onRoutingCompleted() {
                result.complete(AppResult.Ok(Unit))
            }

            override fun onError(errorCode: NaviErrorCode) {
                result.complete(AppResult.Err(AppError.Navigation(errorCode.name, "경로 요청 실패")))
            }
        }
        return try {
            helper.addListener(listener)
            // 출발점과 너무 먼지 알리려고 현재 위치를 먼저 짧게 받아 본다. 못 받아도 경로 요청은 그대로 보낸다.
            runCatching { helper.getCurrentLocationInfo() }.onFailure { logger.w(TAG, "현재 위치 요청 실패", it) }
            val position = withTimeoutOrNull(locationWaitMs) { here.await() }
            helper.requestRouteWithWaypoints(buildRequest(destination, waypoints, title))
            when (val r = withTimeoutOrNull(resultTimeoutMs) { result.await() }) {
                null -> {
                    logger.w(TAG, "경로 요청 응답 없음(${resultTimeoutMs}ms)")
                    AppResult.Err(AppError.Navigation(AppError.Navigation.NO_RESPONSE, "경로 요청 ${resultTimeoutMs}ms 안에 응답 없음"))
                }
                is AppResult.Ok -> AppResult.Ok(NaviStart(position))
                is AppResult.Err -> r
            }
        } catch (e: SecurityException) {
            AppResult.Err(AppError.Navigation("PERMISSION_DENIED", e.javaClass.simpleName))
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (e: Exception) {
            AppResult.Err(AppError.Navigation("REQUEST_FAILED", e.javaClass.simpleName))
        } finally {
            runCatching { helper.removeListener(listener) }
            releaseQuietly(helper)
        }
    }

    private companion object {
        const val TAG = "NaviLauncher"
        const val MAX_WAYPOINTS = 2

        fun pickWaypoints(all: List<LatLng>): List<LatLng> =
            if (all.size <= MAX_WAYPOINTS) all else listOf(all.first(), all.last())

        /** poiId·poiSubId·address는 필수 필드라 앱 고유의 합성 값을 넣는다. */
        fun buildRequest(destination: LatLng, waypoints: List<LatLng>, title: String) = RouteWithWaypointsRequest(
            destination = RouteInfo(
                latitude = destination.lat,
                longitude = destination.lon,
                poiName = title.take(40),
                poiId = "taraang-dest",
                address = "",
                poiSubId = "0",
            ),
            waypoints = waypoints.mapIndexed { i, p ->
                RequestWaypointInfo(
                    latitude = p.lat,
                    longitude = p.lon,
                    poiName = "연습 경유지 ${i + 1}",
                    waypointIndex = if (i == 0) WaypointIndex.FIRST else WaypointIndex.SECOND,
                    poiId = "taraang-wp-${i + 1}",
                    address = "",
                    poiSubId = "0",
                )
            },
        )
    }
}
