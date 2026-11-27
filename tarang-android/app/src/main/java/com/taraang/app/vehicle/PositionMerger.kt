package com.taraang.app.vehicle

import com.taraang.app.core.Geo
import com.taraang.app.core.LatLng
import kotlin.math.atan2
import kotlin.math.cos

/**
 * 내비 위치와 위치 SDK 위치를 하나로 잇는다. 내비 위치가 최근([NAVI_FRESH_MS] 안)에 왔으면 내비를 쓰고(차량 내비가 경로를 잡은 경우),
 * 아니면 위치 SDK 위치를 쓴다(경로 없는 내비는 위치를 스스로 보내지 않는다: 에뮬레이터 실측). 위치 SDK는 방위가 0이라
 * 앞 위치와의 방향으로 계산한다(움직임이 [HEADING_MIN_MOVE_M]보다 작으면 모름). 스레드 안전.
 */
class PositionMerger {
    private var lastNaviAt: Long? = null
    private var lastFused: LatLng? = null

    @Synchronized
    fun onNavi(nowMs: Long) {
        lastNaviAt = nowMs
    }

    /**
     * 위치 SDK 위치를 쓸지. 쓰면 방위(도, 모르면 NaN), 내비가 최근에 위치를 줬으면 null(이 위치는 버린다).
     */
    @Synchronized
    fun onFused(p: LatLng, nowMs: Long): Double? {
        val prev = lastFused
        val heading = if (prev != null && Geo.distanceM(prev, p) >= HEADING_MIN_MOVE_M) bearingDeg(prev, p) else Double.NaN
        if (prev == null || !heading.isNaN()) lastFused = p
        val naviAt = lastNaviAt
        if (naviAt != null && nowMs - naviAt < NAVI_FRESH_MS) return null
        return heading
    }

    companion object {
        /** 내비 위치를 믿는 시간. 내비는 경로가 있으면 1초쯤마다 위치를 보낸다. */
        const val NAVI_FRESH_MS = 3_000L

        /** 방위를 계산할 최소 이동(정차 중 위치 떨림으로 방위가 돌지 않게). */
        const val HEADING_MIN_MOVE_M = 3.0

        fun bearingDeg(a: LatLng, b: LatLng): Double {
            val dx = (b.lon - a.lon) * cos(Math.toRadians(a.lat))
            val dy = b.lat - a.lat
            return (Math.toDegrees(atan2(dx, dy)) + 360.0) % 360.0
        }
    }
}
