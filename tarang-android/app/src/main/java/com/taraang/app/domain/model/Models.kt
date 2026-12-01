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
    /** 구간별 제한속도(4.1 `speedLimits`, 선택). 진행 거리 오름차순·겹침 없음으로 검증된 것만. 모르는 구간은 빠져 있다. */
    val speedLimits: List<SpeedLimitSpan> = emptyList(),
    /** 코스가 지나는 감속 시설(4.1 `facilities`, 선택). 진행 거리 오름차순. 목록에 없다고 시설이 없는 것은 아니다. */
    val facilities: List<Facility> = emptyList(),
    /** 장소 연습 세션의 장소(연습 장소·내 단지). 있으면 경로·회전 없이 그 안에서 연습한다(ARCHITECTURE.md 5장). 보통 코스는 null. */
    val area: PracticeArea? = null,
    /** 주차 연습(장소 연습 세션 위). 있으면 엔진이 주차 단계 안내를 한다(5장 "주차 연습"). 보통 코스·장소 연습은 null. */
    val parking: ParkingSetup? = null,
)

/**
 * 복기의 "시설 앞 감속" 대상(ARCHITECTURE.md 5장). [label]은 복기 문장에 그대로 들어간다.
 * 고원식 횡단보도는 신호 없는 횡단보도 중 서버가 `raised`로 표시한 것이다(차량 내비는 과속방지턱으로 알릴 수 있다).
 */
enum class FacilityKind(val label: String) {
    SPEED_BUMP("과속방지턱"),
    RAISED_CROSSING("고원식 횡단보도"),
    UNSIGNALIZED_CROSSING("신호 없는 횡단보도"),
}

/** 코스 위 시설 한 곳. [alongM]은 코스 출발점부터의 진행 거리(같은 시설을 두 번 지나면 두 항목). */
data class Facility(val kind: FacilityKind, val position: LatLng, val alongM: Double)

/** 시설 위치를 안 출처. 같은 시설이 둘 다에 있으면 [NAVI]가 먼저다. */
enum class FacilitySource { NAVI, COURSE }

/**
 * 시설 하나를 지난 기록(Room `facility_passes`). [seq]는 이 주행에서의 판정 순번(0부터, 같은 틱의 두 판정을 가른다).
 * [speedKmh]는 시설 앞뒤 판정 구간에서 잰 추정 속도의 최고값, [limitKmh]는 판정에 쓴 기준(FeedbackConfig), [slowed]는 [speedKmh] ≤ [limitKmh].
 * 보행자 유무는 모르므로 감속 여부만 담는다. 위치는 복기가 쓰지 않아 담지 않는다(개인정보 최소화).
 */
data class FacilityPass(
    val sessionId: String,
    val seq: Int,
    val kind: FacilityKind,
    val timestampMs: Long,
    val speedKmh: Double,
    val limitKmh: Int,
    val slowed: Boolean,
    val source: FacilitySource,
)

/**
 * 코스 구간 제한속도의 근거(4.1). 쓰임(ARCHITECTURE.md 5장): 내비 제한속도가 있으면 그것이 먼저이고, 없을 때
 * [OBSERVED]만 과속 판정·기록, [ZONE_ESTIMATED]는 보호구역 안내 문장만(기록 없음), [ESTIMATED]는 화면 표지만. 모르는 값은 [ESTIMATED].
 */
enum class SpeedLimitSource { OBSERVED, ESTIMATED, ZONE_ESTIMATED }

/** 코스 출발점부터 [fromM]~[toM](m, 끝 제외) 구간의 제한속도. */
data class SpeedLimitSpan(val fromM: Double, val toM: Double, val kmh: Int, val source: SpeedLimitSource)

/** 진행 거리 [progressM]이 든 구간. 모르면 null. */
fun List<SpeedLimitSpan>.at(progressM: Double?): SpeedLimitSpan? =
    progressM?.let { p -> firstOrNull { p >= it.fromM && p < it.toM } }

/** 주행 화면 제한속도 표지: 판정 엔진이 쓴 값(내비 값 우선, 없으면 코스 구간 값)과 그 값이 어림값인지(옅게 그린다). */
data class ShownSpeedLimit(val kmh: Int, val estimated: Boolean)

/**
 * 주행 시작 방식이 정한 길 안내·회전 판정 입력(ARCHITECTURE.md 5장). 설정 "차량 내비에도 코스 보내기"를 코스 시작 때 한 번 읽어 정한다.
 * - [COURSE_LINE]: 내비에 코스를 보내지 않았다. 차량 내비에 다른 경로가 살아 있어도 그 회전(TBT)·경로 상태는 이 코스가 아니라 쓰지 않는다
 *   (길 안내·판정은 코스 선, 주행은 코스 끝에서 끝난다). 제한속도는 지금 도로 값이라 쓰고, 주의 지점은 지금 구역 안(남은 거리 0 이하)만 쓴다.
 * - [NAVI]: 코스를 내비에 넘겼다(시연 재생 로그도 이것). 내비 TBT가 1순위이고 내비 경로 도착·취소로 주행이 끝난다.
 */
enum class GuidanceInput { COURSE_LINE, NAVI }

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

