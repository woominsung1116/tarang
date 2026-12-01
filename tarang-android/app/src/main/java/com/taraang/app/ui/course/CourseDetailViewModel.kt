package com.taraang.app.ui.course

import kotlinx.coroutines.flow.first
import com.taraang.app.domain.model.hardSpotsOnPath
import com.taraang.app.domain.model.LevelProgress
import com.taraang.app.domain.model.HardSpot
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.taraang.app.core.AppError
import com.taraang.app.core.AppResult
import com.taraang.app.core.getOrNull
import com.taraang.app.core.userMessage
import com.taraang.app.di.AppContainer
import com.taraang.app.domain.model.Course
import com.taraang.app.domain.model.CourseSource
import com.taraang.app.domain.model.Daylight
import com.taraang.app.domain.model.startPoint
import com.taraang.app.domain.model.FeedbackSettings
import com.taraang.app.domain.model.GuidanceInput
import com.taraang.app.domain.model.SignalMode
import com.taraang.app.domain.repository.LiveStart
import com.taraang.app.ui.UiConfig
import com.taraang.app.ui.guard
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.receiveAsFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

enum class StartAction { NAVI, REPLAY }

data class CourseDetailUiState(
    val loading: Boolean = true,
    val course: Course? = null,
    /** 진행 중인 시작 동작. 버튼 로딩 표시와 중복 탭 방지에 쓴다. */
    val starting: StartAction? = null,
    val errorMessage: String? = null,
    /** 실차 연결(내비·차량 신호)이 안 됐을 때 "시연 모드로 보기"를 함께 보여준다(체크리스트 22). */
    val offerReplay: Boolean = false,
    /** 시연 로그가 하나도 없을 때. */
    val replayMissing: Boolean = false,
    /** 시연 로그가 여러 개면 고르게 한다. */
    val replayChoices: List<String> = emptyList(),
    /** 아직 잠긴 단계의 코스. 둘러보기와 시연만 되고 실차 주행(내비 시작)은 막는다. */
    val locked: Boolean = false,
    /** 이 코스에 맞는 시연 기록이 있는지(표시용). 아직 모르거나 읽기에 실패하면 null이고, 그때는 시연 버튼을 그대로 보여 준다. */
    val hasDemoReplay: Boolean? = null,
    /** 4단계(내 길) 코스면 사용자가 찍은 어려운 지점(코스 선 가까운 것만). 지도에 번호 없는 흑연 점으로 그린다. */
    val hardSpots: List<HardSpot> = emptyList(),
    /** 출발 전 점검 한 문장의 내용. 지난 실수 기록을 읽기 전·코스에 기술이 없으면 null. */
    val preDriveTip: PreDriveTip? = null,
    /** 1·2단계 코스를 어두운 시간(출발점 기준 일몰 30분 뒤 ~ 일출 30분 전)에 열었다. 시작 화면에만 한 줄(ARCHITECTURE.md 8장). */
    val night: Boolean = false,
) {
    /** 지금 위치 근처 코스를 못 받아 대신 보여 주는 먼 곳(부산대)의 시연 코스. 내비로 시작해도 의미가 없어 시연만 연다. */
    val demoFar: Boolean get() = course?.source == CourseSource.DEMO_FAR

    /** "내비로 코스 시작"을 보일지. 잠긴 단계와 먼 시연 코스에서는 숨기고 시연 모드를 주 버튼으로 둔다. */
    val naviAvailable: Boolean get() = !locked && !demoFar
}

sealed interface CourseDetailEvent {
    data object DriveStarted : CourseDetailEvent
}

