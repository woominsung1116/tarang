package com.taraang.app.ui.components

import androidx.compose.ui.semantics.contentDescription
import androidx.compose.foundation.Canvas
import com.taraang.app.ui.theme.Graphite2
import androidx.compose.ui.Alignment
import androidx.compose.material3.Text
import androidx.compose.material3.MaterialTheme
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.ui.input.pointer.pointerInput
import com.taraang.app.ui.theme.OrangeText
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.taraang.app.core.Geo
import com.taraang.app.core.LatLng
import com.taraang.app.ui.Format
import com.taraang.app.ui.theme.Divider
import com.taraang.app.ui.theme.Graphite
import com.taraang.app.ui.theme.LightGray
import com.taraang.app.ui.theme.Muted
import com.taraang.app.ui.theme.Orange
import com.taraang.app.ui.theme.White
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.min

/** 지도 범례 한 줄: 색 점 + 글자. 지도 그림과 같은 색 점을 쓴다. */
@Composable
fun MapLegend(color: Color, label: String, modifier: Modifier = Modifier, ring: Boolean = false) {
    Row(modifier, verticalAlignment = Alignment.CenterVertically) {
        // ring: 번호 표지(흰 원 + 색 테두리)를 뜻하는 고리 모양. 채운 점(기록·지점)과 모양으로 구분한다.
        Spacer(
            Modifier.size(if (ring) 20.dp else 16.dp).clip(CircleShape)
                .then(if (ring) Modifier.border(3.dp, color, CircleShape) else Modifier.background(color)),
        )
        Spacer(Modifier.width(8.dp))
        Text(label, style = MaterialTheme.typography.bodySmall, color = Graphite2)
    }
}

/** 지도 위 표시 지점. label이 있으면 지점 위에 띄운 흰 원 번호 표지(테두리·글자는 [color]), 없으면 작은 점. */
data class RoutePin(val position: LatLng, val color: Color, val label: String? = null)

/**
 * 타일 없이 그리는 코스 그림. 오프라인·타일 실패 시 지도 대신, 복기 화면의 궤적 재생에 쓴다.
 * [progress]가 null이면 전체 경로를 주황으로, 값이 있으면 지나온 구간만 주황으로 그리고 현재 위치 점을 찍는다.
 */
