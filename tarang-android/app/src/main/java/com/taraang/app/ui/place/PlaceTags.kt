package com.taraang.app.ui.place

import com.taraang.app.core.LatLng
import com.taraang.app.domain.model.PlaceKind
import com.taraang.app.domain.model.PracticeArea
import com.taraang.app.domain.model.PracticePlace
import kotlin.math.cos
import kotlin.math.sin

/** 장소 행·상세에 붙이는 짧은 표시. 아는 값만 만든다(모르는 값은 그리지 않는다: ARCHITECTURE.md 8장 보이는 문장 규칙). */
enum class PlaceTag { OPEN_NOW, CLOSED_NOW, FREE, PAID, UNDERGROUND }

/** 화면 순서: 지금 운영 → 요금 → 지하. */
fun PracticePlace.tags(): List<PlaceTag> = listOfNotNull(
    when (openNow) {
        true -> PlaceTag.OPEN_NOW
        false -> PlaceTag.CLOSED_NOW
        null -> null
    },
    when (free) {
        true -> PlaceTag.FREE
        false -> PlaceTag.PAID
        null -> null
    },
    PlaceTag.UNDERGROUND.takeIf { kind == PlaceKind.UNDERGROUND_LOT },
)

/** 장소 카드의 가는 길 한 줄: 서버가 묶어 보낸 접근 경고의 첫 줄(서버 문구 그대로). 없으면 null(줄을 두지 않는다). */
fun PracticePlace.cardWarning(): String? = approach?.warnings?.firstOrNull()

/** 장소 범위를 지도에 그릴 원(닫힌 선, [points]개 + 처음 점). 지도는 경로 그리기를 그대로 쓴다. */
fun PracticeArea.ring(points: Int = 48): List<LatLng> {
    val mPerDegLat = 111_320.0
    val mPerDegLon = mPerDegLat * cos(Math.toRadians(center.lat))
    return (0..points).map { i ->
        val a = 2 * Math.PI * i / points
        LatLng(center.lat + radiusM * cos(a) / mPerDegLat, center.lon + radiusM * sin(a) / mPerDegLon)
    }
}
