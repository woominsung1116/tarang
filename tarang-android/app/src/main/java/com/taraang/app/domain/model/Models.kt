package com.taraang.app.domain.model

import com.taraang.app.BuildConfig
import com.taraang.app.core.Geo
import com.taraang.app.core.LatLng

/** 코스와 목표 경로를 구성하는 운전 기술. 코스 JSON의 skill 값과 이름이 같다. */
enum class Skill(val label: String) {
    RIGHT_TURN("우회전"),
    LEFT_TURN_SIGNALIZED("신호 좌회전"),
    LEFT_TURN_UNKNOWN("좌회전(신호 미확인)"),
    U_TURN("유턴"),
    ROUNDABOUT("회전교차로"),
    MERGE("합류"),
    SCHOOL_ZONE("어린이보호구역"),
    UNDERGROUND_PARKING("지하주차장 진입"),
}

/** 데이터 근거 수준. UNKNOWN은 어려운 쪽으로 간주한다. */
enum class DataConfidence { VERIFIED, ESTIMATED, UNKNOWN }

/**
 * 코스 출처. [BUNDLED]는 요청 출발지 근처의 번들(시연 출발지에서 고르면 늘 이것), [DEMO_FAR]는 서버·근처 캐시가 없어 대신 보여 주는
 * 먼 곳의 시연 번들(부산대) 또는 홈 "부산대 시연 코스 보기"로 고른 시연 번들. 홈은 앞의 경우에만 "지금 위치 근처 코스를 받지 못해
 * 시연 코스를 보여 준다"고 말한다. 코스 상세는 둘 다 내비 대신 시연 모드로만 시작한다.
 */
enum class CourseSource { SERVER, CACHE, BUNDLED, DEMO_FAR }

data class Maneuver(
    val index: Int,
    val skill: Skill,
    val street: String,
    val position: LatLng,
    val distanceFromStartM: Double,
    val confidence: DataConfidence,
)

data class Course(
    val id: String,
    val level: Int,
    val title: String,
    val distanceM: Int,
    val origin: LatLng,
    val path: List<LatLng>,
    val waypoints: List<LatLng>,
    val maneuvers: List<Maneuver>,
    val skillCounts: Map<Skill, Int>,
    val warnings: List<String>,
    val source: CourseSource,
    /** 내비 목적지. 순환 코스는 출발지(기본값), 4단계 목표 코스는 도착지(ARCHITECTURE.md 4.1). */
    val destination: LatLng = origin,
    /** 이 코스를 준 응답의 사용자 안내(4.1 `dataNotes`). 서버 문구 그대로, 검증된 개수·길이 안. 옛 응답은 출처 표기도 섞여 있다. */
    val dataNotes: List<String> = emptyList(),
    /** 이 코스를 준 응답의 데이터 출처 표기(4.1 `attributions`, 맨 끝은 OSM). 옛 응답은 빈 목록. */
    val attributions: List<String> = emptyList(),
)

/** 내 길 지점 예고(4단계 기억)를 쓰는 코스. P0은 4단계만이라 1~3단계 연습 코스와 리허설한 시연은 그대로다(ARCHITECTURE.md 5장). */
fun Course.usesCourseMemory(): Boolean = level == LevelProgress.MAX_LEVEL

/** 사용자 지점·지난 실수를 코스 선에 붙이는 거리. 선에서 이보다 먼 지점은 이 코스의 지점이 아니다. */
const val KNOWN_SPOT_ON_PATH_M = 40.0

/**
 * 시연 주행 기록이 있는 코스를 앞으로 옮긴다(각 묶음 안의 추천 순서는 유지). 서버 없는 배포판에서는 번들 코스 일부에만
 * 기록이 있어, 첫 코스를 눌렀는데 "시연 기록 없음"이 뜨지 않게 한다.
 */
/** 지금 위치가 코스 출발점에서 이보다 멀면 출발 전에 알린다(주행은 막지 않는다). */
const val FAR_FROM_START_M = 1_000.0

/** 출발점에서 [FAR_FROM_START_M]보다 멀면 그 거리, 아니면(위치 모름 포함) null. */
fun Course.farFromStartM(position: LatLng?): Double? =
    position?.let { Geo.distanceM(origin, it) }?.takeIf { it > FAR_FROM_START_M }

fun List<Course>.demoReplayFirst(demoCourseIds: Set<String>): List<Course> = sortedBy { it.id !in demoCourseIds }

data class HardSpot(val id: String, val position: LatLng, val label: String)

