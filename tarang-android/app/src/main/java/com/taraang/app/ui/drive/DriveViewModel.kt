package com.taraang.app.ui.drive


import androidx.compose.runtime.Immutable
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.taraang.app.core.AppResult
import com.taraang.app.core.userMessage
import com.taraang.app.di.AppContainer
import com.taraang.app.ui.guard
import com.taraang.app.domain.model.VoiceOutput
import com.taraang.app.domain.model.Course
import com.taraang.app.core.getOrNull
import com.taraang.app.core.LatLng
import com.taraang.app.domain.model.FeedbackType
import com.taraang.app.domain.model.PRACTICE_COURSE_ID_PREFIX
import com.taraang.app.domain.repository.LiveDriveState
import com.taraang.app.domain.signal.SignalKey
import com.taraang.app.domain.signal.SignalStatus
import com.taraang.app.domain.signal.NextTurn
import com.taraang.app.domain.signal.TurnKind
import com.taraang.app.domain.signal.TurnSignalState
import com.taraang.app.ui.UiConfig
import kotlinx.coroutines.Job
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.filter
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.receiveAsFlow
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlin.math.roundToInt

/** 신호 하나의 화면 표시. AVAILABLE이 아니면(UNKNOWN 포함) 모두 UNAVAILABLE이다. */
enum class SignalDisplay { ACTIVE, IDLE, UNAVAILABLE }

/**
 * 주행 화면이 그리는 전부. 틱마다 바뀌는 원시 값(위치, 정밀 거리)은 담지 않아서
 * 보이는 값이 같으면 재구성이 일어나지 않는다(체크리스트 21).
 */
@Immutable
data class DriveUiState(
    val hasSession: Boolean = false,
    val ending: Boolean = false,
    val errorMessage: String? = null,
    /** 지금 크게 보여줄 문장. 새 경고가 켜져 있으면 경고 문장, 아니면 최근 피드백. null이면 기본 문장. */
    val message: String? = null,
    /** [message]가 차량 경고 문장인가(빨강 + 경고 아이콘으로 그린다). */
    val messageIsWarning: Boolean = false,
    /** 메시지 자리가 비었을 때 보여 줄 출발 안내. 코스에 오르면 null. */
    val startNotice: StartNotice? = null,
    /** 내비가 준 다음 안내 종류(가까운지와 무관). 화면은 [bigTurnKind]·[thenTurnKind]로 그린다. */
    val turnKind: TurnKind? = null,
    /** [UiConfig.TURN_DISTANCE_STEP_M] 단위로 반올림한 거리. 잘못된 값이면 null. */
    val turnDistanceM: Int? = null,
    /** 다음 회전이 [UiConfig.TURN_ARROW_NEAR_M] 안에 들어왔는지. 한 번 들어오면 그 회전을 지날 때까지 유지([TurnNearLatch]). */
    val turnNear: Boolean = false,
    val speedLimitKmh: Int? = null,
    /** 표지 숫자가 내비·관측값이 아니라 코스의 어림값(estimated·zone_estimated)이다. 화면은 표지를 옅게 그린다(문구 없음). */
    val speedLimitEstimated: Boolean = false,
    val turnSignal: TurnSignalState? = null,
    val turnSignalDisplay: SignalDisplay = SignalDisplay.UNAVAILABLE,
    val brakeDisplay: SignalDisplay = SignalDisplay.UNAVAILABLE,
    val warningDisplay: SignalDisplay = SignalDisplay.UNAVAILABLE,
    /** 장소 연습 세션(연습 장소·내 단지). 회전 안내 칸을 두지 않는다. */
    val placeSession: Boolean = false,
) {
    val anyUnavailable: Boolean
        get() = listOf(turnSignalDisplay, brakeDisplay, warningDisplay).any { it == SignalDisplay.UNAVAILABLE }

    /**
     * 큰 화살표. 회전이 멀면 직진(지금 할 일), 가까우면 그 회전. 직진·모르는 안내는 그대로. 거리 숫자는 늘 다음 안내까지.
     */
    val bigTurnKind: TurnKind?
        get() = when {
            turnKind == null -> null
            turnNear || turnKind in KEEP_AS_IS -> turnKind
            else -> TurnKind.STRAIGHT
        }

    /** 큰 화살표가 직진일 때 작은 줄로 알릴 그다음 안내("그다음 우회전"). 없으면 null. */
    val thenTurnKind: TurnKind? get() = turnKind?.takeIf { !turnNear && it !in KEEP_AS_IS }

    private companion object {
        val KEEP_AS_IS = setOf(TurnKind.STRAIGHT, TurnKind.OTHER)
    }
}

/**
 * "다음 회전이 가까운가"를 회전 하나 동안 붙잡는다. 기준 거리 근처에서 화살표가 깜빡이지 않게, 한 번 가까워지면
 * 그 회전을 지날 때까지(종류가 바뀌거나 거리가 [NEW_TURN_JUMP_M]보다 늘면 다음 회전) 가깝다고 본다. 화면 표시 전용(판정에 쓰지 않음).
 */
