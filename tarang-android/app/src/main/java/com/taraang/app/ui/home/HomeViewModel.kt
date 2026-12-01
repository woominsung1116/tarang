package com.taraang.app.ui.home

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.taraang.app.core.AppError
import com.taraang.app.core.AppResult
import com.taraang.app.core.getOrNull
import com.taraang.app.core.userMessage
import com.taraang.app.di.AppContainer
import com.taraang.app.domain.model.Course
import com.taraang.app.domain.model.CourseSource
import com.taraang.app.domain.model.GoalRoute
import com.taraang.app.domain.model.HomeArea
import com.taraang.app.domain.model.PracticePlace
import com.taraang.app.core.Geo
import com.taraang.app.domain.model.ResolvedOrigin
import com.taraang.app.domain.model.GoalStage
import com.taraang.app.domain.model.stage
import com.taraang.app.domain.model.LevelProgress
import com.taraang.app.domain.model.Skill
import com.taraang.app.domain.model.demoReplayFirst
import com.taraang.app.ui.UiConfig
import com.taraang.app.ui.guard
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.catch
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlin.coroutines.cancellation.CancellationException
import kotlinx.coroutines.flow.Flow

sealed interface CoursesState {
    data object Loading : CoursesState
    data class Loaded(val courses: List<Course>) : CoursesState
    data class Empty(val message: String?) : CoursesState
    data class Error(val message: String) : CoursesState
    /** 4단계(내 길): 목표가 없거나([hasGoal] false) 목표를 아직 코스로 만들지 않았다. 추천을 부르지 않는다. */
    data class NeedsGoal(val hasGoal: Boolean) : CoursesState
}

data class HomeUiState(
    val progress: LevelProgress? = null,
    /** progress를 한 번이라도 읽어 봤는지. false면 단계 카드를 자리표시로 그린다. */
    val progressLoaded: Boolean = false,
    /** 코스를 고르는 단계. 복기에서 "다음 단계"로 왔으면 progress.currentLevel보다 클 수 있다. */
    val level: Int = 1,
    val goal: GoalRoute? = null,
    /** 목표를 한 번이라도 읽었는지. false면 목표 행을 자리표시로 그린다("목표 경로 등록"이 잠깐 보였다 바뀌지 않게). */
    val goalLoaded: Boolean = false,
    val courses: CoursesState = CoursesState.Loading,
    /** 시연 주행 기록이 있는 코스 id. 목록은 이 코스들이 앞에 오도록 이미 정렬돼 있다. */
    val demoCourseIds: Set<String> = emptySet(),
    /** 1~3단계 코스를 고른 출발지와 그 출처(현재 위치·목표 출발지·시연 위치). 4단계·시연 코스 보기·아직 모름이면 null. */
    val origin: ResolvedOrigin? = null,
    /**
     * 홈 "부산대 시연 코스 보기"를 눌러 1~3단계에서 번들 시연 코스를 보는 중. 단계 탭을 바꿔도 유지하고 저장하지 않는다
     * (앱을 다시 켜면 현재 위치 기준).
     */
    val demoView: Boolean = false,
    /**
     * 홈 "발표용 5분 시연"이 열 코스 id(하이라이트 로그 [UiConfig.PT_HIGHLIGHT_REPLAY]가 붙은 번들 코스). 로그나 코스가 없으면 null이고 행을 숨긴다.
     */
    val ptDemoCourseId: String? = null,
    /** 1단계 "연습 장소"(서버 4.4). 받지 못했거나(실패·404) 1단계가 아니거나 시연 보기 중이면 비어 있고 묶음을 숨긴다. */
    val places: List<PracticePlace> = emptyList(),
    /** 등록한 내 단지. 없으면 1단계 "내 단지" 항목을 숨긴다. */
    val homeArea: HomeArea? = null,
) {
    /** 1단계 장소 묶음(연습 장소 + 내 단지)을 코스 목록 앞에 보일지. 공식 연습 순서가 빈 주차장부터다(조사 문서 0장). */
    val showPlaces: Boolean get() = level == 1 && !demoView && (places.isNotEmpty() || homeArea != null)

    fun hasDemoReplay(course: Course): Boolean = course.id in demoCourseIds

    /** 보고 있는 단계가 아직 잠겼는지(둘러보기·시연만). 진행을 모르면 잠그지 않는다. */
    val levelLocked: Boolean get() = progress?.isUnlocked(level) == false

    private val loadedSources: Set<CourseSource>
        get() = (courses as? CoursesState.Loaded)?.courses?.map { it.source }?.toSet().orEmpty()

    /** 지금 위치 근처 코스를 받지 못해 먼 곳(부산대)의 시연 코스를 대신 보여 주는 중. 저장된 코스 안내 대신 이 안내를 띄운다. */
    val showingDemoFar: Boolean get() = !demoView && CourseSource.DEMO_FAR in loadedSources

    /** 서버 대신 이 근처의 캐시·번들 코스를 보여주는 중이면 안내 한 줄을 띄운다(체크리스트 22). 시연 코스 안내와 겹치면 그쪽만. */
    val showingSavedCourses: Boolean
        get() = !demoView && !showingDemoFar && (CourseSource.CACHE in loadedSources || CourseSource.BUNDLED in loadedSources)

    /**
     * 시연 코스 전환 행("부산대 시연 코스 보기" / "현재 위치 코스로 돌아가기")을 띄울지. 4단계(내 길)는 목표 코스라 없다.
     * 출처로 추정하지 않고 보이는 것으로 판단한다: 재생 기록이 있는 코스가 이미 목록에 있을 때만 같은 정보라 숨긴다.
     * 출발지가 시연 출발지여도 서버가 그 좌표로 만든 코스·오프라인 캐시는 재생 기록과 id가 달라 시연에 닿지 못하므로 띄운다.
     * 오류·빈 목록에서도 띄운다. 목록을 받는 중에는 결과를 모르므로 숨긴다(시연 보기 중이면 돌아가기 행은 그대로).
     */
    val showDemoToggle: Boolean
        get() = level != LevelProgress.MAX_LEVEL && (
            demoView || when (val c = courses) {
                is CoursesState.Error, is CoursesState.Empty -> true
                is CoursesState.Loaded -> c.courses.none { it.id in demoCourseIds }
                else -> false
            }
            )

    /** 목표 경로에 있는 기술. 코스 추천의 focus로 넘긴다. */
    val focus: Set<Skill> get() = goal.focusSkills()

    /**
     * 이 코스가 연습시키는 목표 경로 기술(화면 순서). 없으면 빈 목록. 1단계(출발·정지)는 목표 경로 기술을 연습하는 단계가 아니라
     * "목표 경로의 …를 연습하는 코스예요" 줄이 단계 이름과 어긋나므로 늘 빈 목록이다(2·3단계만).
     */
    fun goalSkillsIn(course: Course): List<Skill> {
        if (course.level <= 1) return emptyList()
        val f = focus
        return Skill.entries.filter { it in f && (course.skillCounts[it] ?: 0) > 0 }
    }
}