@Composable
fun RouteCanvas(
    path: List<LatLng>,
    modifier: Modifier = Modifier,
    pins: List<RoutePin> = emptyList(),
    progress: Float? = null,
    contentDescription: String? = null,
    /** 있으면 누른 곳의 좌표를 넘긴다([CourseMap]의 onTap과 같다). */
    onTap: ((LatLng) -> Unit)? = null,
    /** 내 위치 점([CourseMap]의 here와 같다). 경로가 없으면 가운데에 그린다. */
    here: LatLng? = null,
) {
    val tap by rememberUpdatedState(onTap)
    // 그릴 때 만든 투영을 탭 좌표 변환에 다시 쓴다(상태가 아니라 참조: 그리기 중 쓰기가 재구성을 부르지 않게).
    val projectorRef = remember { arrayOfNulls<Projector>(1) }
    val measurer = rememberTextMeasurer()
    // API·리플레이에서 온 NaN·범위 밖 좌표는 그리지 않는다.
    val path = remember(path) { path.filter(Format::isDrawable) }
    val pins = remember(pins) { pins.filter { Format.isDrawable(it.position) } }
    val track = remember(path) { RouteTrack(path) }
    // 핀이 경로의 어디쯤인지는 프레임마다가 아니라 한 번만 계산한다.
    val pinFractions = remember(track, pins) { pins.map { track.fractionOf(it.position) } }
    Box(
        modifier
            .clip(RoundedCornerShape(20.dp))
            .background(LightGray)
            .then(
                if (contentDescription != null) {
                    Modifier.semantics { this.contentDescription = contentDescription }
                } else {
                    Modifier
                },
            ),
    ) {
        Canvas(
            Modifier
                .fillMaxSize()
                .then(
                    if (onTap != null) {
                        Modifier.pointerInput(Unit) {
                            detectTapGestures { o -> projectorRef[0]?.let { tap?.invoke(it.toLatLng(o)) } }
                        }
                    } else {
                        Modifier
                    },
                ),
        ) {
            drawGrid()
            if (path.size < 2) {
                if (here != null) drawHere(center)
                return@Canvas
            }
            val projector = Projector(
                path + pins.map { it.position } + listOfNotNull(here),
                size,
                padding = fitPadding(72.dp.toPx(), size.width, size.height),
            ).also { projectorRef[0] = it }
            val routeWidth = 10.dp.toPx()
            val full = projector.path(path)
            drawPath(full, White, style = Stroke(routeWidth + 6.dp.toPx(), cap = StrokeCap.Round, join = StrokeJoin.Round))
            drawPath(
                full,
                if (progress == null) Orange else Muted,
                style = Stroke(routeWidth, cap = StrokeCap.Round, join = StrokeJoin.Round),
            )
            if (progress != null) {
                val travelled = track.prefix(progress)
                if (travelled.size >= 2) {
                    drawPath(
                        projector.path(travelled),
                        Orange,
                        style = Stroke(routeWidth, cap = StrokeCap.Round, join = StrokeJoin.Round),
                    )
                }
            }
            // 출발점
            val start = projector.toOffset(path.first())
            drawCircle(Graphite, radius = 14.dp.toPx(), center = start)
            drawCircle(White, radius = 6.dp.toPx(), center = start)

            // 번호 핀은 지점 위에 띄운 흰 원 표지로 그리고, 가까운 표지끼리는 서로 다른 방향으로 비켜 겹치지 않게 한다.
            val markerR = 24.dp.toPx()
            val placed = mutableListOf<Offset>()
            val visible = pins.indices.filter { progress == null || pinFractions[it] <= progress }
            visible.filter { pins[it].label == null }.forEach { i ->
                val c = projector.toOffset(pins[i].position)
                drawCircle(White, radius = 13.dp.toPx(), center = c)
                drawCircle(pins[i].color, radius = 10.dp.toPx(), center = c)
            }
            visible.filter { pins[it].label != null }.forEach { i ->
                val pin = pins[i]
                val point = projector.toOffset(pin.position)
                val center = markerPosition(point, placed, markerR, size)
                placed += center
                drawLine(pin.color, point, center, strokeWidth = 3.dp.toPx())
                drawCircle(pin.color, radius = 6.dp.toPx(), center = point)
                drawCircle(pin.color, radius = markerR + 3.dp.toPx(), center = center)
                drawCircle(White, radius = markerR, center = center)
                val layout = measurer.measure(
                    pin.label!!,
                    // 흰 원 위 글자: 주황 핀은 OrangeText(5.05:1)로 쓴다(주황 #F06519 글자는 3.19:1이라 규칙 위반).
                    TextStyle(color = if (pin.color == Orange) OrangeText else pin.color, fontSize = 24.sp, fontWeight = FontWeight.Bold),
                )
                drawText(layout, topLeft = Offset(center.x - layout.size.width / 2f, center.y - layout.size.height / 2f))
            }

            if (progress != null) {
                val here = projector.toOffset(track.pointAt(progress))
                drawCircle(Graphite.copy(alpha = 0.18f), radius = 26.dp.toPx(), center = here)
                drawCircle(Graphite, radius = 14.dp.toPx(), center = here)
                drawCircle(White, radius = 5.dp.toPx(), center = here)
            }
            if (here != null) drawHere(projector.toOffset(here))
        }
    }
}

/** 내 위치 점. 벡터 지도([CourseMap])와 같은 모양. */
private fun DrawScope.drawHere(at: Offset) {
    drawCircle(Orange.copy(alpha = HERE_HALO_ALPHA), radius = 26.dp.toPx(), center = at)
    drawCircle(White, radius = 14.dp.toPx(), center = at)
    drawCircle(Orange, radius = 10.dp.toPx(), center = at)
}

/** 표지를 띄울 방향 후보(위·오른쪽 위·왼쪽 위·오른쪽·왼쪽·아래…). 앞서 놓은 표지와 겹치지 않는 첫 자리를 쓴다. */
private val MarkerDirections = listOf(
    Offset(0f, -1f), Offset(0.8f, -0.8f), Offset(-0.8f, -0.8f), Offset(1f, 0f),
    Offset(-1f, 0f), Offset(0.8f, 0.8f), Offset(-0.8f, 0.8f), Offset(0f, 1f),
)

