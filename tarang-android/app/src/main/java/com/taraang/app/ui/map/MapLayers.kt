package com.taraang.app.ui.map

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Path
import android.graphics.Typeface
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.toArgb
import com.taraang.app.core.Geo
import com.taraang.app.core.LatLng
import com.taraang.app.ui.theme.Orange
import com.taraang.app.ui.theme.White
import org.maplibre.android.style.layers.Layer
import org.maplibre.android.style.layers.Property
import org.maplibre.android.style.layers.PropertyFactory
import org.maplibre.android.maps.Style
import org.maplibre.android.style.sources.GeoJsonSource
import org.maplibre.geojson.Feature
import org.maplibre.geojson.FeatureCollection
import org.maplibre.geojson.LineString
import org.maplibre.geojson.Point

/** 내장 스타일(assets/map/style.json, tools/map/gen_style.mjs로 만든다)의 레이어 id. */
object MapStyle {
    /** 코스 레이어는 이 아래에 넣어 길 이름이 경로 위에서도 읽히게 한다. */
    const val FIRST_LABEL_LAYER = "label_minor_road"

    /** 정적 지도에만 보이는 자세한 라벨. 주행 지도는 큰길 이름과 동 이름만 남긴다. */
    val DRIVE_HIDDEN = listOf("label_minor_road", "label_gil", "label_campus")

    /** 지나온 구간: 회색으로 바랜 주황. */
    val DoneOrange = Color(0xFFF3C7AC)

    fun hide(style: Style, ids: List<String>) {
        ids.forEach { style.getLayer(it)?.setProperties(PropertyFactory.visibility(Property.NONE)) }
    }

    fun addBelowLabels(style: Style, layer: Layer) {
        if (style.getLayer(FIRST_LABEL_LAYER) != null) style.addLayerBelow(layer, FIRST_LABEL_LAYER) else style.addLayer(layer)
    }

    /** GeoJSON 소스를 만들거나 바꾼다. */
    fun setSource(style: Style, id: String, data: FeatureCollection) {
        val source = style.getSourceAs<GeoJsonSource>(id)
        if (source == null) style.addSource(GeoJsonSource(id, data)) else source.setGeoJson(data)
    }

    fun line(points: List<LatLng>): FeatureCollection =
        if (points.size < 2) FeatureCollection.fromFeatures(emptyList())
        else FeatureCollection.fromFeature(Feature.fromGeometry(LineString.fromLngLats(points.map { Point.fromLngLat(it.lon, it.lat) })))

    fun point(p: LatLng, build: Feature.() -> Unit = {}): Feature =
        Feature.fromGeometry(Point.fromLngLat(p.lon, p.lat)).apply(build)

    fun hex(c: Color): String = String.format("#%06X", c.toArgb() and 0xFFFFFF)
}

/** 거리로 다루는 코스 선: 진행 거리에서 선을 나눈다. */
class CourseLine(val path: List<LatLng>) {
    private val cumulative = DoubleArray(path.size).also { acc ->
        for (i in 1 until path.size) acc[i] = acc[i - 1] + Geo.distanceM(path[i - 1], path[i])
    }
    val lengthM: Double = cumulative.lastOrNull() ?: 0.0

    fun pointAt(m: Double): LatLng {
        if (path.size < 2) return path.firstOrNull() ?: LatLng(0.0, 0.0)
        val d = m.coerceIn(0.0, lengthM)
        var i = 1
        while (i < path.size - 1 && cumulative[i] < d) i++
        val seg = cumulative[i] - cumulative[i - 1]
        val t = if (seg <= 0) 0.0 else (d - cumulative[i - 1]) / seg
        val a = path[i - 1]
        val b = path[i]
        return LatLng(a.lat + (b.lat - a.lat) * t, a.lon + (b.lon - a.lon) * t)
    }

