package com.taraang.app.ui.map

import android.annotation.SuppressLint
import android.location.Location
import android.os.SystemClock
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
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.platform.LocalInspectionMode
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import com.taraang.app.R
import androidx.compose.ui.platform.LocalContext
import kotlin.coroutines.cancellation.CancellationException
import com.taraang.app.core.LatLng
import com.taraang.app.domain.model.Maneuver
import com.taraang.app.ui.Format
import com.taraang.app.ui.components.RouteCanvas
import com.taraang.app.ui.theme.Graphite2
import com.taraang.app.ui.theme.LightGray
import com.taraang.app.ui.theme.Orange
import com.taraang.app.ui.theme.White
import org.maplibre.android.camera.CameraPosition
import org.maplibre.android.location.LocationComponentActivationOptions
import org.maplibre.android.location.LocationComponentOptions
import org.maplibre.android.location.modes.CameraMode
import org.maplibre.android.location.modes.RenderMode
import org.maplibre.android.style.expressions.Expression
import org.maplibre.android.style.layers.CircleLayer
import org.maplibre.android.style.layers.LineLayer
import org.maplibre.android.style.layers.Property
import org.maplibre.android.style.layers.PropertyFactory
import org.maplibre.geojson.FeatureCollection
import org.maplibre.android.geometry.LatLng as MapLatLng

/** 폭 약 800dp 지도의 주행 줌. 더 넓은 지도는 같은 거리 범위가 보이도록 더 확대한다. */
private const val DRIVE_ZOOM = 17.0
private const val DRIVE_ZOOM_REF_WIDTH_DP = 800.0
private const val DRIVE_TILT = 50.0
private const val PUCK = "taraang_puck"
private const val EMPTY = "taraang_empty"
private const val DONE = "drive_done"
private const val REST = "drive_rest"
private const val TURNS = "drive_turns"

/**
 * 주행 화면 지도(내비처럼: 진행 방향 위, 기울기 50°, 줌 17, 차는 화면 아래 1/3).
 * 그리기만 한다: 위치·방위·코스 위 진행 거리는 밖(주행 상태)에서 받는다. 값이 바뀔 때마다 차 표시가 부드럽게 옮겨 간다.
 * 지나온 구간은 옅은 주황, 남은 구간은 주황, 다음 회전 지점만 크게. 지도를 띄울 수 없으면 [RouteCanvas](진행률)로 그린다.
 *
 * @param position 현재 위치(내비 신호). null이면 출발점에서 코스 방향을 보고 기다린다.
 * @param bearingDeg 진행 방위(0 = 북). null이면 코스 선의 방향을 쓴다.
 * @param progressM 코스 위 진행 거리(m). null이면 아직 코스에 오르지 않은 것으로 본다.
 */
@Composable
fun DriveMap(
    path: List<LatLng>,
    maneuvers: List<Maneuver>,
    position: LatLng?,
    bearingDeg: Double?,
    progressM: Double?,
    modifier: Modifier = Modifier,
) {
    val preview = LocalInspectionMode.current
    var useFallback by remember { mutableStateOf(preview) }
    val path = remember(path) { path.filter(Format::isDrawable) }
    val line = remember(path) { CourseLine(path) }
    val position = position?.takeIf(Format::isDrawable)

    Box(modifier.background(LightGray)) {
        if (useFallback || path.size < 2) {
            val fraction = if (progressM != null && line.lengthM > 0) (progressM / line.lengthM).toFloat().coerceIn(0f, 1f) else null
            RouteCanvas(path, Modifier.fillMaxSize(), progress = fraction)
        } else {
            VectorDriveMap(line, maneuvers, position, bearingDeg, progressM, onFailed = { useFallback = true })
        }
        Text(
            stringResource(R.string.osm_attribution),
            style = MaterialTheme.typography.labelSmall,
            color = Graphite2,
            modifier = Modifier
                .align(Alignment.BottomEnd)
                .padding(8.dp)
                .background(White.copy(alpha = 0.85f), RoundedCornerShape(8.dp))
                .padding(horizontal = 10.dp, vertical = 4.dp),
        )
    }
}

