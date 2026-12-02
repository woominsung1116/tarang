package com.taraang.app.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalInspectionMode
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import com.taraang.app.R
import com.taraang.app.core.LatLng
import com.taraang.app.ui.Format
import com.taraang.app.ui.map.MapHandle
import com.taraang.app.ui.map.MapHost
import com.taraang.app.ui.map.MapIcons
import com.taraang.app.ui.map.MapStyle
import com.taraang.app.ui.map.awaitLaidOut
import com.taraang.app.ui.map.logMapFailure
import kotlin.coroutines.cancellation.CancellationException
import com.taraang.app.ui.map.rememberMapSource
import com.taraang.app.ui.theme.Graphite
import com.taraang.app.ui.theme.Graphite2
import com.taraang.app.ui.theme.LightGray
import com.taraang.app.ui.theme.Orange
import com.taraang.app.ui.theme.OrangeText
import com.taraang.app.ui.theme.White
import org.maplibre.android.camera.CameraUpdateFactory
import org.maplibre.android.geometry.LatLngBounds
import org.maplibre.android.style.expressions.Expression
import org.maplibre.android.style.layers.CircleLayer
import org.maplibre.android.style.layers.LineLayer
import org.maplibre.android.style.layers.Property
import org.maplibre.android.style.layers.PropertyFactory
import org.maplibre.android.style.layers.SymbolLayer
import org.maplibre.geojson.FeatureCollection
import org.maplibre.android.geometry.LatLng as MapLatLng

/**
 * 코스 지도(정적: 북쪽 위, 기울기 0, 코스 전체가 들어오게 맞춤). 앱에 내장한 벡터 지도 위에 주황 경로와 번호 표지를 그린다.
 * 지도를 띄울 수 없으면(초기화·스타일 실패, 미리보기) [RouteCanvas]로 대신 그린다(시연 중 검은 화면이 없게).
 */
@Composable
fun CourseMap(
    path: List<LatLng>,
    pins: List<RoutePin>,
    contentDescription: String,
    modifier: Modifier = Modifier,
    /** 있으면 지도를 누른 곳의 좌표를 넘긴다(어려운 지점 찍기). 지도 엔진이 바뀌어도 이 시그니처만 지킨다. */
    onTap: ((LatLng) -> Unit)? = null,
    /** 내 위치 점(홈 지도). 코스와 함께 화면에 들어오게 맞추고, 코스가 없으면 이 점을 가운데 둔다. */
    here: LatLng? = null,
    /** false면 손가락으로 움직이지 않는 지도(홈의 작은 지도). */
    interactive: Boolean = true,
    /** 지도 오른쪽 아래 버튼 자리. 있으면 출처 표기는 왼쪽 아래로 옮긴다. */
    action: (@Composable () -> Unit)? = null,
) {
    val preview = LocalInspectionMode.current
    var useFallback by remember { mutableStateOf(preview) }
    val path = remember(path) { path.filter(Format::isDrawable) }
    val pins = remember(pins) { pins.filter { Format.isDrawable(it.position) } }
    val here = here?.takeIf(Format::isDrawable)

    Box(
        modifier
            .clip(RoundedCornerShape(20.dp))
            .semantics { this.contentDescription = contentDescription },
    ) {
        if (useFallback || (path.size < 2 && here == null)) {
            RouteCanvas(path, Modifier.fillMaxSize(), pins = pins, onTap = onTap, here = here)
        } else {
            VectorRouteMap(path, pins, here, interactive, Modifier.fillMaxSize(), onTap, onFailed = { useFallback = true })
        }
        // 지도 안 오른쪽 아래 "© OpenStreetMap" 한 줄(ODbL 출처 표기). 나머지 데이터 출처는 설정 > 데이터 출처에만 둔다.
        Text(
            stringResource(R.string.osm_attribution),
            style = MaterialTheme.typography.labelSmall,
            color = Graphite2,
            modifier = Modifier
                .align(if (action == null) Alignment.BottomEnd else Alignment.BottomStart)
                .padding(8.dp)
                .background(White.copy(alpha = 0.85f), RoundedCornerShape(8.dp))
                .padding(horizontal = 10.dp, vertical = 4.dp),
        )
        if (action != null) Box(Modifier.align(Alignment.BottomEnd).padding(12.dp)) { action() }
    }
}

