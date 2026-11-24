package com.taraang.app.ui.map

import android.content.ComponentCallbacks
import android.content.res.Configuration
import android.view.View
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.taraang.app.di.AppContainerOwner
import kotlin.coroutines.resume
import kotlinx.coroutines.delay
import kotlinx.coroutines.suspendCancellableCoroutine
import org.maplibre.android.MapLibre
import org.maplibre.android.maps.MapLibreMap
import org.maplibre.android.maps.MapLibreMapOptions
import org.maplibre.android.maps.MapView
import org.maplibre.android.maps.Style

/** 스타일까지 읽힌 지도. 스타일이 바뀌거나 지도가 사라지면 [MapHost]가 null을 다시 알리므로 옛 핸들을 쓰지 않는다. */
class MapHandle(val view: MapView, val map: MapLibreMap, val style: Style)

private const val TAG = "MapHost"

/** 스타일(내장 파일)은 보통 1초 안에 읽힌다. 이보다 늦으면 지도가 고장 난 것으로 본다. */
private const val STYLE_TIMEOUT_MS = 8_000L

/** 주행 지도에 충분하고 60fps보다 GPU 일이 절반이다. */
private const val MAX_FPS = 30

/**
 * Compose 안에 MapLibre [MapView] 하나를 둔다. TextureView 모드(Compose의 둥근 모서리 자르기가 먹는다), 수명주기 전달,
 * 화면 구성 하나에 한 번만 만든다(재구성·소스 변경에도 다시 만들지 않는다).
 * MapLibre가 뜨지 못하거나, 스타일을 못 읽거나, 셰이더 컴파일이 실패하거나, [STYLE_TIMEOUT_MS] 안에 스타일이 안 읽히면
 * 죽지 않고 [onFailed](사유)를 부른다. 부르는 쪽은 서버 지도면 저해상도로 내리고([MapSource.stepDown]), 아니면 RouteCanvas로 그린다.
 * [onReady]는 스타일이 읽히면 핸들을, 소스가 바뀌기 시작하거나 지도가 사라질 때 null을 준다(파괴된 스타일 접근 방지).
 * 시간 초과로 실패를 알린 뒤 늦게 읽힌 스타일은 무시한다.
 * 여기서 잡을 수 없는 것: MapLibre 렌더 스레드의 GL/EGL 오류.
 */
@Composable
fun MapHost(
    sourceUrl: String,
    modifier: Modifier,
    configure: (MapLibreMap) -> Unit,
    onFailed: (String) -> Unit,
    onReady: (MapHandle?) -> Unit,
) {
    val context = LocalContext.current
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    val onFailedLatest by rememberUpdatedState(onFailed)
    val failed: (String) -> Unit = { reason ->
        logMapFailure(context, reason)
        onFailedLatest(reason)
    }
    val ready by rememberUpdatedState(onReady)
    val setUp by rememberUpdatedState(configure)

    val view: MapView? = remember {
        runCatching {
            MapLibre.getInstance(context.applicationContext)
            val options = MapLibreMapOptions.createFromAttributes(context)
                .textureMode(true)
                .compassEnabled(false)
                .logoEnabled(false)
                .attributionEnabled(false)
            MapView(context, options).apply {
                onCreate(null)
                setMaximumFps(MAX_FPS)
                addOnDidFailLoadingMapListener { message -> failed("style: $message") }
                addOnShaderCompileFailedListener { _, _, _ -> failed("shader compile failed") }
            }
        }.onFailure { logMapFailure(context, "init", it) }.getOrNull()
    }

    if (view == null) {
        LaunchedEffect(Unit) { failed("init") }
        return
    }

    val configured = remember { booleanArrayOf(false) }
    // 스타일 요청마다 하나씩 늘린다. 옛 요청의 늦은 콜백은 번호가 달라 무시한다.
    val generation = remember { intArrayOf(0) }
    LaunchedEffect(view, sourceUrl) {
        val gen = ++generation[0]
        ready(null)
        var loaded = false
        val map = suspendCancellableCoroutine { cont -> view.getMapAsync { cont.resume(it) } }
        if (!configured[0]) {
            setUp(map)
            configured[0] = true
        }
        val json = runCatching { MapTiles.styleJson(context, sourceUrl) }.getOrElse {
            failed("style asset: ${it.message}")
            return@LaunchedEffect
        }
        map.setStyle(Style.Builder().fromJson(json)) { style ->
            if (gen != generation[0]) return@setStyle
            loaded = true
            ready(MapHandle(view, map, style))
        }
        delay(STYLE_TIMEOUT_MS)
        if (!loaded) {
            generation[0]++ // 늦게 읽혀도 ready를 부르지 않는다.
            failed("style timeout")
        }
    }

    DisposableEffect(lifecycle, view) {
        val observer = LifecycleEventObserver { _, event ->
            when (event) {
                Lifecycle.Event.ON_START -> view.onStart()
                Lifecycle.Event.ON_RESUME -> view.onResume()
                Lifecycle.Event.ON_PAUSE -> view.onPause()
                Lifecycle.Event.ON_STOP -> view.onStop()
                else -> Unit
            }
        }
        val memory = object : ComponentCallbacks {
            override fun onConfigurationChanged(newConfig: Configuration) = Unit
            override fun onLowMemory() = view.onLowMemory()
        }
        // 화면이 이미 떠 있으면 ON_START/ON_RESUME이 바로 다시 전달된다.
        lifecycle.addObserver(observer)
        context.registerComponentCallbacks(memory)
        onDispose {
            generation[0]++
            ready(null)
            lifecycle.removeObserver(observer)
            context.unregisterComponentCallbacks(memory)
            val state = lifecycle.currentState
            if (state.isAtLeast(Lifecycle.State.RESUMED)) view.onPause()
            if (state.isAtLeast(Lifecycle.State.STARTED)) view.onStop()
            view.onDestroy()
        }
    }

    AndroidView(factory = { view }, modifier = modifier)
}

/** [view]에 크기가 생길 때까지 기다린다(코스 맞춤에 필요하다). */
suspend fun awaitLaidOut(view: View) {
    if (view.width > 0 && view.height > 0) return
    suspendCancellableCoroutine { cont ->
        val listener = object : View.OnLayoutChangeListener {
            override fun onLayoutChange(v: View, l: Int, t: Int, r: Int, b: Int, ol: Int, ot: Int, or: Int, ob: Int) {
                if (v.width > 0 && v.height > 0) {
                    v.removeOnLayoutChangeListener(this)
                    if (cont.isActive) cont.resume(Unit)
                }
            }
        }
        view.addOnLayoutChangeListener(listener)
        cont.invokeOnCancellation { view.removeOnLayoutChangeListener(listener) }
    }
}

/** 지도 실패 사유를 앱 로거로 남긴다(로거가 없는 미리보기·시험에서는 조용히 넘어간다). */
internal fun logMapFailure(context: android.content.Context, reason: String, error: Throwable? = null) {
    (context.applicationContext as? AppContainerOwner)?.container?.logger?.w(TAG, "지도 대체: $reason", error)
}
