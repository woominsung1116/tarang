package com.taraang.app.data.db

import com.taraang.app.core.LatLng
import com.taraang.app.domain.model.Course
import com.taraang.app.domain.model.CourseSource
import com.taraang.app.domain.model.DriveEvent
import com.taraang.app.domain.model.DriveEventType
import com.taraang.app.domain.model.DriveSession
import com.taraang.app.domain.model.FacilityKind
import com.taraang.app.domain.model.FacilityPass
import com.taraang.app.domain.model.FacilitySource
import com.taraang.app.domain.model.Feeling
import com.taraang.app.domain.model.GoalRoute
import com.taraang.app.domain.model.HardSpot
import com.taraang.app.domain.model.HomeArea
import com.taraang.app.domain.model.ParkingManeuver
import com.taraang.app.domain.model.ParkingResult
import com.taraang.app.domain.model.ParkingSide
import com.taraang.app.domain.model.SegmentFeeling
import com.taraang.app.domain.model.SignalMode
import com.taraang.app.domain.model.Skill
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.builtins.MapSerializer
import kotlinx.serialization.builtins.serializer
import kotlinx.serialization.json.Json

private val json = Json { ignoreUnknownKeys = true }

internal fun SessionEntity.toDomain() = DriveSession(
    id = id,
    courseId = courseId,
    mode = enumValues<SignalMode>().firstOrNull { it.name == mode } ?: SignalMode.LIVE,
    startedAtMs = startedAtMs,
    endedAtMs = endedAtMs,
    interrupted = interrupted,
    drivenM = drivenM,
    courseDistanceM = courseDistanceM,
    maxSpeedKmh = maxSpeedKmh,
)

internal fun DriveEvent.toEntity() = EventEntity(
    sessionId = sessionId,
    type = type.name,
    timestampMs = timestampMs,
    lat = position?.lat,
    lon = position?.lon,
    maneuverIndex = maneuverIndex,
    detail = detail,
)

/** 저장 후 enum이 빠졌으면 그 행은 버린다(앱이 죽지 않게). */
internal fun EventEntity.toDomainOrNull(): DriveEvent? {
    val type = enumValues<DriveEventType>().firstOrNull { it.name == type } ?: return null
    val position = if (lat != null && lon != null) LatLng(lat, lon) else null
    return DriveEvent(sessionId, type, timestampMs, position, maneuverIndex, detail)
}

internal fun FacilityPass.toEntity() = FacilityPassEntity(
    sessionId = sessionId,
    seq = seq,
    kind = kind.name,
    timestampMs = timestampMs,
    speedKmh = speedKmh,
    limitKmh = limitKmh,
    slowed = slowed,
    source = source.name,
)

/** 모르는 종류·출처 이름(다음 버전이 늘린 값)은 버린다. */
internal fun FacilityPassEntity.toDomainOrNull(): FacilityPass? {
    val kind = enumValues<FacilityKind>().firstOrNull { it.name == kind } ?: return null
    val source = enumValues<FacilitySource>().firstOrNull { it.name == source } ?: return null
    return FacilityPass(sessionId, seq, kind, timestampMs, speedKmh, limitKmh, slowed, source)
}

internal fun SegmentFeeling.toEntity() = FeelingEntity(sessionId, maneuverIndex, feeling.name)

internal fun FeelingEntity.toDomainOrNull(): SegmentFeeling? =
    enumValues<Feeling>().firstOrNull { it.name == feeling }?.let { SegmentFeeling(sessionId, maneuverIndex, it) }

@Serializable
private data class HardSpotJson(val id: String, val lat: Double, val lon: Double, val label: String)

private val skillsSerializer = MapSerializer(String.serializer(), Int.serializer())
private val hardSpotsSerializer = ListSerializer(HardSpotJson.serializer())

internal fun GoalRoute.toEntity() = GoalEntity(
    id = id,
    name = name,
    originLat = origin.lat,
    originLon = origin.lon,
    destinationLat = destination.lat,
    destinationLon = destination.lon,
    skillsJson = json.encodeToString(skillsSerializer, skills.mapKeys { it.key.name }),
    hardSpotsJson = json.encodeToString(hardSpotsSerializer, hardSpots.map { HardSpotJson(it.id, it.position.lat, it.position.lon, it.label) }),
    createdAtMs = createdAtMs,
    courseJson = course?.let { CourseSnapshot.encode(it.asGoalCourse()) },
)

/**
 * 목표에 저장된 4단계 코스(사용자가 저장한 "내 길")의 출처. 서버를 못 받아 대신 보여 주는 코스(CACHE·BUNDLED·DEMO_FAR)가 아니므로
 * 화면이 "저장된 코스"·서버 미연결 안내를 붙이지 않게 [CourseSource.SERVER]로 둔다. 시연 번들에서 만든 코스도 저장하면 같다.
 * 저장·읽기·코스 저장소 조회가 모두 이 함수 하나를 거친다(이미 BUNDLED로 저장된 옛 행도 읽을 때 맞춘다).
 */
internal fun Course.asGoalCourse(): Course = copy(source = CourseSource.SERVER)

internal fun GoalEntity.toDomain(): GoalRoute {
    val skills = runCatching { json.decodeFromString(skillsSerializer, skillsJson) }.getOrDefault(emptyMap())
        .mapNotNull { (k, v) -> enumValues<Skill>().firstOrNull { it.name == k }?.let { it to v } }
        .toMap()
    val spots = runCatching { json.decodeFromString(hardSpotsSerializer, hardSpotsJson) }.getOrDefault(emptyList())
        .map { HardSpot(it.id, LatLng(it.lat, it.lon), it.label) }
    // 깨진 코스 스냅샷은 null("코스 필요")로 읽어 다시 분석하게 한다.
    val course = courseJson?.let(CourseSnapshot::decode)?.asGoalCourse()
    return GoalRoute(id, name, LatLng(originLat, originLon), LatLng(destinationLat, destinationLon), skills, spots, createdAtMs, course)
}

internal fun HomeAreaEntity.toDomain() = HomeArea(LatLng(centerLat, centerLon), radiusM, createdAtMs)

internal fun HomeArea.toEntity() = HomeAreaEntity(centerLat = center.lat, centerLon = center.lon, radiusM = radiusM, createdAtMs = createdAtMs)

internal fun ParkingResult.toEntity() = ParkingResultEntity(
    sessionId, maneuver.name, side.name, completed, shuttles, durationMs, reverseStops, stoppedSteers, wrongWay, endStraight, signalLost,
)

/** 모르는 종류·방향 이름(다음 버전)은 버린다. */
internal fun ParkingResultEntity.toDomainOrNull(): ParkingResult? {
    val m = enumValues<ParkingManeuver>().firstOrNull { it.name == maneuver } ?: return null
    val s = enumValues<ParkingSide>().firstOrNull { it.name == side } ?: return null
    return ParkingResult(sessionId, m, s, completed, shuttles, durationMs, reverseStops, stoppedSteers, wrongWay, endStraight, signalLost)
}