internal class TurnNearLatch(private val nearM: Double = UiConfig.TURN_ARROW_NEAR_M) {
    private var kind: TurnKind? = null
    private var lastM: Double? = null
    private var near = false

    fun update(turn: NextTurn?): Boolean {
        val m = turn?.distanceM?.takeIf { it.isFinite() && it >= 0 }
        if (turn == null || m == null) {
            kind = null; lastM = null; near = false
            return false
        }
        val previous = lastM
        if (turn.kind != kind || previous != null && m > previous + NEW_TURN_JUMP_M) near = false
        kind = turn.kind
        lastM = m
        if (m <= nearM) near = true
        return near
    }

    private companion object {
        /** 같은 회전으로 보는 거리 흔들림 한도. 엔진의 새 회전 판정(25m)과 같다. */
        const val NEW_TURN_JUMP_M = 25.0
    }
}

/** 코스에 오르기 전 출발 안내. 경고·피드백보다 낮고 기본 문장보다 높다. */
sealed interface StartNotice {
    /** [distanceM]: 100m 단위로 반올림(틱마다 화면이 다시 그려지지 않게). */
    data class FarFromStart(val distanceM: Int) : StartNotice
    data object NaviUnconfirmed : StartNotice

    /** 장소 연습 세션에서 장소를 벗어난 채다. 종료를 제안한다(종료는 운전자가 "주행 종료"로). 다른 안내보다 먼저. */
    data object LeftPlace : StartNotice
}

/**
 * 주행 지도만 쓰는 값(틱마다 바뀐다). [DriveUiState]에 넣지 않아 지도 칸 밖의 화면은 다시 그려지지 않는다.
 * [progressAlongM]: 코스 선을 따라 진행한 거리(엔진이 재는 값, 판정에 쓰지 않음).
 */
@Immutable
data class MapPose(val position: LatLng? = null, val headingDeg: Double? = null, val progressAlongM: Double? = null)

sealed interface DriveEvent {
    /** sessionId가 null이면 기록할 세션이 없었다는 뜻 → 홈으로. */
    data class Finished(val sessionId: String?) : DriveEvent
}

class DriveViewModel(private val container: AppContainer) : ViewModel() {
    private val controller = container.driveController

    /** 화면에서만 생기는 상태: 종료 중, 종료 오류, 피드백 표시 시간, 경고 띠. */
    internal data class Local(
        val ending: Boolean = false,
        val errorMessage: String? = null,
        val message: String? = null,
        val warningText: String? = null,
    )

    private val local = MutableStateFlow(Local())
    private var feedbackJob: Job? = null

    /** combine이 한 번에 하나씩 부르므로 따로 잠그지 않는다. */
    private val turnLatch = TurnNearLatch()

    val state: StateFlow<DriveUiState> = combine(controller.state, local) { live, l -> toUiState(live, l, turnLatch.update(live.guidanceTurn ?: live.navi.nextTurn)) }
        .distinctUntilChanged()
        .stateIn(viewModelScope, SharingStarted.Eagerly, toUiState(controller.state.value, local.value, turnLatch.update(controller.state.value.let { it.guidanceTurn ?: it.navi.nextTurn })))

