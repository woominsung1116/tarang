package com.taraang.app.domain.repository

import com.taraang.app.core.AppError
import com.taraang.app.core.AppResult
import com.taraang.app.core.LatLng
import com.taraang.app.domain.model.Course
import com.taraang.app.domain.model.DemoGoal
import com.taraang.app.domain.model.DriveEvent
import com.taraang.app.domain.model.DriveSession
import com.taraang.app.domain.model.DriveEventType
import com.taraang.app.domain.model.DriveSummary
import com.taraang.app.domain.model.FacilityPass
import com.taraang.app.domain.model.FeedbackMessage
import com.taraang.app.domain.model.FeedbackSettings
import com.taraang.app.domain.model.GoalRoute
import com.taraang.app.domain.model.HomeArea
import com.taraang.app.domain.model.PracticePlace
import com.taraang.app.domain.model.LevelProgress
import com.taraang.app.domain.model.PastMistake
import com.taraang.app.domain.model.SegmentFeeling
import com.taraang.app.domain.model.SignalMode
import com.taraang.app.domain.model.Skill
import com.taraang.app.domain.signal.NaviSnapshot
import com.taraang.app.domain.signal.NextTurn
import com.taraang.app.domain.signal.SignalAvailability
import com.taraang.app.domain.signal.VehicleSnapshot
import com.taraang.app.domain.signal.WarningType
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.StateFlow

interface CourseRepository {
    /** 서버 → 캐시 → 번들 순으로 대체한다. 결과의 Course.source로 출처를 알 수 있다. */
    suspend fun recommend(origin: LatLng, level: Int, focus: Set<Skill> = emptySet()): AppResult<List<Course>>

    /** 목표 경로(출발→도착)를 운전 기술 단위로 분해한다(IDEA 3.1). 서버 `/v1/route-skills`. 결과는 저장하지 않아도 되는 계산값. */
    suspend fun analyzeRoute(origin: LatLng, destination: LatLng): AppResult<Map<Skill, Int>>
    /**
     * 목표 경로 → 4단계 편도 코스(ARCHITECTURE.md 4.2 `/v1/goal-course`). 번들 시연 목표 일치 → 서버 → Err 순.
     * 저장하지 않는다(목표 저장이 [com.taraang.app.domain.model.GoalRoute.course]로 함께 저장한다).
     */
    suspend fun goalCourse(origin: LatLng, destination: LatLng): AppResult<Course>
    /** 번들 시연 목표(이름·도착·어려운 지점). 목표 화면 "시연값 채우기"가 쓴다. 번들에 없으면 null. */
    suspend fun demoGoal(): DemoGoal?
    suspend fun get(courseId: String): Course?
    /**
     * 최근 서버 실패 기억을 지운다. 사용자가 "다시 시도"를 눌렀을 때 부르면 다음 [recommend]가 바로 서버를 부른다.
     * 서버 주소를 바꾸면 기억은 저절로 쓰이지 않는다(주소별 기억). 기억이 없는 구현(미리보기·테스트 가짜)은 할 일이 없다.
     */
    fun forgetServerFailure() = Unit
    /** 번들 코스의 출발지. 시연·오프라인 기본값. */
    fun demoOrigin(): LatLng
    /**
     * 번들 시연 코스(부산대)만 준다. 서버를 부르지 않는다. 홈 "부산대 시연 코스 보기"가 쓴다(지금 위치와 무관하게 시연 주행을 보이려고).
     * 출처는 [com.taraang.app.domain.model.CourseSource.DEMO_FAR](내비로 시작하지 않고 시연 모드로만). 단계 고르기 규칙은 [recommend]의 번들 대체와 같다.
     * 번들이 없는 구현(미리보기·테스트 가짜)은 코스 없음.
     */
    suspend fun demoCourses(level: Int): AppResult<List<Course>> = AppResult.Err(AppError.NoCourse("시연 코스 없음"))

