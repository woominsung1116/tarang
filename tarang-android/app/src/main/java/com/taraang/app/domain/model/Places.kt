package com.taraang.app.domain.model

import com.taraang.app.core.Geo
import com.taraang.app.core.LatLng

/** 연습 장소 종류(ARCHITECTURE.md 4.4 `kind`). 모르는 값은 해석에서 버린다. */
enum class PlaceKind(val wire: String) {
    SURFACE_LOT("surface_lot"),
    UNDERGROUND_LOT("underground_lot"),
    ;

    companion object {
        fun fromWire(value: String): PlaceKind? = entries.firstOrNull { it.wire == value }
    }
}

/** 출발지에서 장소 입구까지 1단계 조건으로 잰 접근 경로(4.4 `approach`). [warnings]는 서버 문구 그대로다. */
data class PlaceApproach(val distanceM: Int, val levelOk: Boolean, val warnings: List<String>)

/**
 * 1단계 연습 장소(공영 주차장, 서버 `/v1/practice-places`). 모르는 값은 null이고 화면은 그 값을 그리지 않는다.
 * [openNow]는 받은 순간의 값이라 캐시에서 꺼낸 장소는 null로 둔다(시간이 지나면 틀린 사실이 된다).
 */
data class PracticePlace(
    val id: String,
    val name: String,
    val kind: PlaceKind,
    val position: LatLng,
    val entrance: LatLng?,
    val capacity: Int?,
    val free: Boolean?,
    val openNow: Boolean?,
    val hours: String?,
    val distanceM: Int,
    val approach: PlaceApproach?,
    val attributions: List<String> = emptyList(),
)

/** 장소 연습 세션의 장소 종류. 권장 속도 상한을 고른다(FeedbackConfig). */
enum class PracticeAreaKind { PARKING_LOT, HOME_COMPLEX }

/**
 * 코스(경로) 없이 그 안에서 자유롭게 저속 연습하는 장소(ARCHITECTURE.md 5장 "장소 연습 세션").
 * [center]에서 [radiusM]을 벗어나면 엔진이 종료를 제안한다(종료는 하지 않는다).
 */
data class PracticeArea(
    val center: LatLng,
    val radiusM: Double,
    val kind: PracticeAreaKind,
    /** 지하 주차장. 위치가 튀어 "장소 밖" 판정을 믿을 수 없으므로 엔진이 그 음성을 끈다(화면 표시는 그대로). */
    val underground: Boolean = false,
) {
    fun contains(position: LatLng): Boolean = Geo.distanceM(center, position) <= radiusM
}

/** 사용자가 등록한 자기 아파트 단지(Room `home_area`, 한 개). 앱 안에만 있고 서버로 보내지 않는다. */
data class HomeArea(val center: LatLng, val radiusM: Int, val createdAtMs: Long) {
    companion object {
        /** 등록 화면의 반경 선택지(m). 단지 규모(수백 세대 ~ 대단지)를 덮는 코칭 가설값. */
        val RADIUS_CHOICES_M = listOf(100, 200, 300)
        const val DEFAULT_RADIUS_M = 200
    }
}

/** 장소 연습 세션 코스 id 접두어. 1~4단계 코스(`L…`)와 겹치지 않아 단계 진행·코스 찾기에 섞이지 않는다. */
const val PRACTICE_COURSE_ID_PREFIX = "P-"

/** 내 단지 연습 세션 코스 id. 단지는 하나라 "지난번과 비교"가 같은 id로 이어진다. */
const val HOME_AREA_COURSE_ID = "${PRACTICE_COURSE_ID_PREFIX}home"

/**
 * 연습 장소를 벗어났다고 보는 반경(m). 서버 좌표는 주차장 대표점이지 경계가 아니고(시설 PROVENANCE 한계 7), 대형 공영 주차장(면수 100 이상)이
 * 대표점에서 100m 안팎으로 퍼져 있어 넉넉히 잡은 코칭 가설값이다.
 */
const val PRACTICE_PLACE_RADIUS_M = 150.0

/** 장소 연습 세션인지. 이런 코스는 경로·회전이 없고 단계 진행에 세지 않는다(거리 0). */
val Course.isPracticeArea: Boolean get() = area != null

private fun practiceCourse(id: String, title: String, center: LatLng, destination: LatLng, area: PracticeArea, attributions: List<String>) = Course(
    id = id,
    level = 1,
    title = title,
    distanceM = 0,
    origin = center,
    path = emptyList(),
    waypoints = emptyList(),
    maneuvers = emptyList(),
    skillCounts = emptyMap(),
    warnings = emptyList(),
    source = CourseSource.SERVER,
    destination = destination,
    attributions = attributions,
    area = area,
)

/** 연습 장소 → 장소 연습 세션 코스. 내비 목적지는 입구(없으면 대표점). */
fun PracticePlace.toPracticeCourse(): Course = practiceCourse(
    id = PRACTICE_COURSE_ID_PREFIX + id,
    title = name,
    center = position,
    destination = entrance ?: position,
    area = PracticeArea(position, PRACTICE_PLACE_RADIUS_M, PracticeAreaKind.PARKING_LOT, underground = kind == PlaceKind.UNDERGROUND_LOT),
    attributions = attributions,
)

/** 내 단지 → 장소 연습 세션 코스. [title]은 화면 이름("내 단지"). */
fun HomeArea.toPracticeCourse(title: String): Course = practiceCourse(
    id = HOME_AREA_COURSE_ID,
    title = title,
    center = center,
    destination = center,
    area = PracticeArea(center, radiusM.toDouble(), PracticeAreaKind.HOME_COMPLEX),
    attributions = emptyList(),
)