internal fun markerPosition(point: Offset, placed: List<Offset>, radius: Float, bounds: Size): Offset {
    val minGap = radius * 2 + radius * 0.4f
    for (distance in listOf(radius * 1.8f, radius * 3.2f)) {
        for (d in MarkerDirections) {
            val c = Offset(point.x + d.x * distance, point.y + d.y * distance)
            val inside = c.x in radius..(bounds.width - radius) && c.y in radius..(bounds.height - radius)
            if (inside && placed.none { (it - c).getDistance() < minGap }) return c
        }
    }
    return Offset(point.x, point.y - radius * 1.8f)
}

private fun DrawScope.drawGrid() {
    val step = 64.dp.toPx()
    var x = step
    while (x < size.width) {
        drawLine(Divider, Offset(x, 0f), Offset(x, size.height), strokeWidth = 1.dp.toPx())
        x += step
    }
    var y = step
    while (y < size.height) {
        drawLine(Divider, Offset(0f, y), Offset(size.width, y), strokeWidth = 1.dp.toPx())
        y += step
    }
}

/** 위경도 → 화면 좌표. 좁은 지역이므로 위도 보정한 등장방형 투영으로 충분하다. */
internal class Projector(points: List<LatLng>, private val size: Size, padding: Float) {
    private val minLat = points.minOf { it.lat }
    private val maxLat = points.maxOf { it.lat }
    private val minLon = points.minOf { it.lon }
    private val maxLon = points.maxOf { it.lon }
    private val lonScale = cos(Math.toRadians((minLat + maxLat) / 2))
    private val spanX = max((maxLon - minLon) * lonScale, 1e-6)
    private val spanY = max(maxLat - minLat, 1e-6)
    private val scale = min((size.width - 2 * padding) / spanX, (size.height - 2 * padding) / spanY).coerceAtLeast(1.0)
    private val offsetX = (size.width - spanX * scale) / 2
    private val offsetY = (size.height - spanY * scale) / 2

    fun toOffset(p: LatLng): Offset = Offset(
        (offsetX + (p.lon - minLon) * lonScale * scale).toFloat(),
        (offsetY + (maxLat - p.lat) * scale).toFloat(),
    )

    /** [toOffset]의 역변환(탭한 화면 좌표 → 위경도). */
    fun toLatLng(o: Offset): LatLng = LatLng(
        maxLat - (o.y - offsetY) / scale,
        minLon + (o.x - offsetX) / (lonScale * scale),
    )

    fun path(points: List<LatLng>): Path = Path().apply {
        points.forEachIndexed { i, p ->
            val o = toOffset(p)
            if (i == 0) moveTo(o.x, o.y) else lineTo(o.x, o.y)
        }
    }
}

/** 경로를 거리 기준 0..1로 다룬다(재생 진행, 핀이 경로의 어디쯤인지). */
private class RouteTrack(private val path: List<LatLng>) {
    private val cumulative: DoubleArray = DoubleArray(path.size).also { acc ->
        for (i in 1 until path.size) acc[i] = acc[i - 1] + Geo.distanceM(path[i - 1], path[i])
    }
    private val total = cumulative.lastOrNull()?.takeIf { it > 0 } ?: 1.0

    fun pointAt(fraction: Float): LatLng {
        if (path.isEmpty()) return LatLng(0.0, 0.0)
        val target = fraction.coerceIn(0f, 1f) * total
        val i = cumulative.indexOfFirst { it >= target }.let { if (it <= 0) return path.first() else it }
        val segment = cumulative[i] - cumulative[i - 1]
        val t = if (segment <= 0) 0.0 else (target - cumulative[i - 1]) / segment
        val a = path[i - 1]
        val b = path[i]
        return LatLng(a.lat + (b.lat - a.lat) * t, a.lon + (b.lon - a.lon) * t)
    }

    fun prefix(fraction: Float): List<LatLng> {
        if (path.isEmpty()) return emptyList()
        val target = fraction.coerceIn(0f, 1f) * total
        val kept = path.indices.filter { cumulative[it] <= target }.map { path[it] }
        return kept + pointAt(fraction)
    }

    /** 가장 가까운 경로 꼭짓점의 진행 비율. */
    fun fractionOf(p: LatLng): Float {
        if (path.isEmpty()) return 0f
        val nearest = path.indices.minBy { Geo.distanceM(path[it], p) }
        return (cumulative[nearest] / total).toFloat()
    }
}
