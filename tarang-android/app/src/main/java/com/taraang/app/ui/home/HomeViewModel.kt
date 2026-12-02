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
import com.taraang.app.core.Geo
import com.taraang.app.core.LatLng
import com.taraang.app.domain.model.NEARBY_COURSE_M
import com.taraang.app.domain.model.OriginSource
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
import kotlinx.coroutines.flow.flow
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
    val courses: CoursesState = CoursesState.Loading,
    /** 시연 주행 기록이 있는 코스 id. 목록은 이 코스들이 앞에 오도록 이미 정렬돼 있다. */
    val demoCourseIds: Set<String> = emptySet(),
    /** 1~3단계 코스를 고른 출발지와 그 출처(현재 위치·목표 출발지·시연 위치). 4단계·아직 모름이면 null. */
    val origin: ResolvedOrigin? = null,
    /**
     * 홈 "발표용 5분 시연"이 열 코스 id(하이라이트 로그 [UiConfig.PT_HIGHLIGHT_REPLAY]가 붙은 번들 코스). 로그나 코스가 없으면 null이고 행을 숨긴다.
     */
    val ptDemoCourseId: String? = null,
) {
    fun hasDemoReplay(course: Course): Boolean = course.id in demoCourseIds

    /** 보고 있는 단계가 아직 잠겼는지(둘러보기·시연만). 진행을 모르면 잠그지 않는다. */
    val levelLocked: Boolean get() = progress?.isUnlocked(level) == false

    private val loadedSources: Set<CourseSource>
        get() = (courses as? CoursesState.Loaded)?.courses?.map { it.source }?.toSet().orEmpty()

    /** 지금 위치 근처 코스를 받지 못해 먼 곳(부산대)의 시연 코스를 대신 보여 주는 중. 저장된 코스 안내 대신 이 안내를 띄운다. */
    val showingDemoFar: Boolean get() = CourseSource.DEMO_FAR in loadedSources

    /** 서버 대신 이 근처의 캐시·번들 코스를 보여주는 중이면 안내 한 줄을 띄운다(체크리스트 22). 시연 코스 안내와 겹치면 그쪽만. */
    val showingSavedCourses: Boolean
        get() = !showingDemoFar && (CourseSource.CACHE in loadedSources || CourseSource.BUNDLED in loadedSources)

    /** 홈 지도에 그리는 코스: 목록 1위. 4단계는 내 길 코스. 받는 중·오류·빈 목록이면 없다. */
    val mapCourse: Course? get() = (courses as? CoursesState.Loaded)?.courses?.firstOrNull()

    /**
     * 홈 지도의 '내 위치' 점. 출발지가 현재 위치일 때만 있다: 목표·시연 출발지로 고른 코스에 점을 찍으면 내 위치로 오해한다.
     * 지도의 코스가 이 근처([NEARBY_COURSE_M])가 아니면(서버 대신 보여 주는 먼 시연 코스) 지도는 코스만 보여 주므로 없다.
     */
    val myLocation: LatLng?
        get() {
            val here = origin?.takeIf { it.source == OriginSource.CURRENT }?.position ?: return null
            val start = mapCourse?.path?.firstOrNull() ?: return here
            return here.takeIf { Geo.distanceM(it, start) <= NEARBY_COURSE_M }
        }

    /** 지도의 '내 위치' 버튼(현재 위치에서 다시 찾기). 4단계(내 길)는 목표 코스라 출발지를 고르지 않아 없다. */
    val canRelocate: Boolean get() = level != LevelProgress.MAX_LEVEL

    /** 홈 지도를 띄울지. 1~3단계는 늘(받는 중·오류에도 위치를 다시 찾을 수 있게), 4단계는 내 길 코스가 있을 때만. */
    val showMap: Boolean get() = canRelocate || mapCourse != null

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
                    _state.update { it.copy(goal = goal) }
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
        if (!goalLoaded || _state.value.level == LevelProgress.MAX_LEVEL) return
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

    /**
     * 홈 지도의 '내 위치' 버튼: 기억한 위치(1분 재사용)를 쓰지 않고 현재 위치를 새로 받아 지금 단계 코스를 다시 받는다.
     * 목록은 받는 동안 비운다. 위치를 못 받으면 늘 규칙대로 목표 출발지 → 시연 출발지.
     */
    fun relocate() {
        if (!goalLoaded || _state.value.level == LevelProgress.MAX_LEVEL) return
        loadCourses(freshLocation = true)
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
     * [freshLocation]이면 기다리지 않는 첫 값 없이 현재 위치를 새로 물은 값 하나로 받는다([relocate]).
     * 단계 탭·목표 변경·재시도가 새 작업을 시작하면 이전 수집은 취소된다(오래된 결과가 새 목록을 덮지 않게).
     */
    private fun loadCourses(keepList: Boolean = false, freshLocation: Boolean = false) {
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
            var shown: ResolvedOrigin? = if (keep) _state.value.origin else null
            originUpdates(freshLocation).collect { resolved ->
                val prev = shown
                if (prev != null && !movedFrom(prev, resolved)) return@collect
                _state.update { it.copy(origin = resolved) }
                val result = container.courseRepository.recommend(resolved.position, level, _state.value.focus)
                _state.update { it.copy(courses = toCoursesState(result, demoIds), demoCourseIds = demoIds) }
                shown = resolved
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
     * [fresh]면 [com.taraang.app.domain.model.OriginResolver.resolveFresh] 값 하나. 그것이 실패하면 기다리지 않는 값으로 대신한다
     * (목록이 Loading에 남지 않게).
     */
    private fun originUpdates(fresh: Boolean): Flow<ResolvedOrigin> {
        val goal = _state.value.goal
        val resolver = container.originResolver
        if (fresh) {
            return flow {
                val resolved = try {
                    resolver.resolveFresh(goal)
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    container.logger.w(TAG, "fresh origin failed", e)
                    resolver.peek(goal)
                }
                emit(resolved)
            }
        }
        return resolver.updates(goal)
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
