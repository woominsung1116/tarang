package com.taraang.app.ui.map

import android.content.Context
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import com.taraang.app.core.LatLng
import java.net.HttpURLConnection
import java.net.URL
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull

/**
 * 지도 타일을 어디서 읽는가. 스타일은 하나([styleAsset])이고 벡터 소스 URL 하나만 바뀐다(ARCHITECTURE.md 8.1).
 * 1. 코스가 내장 상세 지도(부산) 안 → 내장 상세 지도(오프라인).
 * 2. 아니면 코스 서버가 있고 답하면 → 서버의 한국 전체 지도(`pmtiles://http(s)://…`).
 * 3. 아니면 → 내장 한국 저해상도 지도(확대하면 큰길만) + 코스 선. 서버 지도가 읽기에 실패해도 여기로 내린다.
 * 지도 자체를 띄울 수 없으면 부르는 쪽이 RouteCanvas로 그린다([MapHost]).
 *
 * 서버 접속 확인 결과는 기억한다: 성공은 프로세스 끝까지, 실패는 [FAILURE_MEMORY_MS] 동안만(그 뒤 다시 확인).
 */
object MapTiles {
    /** 내장 스타일. 시험에서 없는 파일을 넣어 RouteCanvas 대체 경로를 확인할 때만 바꾼다. */
    @Volatile
    internal var styleAsset = "map/style.json"
    private const val SOURCE_PLACEHOLDER = "pmtiles://asset://map/busan.pmtiles"

    const val DETAIL_URL = "pmtiles://asset://map/busan.pmtiles"
    const val LOW_ZOOM_URL = "pmtiles://asset://map/korea_low.pmtiles"

    /** [DETAIL_URL]이 덮는 범위(추출 bbox, 줌 0–15). */
    private val DETAIL_LAT = 34.88..35.40
    private val DETAIL_LON = 128.75..129.32

    /** 코스 서버에서 지도 파일 경로(HTTP 범위 요청으로 읽는다). */
    const val SERVER_ARCHIVE_PATH = "/tiles/korea.pmtiles"

    private const val PROBE_TIMEOUT_MS = 1_500L

    /** 실패한 서버 확인을 기억하는 시간. 서버가 잠깐 끊겼다 돌아오면 이만큼 뒤 지도부터 다시 서버를 쓴다. */
    const val FAILURE_MEMORY_MS = 60_000L

    /** 서버의 한국 전체 지도 주소(예: "https://…/tiles/korea.pmtiles"). 빈 값 = 서버 없음. Compose가 읽으면 바뀔 때 다시 고른다. */
    var remoteArchiveUrl: String by mutableStateOf("")
        private set

    /** 서버 확인 결과: 어느 주소를, 성공했는지, 언제. */
    private data class Probe(val url: String, val ok: Boolean, val atMs: Long)

    @Volatile
    private var probe: Probe? = null

    /** 시험에서 바꾼다. */
    internal var clock: () -> Long = { System.currentTimeMillis() }
    internal var prober: suspend (String) -> Boolean = ::httpProbe

    /** 설정의 코스 서버 주소(ServerUrlPolicy로 이미 검증됨)를 따른다. 빈 값 = 서버 없음. 주소가 바뀌면 확인 결과를 지운다. */
    fun setServer(baseUrl: String) {
        val base = baseUrl.trim().trimEnd('/')
        val url = if (base.isEmpty()) "" else base + SERVER_ARCHIVE_PATH
        if (url != remoteArchiveUrl) {
            remoteArchiveUrl = url
            probe = null
        }
    }

    fun inDetailArea(path: List<LatLng>): Boolean =
        path.isNotEmpty() && path.all { it.lat in DETAIL_LAT && it.lon in DETAIL_LON }

    fun isRemote(sourceUrl: String): Boolean = sourceUrl.startsWith("pmtiles://http")

    fun styleJson(context: Context, sourceUrl: String): String {
        val template = context.assets.open(styleAsset).bufferedReader().use { it.readText() }
        return template.replace(SOURCE_PLACEHOLDER, sourceUrl)
    }