    /** 주행 지도 칸에서만 collect한다. */
    val mapPose: StateFlow<MapPose> = controller.state
        .map { MapPose(it.navi.position, it.navi.headingDeg, it.progressAlongM) }
        .distinctUntilChanged()
        .stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), MapPose())

    /** 이번 주행의 코스(지도에 그린다). 세션이 생기면 한 번 읽는다. 코스를 못 찾으면 null이고, 화면은 지도 없이 그린다. */
    val mapCourse: StateFlow<Course?> = controller.state
        .map { it.session?.courseId }
        .distinctUntilChanged()
        .map { id -> id?.let { container.logger.guard(TAG, "course get") { container.courseRepository.get(it) }.getOrNull() } }
        .stateIn(viewModelScope, SharingStarted.Eagerly, null)

    /** 음성을 하나도 쓸 수 없어 알림음만 나가는 중(그때만 안내 한 줄). */
    val earconOnly: StateFlow<Boolean> = container.voiceOutput
        .map { it == VoiceOutput.EARCON_ONLY }
        .distinctUntilChanged()
        .stateIn(viewModelScope, SharingStarted.Eagerly, container.voiceOutput.value == VoiceOutput.EARCON_ONLY)

    private val _events = Channel<DriveEvent>(Channel.BUFFERED)
    val events: Flow<DriveEvent> = _events.receiveAsFlow()

    init {
        viewModelScope.launch {
            controller.state.map { it.lastFeedback }.distinctUntilChanged().collect { feedback ->
                if (feedback == null) return@collect
                if (feedback.type == FeedbackType.NEW_WARNING) {
                    // 말하기 전에 이미 꺼졌으면 띄우지 않는다.
                    if (controller.state.value.newWarnings.isNotEmpty()) local.update { it.copy(warningText = feedback.text) }
                } else {
                    local.update { it.copy(message = feedback.text) }
                    feedbackJob?.cancel()
                    feedbackJob = launch {
                        delay(UiConfig.FEEDBACK_VISIBLE_MS)
                        local.update { it.copy(message = null) }
                    }
                }
            }
        }
        // 경고 표시는 새로 켜진 경고가 모두 꺼지면 내린다(ARCHITECTURE.md 5장).
        viewModelScope.launch {
            controller.state.map { it.newWarnings.isEmpty() }.distinctUntilChanged().filter { it }.collect {
                local.update { it.copy(warningText = null) }
            }
        }
        // 리플레이가 끝나면 사용자가 누르지 않아도 복기로 넘어간다.
        viewModelScope.launch {
            controller.state.map { it.finished }.distinctUntilChanged().filter { it }.first()
            endDrive()
        }
    }

    /** 여러 번 눌러도 stop()은 한 번만 부른다. */
    fun endDrive() {
        if (local.value.ending) return
        local.update { it.copy(ending = true, errorMessage = null) }
        viewModelScope.launch {
            val knownId = controller.state.value.session?.id
            val sessionId = when (val result = controller.stop()) {
                is AppResult.Ok -> result.value?.id ?: knownId
                is AppResult.Err -> {
                    container.logger.w(TAG, "stop failed: ${result.error.debugMessage}")
                    // 이벤트는 발생 즉시 저장되므로 세션 id가 있으면 복기는 그대로 연다.
                    if (knownId == null) {
                        local.update { it.copy(ending = false, errorMessage = result.error.userMessage()) }
                        return@launch
                    }
                    knownId
                }
            }
            _events.send(DriveEvent.Finished(sessionId))
        }
    }

    companion object {
        private const val TAG = "DriveVM"

        /**
         * 화면 상태는 한 가지만. 메시지 자리 순서: 새 경고 > 최근 피드백 > 출발 안내(코스에 오르기 전) > 기본 문장.
         * 새 경고가 켜져 있는 동안 코칭은 음성으로만 나간다.
         */
        internal fun toUiState(live: LiveDriveState, local: Local, turnNear: Boolean = false): DriveUiState {
            val status = live.availability.status
            fun available(key: SignalKey) = status[key] == SignalStatus.AVAILABLE
            // 코스 선 기준 길 안내 중이면 말하는 회전과 같은 회전을 가리킨다.
            val turn = live.guidanceTurn ?: live.navi.nextTurn
            return DriveUiState(
                hasSession = live.session != null || live.finished,
                ending = local.ending,
                errorMessage = local.errorMessage,
                message = local.warningText ?: local.message,
                messageIsWarning = local.warningText != null,
                startNotice = when {
                    live.outsideArea -> StartNotice.LeftPlace
                    live.joinedCourse -> null
                    live.farFromStartM != null -> StartNotice.FarFromStart((live.farFromStartM / 100).roundToInt() * 100)
                    live.naviUnconfirmed -> StartNotice.NaviUnconfirmed
                    else -> null
                },
                turnKind = turn?.kind,
                turnDistanceM = turn?.distanceM?.let(::roundDistance),
                turnNear = turnNear,
                // 우선순위(내비 값 → 코스 구간 값, 이탈 중에는 구간 값 없음)는 판정 엔진 한 곳에서 정한다.
                speedLimitKmh = live.speedLimit?.kmh,
                speedLimitEstimated = live.speedLimit?.estimated == true,
                turnSignal = live.vehicle.turnSignal.takeIf { available(SignalKey.TURN_SIGNAL) },
                turnSignalDisplay = when {
                    !available(SignalKey.TURN_SIGNAL) -> SignalDisplay.UNAVAILABLE
                    live.vehicle.turnSignal == TurnSignalState.LEFT || live.vehicle.turnSignal == TurnSignalState.RIGHT -> SignalDisplay.ACTIVE
                    else -> SignalDisplay.IDLE
                },
                brakeDisplay = when {
                    !available(SignalKey.BRAKE) -> SignalDisplay.UNAVAILABLE
                    live.vehicle.brakePressed == true -> SignalDisplay.ACTIVE
                    else -> SignalDisplay.IDLE
                },
                placeSession = live.session?.courseId?.startsWith(PRACTICE_COURSE_ID_PREFIX) == true,
                warningDisplay = when {
                    !available(SignalKey.WARNINGS) -> SignalDisplay.UNAVAILABLE
                    live.vehicle.activeWarnings.isNotEmpty() -> SignalDisplay.ACTIVE
                    else -> SignalDisplay.IDLE
                },
            )
        }

        /** NaN·음수는 null. 그 밖은 10m 단위. */
        internal fun roundDistance(meters: Double): Int? {
            if (!meters.isFinite() || meters < 0) return null
            val step = UiConfig.TURN_DISTANCE_STEP_M
            return (meters / step).roundToInt() * step
        }
    }
}