/**
 * 코스의 실제 출발점: 코스 선의 첫 점. 선이 없으면 요청 좌표([Course.origin]).
 * 구성 코스는 요청 좌표에서 최대 1km 떨어진 곳에서 시작하므로 origin으로 재면 틀린다.
 */
val Course.startPoint: LatLng get() = path.firstOrNull() ?: origin

/** 출발점에서 [minM]보다 멀면 그 거리, 아니면(위치 모름 포함) null. */
fun Course.farFromStartM(position: LatLng?, minM: Double = FAR_FROM_START_M): Double? =
    position?.let { Geo.distanceM(startPoint, it) }?.takeIf { it > minM }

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
    /** v5: 이 주행의 최고 추정 속도(평활, km/h). 장소 연습 복기가 쓴다. 모르면 null(v4 이전 행·위치 없음). */
    val maxSpeedKmh: Double? = null,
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
    /** 장소 연습 세션의 권장 상한 초과. 법정 제한속도가 아니라 코칭 가설값이라 [SPEEDING]과 나눈다. */
    PLACE_SPEEDING("권장 속도 초과"),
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
    /** 이번 주행에서 지난 감속 시설과 판정(시설 앞 감속 코칭). 옛 행·시설을 모르는 주행은 빈 목록. */
    val facilityPasses: List<FacilityPass> = emptyList(),
    /** 주차 연습 복기 숫자. 주차 연습이 아니거나 기록이 없으면 null. */
    val parking: ParkingResult? = null,
) {
    /** 코스 일부만 달린 주행인지. 규칙은 [DriveSession.isPartial] 한 곳. */
    val partial: Boolean
        get() = session.isPartial()
}

data class FeedbackSettings(
    val enabled: Map<FeedbackType, Boolean> = FeedbackType.entries.associateWith { it.defaultEnabled },
    val voiceEnabled: Boolean = true,
    val courseServerUrl: String = DEFAULT_SERVER_URL,
    /**
     * 길 안내 음성: 내비가 준 다음 회전(없으면 코스 회전 지점)을 타랑 목소리로 코칭과 함께 말한다(ARCHITECTURE.md 5장 "길 안내").
     * 차량 내비 음성을 SDK로 끌 수 없어 켤 때 내비 안내 음량을 꺼 달라고 안내한다. 끄면 예전처럼 코칭만 말한다.
     * 기본은 켬([GUIDANCE_VOICE_DEFAULT]). 시연 재생 기대 결과도 켠 상태로 만든다.
     */
    val guidanceVoice: Boolean = GUIDANCE_VOICE_DEFAULT,
    /**
     * "차량 내비에도 코스 보내기". 끄면(기본) "코스 시작"이 내비 경로 요청 없이 바로 주행을 시작하고, 타랑이 코스 선 기준으로
     * 길 안내와 코칭을 한 목소리로 말한다(겹칠 내비 음성이 없다). 켜면 코스를 차량 내비에 넘기고 내비 TBT를 읽는다(내비 안내 음량은 꺼 달라고 안내).
     */
    val sendCourseToNavi: Boolean = SEND_COURSE_TO_NAVI_DEFAULT,
) {
    fun isEnabled(type: FeedbackType): Boolean = !type.userToggleable || (enabled[type] ?: type.defaultEnabled)

    companion object {
        /** 빌드의 기본 코스 서버 주소. 값은 app/build.gradle.kts 한 곳에서 정한다(BuildConfig). */
        val DEFAULT_SERVER_URL: String get() = BuildConfig.COURSE_SERVER_URL

        /** 길 안내 음성 기본값(켬). 시연 재생 기대 파일(assets/replay의 X.expected.json)이 이 값으로 만들어진다. */
        const val GUIDANCE_VOICE_DEFAULT = true

        /** 차량 내비에도 코스 보내기 기본값(끔: 타랑만 안내한다). */
        const val SEND_COURSE_TO_NAVI_DEFAULT = false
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

    /**
     * 길 안내(설정 "길 안내 음성", [FeedbackSettings.guidanceVoice]). 코칭과 별개 계열이라 주행당 상한·최소 간격·쿨다운에 들지 않는다.
     * 회전 임박 안내는 새 경고 다음으로 우선하고 말하는 중인 코칭 문장을 끊는다.
     */
    TURN_GUIDANCE(2, "길 안내(회전 임박)", false),

    /** 먼 예고·직진·도착·코스 이탈·출발점 안내. 가장 낮은 우선순위로, 말하는 중이면 기다린다. */
    ROUTE_GUIDANCE(7, "길 안내", false),

    /**
     * 주차 연습 안내(단계 문장·후진 핸들 교정·바퀴 정렬, ARCHITECTURE.md 5장 "주차 연습"). 길 안내 계열이라 코칭 상한·간격에 들지 않고,
     * 말하는 중이면 기다린다. 규칙이 정지 순간·교정 조건에서만 내고 단계마다 횟수를 묶는다.
     */
    PARKING_GUIDANCE(2, "주차 안내", false),
    ;

    /** 길 안내 계열(코칭 발화 제한 밖). */
    val isGuidance: Boolean get() = this == TURN_GUIDANCE || this == ROUTE_GUIDANCE || this == PARKING_GUIDANCE
}

data class FeedbackMessage(val type: FeedbackType, val text: String, val timestampMs: Long)