private fun GoalRoute?.focusSkills(): Set<Skill> = this?.skills?.filterValues { it > 0 }?.keys.orEmpty()

/** @param requestedLevel 1..4면 그 단계 코스를, 그 밖(0 등)이면 현재 단계 코스를 보여준다. */
class HomeViewModel(
    private val container: AppContainer,
    requestedLevel: Int,
) : ViewModel() {
    private var levelOverride = requestedLevel.takeIf { it in 1..LevelProgress.MAX_LEVEL }

    private val _state = MutableStateFlow(HomeUiState())
    val state: StateFlow<HomeUiState> = _state.asStateFlow()

    private var loadJob: Job? = null
    private var goalLoaded = false

    init {
        viewModelScope.launch { findPtDemoCourse() }
        viewModelScope.launch {
            container.homeAreaRepository.area
                .catch { e ->
                    container.logger.w(TAG, "home area flow failed", e)
                    emit(null)
                }
                .collect { area -> _state.update { it.copy(homeArea = area) } }
        }
        viewModelScope.launch {
            container.goalRepository.goals
                .map { it.firstOrNull() }
                .distinctUntilChanged()
                .catch { e ->
                    container.logger.w(TAG, "goals flow failed", e)
                    emit(null)
                }
                .collect { goal ->
                    val previous = _state.value.goal
                    // 출발지나 연습할 기술이 바뀌었을 때만 다시 추천받는다(이름만 고친 경우는 그대로).
                    // 4단계는 목표 코스 자체가 목록이라 코스가 바뀌어도 다시 만든다.
                    val inputsChanged = !goalLoaded || goal?.origin != previous?.origin || goal.focusSkills() != previous.focusSkills() ||
                        goal?.course?.id != previous?.course?.id
                    goalLoaded = true
                    _state.update { it.copy(goal = goal, goalLoaded = true) }
                    if (inputsChanged) loadCourses()
                }
        }
    }

    /**
     * 화면에 다시 들어올 때(복기 후 등) 단계 진행을 새로 읽고 출발지를 다시 확인한다. 지금 목록은 그대로 두고,
     * 출발지가 정말 달라졌을 때(출처가 바뀌었거나 [ORIGIN_MOVED_M]보다 움직임)만 코스를 다시 받는다.
     */
    fun refreshProgress() {
        if (!goalLoaded) return
        if (loadJob?.isActive == true || _state.value.level == LevelProgress.MAX_LEVEL || _state.value.origin == null) {
            viewModelScope.launch { readProgress() }
            return
        }
        loadCourses(keepList = true)
    }

    /** 다시 시도: 서버가 방금 실패했다는 기억을 지우고 다시 받는다(지우지 않으면 서버를 묻지 않고 대체 코스를 준다). */
    fun retry() {
        container.courseRepository.forgetServerFailure()
        loadCourses()
    }

    /** 위치 권한을 막 허용했다: 지금 목록은 두고 출발지를 다시 확인해 현재 위치 근처면 다시 받는다. */
    fun onLocationGranted() {
        if (!goalLoaded || _state.value.level == LevelProgress.MAX_LEVEL || _state.value.demoView) return
        // 권한 전의 "위치 모름" 기억을 지워 바로 다시 묻는다.
        container.originResolver.forgetLocationMiss()
        loadCourses(keepList = true)
    }

    /** 하이라이트 로그가 붙은 코스의 단계. [openPtDemo]가 그 단계 시연 코스를 다시 기억시킬 때 쓴다. */
    private var ptDemoLevel: Int? = null

    /** 하이라이트 로그가 붙은 코스를 찾는다. 실패하면 행을 숨긴다(발표 진행을 막지 않는다). */
    private suspend fun findPtDemoCourse() {
        val course = container.logger.guard(TAG, "pt demo course") {
            val ids = container.driveController.demoCourseIds()
            val id = ids.firstOrNull { c -> container.driveController.replayAssets(c).any(UiConfig::isPtHighlight) }
            id?.let { container.courseRepository.get(it) }
        }.getOrNull()
        ptDemoLevel = course?.level
        _state.update { it.copy(ptDemoCourseId = course?.id) }
    }

    /**
     * 홈 "발표용 5분 시연": 그 단계의 시연 코스([CourseRepository.demoCourses], 출처 DEMO_FAR)를 누르는 순간 다시 기억시키고 상세를 연다.
     * 그래서 상세가 내비 대신 시연 모드로 연다(발표장이 부산이 아니어도, 홈 목록이 같은 코스를 다른 출처로 받았어도).
     */
    fun openPtDemo(open: (String) -> Unit) {
        val id = _state.value.ptDemoCourseId ?: return
        val level = ptDemoLevel ?: return
        viewModelScope.launch {
            container.logger.guard(TAG, "pt demo remember") { container.courseRepository.demoCourses(level) }
            open(id)
        }
    }

    /** 홈 "부산대 시연 코스 보기": 번들 시연 코스로 바꾼다(서버를 부르지 않는다). */
    fun showDemoCourses() {
        if (_state.value.demoView || _state.value.level == LevelProgress.MAX_LEVEL) return
        _state.update { it.copy(demoView = true) }
        loadCourses()
    }

    /** 시연 보기에서 "현재 위치 코스로 돌아가기": 출발지를 다시 정해 그 근처 코스를 받는다. */
    fun showNearbyCourses() {
        if (!_state.value.demoView) return
        _state.update { it.copy(demoView = false) }
        loadCourses()
    }

    /** 단계 탭: 그 단계 코스를 보여 준다. 잠긴 단계도 둘러보고 시연할 수 있게 막지 않는다. */
    fun selectLevel(level: Int) {
        if (level !in 1..LevelProgress.MAX_LEVEL || level == _state.value.level && _state.value.courses !is CoursesState.Error) return
        levelOverride = level
        loadCourses()
    }

    /**
     * 그 단계 코스를 받는다. 출발지는 [com.taraang.app.domain.model.OriginResolver.updates]로 받는다: 기다리지 않는 첫 값으로
     * 바로 목록을 그리고, 현재 위치를 확인한 두 번째 값이 정말 다를 때만 다시 받는다(그동안 첫 목록은 그대로).
     * [keepList]면 처음부터 지금 목록을 두고, 지금 출발지와 다를 때만 다시 받는다(재진입).
     * 단계 탭·목표 변경·재시도가 새 작업을 시작하면 이전 수집은 취소된다(오래된 결과가 새 목록을 덮지 않게).
     */
    private fun loadCourses(keepList: Boolean = false) {
        loadJob?.cancel()
        loadJob = viewModelScope.launch {
            // 지금 목록을 두는 것은 보이는 목록이 있을 때뿐이다. 오류·빈 목록이면 처음처럼 다시 받는다(그러지 않으면 출발지가 같아
            // 아무것도 받지 않은 채 Loading에 남는다).
            val keep = keepList && _state.value.courses is CoursesState.Loaded
            if (!keep) _state.update { it.copy(courses = CoursesState.Loading) }
            val progress = readProgress()
            val level = (levelOverride ?: progress?.currentLevel ?: 1).coerceIn(1, LevelProgress.MAX_LEVEL)
            _state.update { it.copy(level = level) }
            val demoIds = container.logger.guard(TAG, "demoCourseIds") { container.driveController.demoCourseIds() }.getOrNull().orEmpty()
            if (level == LevelProgress.MAX_LEVEL) {
                // 4단계 = 내 길: 추천 코스 대신 목표 경로로 만든 코스 하나(ARCHITECTURE.md 6장).
                val courses = when (val stage = _state.value.goal.stage()) {
                    GoalStage.NoGoal -> CoursesState.NeedsGoal(hasGoal = false)
                    is GoalStage.NeedsCourse -> CoursesState.NeedsGoal(hasGoal = true)
                    is GoalStage.Ready -> CoursesState.Loaded(listOf(stage.course))
                }
                _state.update { it.copy(courses = courses, demoCourseIds = demoIds, origin = null) }
                return@launch
            }
            if (level != 1) _state.update { it.copy(places = emptyList()) }
            if (_state.value.demoView) {
                // 시연 보기: 출발지와 무관한 번들 시연 코스. 위치를 묻지 않는다.
                _state.update { it.copy(origin = null, places = emptyList()) }
                val result = container.courseRepository.demoCourses(level)
                _state.update { it.copy(courses = toCoursesState(result, demoIds), demoCourseIds = demoIds) }
                return@launch
            }
            var shown: ResolvedOrigin? = if (keep) _state.value.origin else null
            originUpdates().collect { resolved ->
                val prev = shown
                if (prev != null && !movedFrom(prev, resolved)) return@collect
                _state.update { it.copy(origin = resolved) }
                val result = container.courseRepository.recommend(resolved.position, level, _state.value.focus)
                _state.update { it.copy(courses = toCoursesState(result, demoIds), demoCourseIds = demoIds) }
                shown = resolved
                // 1단계 연습 장소는 코스를 그린 뒤 받는다(장소 실패가 코스 목록을 늦추지 않게). 실패·404면 그 묶음만 숨긴다.
                if (level == 1) {
                    val places = container.logger.guard(TAG, "practicePlaces") { container.courseRepository.practicePlaces(resolved.position) }
                        .getOrNull()?.getOrNull().orEmpty()
                    _state.update { it.copy(places = places.distinctBy { p -> p.id }) }
                }
            }
        }
    }

    /** 출처가 바뀌었거나 [ORIGIN_MOVED_M]보다 움직였으면 다른 출발지로 본다. */
    private fun movedFrom(before: ResolvedOrigin, now: ResolvedOrigin): Boolean =
        now.source != before.source || Geo.distanceM(now.position, before.position) > ORIGIN_MOVED_M

    private fun toCoursesState(result: AppResult<List<Course>>, demoIds: Set<String>): CoursesState = when (result) {
        // 같은 id가 두 번 오면 목록 key가 충돌하므로 첫 번째만 남긴다.
        is AppResult.Ok -> result.value.distinctBy { it.id }.demoReplayFirst(demoIds).let {
            if (it.isEmpty()) CoursesState.Empty(null) else CoursesState.Loaded(it)
        }
        is AppResult.Err -> {
            container.logger.w(TAG, "recommend failed: ${result.error.debugMessage}")
            if (result.error is AppError.NoCourse) CoursesState.Empty(result.error.userMessage())
            else CoursesState.Error(result.error.userMessage())
        }
    }

    /** 실패하면 이전 값을 유지한다. 처음부터 실패면 null(단계 카드는 숨기고 1단계 코스를 보여준다). */
    private suspend fun readProgress(): LevelProgress? {
        val progress = container.logger.guard(TAG, "levelProgress") { container.driveRepository.levelProgress() }.getOrNull()
            ?: _state.value.progress
        _state.update { it.copy(progress = progress, progressLoaded = true) }
        return progress
    }

    /**
     * 현재 위치 → 목표 출발지 → 시연 출발지(규칙은 [com.taraang.app.domain.model.OriginResolver] 한 곳).
     * 위치 확인이 실패하면 두 번째 값 없이 끝난다(첫 값은 기다리지 않는 목표·시연 출발지라 실패하지 않는다).
     */
    private fun originUpdates(): Flow<ResolvedOrigin> {
        val goal = _state.value.goal
        return container.originResolver.updates(goal)
            .catch { e ->
                if (e is CancellationException) throw e
                container.logger.w(TAG, "origin updates failed", e)
            }
    }

    private companion object {
        const val TAG = "HomeVM"

        /** 다시 들어왔을 때 이만큼 넘게 움직였으면 코스를 다시 받는다. 순환 코스 길이(1~6km)에 비해 출발점이 의미 있게 달라지는 거리. */
        const val ORIGIN_MOVED_M = 500.0
    }
}