    /** 네트워크 없이 정할 수 있으면 그 소스, 서버 확인이 필요하면 null. */
    fun knownSourceFor(path: List<LatLng>): String? {
        if (inDetailArea(path)) return DETAIL_URL
        val remote = remoteArchiveUrl
        if (remote.isEmpty()) return LOW_ZOOM_URL
        val p = probe?.takeIf { it.url == remote } ?: return null
        return when {
            p.ok -> "pmtiles://$remote"
            clock() - p.atMs < FAILURE_MEMORY_MS -> LOW_ZOOM_URL
            else -> null
        }
    }

    /** [path]에 쓸 소스. 네트워크는 상세 지도 밖 코스에서, 기억한 결과가 없을 때만 쓴다. */
    suspend fun sourceFor(path: List<LatLng>): String {
        knownSourceFor(path)?.let { return it }
        val remote = remoteArchiveUrl
        val ok = prober(remote)
        // 확인하는 동안 주소가 바뀌었으면 이 결과는 기억하지 않는다.
        if (remote == remoteArchiveUrl) probe = Probe(remote, ok, clock())
        return if (ok) "pmtiles://$remote" else LOW_ZOOM_URL
    }

    /** 서버 지도가 읽기에 실패했다: 실패로 기억하고 내릴 소스(저해상도)를 준다. 서버 지도가 아니면 null(더 내릴 곳 없음). */
    fun stepDown(sourceUrl: String): String? {
        if (!isRemote(sourceUrl)) return null
        val remote = sourceUrl.removePrefix("pmtiles://")
        probe = Probe(remote, ok = false, atMs = clock())
        return LOW_ZOOM_URL
    }

    /** 시험용: 기억한 결과를 지운다. */
    internal fun resetForTest() {
        remoteArchiveUrl = ""
        probe = null
        clock = { System.currentTimeMillis() }
        prober = ::httpProbe
    }

    /** [url]이 범위 요청으로 PMTiles를 주는가(첫 7바이트 = "PMTiles"). */
    private suspend fun httpProbe(url: String): Boolean = withTimeoutOrNull(PROBE_TIMEOUT_MS) {
        withContext(Dispatchers.IO) {
            runCatching {
                val conn = URL(url).openConnection() as HttpURLConnection
                conn.connectTimeout = PROBE_TIMEOUT_MS.toInt()
                conn.readTimeout = PROBE_TIMEOUT_MS.toInt()
                conn.setRequestProperty("Range", "bytes=0-6")
                try {
                    conn.responseCode == 206 && conn.inputStream.use { input ->
                        val magic = ByteArray(7)
                        var n = 0
                        while (n < magic.size) {
                            val r = input.read(magic, n, magic.size - n)
                            if (r < 0) break
                            n += r
                        }
                        String(magic, 0, n, Charsets.US_ASCII)
                    } == "PMTiles"
                } finally {
                    conn.disconnect()
                }
            }.getOrDefault(false)
        }
    } ?: false
}

/**
 * 한 지도의 소스. [url]이 null이면 아직 정하지 못했다(처음 서버 확인 중, 최대 1.5초).
 * 한 번 정한 뒤에는 새 경로·새 서버 주소의 확인이 끝날 때까지 이전 소스를 그대로 둔다(지도를 다시 만들지 않는다).
 */
@Stable
class MapSource internal constructor() {
    var url: String? by mutableStateOf(null)
        internal set

    /** 지도가 이 소스를 읽지 못했다. 서버 지도면 저해상도로 내리고 true, 더 내릴 곳이 없으면 false(→ RouteCanvas). */
    fun stepDown(): Boolean {
        val next = url?.let(MapTiles::stepDown) ?: return false
        url = next
        return true
    }
}

@Composable
fun rememberMapSource(path: List<LatLng>): MapSource {
    // 기억한 결과가 있으면 처음부터 그 소스로 시작한다(서버 확인을 기다리며 지도를 비우지 않는다).
    val source = remember { MapSource().also { it.url = MapTiles.knownSourceFor(path) } }
    // remoteArchiveUrl은 Compose 상태라, 서버 주소가 늦게 오면 여기서 다시 고른다.
    val server = MapTiles.remoteArchiveUrl
    LaunchedEffect(path, server) {
        source.url = MapTiles.sourceFor(path)
    }
    return source
}