@Composable
private fun VectorDriveMap(
    line: CourseLine,
    maneuvers: List<Maneuver>,
    position: LatLng?,
    bearingDeg: Double?,
    progressM: Double?,
    onFailed: () -> Unit,
) {
    val source = rememberMapSource(line.path)
    // MapHost가 스타일이 바뀌거나 사라질 때 null로 비운다. 따라가기 준비도 새 스타일마다 다시 한다.
    var handle by remember { mutableStateOf<MapHandle?>(null) }
    var following by remember(handle) { mutableStateOf(false) }
    val context = LocalContext.current
    // MapLibre 예외는 앱을 끄지 않고 RouteCanvas로 내린다(주행 화면은 시연 내내 떠 있다).
    suspend fun guarded(what: String, block: suspend () -> Unit) {
        try {
            block()
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            logMapFailure(context, what, e)
            onFailed()
        }
    }

    val url = source.url
    if (url != null) {
        MapHost(
            sourceUrl = url,
            modifier = Modifier.fillMaxSize(),
            configure = { map ->
                // 운전 중 조작 없음: 지도는 따라가기만 한다.
                map.uiSettings.setAllGesturesEnabled(false)
            },
            onFailed = { if (!source.stepDown()) onFailed() },
            onReady = { handle = it },
        )
    }

    LaunchedEffect(handle) {
        val h = handle ?: return@LaunchedEffect
        guarded("drive setup") {
            awaitLaidOut(h.view)
            if (!h.style.isFullyLoaded) return@guarded
            MapStyle.hide(h.style, MapStyle.DRIVE_HIDDEN)
            // 길 이름은 기울어진 도로 위에 누워 멀수록 작아지므로 정적 지도보다 크게 시작한다.
            h.style.getLayer("label_major_road")?.setProperties(PropertyFactory.textSize(30f))
            addCourseLayers(h)
            startFollowing(h, line)
            following = true
        }
    }

    LaunchedEffect(handle, progressM, maneuvers) {
        val h = handle ?: return@LaunchedEffect
        guarded("drive progress") {
            if (!h.style.isFullyLoaded) return@guarded
            val (done, rest) = line.split(progressM)
            MapStyle.setSource(h.style, DONE, MapStyle.line(done))
            MapStyle.setSource(h.style, REST, MapStyle.line(rest))
            val ahead = turnsAhead(maneuvers, progressM)
            val next = ahead.firstOrNull()
            val turns = ahead.filter { Format.isDrawable(it.position) }.map { m ->
                MapStyle.point(m.position) { addBooleanProperty("next", m == next) }
            }
            MapStyle.setSource(h.style, TURNS, FeatureCollection.fromFeatures(turns))
        }
    }

    LaunchedEffect(following, position, bearingDeg) {
        val h = handle ?: return@LaunchedEffect
        if (!following) return@LaunchedEffect
        guarded("drive camera") { follow(h, line, position, bearingDeg, progressM) }
    }
}

/**
 * 아직 지나지 않은 회전 지점(가까운 순). 진행 거리 0 이하·null은 "코스에 오르기 전"으로 보고 모두 남긴다
 * (주행 제어기가 오르기 전에도 0.0을 줄 수 있어, 출발점의 회전(거리 0)이 숨지 않게).
 */
internal fun turnsAhead(maneuvers: List<Maneuver>, progressM: Double?): List<Maneuver> {
    val passedBefore = progressM?.takeIf { it > 0.0 }
    return maneuvers
        .filter { passedBefore == null || it.distanceFromStartM > passedBefore }
        .sortedBy { it.distanceFromStartM }
}

private fun follow(h: MapHandle, line: CourseLine, position: LatLng?, bearingDeg: Double?, progressM: Double?) {
    val lc = h.map.locationComponent
    if (position == null) {
        // 아직 위치가 없다: 따라가기를 멈추고 출발점에서 코스 방향을 위로 두고 기다린다.
        // (따라가는 중에 카메라를 직접 옮기면 MapLibre가 따라가기를 풀어 버리므로 순서가 중요하다.)
        lc.cameraMode = CameraMode.NONE
        h.map.cameraPosition = driveCamera(h, line.path.first(), line.bearingAt(0.0))
        return
    }
    val firstFix = lc.lastKnownLocation == null || lc.cameraMode != CameraMode.TRACKING_GPS
    if (lc.cameraMode != CameraMode.TRACKING_GPS) lc.cameraMode = CameraMode.TRACKING_GPS
    val bearing = bearingDeg ?: line.bearingAt(progressM ?: 0.0)
    lc.forceLocationUpdate(
        Location("course").apply {
            latitude = position.lat
            longitude = position.lon
            this.bearing = bearing.toFloat()
            accuracy = 0f
            time = System.currentTimeMillis()
            elapsedRealtimeNanos = SystemClock.elapsedRealtimeNanos()
        },
    )
    // 따라가기는 위치가 하나라도 들어온 뒤에야 줌·기울기·여백을 적용한다.
    if (firstFix) {
        lc.zoomWhileTracking(driveZoom(h), 0)
        lc.tiltWhileTracking(DRIVE_TILT, 0)
        lc.paddingWhileTracking(doubleArrayOf(0.0, h.view.height / 3.0, 0.0, 0.0), 0)
    }
}

