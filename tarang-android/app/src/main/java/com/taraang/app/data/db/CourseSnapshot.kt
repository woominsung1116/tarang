package com.taraang.app.data.db

import com.taraang.app.core.LatLng
import com.taraang.app.domain.model.Course
import com.taraang.app.domain.model.CourseSource
import com.taraang.app.domain.model.DataConfidence
import com.taraang.app.domain.model.Facility
import com.taraang.app.domain.model.FacilityKind
import com.taraang.app.domain.model.Maneuver
import com.taraang.app.domain.model.ParkingManeuver
import com.taraang.app.domain.model.ParkingSetup
import com.taraang.app.domain.model.ParkingSide
import com.taraang.app.domain.model.PracticeArea
import com.taraang.app.domain.model.PracticeAreaKind
import com.taraang.app.domain.model.Skill
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

/**
 * 세션·목표에 저장하는 코스 스냅샷(sessions.courseJson, goals.courseJson). 도메인 모델은 직렬화 주석을 달지 않으므로 여기서 옮긴다.
 * 스냅샷 형식이 바뀌어도 옛 행을 읽을 수 있게 모르는 필드는 무시하고, 깨진 값이면 null(코스 다시 찾기)로 둔다.
 */
internal object CourseSnapshot {
    private val json = Json { ignoreUnknownKeys = true }

    @Serializable
    private data class Point(val lat: Double, val lon: Double)

    @Serializable
    private data class ManeuverJson(
        val index: Int,
        val skill: String,
        val street: String,
        val at: Point,
        val distanceFromStartM: Double,
        val confidence: String,
    )

    @Serializable
    private data class FacilityJson(val kind: String, val at: Point, val alongM: Double)

    /** 장소 연습 세션의 장소. 종류 이름을 모르면(다음 버전) 장소 없는 코스로 읽지 않고 스냅샷 전체를 버린다(경로 없는 코스가 되므로). */
    @Serializable
    private data class AreaJson(val center: Point, val radiusM: Double, val kind: String, val underground: Boolean = false)

    /** 주차 연습 설정. 모르는 종류·방향 이름이면 스냅샷 전체를 버린다(장소 코스로 잘못 읽지 않게). */
    @Serializable
    private data class ParkingJson(val maneuver: String, val side: String)

    @Serializable
    private data class CourseJson(
        val v: Int = 1,
        val id: String,
        val level: Int,
        val title: String,
        val distanceM: Int,
        val origin: Point,
        val path: List<Point>,
        val waypoints: List<Point>,
        val maneuvers: List<ManeuverJson>,
        val skillCounts: Map<String, Int>,
        val warnings: List<String>,
        val source: String,
        /** 없으면(옛 스냅샷·순환 코스) origin. */
        val destination: Point? = null,
        val dataNotes: List<String> = emptyList(),
        val attributions: List<String> = emptyList(),
        /** 감속 시설(복기 코칭). 옛 스냅샷은 빈 목록. 4단계 목표 코스는 이 스냅샷으로 주행하므로 남겨야 한다. */
        val facilities: List<FacilityJson> = emptyList(),
        /** 장소 연습 세션(연습 장소·내 단지). 보통 코스·옛 스냅샷은 없다. */
        val area: AreaJson? = null,
        val parking: ParkingJson? = null,
    )

    fun encode(course: Course): String = json.encodeToString(
        CourseJson.serializer(),
        CourseJson(
            id = course.id,
            level = course.level,
            title = course.title,
            distanceM = course.distanceM,
            origin = course.origin.toPoint(),
            path = course.path.map { it.toPoint() },
            waypoints = course.waypoints.map { it.toPoint() },
            maneuvers = course.maneuvers.map {
                ManeuverJson(it.index, it.skill.name, it.street, it.position.toPoint(), it.distanceFromStartM, it.confidence.name)
            },
            skillCounts = course.skillCounts.mapKeys { it.key.name },
            warnings = course.warnings,
            source = course.source.name,
            // 순환 코스는 쓰지 않아 옛 스냅샷과 같은 모양을 유지한다.
            destination = course.destination.takeIf { it != course.origin }?.toPoint(),
            dataNotes = course.dataNotes,
            attributions = course.attributions,
            facilities = course.facilities.map { FacilityJson(it.kind.name, it.position.toPoint(), it.alongM) },
            area = course.area?.let { AreaJson(it.center.toPoint(), it.radiusM, it.kind.name, it.underground) },
            parking = course.parking?.let { ParkingJson(it.maneuver.name, it.side.name) },
        ),
    )

    fun decode(text: String): Course? = runCatching {
        val c = json.decodeFromString(CourseJson.serializer(), text)
        Course(
            id = c.id,
            level = c.level,
            title = c.title,
            distanceM = c.distanceM,
            origin = c.origin.toLatLng(),
            path = c.path.map { it.toLatLng() },
            waypoints = c.waypoints.map { it.toLatLng() },
            maneuvers = c.maneuvers.mapNotNull { m ->
                val skill = enumOrNull<Skill>(m.skill) ?: return@mapNotNull null
                Maneuver(m.index, skill, m.street, m.at.toLatLng(), m.distanceFromStartM, enumOrNull<DataConfidence>(m.confidence) ?: DataConfidence.UNKNOWN)
            },
            skillCounts = c.skillCounts.mapNotNull { (k, v) -> enumOrNull<Skill>(k)?.let { it to v } }.toMap(),
            warnings = c.warnings,
            source = enumOrNull<CourseSource>(c.source) ?: CourseSource.CACHE,
            destination = (c.destination ?: c.origin).toLatLng(),
            dataNotes = c.dataNotes,
            attributions = c.attributions,
            facilities = c.facilities.mapNotNull { f -> enumOrNull<FacilityKind>(f.kind)?.let { Facility(it, f.at.toLatLng(), f.alongM) } },
            area = c.area?.let { a -> PracticeArea(a.center.toLatLng(), a.radiusM, requireNotNull(enumOrNull<PracticeAreaKind>(a.kind)), a.underground) },
            parking = c.parking?.let { p ->
                ParkingSetup(requireNotNull(enumOrNull<ParkingManeuver>(p.maneuver)), requireNotNull(enumOrNull<ParkingSide>(p.side)))
            },
        )
    }.getOrNull()

    private fun LatLng.toPoint() = Point(lat, lon)
    private fun Point.toLatLng() = LatLng(lat, lon)
    private inline fun <reified E : Enum<E>> enumOrNull(name: String): E? = enumValues<E>().firstOrNull { it.name == name }
}