/** 사용자가 결국 혼자 다니고 싶은 생활 경로. */
data class GoalRoute(
    val id: String,
    val name: String,
    val origin: LatLng,
    val destination: LatLng,
    val skills: Map<Skill, Int>,
    val hardSpots: List<HardSpot>,
    val createdAtMs: Long,
    /** 이 경로를 분석해 만든 4단계 편도 코스. 없으면 "코스 필요"(ARCHITECTURE.md 6장). */
    val course: Course? = null,
)

/** 홈 4단계(내 길) 탭 상태. 규칙은 [stage] 한 곳. */
sealed interface GoalStage {
    data object NoGoal : GoalStage
    data class NeedsCourse(val goal: GoalRoute) : GoalStage
    data class Ready(val goal: GoalRoute, val course: Course) : GoalStage
}

fun GoalRoute?.stage(): GoalStage {
    val goal = this ?: return GoalStage.NoGoal
    val course = goal.course ?: return GoalStage.NeedsCourse(goal)
    return GoalStage.Ready(goal, course)
}

/** 시연 목표(번들 `courses/demo_goal.json`의 `demoGoal`). 목표 화면 "시연값 채우기"가 쓴다. 출발지는 [com.taraang.app.domain.repository.CourseRepository.demoOrigin]. */
data class DemoGoal(val name: String, val destination: LatLng, val hardSpots: List<HardSpot>)

enum class PastMistakeKind { SIGNAL_MISSED, HARD_BRAKE, FELT_MISTAKE, FELT_TENSE }

/** 지난 주행에서 실수한 곳. 위치([position])나 회전 지점 번호([maneuverIndex]) 중 하나는 있다. */
data class PastMistake(val kind: PastMistakeKind, val position: LatLng?, val maneuverIndex: Int?) {
    companion object {
        /**
         * 저장소·시연 테스트·시뮬레이터가 같이 쓰는 변환(단일 출처, ARCHITECTURE.md 5장). 대상 종류가 아니거나
         * 위치도 회전 지점 번호(0 이상)도 없어 코스 위에 놓을 수 없으면 null.
         */
        fun from(event: DriveEvent): PastMistake? {
            val kind = when (event.type) {
                DriveEventType.TURN_SIGNAL_MISSED -> PastMistakeKind.SIGNAL_MISSED
                DriveEventType.HARD_BRAKE -> PastMistakeKind.HARD_BRAKE
                else -> return null
            }
            val index = event.maneuverIndex?.takeIf { it >= 0 }
            if (event.position == null && index == null) return null
            return PastMistake(kind, event.position, index)
        }

        /** 느낌은 위치가 없어 회전 지점 번호로만 놓는다. `OK`나 음수 번호는 null. */
        fun from(feeling: SegmentFeeling): PastMistake? {
            val kind = when (feeling.feeling) {
                Feeling.MISTAKE -> PastMistakeKind.FELT_MISTAKE
                Feeling.TENSE -> PastMistakeKind.FELT_TENSE
                Feeling.OK -> return null
            }
            if (feeling.maneuverIndex < 0) return null
            return PastMistake(kind, null, feeling.maneuverIndex)
        }
    }
}

/** 주행 시작 때 엔진에 넣는 "이 코스에 대해 앱이 아는 것". 내 길 지점 예고의 입력(ARCHITECTURE.md 5장). */
data class CourseMemory(val hardSpots: List<HardSpot>, val lastMistakes: List<PastMistake>) {
    companion object {
        val EMPTY = CourseMemory(emptyList(), emptyList())
    }
}

/** 단계 1..4. IDEA 3.2. */
data class LevelProgress(val currentLevel: Int, val completedCoursesAtLevel: Int, val requiredToAdvance: Int) {
    val canAdvance: Boolean get() = currentLevel < MAX_LEVEL && completedCoursesAtLevel >= requiredToAdvance

    /**
     * 실차로 달릴 수 있는 단계: 지금 단계까지, 그리고 올라갈 준비가 됐으면 바로 다음 단계.
     * 잠긴 단계도 코스를 둘러보고 시연(리플레이)은 할 수 있다. 실차 주행만 막는다(ARCHITECTURE.md 6장).
     */
    fun isUnlocked(level: Int): Boolean = level <= currentLevel || (canAdvance && level == currentLevel + 1)

    companion object {
        const val MAX_LEVEL = 4

        /** 코스 거리의 이 비율 이상 진행해야 "끝낸 주행"이다. 단계 진행과 복기의 "일부만 주행" 표시가 같이 쓴다. */
        const val MIN_DRIVEN_RATIO = 0.7
    }
}

enum class SignalMode { LIVE, REPLAY }