    /**
     * [origin] 근처 1단계 연습 장소(ARCHITECTURE.md 4.4 `/v1/practice-places`). 서버 → 근처의 마지막 성공 캐시 순이고 번들은 없다.
     * 실패 기억은 [recommend]와 같은 서버 기억을 쓴다(3장). 장소가 없거나(404) 실패하면 Err이고 홈은 그 묶음만 숨긴다.
     * 장소가 없는 구현(미리보기·테스트 가짜)은 Err.
     */
    suspend fun practicePlaces(origin: LatLng): AppResult<List<PracticePlace>> = AppResult.Err(AppError.NoCourse("연습 장소 없음"))

    /** [practicePlaces]가 마지막으로 준 장소를 id로 찾는다(장소 상세). 모르면 null. */
    suspend fun practicePlace(id: String): PracticePlace? = null
}

/** 내 단지(사용자가 등록한 아파트 단지 하나, Room `home_area`). 앱 안에만 둔다. */
interface HomeAreaRepository {
    val area: Flow<HomeArea?>
    suspend fun save(area: HomeArea): AppResult<Unit>
    suspend fun delete(): AppResult<Unit>

    companion object {
        /** 저장소가 없는 구성(미리보기·테스트): 등록한 단지 없음, 저장은 실패. */
        val NONE = object : HomeAreaRepository {
            override val area: Flow<HomeArea?> = kotlinx.coroutines.flow.flowOf(null)
            override suspend fun save(area: HomeArea): AppResult<Unit> = AppResult.Err(AppError.Storage("내 단지 저장소 없음"))
            override suspend fun delete(): AppResult<Unit> = AppResult.Err(AppError.Storage("내 단지 저장소 없음"))
        }
    }
}

interface GoalRepository {
    val goals: Flow<List<GoalRoute>>
    suspend fun save(goal: GoalRoute): AppResult<Unit>
    suspend fun delete(goalId: String): AppResult<Unit>
}

interface DriveRepository {
    val sessions: Flow<List<DriveSession>>
    suspend fun startSession(courseId: String, mode: SignalMode): AppResult<DriveSession>

    /**
     * 이 코스로 세션을 연다. 스냅샷은 넘긴 코스로 남긴다(장소 연습 세션처럼 코스 저장소에 없는 코스도 복기가 읽게).
     * 기본 구현(시험용 저장소)은 id로 연다.
     */
    suspend fun startSession(course: Course, mode: SignalMode): AppResult<DriveSession> = startSession(course.id, mode)
    suspend fun appendEvent(event: DriveEvent): AppResult<Unit>
    /** 감속 시설 판정 한 건(복기 "시설 앞 감속"). 같은 판정이 다시 와도 한 줄만 남는다. 기록을 남기지 않는 시험용 저장소는 무시한다. */
    suspend fun appendFacilityPass(pass: FacilityPass): AppResult<Unit> = AppResult.Ok(Unit)
    /** 주차 연습 복기 숫자(세션당 한 줄, 다시 쓰면 덮어쓴다). 주행이 끝날 때 컨트롤러가 쓴다. 기록을 남기지 않는 시험용 저장소는 무시한다. */
    suspend fun saveParkingResult(result: com.taraang.app.domain.model.ParkingResult): AppResult<Unit> = AppResult.Ok(Unit)
    /** 끝까지 마치고 신호가 끊기지 않은 주차 연습 수(실차·시연 모두). 처음 몇 번만 하는 안내를 정한다. 모르면 0. */
    suspend fun parkingPracticeCount(): Int = 0
    /** 가장 최근 주차 연습 결과(고르기 창이 "지난번 신호를 못 받았다"를 알린다). 없거나 모르면 null. */
    suspend fun lastParkingResult(): com.taraang.app.domain.model.ParkingResult? = null
    /**
     * [drivenAlongCourseM]: 코스 경로를 따라 실제로 진행한 거리(단계 진행 판정용). 모르면 null.
     * [interrupted]: 정상 종료가 아니다(시작 중 취소·주행 루프 오류). 단계 진행과 "지난 주행" 비교에서 빠진다.
     */
    suspend fun finishSession(sessionId: String, drivenAlongCourseM: Double? = null, interrupted: Boolean = false): AppResult<DriveSession>

