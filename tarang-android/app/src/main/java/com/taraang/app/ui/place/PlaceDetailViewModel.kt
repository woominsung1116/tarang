package com.taraang.app.ui.place

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.taraang.app.core.AppError
import com.taraang.app.core.AppResult
import com.taraang.app.core.getOrNull
import com.taraang.app.core.userMessage
import com.taraang.app.di.AppContainer
import com.taraang.app.domain.model.Course
import com.taraang.app.domain.model.Daylight
import com.taraang.app.domain.model.HomeArea
import com.taraang.app.domain.model.ParkingSetup
import com.taraang.app.domain.model.withParking
import com.taraang.app.domain.model.PracticePlace
import com.taraang.app.domain.model.SignalMode
import com.taraang.app.domain.model.toPracticeCourse
import com.taraang.app.domain.repository.LiveStart
import com.taraang.app.ui.guard
import com.taraang.app.ui.navigation.PlaceDetailRoute
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.receiveAsFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

data class PlaceDetailUiState(
    val loading: Boolean = true,
    /** 장소 연습 세션 코스(경로 없음, 장소 [Course.area]). 장소를 못 찾으면 null. */
    val course: Course? = null,
    /** 연습 장소면 그 장소(이름·태그·운영 시간·접근 경고), 내 단지면 null. */
    val place: PracticePlace? = null,
    val homeArea: HomeArea? = null,
    /** 어두운 시간(일몰 30분 뒤 ~ 일출 30분 전)에 열었다. 시작 화면에만 한 줄. */
    val night: Boolean = false,
    val starting: Boolean = false,
    val sendingToNavi: Boolean = false,
    val errorMessage: String? = null,
    /** 주차 연습 버튼을 보일지(개발 스위치 BuildConfig.PARKING_PRACTICE, 기본 꺼짐). */
    val parkingEnabled: Boolean = false,
    /** 가장 최근 주차 연습이 이 차의 주차 신호를 받지 못했다. 고르기 창에 한 줄로 알린다. */
    val parkingNoSignalBefore: Boolean = false,
) {
    /** 입구를 차량 내비로 보낼 수 있는지. 내 단지는 지금 있는 곳이라 두지 않는다. */
    val canSendToNavi: Boolean get() = place != null && course != null
}

sealed interface PlaceDetailEvent {
    data object DriveStarted : PlaceDetailEvent
}

/**
 * 1단계 장소 상세(연습 장소·내 단지). "여기서 연습 시작"은 내비 경로 없이 장소 연습 세션을 시작하고(코스 선 입력, 경로 없음),
 * "내비로 입구까지 안내"는 기존 내비 연동으로 입구(없으면 대표점)를 목적지로 보낸다(주행은 시작하지 않는다).
 */
class PlaceDetailViewModel(
    private val container: AppContainer,
    private val placeId: String,
    /** 내 단지 세션 코스 이름(화면 문구). 기록·복기에 이 이름으로 남는다. */
    private val homeAreaTitle: String,
    /** 주차 연습 개발 스위치. 시험은 켜서 본다. */
    private val parkingEnabled: Boolean = com.taraang.app.BuildConfig.PARKING_PRACTICE,
) : ViewModel() {
    private val _state = MutableStateFlow(PlaceDetailUiState(parkingEnabled = parkingEnabled))
    val state: StateFlow<PlaceDetailUiState> = _state.asStateFlow()

    private val _events = Channel<PlaceDetailEvent>(Channel.BUFFERED)
    val events: Flow<PlaceDetailEvent> = _events.receiveAsFlow()

    init {
        load()
    }

    fun load() {
        viewModelScope.launch {
            _state.update { it.copy(loading = true) }
            val (place, area) = if (placeId == PlaceDetailRoute.HOME_AREA) {
                null to container.logger.guard(TAG, "home area read") { container.homeAreaRepository.area.first() }.getOrNull()
            } else {
                container.logger.guard(TAG, "place get") { container.courseRepository.practicePlace(placeId) }.getOrNull() to null
            }
            val course = place?.toPracticeCourse() ?: area?.toPracticeCourse(homeAreaTitle)
            val night = course != null && Daylight.isDark(course.origin, container.clock.nowMs())
            val noSignalBefore = parkingEnabled &&
                container.logger.guard(TAG, "last parking read") { container.driveRepository.lastParkingResult() }.getOrNull()?.noSignal == true
            _state.update { it.copy(loading = false, course = course, place = place, homeArea = area, night = night, parkingNoSignalBefore = noSignalBefore) }
        }
    }

    fun dismissError() = _state.update { it.copy(errorMessage = null) }

    /**
     * 장소 연습 세션 시작. [parking]이 있으면 그 장소에서 주차 연습(코스 id·이름에 종류를 붙인다, 단계 안내는 엔진).
     * 실패하면(차량 신호 등) 문구만 띄우고 화면에 남는다. 빠른 두 번 탭은 한 번만.
     */
    fun startPractice(parking: ParkingSetup? = null) {
        val current = _state.value
        if (parking != null && !parkingEnabled) return
        val course = current.course?.let { c -> parking?.let(c::withParking) ?: c } ?: return
        if (current.starting || current.sendingToNavi) return
        _state.update { it.copy(starting = true, errorMessage = null) }
        viewModelScope.launch {
            when (val result = container.driveController.start(course, SignalMode.LIVE, null, LiveStart())) {
                is AppResult.Ok -> {
                    _state.update { it.copy(starting = false) }
                    _events.send(PlaceDetailEvent.DriveStarted)
                }
                is AppResult.Err -> fail(result.error)
            }
        }
    }

    /** 입구를 차량 내비 목적지로 보낸다. 주행은 시작하지 않는다(장소에 닿으면 "여기서 연습 시작"). */
    fun sendEntranceToNavi() {
        val current = _state.value
        val course = current.course ?: return
        if (!current.canSendToNavi || current.starting || current.sendingToNavi) return
        _state.update { it.copy(sendingToNavi = true, errorMessage = null) }
        viewModelScope.launch {
            val result = container.navigationLauncher.startCourse(course.destination, emptyList(), course.title)
            _state.update { it.copy(sendingToNavi = false) }
            if (result is AppResult.Err) fail(result.error)
        }
    }

    private fun fail(error: AppError) {
        container.logger.w(TAG, "place action failed: ${error.debugMessage}")
        _state.update { it.copy(starting = false, sendingToNavi = false, errorMessage = error.userMessage()) }
    }

    private companion object {
        const val TAG = "PlaceDetailVM"
    }
}