    /** (지나온 구간, 남은 구간). 두 선이 이어지도록 둘 다 나누는 점을 포함한다. */
    fun split(progressM: Double?): Pair<List<LatLng>, List<LatLng>> {
        if (progressM == null || progressM <= 0 || path.size < 2) return emptyList<LatLng>() to path
        if (progressM >= lengthM) return path to emptyList()
        val at = pointAt(progressM)
        val done = path.indices.filter { cumulative[it] < progressM }.map { path[it] } + at
        val rest = listOf(at) + path.indices.filter { cumulative[it] > progressM }.map { path[it] }
        return done to rest
    }

    /** 거리 [m]이 속한 구간의 방위(도, 0 = 북). */
    fun bearingAt(m: Double): Double {
        if (path.size < 2) return 0.0
        var i = 1
        while (i < path.size - 1 && cumulative[i] < m) i++
        val r = FloatArray(2)
        android.location.Location.distanceBetween(path[i - 1].lat, path[i - 1].lon, path[i].lat, path[i].lon, r)
        return ((r[1] + 360f) % 360f).toDouble()
    }
}

/** 코드로 그리는 그림(리소스 파일이 필요 없다). */
object MapIcons {
    /** 차 표시: 주황 원 + 위를 향한 흰 화살표(위치 레이어가 방위만큼 돌린다) + 흰 테두리 + 옅은 그림자. [sizeDp]는 바깥 지름. */
    fun puck(density: Float, sizeDp: Int = 64): Bitmap {
        val size = (sizeDp * density).toInt()
        val bmp = Bitmap.createBitmap(size, size, Bitmap.Config.ARGB_8888)
        val c = Canvas(bmp)
        val r = size / 2f
        val p = Paint(Paint.ANTI_ALIAS_FLAG)
        p.color = 0x33000000
        c.drawCircle(r, r + 2 * density, r - 2 * density, p)
        p.color = White.toArgb()
        c.drawCircle(r, r, r - 3 * density, p)
        p.color = Orange.toArgb()
        c.drawCircle(r, r, r - 7 * density, p)
        val arrow = Path().apply {
            moveTo(r, r - 0.55f * r)
            lineTo(r + 0.38f * r, r + 0.42f * r)
            lineTo(r, r + 0.22f * r)
            lineTo(r - 0.38f * r, r + 0.42f * r)
            close()
        }
        p.color = White.toArgb()
        c.drawPath(arrow, p)
        return bmp
    }

    fun empty(): Bitmap = Bitmap.createBitmap(1, 1, Bitmap.Config.ARGB_8888)

    /**
     * RouteCanvas와 같은 번호 표지: 지점 위 점, 지시선, 색 테두리 흰 원과 번호. 가까운 표지끼리 겹치지 않게
     * ([dx], [dy]) px만큼 비킨다. 그림의 가운데가 지점이다.
     */
    fun numberedPin(density: Float, label: String, color: Color, textColor: Color, dx: Float, dy: Float): Bitmap {
        val radius = 24 * density
        val ring = 3 * density
        val half = maxOf(kotlin.math.abs(dx), kotlin.math.abs(dy)) + radius + ring + 2 * density
        val size = (half * 2).toInt().coerceAtLeast(1)
        val bmp = Bitmap.createBitmap(size, size, Bitmap.Config.ARGB_8888)
        val c = Canvas(bmp)
        val px = size / 2f
        val cx = px + dx
        val cy = px + dy
        val p = Paint(Paint.ANTI_ALIAS_FLAG)
        p.color = color.toArgb()
        p.strokeWidth = 3 * density
        c.drawLine(px, px, cx, cy, p)
        c.drawCircle(px, px, 6 * density, p)
        c.drawCircle(cx, cy, radius + ring, p)
        p.color = White.toArgb()
        c.drawCircle(cx, cy, radius, p)
        p.color = textColor.toArgb()
        p.textSize = 24 * density
        p.typeface = Typeface.DEFAULT_BOLD
        p.textAlign = Paint.Align.CENTER
        c.drawText(label, cx, cy - (p.descent() + p.ascent()) / 2, p)
        return bmp
    }
}