    /** [finishSession]에 이 주행의 최고 추정 속도([maxSpeedKmh], 모르면 null)를 함께 적는다. 기록을 남기지 않는 시험용 저장소는 버린다. */
    suspend fun finishSession(sessionId: String, drivenAlongCourseM: Double?, interrupted: Boolean, maxSpeedKmh: Double?): AppResult<DriveSession> =
        finishSession(sessionId, drivenAlongCourseM, interrupted)
    suspend fun saveFeelings(feelings: List<SegmentFeeling>): AppResult<Unit>
    suspend fun summary(sessionId: String): AppResult<DriveSummary>
    /**
     * 그 세션을 시작할 때 남긴 코스 스냅샷. 코스 저장소에 없는 장소 연습 세션(`P-…`)의 이름을 지난 주행 목록이 쓴다.
     * 스냅샷이 없거나(v1 행) 깨졌거나 기록을 남기지 않는 시험용 저장소면 null.
     */
    suspend fun sessionCourse(sessionId: String): Course? = null
    /**
     * 같은 코스·같은 방식([mode], LIVE/REPLAY)의 직전 정상 종료 주행 1회에서 실수한 곳(내 길 지점 예고 입력, ARCHITECTURE.md 5·6장).
     * 변환은 [PastMistake.from]. 지난 주행이 없으면 빈 목록.
     */
    suspend fun lastDriveMistakes(courseId: String, mode: SignalMode): AppResult<List<PastMistake>>
    /** 지난 주행 목록 표시용: 세션 id → 종류별 기록 수. 읽기 전용, 한 번의 조회. 모르는 종류는 빠진다. */
    suspend fun eventCounts(): AppResult<Map<String, Map<DriveEventType, Int>>>
    suspend fun levelProgress(): LevelProgress
    /** 앱 시작 시 끝나지 않은 세션을 "중단됨"으로 닫는다. */
    suspend fun closeInterruptedSessions(): Int
    /** 사용자 요청으로 주행 기록(세션·이벤트·느낌·시설 판정)을 모두 지운다. 목표 경로와 설정은 남긴다. 진행 중인 주행이 있으면 Err. */
    suspend fun deleteAllHistory(): AppResult<Unit>
}

interface SettingsRepository {
    val settings: Flow<FeedbackSettings>
    suspend fun update(transform: (FeedbackSettings) -> FeedbackSettings)
}