class CourseDetailViewModel(
    private val container: AppContainer,
    private val courseId: String,
    /** replayAssets()는 assets 목록을 읽으므로 메인 밖에서 부른다. 테스트에서 교체한다. */
    private val io: CoroutineDispatcher = Dispatchers.IO,
) : ViewModel() {
    private val _state = MutableStateFlow(CourseDetailUiState())
    val state: StateFlow<CourseDetailUiState> = _state.asStateFlow()

    private val _events = Channel<CourseDetailEvent>(Channel.BUFFERED)
    val events: Flow<CourseDetailEvent> = _events.receiveAsFlow()

    init {
        load()
    }

    fun load() {
        viewModelScope.launch {
            _state.update { it.copy(loading = true) }
            // courseId에는 좌표가 들어 있어 로그에 남기지 않는다(체크리스트 19).
            val course = container.logger.guard(TAG, "course get") { container.courseRepository.get(courseId) }.getOrNull()
            if (course == null) container.logger.w(TAG, "course not found")
            // 진행을 못 읽으면 잠그지 않는다(기록 오류로 주행을 막지 않게).
            val progress = container.logger.guard(TAG, "levelProgress") { container.driveRepository.levelProgress() }.getOrNull()
            val locked = course != null && progress != null && !progress.isUnlocked(course.level)
            // 코스를 먼저 보여 주고, 시연 기록 목록(로그를 다 읽어야 앎)과 내 길 지점은 뒤에 채운다.
            val night = course != null && course.level in NIGHT_NOTICE_LEVELS && Daylight.isDark(course.startPoint, container.clock.nowMs())
            _state.update { it.copy(loading = false, course = course, locked = locked, night = night) }
            if (course == null) return@launch
            if (course.level == LevelProgress.MAX_LEVEL) {
                val spots = container.logger.guard(TAG, "goals read") { container.goalRepository.goals.first() }.getOrNull()
                    ?.firstOrNull()?.hardSpots.orEmpty()
                _state.update { it.copy(hardSpots = course.hardSpotsOnPath(spots)) }
            }
            val hasDemo = container.logger.guard(TAG, "demoCourseIds") { withContext(io) { container.driveController.demoCourseIds() } }
                .getOrNull()?.let { course.id in it }
            _state.update { it.copy(hasDemoReplay = hasDemo) }
            // 지난 실수: 실차 기록을 먼저, 없으면 시연 기록(시연 1회차 → 2회차도 이어지게). 읽기에 실패하면 기술 문장으로.
            val mistakes = listOf(SignalMode.LIVE, SignalMode.REPLAY).firstNotNullOfOrNull { mode ->
                container.logger.guard(TAG, "lastDriveMistakes") { container.driveRepository.lastDriveMistakes(course.id, mode) }
                    .getOrNull()?.getOrNull()?.takeIf { it.isNotEmpty() }
            }.orEmpty()
            _state.update { it.copy(preDriveTip = PreDriveTip.of(mistakes, course)) }
        }
    }

    fun dismissError() = _state.update { it.copy(errorMessage = null, offerReplay = false, replayMissing = false) }

    /**
     * "코스 시작": 실제 차량 신호로 주행을 시작한다. 설정 "차량 내비에도 코스 보내기"([FeedbackSettings.sendCourseToNavi])가
     * 꺼져 있으면(기본) 내비 경로 요청 없이 바로 시작한다: 타랑이 코스 선 기준으로 길 안내와 코칭을 한 목소리로 말한다.
     * 켜져 있으면 내비에 코스를 넘긴 뒤 시작한다. 내비 실패 시 주행을 시작하지 않는다.
     * 내비가 답하지 않은 것(요청은 갔을 수 있음)은 실패가 아니라 안내만 하고 주행을 시작한다.
     */
    fun startWithNavigation() {
        if (!_state.value.naviAvailable) return
        val course = claimStart(StartAction.NAVI) ?: return
        val controller = container.driveController
        // 내비가 앞에 오면 앱은 배경이라 포그라운드 서비스를 켤 수 없다. 넘기기 전에 켠다.
        controller.prepareLiveStart()
        viewModelScope.launch {
            try {
                // 설정을 못 읽으면 기본값(내비에 보내지 않음)으로 간다.
                val sendToNavi = container.logger.guard(TAG, "settings") { container.settingsRepository.settings.first() }
                    .getOrNull()?.sendCourseToNavi ?: FeedbackSettings.SEND_COURSE_TO_NAVI_DEFAULT
                // 시작 방식(길 안내·판정 입력)은 여기서 한 번 정해 주행에 넘긴다(주행 쪽은 이 설정을 다시 읽지 않는다).
                if (!sendToNavi) {
                    startDrive(course, SignalMode.LIVE, null, LiveStart(guidanceInput = GuidanceInput.COURSE_LINE))
                    return@launch
                }
                // 내비 응답 없음·출발점 거리 안내는 주행 화면이 보여 준다(내비가 앞에 있는 동안 토스트는 안 보인다).
                val liveStart = when (val navi = container.navigationLauncher.startCourse(course.destination, course.waypoints, course.title)) {
                    is AppResult.Ok -> LiveStart(positionHint = navi.value.currentPosition, guidanceInput = GuidanceInput.NAVI, naviStarted = true)
                    is AppResult.Err -> {
                        val error = navi.error
                        if (error is AppError.Navigation && error.unconfirmed) {
                            container.logger.w(TAG, "navi unconfirmed: ${error.debugMessage}")
                            // 요청은 갔을 수 있다: 내비 입력으로 두되 경로 상태는 신호 소스가 실제로 받은 값만 믿는다.
                            LiveStart(naviUnconfirmed = true, guidanceInput = GuidanceInput.NAVI)
                        } else {
                            fail(error)
                            return@launch
                        }
                    }
                }
                startDrive(course, SignalMode.LIVE, null, liveStart)
            } finally {
                // 주행이 시작됐으면 아무 일도 안 한다. 실패·취소면 미리 켠 서비스를 내린다.
                controller.cancelPreparedStart()
            }
        }
    }

    /** 로그가 하나면 바로, 여러 개면 고르게 한다. */
    fun startReplay() {
        val course = claimStart(StartAction.REPLAY) ?: return
        viewModelScope.launch {
            val assets = replayAssets(course)
            when {
                assets.isEmpty() -> {
                    container.logger.w(TAG, "no replay assets")
                    _state.update { it.copy(starting = null, replayMissing = true) }
                }
                assets.size == 1 -> startDrive(course, SignalMode.REPLAY, assets.first())
                else -> _state.update { it.copy(starting = null, replayChoices = assets) }
            }
        }
    }

    /** 실차 시작 실패 뒤 "시연 모드로 보기": 첫 시연 로그로 바로 시작한다. */
    fun startFallbackReplay() {
        val course = claimStart(StartAction.REPLAY) ?: return
        viewModelScope.launch {
            val asset = replayAssets(course).firstOrNull()
            if (asset == null) {
                _state.update { it.copy(starting = null, replayMissing = true, offerReplay = false) }
            } else {
                startDrive(course, SignalMode.REPLAY, asset)
            }
        }
    }

    fun dismissReplayChoices() = _state.update { it.copy(replayChoices = emptyList()) }

    fun chooseReplay(asset: String) {
        val course = claimStart(StartAction.REPLAY) ?: return
        _state.update { it.copy(replayChoices = emptyList()) }
        viewModelScope.launch { startDrive(course, SignalMode.REPLAY, asset) }
    }

    /** 시작 중이 아니면 즉시 시작 상태로 바꾸고 코스를 돌려준다. 빠른 두 번 탭의 두 번째는 null. */
    private fun claimStart(action: StartAction): Course? {
        val current = _state.value
        val course = current.course ?: return null
        if (current.starting != null) return null
        _state.update {
            it.copy(starting = action, errorMessage = null, offerReplay = false, replayMissing = false)
        }
        return course
    }

    private suspend fun replayAssets(course: Course): List<String> =
        container.logger.guard(TAG, "replayAssets") {
            withContext(io) { container.driveController.replayAssets(course.id) }
        }.getOrNull().orEmpty().sortedBy { !UiConfig.isPtHighlight(it) } // 발표용 하이라이트가 있으면 맨 위(기본값)

    private suspend fun startDrive(course: Course, mode: SignalMode, asset: String?, liveStart: LiveStart = LiveStart()) {
        when (val result = container.driveController.start(course, mode, asset, liveStart)) {
            is AppResult.Ok -> {
                _state.update { it.copy(starting = null) }
                _events.send(CourseDetailEvent.DriveStarted)
            }
            is AppResult.Err -> fail(result.error)
        }
    }

    private fun fail(error: AppError) {
        container.logger.w(TAG, "start failed: ${error.debugMessage}")
        val carNotReady = error is AppError.Navigation || error is AppError.SignalUnavailable
        _state.update { it.copy(starting = null, errorMessage = error.userMessage(), offerReplay = carNotReady) }
    }

    private companion object {
        const val TAG = "CourseDetailVM"

        /** 시간대 안내를 띄우는 단계(조사 문서 5.3: 처음엔 밝은 낮). 3·4단계는 해질녘·실제 시간대로 넓히는 단계라 띄우지 않는다. */
        val NIGHT_NOTICE_LEVELS = 1..2
    }
}