data class DriveSession(
    val id: String,
    val courseId: String,
    val mode: SignalMode,
    val startedAtMs: Long,
    val endedAtMs: Long?,
    val interrupted: Boolean,
    /** 코스 선을 따라 진행한 거리. 모르면 null(v1 행·진행 중). */
    val drivenM: Double? = null,
    /** 주행 시작 때 세션에 적은 코스 거리(sessions.courseDistanceM). 단계 진행 SQL과 같은 값. 모르면 null(v1 행). */
    val courseDistanceM: Int? = null,
) {
    /**
     * 코스를 다 돌지 않고 끝난 주행(직접 종료·내비 경로 취소 등). 정상 종료했고 진행 거리를 아는데 코스 거리([courseDistanceM])의
     * [LevelProgress.MIN_DRIVEN_RATIO]에 못 미치면 true. 진행 거리나 코스 거리를 모르면 판단하지 않는다(false).
     * 코스 거리는 세션 행의 값만 쓴다. 단계 진행 SQL(`SessionQueries`)과 화면(복기·지난 주행)이 같은 주행을 같게 판정하게 한다.
     */
    fun isPartial(): Boolean {
        val driven = drivenM ?: return false
        val distance = courseDistanceM?.takeIf { it > 0 } ?: return false
        return endedAtMs != null && !interrupted && driven < LevelProgress.MIN_DRIVEN_RATIO * distance
    }
}

enum class DriveEventType(val label: String) {
    TURN_SIGNAL_OK("회전 전 방향지시등"),
    TURN_SIGNAL_MISSED("방향지시등 미사용"),
    SPEEDING("제한속도 초과"),
    SCHOOL_ZONE_SPEEDING("어린이보호구역 속도 초과"),
    HARD_BRAKE("급제동"),
    NEW_WARNING("새 차량 경고"),
    OFF_COURSE("코스 이탈"),
}

data class DriveEvent(
    val sessionId: String,
    val type: DriveEventType,
    val timestampMs: Long,
    val position: LatLng?,
    val maneuverIndex: Int?,
    val detail: String,
)

enum class Feeling(val label: String) { OK("괜찮았음"), TENSE("긴장됨"), MISTAKE("실수함") }

data class SegmentFeeling(val sessionId: String, val maneuverIndex: Int, val feeling: Feeling)

/** 주행 1회 요약. 같은 코스의 이전 주행과 비교한다(IDEA 3.5). */
data class DriveSummary(
    val session: DriveSession,
    val course: Course?,
    val events: List<DriveEvent>,
    val feelings: List<SegmentFeeling>,
    val turnSignalOk: Int,
    val turnSignalTotal: Int,
    val previous: DriveSummary?,
) {
    /** 코스 일부만 달린 주행인지. 규칙은 [DriveSession.isPartial] 한 곳. */
    val partial: Boolean
        get() = session.isPartial()
}

data class FeedbackSettings(
    val enabled: Map<FeedbackType, Boolean> = FeedbackType.entries.associateWith { it.defaultEnabled },
    val voiceEnabled: Boolean = true,
    val courseServerUrl: String = DEFAULT_SERVER_URL,
) {
    fun isEnabled(type: FeedbackType): Boolean = !type.userToggleable || (enabled[type] ?: type.defaultEnabled)

    companion object {
        /** 빌드의 기본 코스 서버 주소. 값은 app/build.gradle.kts 한 곳에서 정한다(BuildConfig). */
        val DEFAULT_SERVER_URL: String get() = BuildConfig.COURSE_SERVER_URL
    }
}

/**
 * 주행 중 피드백 종류. priority가 낮을수록 우선. ARCHITECTURE.md 5장.
 * [defaultEnabled]: 사용자가 고르기 전 기본값. 보호구역 진입 예고는 차량 내비가 이미 안내해 겹치지 않게 기본으로 끈다.
 */
enum class FeedbackType(val priority: Int, val label: String, val userToggleable: Boolean, val defaultEnabled: Boolean = true) {
    NEW_WARNING(1, "새 차량 경고", false),
    SCHOOL_ZONE_AHEAD(2, "어린이보호구역 예고", true, defaultEnabled = false),
    SCHOOL_ZONE_SPEED(2, "어린이보호구역 속도", true),
    SPEED_LIMIT_SUSTAINED(3, "제한속도 초과", true),
    TURN_SIGNAL_MISSING(4, "회전 전 방향지시등", true),
    /** SKILL_PREVIEW와 같은 우선순위. 같은 우선순위에서는 앞선 후보가 이기므로 규칙 목록에서도 앞에 둔다. */
    KNOWN_SPOT_PREVIEW(5, "내 길 지점 예고", true),
    SKILL_PREVIEW(5, "연습 기술 예고", true),
    HARD_BRAKE_REPEAT(6, "급제동 반복", true),
}

data class FeedbackMessage(val type: FeedbackType, val text: String, val timestampMs: Long)