@Composable
private fun VectorRouteMap(
    path: List<LatLng>,
    pins: List<RoutePin>,
    here: LatLng?,
    interactive: Boolean,
    modifier: Modifier,
    onTap: ((LatLng) -> Unit)?,
    onFailed: () -> Unit,
) {
    val tap by rememberUpdatedState(onTap)
    // 화면에 들어와야 하는 점들: 코스와 내 위치. 타일 소스도 이 범위로 고른다.
    val frame = remember(path, here) { path + listOfNotNull(here) }
    val source = rememberMapSource(frame)
    // MapHost가 스타일이 바뀌거나 사라질 때 null로 비운다. 옛 스타일에 손대지 않는다.
    var handle by remember { mutableStateOf<MapHandle?>(null) }
    val context = LocalContext.current
    // 맞춘 범위를 기억해 핀만 바뀔 때(지점 찍기)는 사용자가 맞춘 확대를 풀지 않는다.
    val fitted = remember { arrayOfNulls<List<LatLng>>(1) }

    Box(modifier.background(LightGray)) {
        val url = source.url
        if (url != null) {
            MapHost(
                sourceUrl = url,
                modifier = Modifier.fillMaxSize(),
                configure = { map ->
                    map.uiSettings.isRotateGesturesEnabled = false
                    map.uiSettings.isTiltGesturesEnabled = false
                    if (!interactive) map.uiSettings.setAllGesturesEnabled(false)
                    map.addOnMapClickListener { p ->
                        val t = tap ?: return@addOnMapClickListener false
                        t(LatLng(p.latitude, p.longitude))
                        true
                    }
                },
                onFailed = { if (!source.stepDown()) onFailed() },
                onReady = { handle = it },
            )
        }
    }

    LaunchedEffect(handle, path, pins, here) {
        val h = handle ?: return@LaunchedEffect
        // MapLibre 예외(스타일 상태·이미지·레이어)는 앱을 끄지 않고 RouteCanvas로 내린다.
        try {
            awaitLaidOut(h.view)
            if (!h.style.isFullyLoaded) return@LaunchedEffect
            drawCourse(h, path)
            if (fitted[0] != frame) {
                fitCourse(h, frame)
                fitted[0] = frame
            }
            drawPins(h, pins)
            drawHere(h, here)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            logMapFailure(context, "course layers", e)
            onFailed()
        }
    }
}

private const val COURSE = "course"
private const val START = "course_start"
private const val DOTS = "pin_dots"
private const val MARKS = "pin_marks"
private const val HERE = "here"

/** 코스 맞춤 여백. 작은 지도(홈)에서는 짧은 변의 1/5까지만 써서 여백이 지도를 다 먹지 않게 한다. [RouteCanvas]와 같은 규칙. */
internal fun fitPadding(base: Float, width: Float, height: Float): Float = minOf(base, minOf(width, height) / 5f)

private fun drawCourse(h: MapHandle, path: List<LatLng>) {
    val style = h.style
    val first = style.getSource(COURSE) == null
    MapStyle.setSource(style, COURSE, MapStyle.line(path))
    MapStyle.setSource(style, START, FeatureCollection.fromFeatures(listOfNotNull(path.firstOrNull()?.let { MapStyle.point(it) })))
    if (!first) return
    MapStyle.addBelowLabels(
        style,
        LineLayer("course_casing", COURSE).withProperties(
            PropertyFactory.lineColor(White.toArgb()),
            PropertyFactory.lineWidth(16f),
            PropertyFactory.lineCap(Property.LINE_CAP_ROUND),
            PropertyFactory.lineJoin(Property.LINE_JOIN_ROUND),
        ),
    )
    MapStyle.addBelowLabels(
        style,
        LineLayer("course_line", COURSE).withProperties(
            PropertyFactory.lineColor(Orange.toArgb()),
            PropertyFactory.lineWidth(10f),
            PropertyFactory.lineCap(Property.LINE_CAP_ROUND),
            PropertyFactory.lineJoin(Property.LINE_JOIN_ROUND),
        ),
    )
    style.addLayer(CircleLayer("start_outer", START).withProperties(PropertyFactory.circleColor(Graphite.toArgb()), PropertyFactory.circleRadius(14f)))
    style.addLayer(CircleLayer("start_inner", START).withProperties(PropertyFactory.circleColor(White.toArgb()), PropertyFactory.circleRadius(6f)))
}

