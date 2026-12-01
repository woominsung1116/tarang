package com.taraang.app.ui.homearea

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.taraang.app.core.AppResult
import com.taraang.app.core.LatLng
import com.taraang.app.core.getOrNull
import com.taraang.app.core.userMessage
import com.taraang.app.di.AppContainer
import com.taraang.app.domain.model.HomeArea
import com.taraang.app.domain.model.OriginSource
import com.taraang.app.ui.guard
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.receiveAsFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

data class HomeAreaEditUiState(
    val loading: Boolean = true,
    /** 단지 중심. 아직 정하지 않았으면 null(저장 버튼 비활성). */
    val center: LatLng? = null,
    val radiusM: Int = HomeArea.DEFAULT_RADIUS_M,
    /** 이미 등록한 단지가 있다(지우기 버튼을 보인다). */
    val registered: Boolean = false,
    val locating: Boolean = false,
    /** 지금 위치를 받지 못했다(차 위치 SDK·내비 모두 모름). */
    val locateFailed: Boolean = false,
    val saving: Boolean = false,
    val errorMessage: String? = null,
) {
    val canSave: Boolean get() = center != null && !saving && !locating
}

sealed interface HomeAreaEditEvent {
    data object Done : HomeAreaEditEvent
}

/**
 * 내 단지 등록: 지금 위치를 단지 중심으로 쓰고 반경을 고른다(지도에서 찍기보다 쉬운 쪽).
 * 지금 위치는 코스 출발지와 같은 규칙([com.taraang.app.domain.model.OriginResolver])에서 현재 위치일 때만 쓴다(목표·시연 출발지는 단지가 아니다).
 */
class HomeAreaEditViewModel(private val container: AppContainer) : ViewModel() {
    private val _state = MutableStateFlow(HomeAreaEditUiState())
    val state: StateFlow<HomeAreaEditUiState> = _state.asStateFlow()

    private val _events = Channel<HomeAreaEditEvent>(Channel.BUFFERED)
    val events: Flow<HomeAreaEditEvent> = _events.receiveAsFlow()

    init {
        viewModelScope.launch {
            val area = container.logger.guard(TAG, "home area read") { container.homeAreaRepository.area.first() }.getOrNull()
            _state.update {
                it.copy(loading = false, center = area?.center, radiusM = area?.radiusM ?: HomeArea.DEFAULT_RADIUS_M, registered = area != null)
            }
        }
    }

    fun useCurrentLocation() {
        if (_state.value.locating) return
        _state.update { it.copy(locating = true, locateFailed = false, errorMessage = null) }
        viewModelScope.launch {
            // 권한 직후 "위치 모름" 기억 때문에 바로 다시 묻지 못하지 않게 지운다(사용자가 누른 동작).
            container.originResolver.forgetLocationMiss()
            val resolved = container.logger.guard(TAG, "locate") { container.originResolver.resolve(null) }.getOrNull()
            val here = resolved?.takeIf { it.source == OriginSource.CURRENT }?.position
            _state.update { it.copy(locating = false, locateFailed = here == null, center = here ?: it.center) }
        }
    }

    fun selectRadius(radiusM: Int) {
        if (radiusM in HomeArea.RADIUS_CHOICES_M) _state.update { it.copy(radiusM = radiusM) }
    }

    fun save() {
        val current = _state.value
        val center = current.center ?: return
        if (!current.canSave) return
        _state.update { it.copy(saving = true, errorMessage = null) }
        viewModelScope.launch {
            when (val result = container.homeAreaRepository.save(HomeArea(center, current.radiusM, container.clock.nowMs()))) {
                is AppResult.Ok -> _events.send(HomeAreaEditEvent.Done)
                is AppResult.Err -> _state.update { it.copy(saving = false, errorMessage = result.error.userMessage()) }
            }
        }
    }

    fun delete() {
        if (_state.value.saving) return
        _state.update { it.copy(saving = true, errorMessage = null) }
        viewModelScope.launch {
            when (val result = container.homeAreaRepository.delete()) {
                is AppResult.Ok -> _events.send(HomeAreaEditEvent.Done)
                is AppResult.Err -> _state.update { it.copy(saving = false, errorMessage = result.error.userMessage()) }
            }
        }
    }

    fun dismissError() = _state.update { it.copy(errorMessage = null) }

    private companion object {
        const val TAG = "HomeAreaVM"
    }
}
