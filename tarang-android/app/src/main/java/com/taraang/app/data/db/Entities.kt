package com.taraang.app.data.db

import androidx.room.Entity
import androidx.room.ForeignKey
import androidx.room.Index
import androidx.room.PrimaryKey

/** enum은 이름(String)으로 저장한다. 순서가 바뀌어도 기존 행이 깨지지 않게. */
@Entity(
    tableName = "sessions",
    indices = [Index("courseId"), Index("startedAtMs")],
)
data class SessionEntity(
    @PrimaryKey val id: String,
    val courseId: String,
    /** 단계 진행 계산용. 코스를 나중에 못 찾아도 단계는 남는다. */
    val courseLevel: Int,
    val mode: String,
    val startedAtMs: Long,
    val endedAtMs: Long?,
    val interrupted: Boolean,
    /** v2: 주행 시작 시 코스 전체 스냅샷(JSON). 같은 id의 코스가 나중에 바뀌어도 기록은 원래 코스를 보여 준다. v1 행은 null. */
    val courseJson: String? = null,
    /** v2: 단계 진행 판정용 코스 거리. v1 행은 null. */
    val courseDistanceM: Int? = null,
    /** v2: 코스 경로를 따라 실제로 진행한 거리. 모르면 null. */
    val drivenM: Double? = null,
    /** v5: 이 주행의 최고 추정 속도(km/h, 평활). 장소 연습 복기가 쓴다. v4 이전 행·위치를 못 받은 주행은 null. */
    val maxSpeedKmh: Double? = null,
)

@Entity(
    tableName = "events",
    foreignKeys = [ForeignKey(entity = SessionEntity::class, parentColumns = ["id"], childColumns = ["sessionId"], onDelete = ForeignKey.CASCADE)],
    // 같은 이벤트를 두 번 써도 한 줄만 남게 한다(재시도·중복 호출에 멱등).
    indices = [Index("sessionId"), Index(value = ["sessionId", "type", "timestampMs", "detail"], unique = true)],
)
data class EventEntity(
    @PrimaryKey(autoGenerate = true) val rowId: Long = 0,
    val sessionId: String,
    val type: String,
    val timestampMs: Long,
    val lat: Double?,
    val lon: Double?,
    val maneuverIndex: Int?,
    val detail: String,
)

@Entity(
    tableName = "feelings",
    primaryKeys = ["sessionId", "maneuverIndex"],
    foreignKeys = [ForeignKey(entity = SessionEntity::class, parentColumns = ["id"], childColumns = ["sessionId"], onDelete = ForeignKey.CASCADE)],
)
data class FeelingEntity(
    val sessionId: String,
    val maneuverIndex: Int,
    val feeling: String,
)

/** skills·hardSpots는 구조가 작고 함께만 읽으므로 JSON 문자열로 둔다. */
@Entity(tableName = "goals")
data class GoalEntity(
    @PrimaryKey val id: String,
    val name: String,
    val originLat: Double,
    val originLon: Double,
    val destinationLat: Double,
    val destinationLon: Double,
    val skillsJson: String,
    val hardSpotsJson: String,
    val createdAtMs: Long,
    /** v3: 이 목표 경로로 만든 4단계 코스 스냅샷([CourseSnapshot] JSON). 분석 전·v2 행은 null. 목표 행과 함께 지워진다. */
    val courseJson: String? = null,
)

/**
 * v4: 주행 중 지난 감속 시설과 판정(복기 "시설 앞 감속"). 이벤트(events)와 따로 두어 기존 기록 집계·지난 주행 목록에 섞이지 않게 한다.
 * (세션, 판정 순번)이 유일해 같은 판정을 두 번 써도 한 줄만 남고(재시도·중복 호출에 멱등), 한 틱의 두 판정은 둘 다 남는다.
 * 위치는 복기가 쓰지 않아 저장하지 않는다(개인정보 최소화).
 */
@Entity(
    tableName = "facility_passes",
    foreignKeys = [ForeignKey(entity = SessionEntity::class, parentColumns = ["id"], childColumns = ["sessionId"], onDelete = ForeignKey.CASCADE)],
    indices = [Index("sessionId"), Index(value = ["sessionId", "seq"], unique = true)],
)
data class FacilityPassEntity(
    @PrimaryKey(autoGenerate = true) val rowId: Long = 0,
    val sessionId: String,
    val seq: Int,
    val kind: String,
    val timestampMs: Long,
    val speedKmh: Double,
    val limitKmh: Int,
    val slowed: Boolean,
    val source: String,
)

/**
 * v5: 내 단지(사용자가 등록한 자기 아파트 단지). 한 사람에 하나라 행 id는 늘 [SINGLE_ID]다. 위치는 기기 안에만 있다(서버로 보내지 않는다).
 * 주행 기록이 아니라 설정에 가까워 기록 전체 삭제는 지우지 않는다(목표 경로와 같다).
 */
@Entity(tableName = "home_area")
data class HomeAreaEntity(
    @PrimaryKey val id: Int = SINGLE_ID,
    val centerLat: Double,
    val centerLon: Double,
    val radiusM: Int,
    val createdAtMs: Long,
) {
    companion object {
        const val SINGLE_ID = 1
    }
}

/**
 * v5: 주차 연습 복기 숫자(세션당 한 줄). 이벤트(events)와 따로 두어 지난 주행 집계·복기 지표에 섞이지 않게 한다. 세션을 지우면 함께 지워진다.
 * 위치는 담지 않는다. [durationMs]·[endStraight]는 모르면 null.
 */
@Entity(
    tableName = "parking_results",
    foreignKeys = [ForeignKey(entity = SessionEntity::class, parentColumns = ["id"], childColumns = ["sessionId"], onDelete = ForeignKey.CASCADE)],
)
data class ParkingResultEntity(
    @PrimaryKey val sessionId: String,
    val maneuver: String,
    val side: String,
    val completed: Boolean,
    val shuttles: Int,
    val durationMs: Long?,
    val reverseStops: Int,
    val stoppedSteers: Int,
    val wrongWay: Int,
    val endStraight: Boolean?,
    val signalLost: Boolean = false,
)