/**
 * 코스 선에만 맞춘다. 핀까지 넣으면 경로를 다시 분석한 뒤 남은 먼 지점(예: 다른 도시의 옛 지점)
 * 하나 때문에 지도가 전국으로 물러난다. 번호 핀은 코스 위에 있고, 먼 핀은 화면 밖에 둔다.
 */
private fun fitCourse(h: MapHandle, frame: List<LatLng>) {
    val points = frame.distinct().map { MapLatLng(it.lat, it.lon) }
    if (points.isEmpty()) return
    if (points.size == 1) {
        // 코스 없이 내 위치만: 동네가 보이는 확대로 가운데 둔다.
        h.map.moveCamera(CameraUpdateFactory.newLatLngZoom(points.single(), HERE_ONLY_ZOOM))
        return
    }
    val pad = fitPadding(72 * h.view.resources.displayMetrics.density, h.view.width.toFloat(), h.view.height.toFloat()).toInt()
    val bounds = LatLngBounds.Builder().includes(points).build()
    h.map.moveCamera(CameraUpdateFactory.newLatLngBounds(bounds, pad, pad, pad, pad))
}

private const val HERE_ONLY_ZOOM = 14.0

/** 내 위치 점: 옅은 주황 번짐 + 흰 테두리 + 주황 점([RouteCanvas]와 같은 모양). 출발점(흑연 고리)과 색으로 구분한다. */
private fun drawHere(h: MapHandle, here: LatLng?) {
    val style = h.style
    val first = style.getSource(HERE) == null
    MapStyle.setSource(style, HERE, FeatureCollection.fromFeatures(listOfNotNull(here?.let { MapStyle.point(it) })))
    if (!first) return
    style.addLayer(
        CircleLayer("here_halo", HERE).withProperties(
            PropertyFactory.circleColor(Orange.toArgb()), PropertyFactory.circleOpacity(HERE_HALO_ALPHA), PropertyFactory.circleRadius(26f),
        ),
    )
    style.addLayer(CircleLayer("here_ring", HERE).withProperties(PropertyFactory.circleColor(White.toArgb()), PropertyFactory.circleRadius(14f)))
    style.addLayer(CircleLayer("here_dot", HERE).withProperties(PropertyFactory.circleColor(Orange.toArgb()), PropertyFactory.circleRadius(10f)))
}

internal const val HERE_HALO_ALPHA = 0.22f

/** RouteCanvas와 같은 핀 모양·겹침 회피(markerPosition). 번호 핀 하나를 그림 하나로 그려 올린다. 마커 정보 창은 없다. */
private fun drawPins(h: MapHandle, pins: List<RoutePin>) {
    val style = h.style
    val density = h.view.resources.displayMetrics.density
    val dots = pins.filter { it.label == null }.map { pin -> MapStyle.point(pin.position) { addStringProperty("color", MapStyle.hex(pin.color)) } }
    MapStyle.setSource(style, DOTS, FeatureCollection.fromFeatures(dots))

    val radius = 24 * density
    val bounds = Size(h.view.width.toFloat(), h.view.height.toFloat())
    val placed = mutableListOf<Offset>()
    val marks = pins.filter { it.label != null }.mapIndexed { i, pin ->
        val screen = h.map.projection.toScreenLocation(MapLatLng(pin.position.lat, pin.position.lon))
        val point = Offset(screen.x, screen.y)
        val center = markerPosition(point, placed, radius, bounds)
        placed += center
        val name = "pin_mark_$i"
        val textColor = if (pin.color == Orange) OrangeText else pin.color
        style.addImage(name, MapIcons.numberedPin(density, pin.label!!, pin.color, textColor, center.x - point.x, center.y - point.y))
        MapStyle.point(pin.position) { addStringProperty("icon", name) }
    }
    MapStyle.setSource(style, MARKS, FeatureCollection.fromFeatures(marks))

    if (style.getLayer("pin_dot_color") == null) {
        style.addLayer(CircleLayer("pin_dot_halo", DOTS).withProperties(PropertyFactory.circleColor(White.toArgb()), PropertyFactory.circleRadius(13f)))
        style.addLayer(CircleLayer("pin_dot_color", DOTS).withProperties(PropertyFactory.circleColor(Expression.get("color")), PropertyFactory.circleRadius(10f)))
        style.addLayer(
            SymbolLayer("pin_marks", MARKS).withProperties(
                PropertyFactory.iconImage(Expression.get("icon")),
                PropertyFactory.iconAllowOverlap(true),
                PropertyFactory.iconIgnorePlacement(true),
            ),
        )
    }
}
