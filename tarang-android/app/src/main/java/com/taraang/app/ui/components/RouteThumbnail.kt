package com.taraang.app.ui.components

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.taraang.app.core.LatLng
import com.taraang.app.ui.Format
import com.taraang.app.ui.preview.PreviewData
import com.taraang.app.ui.theme.Orange
import com.taraang.app.ui.theme.TaraangTheme
import com.taraang.app.ui.theme.White
import kotlin.math.atan2

/**
 * 코스 행 왼쪽의 경로 그림(A안). 지도 타일 없이 실제 경로 좌표를 주황 선으로, 회전 지점은 흰 속 주황 테두리 점,
 * 첫 구간 가운데에 진행 방향 화살표 하나. 투영은 [RouteCanvas]와 같은 [Projector]. 장식이라 접근성에서는 읽지 않는다.
 */
@Composable
fun RouteThumbnail(path: List<LatLng>, turns: List<LatLng>, modifier: Modifier = Modifier, width: Dp = 200.dp, height: Dp = 136.dp) {
    val drawable = remember(path) { path.filter(Format::isDrawable) }
    val points = remember(turns) { turns.filter(Format::isDrawable) }
    Canvas(modifier.size(width = width, height = height)) {
        if (drawable.size < 2) return@Canvas
        val projector = Projector(drawable + points, size, padding = 14.dp.toPx())
        val stroke = 6.dp.toPx()
        drawPath(projector.path(drawable), Orange, style = Stroke(stroke, cap = StrokeCap.Round, join = StrokeJoin.Round))

        // 진행 방향: 처음으로 충분히 긴 구간의 가운데에 삼각형.
        val screen = drawable.map(projector::toOffset)
        val seg = screen.zipWithNext().firstOrNull { (a, b) -> (b - a).getDistance() > 24.dp.toPx() } ?: screen.zipWithNext().first()
        val mid = Offset((seg.first.x + seg.second.x) / 2, (seg.first.y + seg.second.y) / 2)
        val angle = Math.toDegrees(atan2((seg.second.y - seg.first.y).toDouble(), (seg.second.x - seg.first.x).toDouble())).toFloat()
        val h = 11.dp.toPx()
        rotate(angle, pivot = mid) {
            drawPath(
                Path().apply {
                    moveTo(mid.x + h, mid.y)
                    lineTo(mid.x - h * 0.8f, mid.y - h)
                    lineTo(mid.x - h * 0.8f, mid.y + h)
                    close()
                },
                Orange,
            )
        }

        val r = 8.dp.toPx()
        points.forEach { p ->
            val c = projector.toOffset(p)
            drawCircle(White, radius = r, center = c)
            drawCircle(Orange, radius = r, center = c, style = Stroke(4.dp.toPx()))
        }
    }
}

@Preview(widthDp = 240, heightDp = 160, showBackground = true)
@Composable
private fun RouteThumbnailPreview() {
    TaraangTheme { RouteThumbnail(PreviewData.course.path, PreviewData.course.maneuvers.map { it.position }) }
}
