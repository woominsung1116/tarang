package com.taraang.app.domain.model

import com.taraang.app.core.Geo
import com.taraang.app.core.LatLng
import kotlin.math.cos

/**
 * [p]를 코스 선 위 가장 가까운 점으로 맞춘다. 선에서 [maxM]보다 멀면 null(사용자가 찍은 지점이 코스와 무관한 곳).
 * 좁은 지역이라 위도 보정한 평면으로 선분 투영을 하고, 거리는 [Geo.distanceM]으로 잰다.
 */
fun Course.snapToPath(p: LatLng, maxM: Double = KNOWN_SPOT_ON_PATH_M): LatLng? {
    val points = path.filter { it.lat.isFinite() && it.lon.isFinite() }
    if (points.isEmpty() || !p.lat.isFinite() || !p.lon.isFinite()) return null
    if (points.size == 1) return points.first().takeIf { Geo.distanceM(it, p) <= maxM }
    val k = cos(Math.toRadians(p.lat))
    var best: LatLng? = null
    var bestM = Double.MAX_VALUE
    for (i in 0 until points.size - 1) {
        val a = points[i]
        val b = points[i + 1]
        val ax = a.lon * k
        val bx = b.lon * k
        val px = p.lon * k
        val dx = bx - ax
        val dy = b.lat - a.lat
        val len2 = dx * dx + dy * dy
        val t = if (len2 == 0.0) 0.0 else (((px - ax) * dx + (p.lat - a.lat) * dy) / len2).coerceIn(0.0, 1.0)
        val q = LatLng(a.lat + dy * t, a.lon + (b.lon - a.lon) * t)
        val d = Geo.distanceM(q, p)
        if (d < bestM) {
            bestM = d
            best = q
        }
    }
    return best?.takeIf { bestM <= maxM }
}

/** 사용자가 찍은 지점 중 이 코스 선 가까이에 있는 것만(코스 상세·복기 지도에 그린다). */
fun Course.hardSpotsOnPath(spots: List<HardSpot>, maxM: Double = KNOWN_SPOT_ON_PATH_M): List<HardSpot> =
    spots.filter { snapToPath(it.position, maxM) != null }