private fun addCourseLayers(h: MapHandle) {
    val style = h.style
    // 진행 효과가 이미 데이터와 함께 만들었을 수 있다. 없는 것만 만든다.
    listOf(DONE, REST, TURNS).filter { style.getSource(it) == null }
        .forEach { MapStyle.setSource(style, it, FeatureCollection.fromFeatures(emptyList())) }
    fun courseLine(id: String, src: String, color: Int, width: Float) = LineLayer(id, src).withProperties(
        PropertyFactory.lineColor(color),
        PropertyFactory.lineWidth(width),
        PropertyFactory.lineCap(Property.LINE_CAP_ROUND),
        PropertyFactory.lineJoin(Property.LINE_JOIN_ROUND),
    )
    MapStyle.addBelowLabels(style, courseLine("drive_casing_done", DONE, White.toArgb(), 22f))
    MapStyle.addBelowLabels(style, courseLine("drive_casing_rest", REST, White.toArgb(), 22f))
    MapStyle.addBelowLabels(style, courseLine("drive_done", DONE, MapStyle.DoneOrange.toArgb(), 16f))
    MapStyle.addBelowLabels(style, courseLine("drive_rest", REST, Orange.toArgb(), 16f))
    val next = Expression.get("next")
    style.addLayer(
        CircleLayer("drive_turns", TURNS).withProperties(
            PropertyFactory.circleRadius(Expression.switchCase(next, Expression.literal(16f), Expression.literal(9f))),
            PropertyFactory.circleColor(Expression.switchCase(next, Expression.color(Orange.toArgb()), Expression.color(White.toArgb()))),
            PropertyFactory.circleStrokeColor(Expression.switchCase(next, Expression.color(White.toArgb()), Expression.color(Orange.toArgb()))),
            PropertyFactory.circleStrokeWidth(Expression.switchCase(next, Expression.literal(5f), Expression.literal(4f))),
            PropertyFactory.circlePitchAlignment(Property.CIRCLE_PITCH_ALIGNMENT_VIEWPORT),
        ),
    )
}

/** 위치 엔진 없음: 위치는 [DriveMap] 인자로만 들어오므로 위치 권한이 필요 없다. */
@SuppressLint("MissingPermission")
private fun startFollowing(h: MapHandle, line: CourseLine) {
    val context = h.view.context
    val density = context.resources.displayMetrics.density
    h.style.addImage(PUCK, MapIcons.puck(density))
    h.style.addImage(EMPTY, MapIcons.empty())
    val options = LocationComponentOptions.builder(context)
        .gpsName(PUCK).foregroundName(PUCK).foregroundStaleName(PUCK)
        .backgroundName(EMPTY).backgroundStaleName(EMPTY).bearingName(EMPTY)
        .accuracyAlpha(0f)
        .pulseEnabled(false)
        .elevation(0f)
        .minZoomIconScale(1f)
        .maxZoomIconScale(1f)
        .build()
    // 첫 위치 전에는 따라가기 줌·기울기·여백이 무시되므로 카메라를 처음부터 그 상태로 둔다.
    h.map.cameraPosition = driveCamera(h, line.path.first(), line.bearingAt(0.0))
    val lc = h.map.locationComponent
    // 소스가 바뀌어 스타일이 새로 읽혀도 위치 구성요소는 스스로 새 스타일에 다시 붙는다. 활성화는 한 번만.
    if (!lc.isLocationComponentActivated) {
        lc.activateLocationComponent(
            LocationComponentActivationOptions.builder(context, h.style)
                .locationComponentOptions(options)
                .useDefaultLocationEngine(false)
                .build(),
        )
    }
    lc.isLocationComponentEnabled = true
    lc.renderMode = RenderMode.GPS
    lc.cameraMode = CameraMode.TRACKING_GPS
    lc.setMaxAnimationFps(30)
}

private fun driveZoom(h: MapHandle): Double {
    val widthDp = h.view.width / h.view.resources.displayMetrics.density
    return (DRIVE_ZOOM + kotlin.math.log2(widthDp / DRIVE_ZOOM_REF_WIDTH_DP)).coerceIn(16.0, 18.5)
}

/** 위 여백 = 화면 높이의 1/3 → 지도 중심(차 위치)이 위에서 2/3 지점으로 내려간다. */
private fun driveCamera(h: MapHandle, at: LatLng, bearing: Double): CameraPosition = CameraPosition.Builder()
    .target(MapLatLng(at.lat, at.lon))
    .zoom(driveZoom(h))
    .tilt(DRIVE_TILT)
    .bearing(bearing)
    .padding(0.0, h.view.height / 3.0, 0.0, 0.0)
    .build()