/** 화면이 구독하는 진행 중 주행 상태. */
data class LiveDriveState(
    val session: DriveSession? = null,
    val vehicle: VehicleSnapshot = VehicleSnapshot(),
    val navi: NaviSnapshot = NaviSnapshot(),
    val availability: SignalAvailability = SignalAvailability(),
    val estimatedSpeedKmh: Double? = null,
    val lastFeedback: FeedbackMessage? = null,
    val eventCount: Int = 0,
    val finished: Boolean = false,
    /** 주행 중 새로 켜졌고 아직 켜진 경고. 비어 있지 않은 동안 화면은 경고를 보여 준다(ARCHITECTURE.md 5장). */
    val newWarnings: Set<WarningType> = emptySet(),
    /** 코스 선에 한 번이라도 올라왔는가. 아래 두 안내는 올라오면 내린다. */
    val joinedCourse: Boolean = false,
    /** 아직 코스에 오르지 않았고 출발점에서 1km보다 멀면 그 거리. */
    val farFromStartM: Double? = null,
    /** 실차 시작 때 내비가 경로 요청에 답하지 않았다(요청은 갔을 수 있다). */
    val naviUnconfirmed: Boolean = false,
    /** 코스 선을 따라 진행한 거리(주행 지도의 지나온 구간 표시용). 코스 선이 없으면 null. 판정에는 쓰지 않는다. */
    val progressAlongM: Double? = null,
    /** 회전 입력이 코스 선일 때의 다음 회전(화면 화살표·거리). null이면 화면은 내비 [NaviSnapshot.nextTurn]을 쓴다(코스 선 시작이면 주행 루프가 그 값을 비운다). */
    val guidanceTurn: NextTurn? = null,
    /** 화면 제한속도 표지. 판정 엔진이 쓴 값([com.taraang.app.feedback.TickResult.shownSpeedLimit])을 그대로 받는다. */
    val speedLimit: com.taraang.app.domain.model.ShownSpeedLimit? = null,
    /** 장소 연습 세션에서 장소를 벗어난 채다(엔진 [com.taraang.app.feedback.TickResult.outsideArea]). 화면은 종료를 제안한다(종료는 하지 않는다). */
    val outsideArea: Boolean = false,
)

/** 실차 시작 때 내비 단계에서 알게 된 것. 주행 화면 안내에 쓴다. */
data class LiveStart(
    val naviUnconfirmed: Boolean = false,
    /** 경로 요청 직전 내비가 준 현재 위치. 첫 위치 신호가 오기 전 출발점 거리 안내에 쓴다. */
    val positionHint: LatLng? = null,
    /** 길 안내·판정 입력. 기본은 내비에 보내지 않은 시작(코스 선). 코스 상세가 설정을 한 번 읽어 정한다. */
    val guidanceInput: com.taraang.app.domain.model.GuidanceInput = com.taraang.app.domain.model.GuidanceInput.COURSE_LINE,
    /**
     * 내비가 경로 요청에 시작(onRouteStarted/onRoutingCompleted)으로 답했다. 그 콜백은 런처 리스너가 받고 신호 소스는 받지 못하므로,
     * 주행 루프가 경로 상태를 모르는(UNKNOWN) 동안 ACTIVE로 본다(취소·도착 콜백은 신호 소스가 받는다).
     */
    val naviStarted: Boolean = false,
)

/**
 * 주행 세션 오케스트레이션: 신호 소스 시작 → 피드백 엔진 → 이벤트 저장 → 음성 출력.
 * ViewModel은 이것만 호출한다.
 */
interface DriveController {
    val state: StateFlow<LiveDriveState>
    suspend fun start(course: Course, mode: SignalMode, replayAsset: String? = null, liveStart: LiveStart = LiveStart()): AppResult<DriveSession>

    /**
     * 실차 주행을 차량 내비로 넘기기 직전(앱이 아직 앞에 있을 때) 부른다. 주행 유지 장치(포그라운드 서비스)를 미리 켠다.
     * Android 12+는 배경에서 포그라운드 서비스를 시작할 수 없는데, 내비가 앞에 온 뒤에야 [start]가 불리기 때문이다.
     * [start]가 이어지지 않으면 [cancelPreparedStart]로 되돌린다.
     */
    fun prepareLiveStart()

    /** [prepareLiveStart] 뒤 주행을 시작하지 않았을 때 부른다. 주행이 이미 시작됐으면 아무것도 안 한다. */
    fun cancelPreparedStart()
    suspend fun stop(): AppResult<DriveSession?>
    /** [courseId] 코스에서 녹화한 시연 로그 이름. 다른 코스의 로그는 회전 판정·코스 이탈 기록을 틀리게 만든다. */
    suspend fun replayAssets(courseId: String): List<String>
    /** 시연 로그가 있는 코스 id. 홈에서 시연 가능한 코스를 앞에 두고 표시한다. 한 번 읽어 캐시한다. */
    suspend fun demoCourseIds(): Set<String>
}
