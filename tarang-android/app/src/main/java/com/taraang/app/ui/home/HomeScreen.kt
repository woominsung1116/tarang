package com.taraang.app.ui.home

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.CloudOff
import androidx.compose.material.icons.outlined.History
import androidx.compose.material.icons.outlined.Home
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.MyLocation
import androidx.compose.material.icons.outlined.PlayCircle
import androidx.compose.material.icons.outlined.PinDrop
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material.icons.outlined.Slideshow
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.navigation.toRoute
import com.taraang.app.R
import com.taraang.app.domain.model.Course
import com.taraang.app.domain.model.CourseSource
import com.taraang.app.domain.model.OriginSource
import com.taraang.app.ui.components.courseSourceLabel
import androidx.compose.material.icons.outlined.Info
import com.taraang.app.domain.model.GoalRoute
import com.taraang.app.domain.model.LevelProgress
import com.taraang.app.domain.model.Skill
import com.taraang.app.ui.Format
import com.taraang.app.ui.UiConfig
import com.taraang.app.ui.components.Badge
import com.taraang.app.ui.components.BrandLockup
import com.taraang.app.ui.components.ButtonSize
import com.taraang.app.ui.components.EmptyState
import com.taraang.app.ui.components.ErrorState
import com.taraang.app.ui.components.GraphiteBlock
import com.taraang.app.ui.components.LevelStepper
import com.taraang.app.ui.components.LineRow
import com.taraang.app.ui.components.MetaFlowRow
import com.taraang.app.ui.components.NarrowGutter
import com.taraang.app.ui.components.NavRow
import com.taraang.app.ui.components.NoteBox
import com.taraang.app.ui.components.PrimaryButton
import com.taraang.app.ui.components.RouteThumbnail
import com.taraang.app.ui.components.RowChevron
import com.taraang.app.ui.components.ScreenGutter
import com.taraang.app.ui.components.SecondaryButton
import com.taraang.app.ui.components.SkeletonBlock
import com.taraang.app.ui.components.SkeletonList
import com.taraang.app.ui.components.SkillLine
import com.taraang.app.ui.containerViewModel
import com.taraang.app.ui.navigation.HomeRoute
import com.taraang.app.ui.navigation.PlaceDetailRoute
import com.taraang.app.ui.place.PlaceRow
import com.taraang.app.ui.preview.PreviewData
import com.taraang.app.ui.theme.Graphite
import com.taraang.app.ui.theme.Graphite2
import com.taraang.app.ui.theme.OnGraphite2
import com.taraang.app.ui.theme.OrangeText
import com.taraang.app.ui.theme.TaraangDisplay
import com.taraang.app.ui.theme.TaraangTheme
import com.taraang.app.ui.theme.White
import com.taraang.app.ui.theme.koreanPhrase
import com.taraang.app.ui.theme.tabular

@Composable
fun HomeDestination(
    onOpenCourse: (String) -> Unit,
    onOpenPlace: (String) -> Unit = {},
    onOpenHistory: () -> Unit,
    onOpenGoal: () -> Unit,
    onOpenSettings: () -> Unit,
) {
    val vm = containerViewModel { c, h -> HomeViewModel(c, h.toRoute<HomeRoute>().level) }
    val state by vm.state.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { vm.refreshProgress() }
    // 위치 권한: 안내를 한 번 보이고 확인하면 요청한다. 허용하면 현재 위치 근처로 다시 받는다.
    LocationPermissionGate(onGranted = vm::onLocationGranted)
    HomeScreen(
        state = state,
        onRetry = vm::retry,
        onSelectLevel = vm::selectLevel,
        onToggleDemo = { if (state.demoView) vm.showNearbyCourses() else vm.showDemoCourses() },
        onOpenPtDemo = { vm.openPtDemo(onOpenCourse) },
        onOpenCourse = onOpenCourse,
        onOpenHistory = onOpenHistory,
        onOpenGoal = onOpenGoal,
        onOpenSettings = onOpenSettings,
        onOpenPlace = onOpenPlace,
    )
}

/**
 * A안 홈: 왼쪽 = 브랜드 머리 → 흑연 단계 블록 → 메뉴 3행, 오른쪽 = "오늘의 연습 코스" 큰 제목 → 코스 행(경로 그림 + 이름 + 거리·회전 수).
 * 좁은 화면은 한 줄로 쌓는다.
 */
@Composable
fun HomeScreen(
    state: HomeUiState,
    onRetry: () -> Unit,
    onSelectLevel: (Int) -> Unit = {},
    onToggleDemo: () -> Unit = {},
    onOpenPtDemo: () -> Unit = {},
    onOpenCourse: (String) -> Unit,
    onOpenHistory: () -> Unit,
    onOpenGoal: () -> Unit,
    onOpenSettings: () -> Unit,
    onOpenPlace: (String) -> Unit = {},
) {
    BoxWithConstraints(
        Modifier
            .fillMaxSize()
            .background(White)
            .windowInsetsPadding(WindowInsets.safeDrawing),
    ) {
        val wide = maxWidth >= UiConfig.WideLayoutMinWidth
        if (wide) {
            Row(Modifier.fillMaxSize().padding(horizontal = ScreenGutter)) {
                Column(
                    Modifier
                        .weight(0.42f)
                        .fillMaxHeight()
                        .verticalScroll(rememberScrollState())
                        .padding(vertical = 32.dp),
                ) {
                    SummaryPanel(state, onSelectLevel, onOpenGoal, onOpenHistory, onOpenSettings, onOpenPtDemo)
                }
                Spacer(Modifier.width(48.dp))
                LazyColumn(
                    Modifier.weight(0.58f).fillMaxHeight(),
                    contentPadding = PaddingValues(vertical = 32.dp),
                ) {
                    courseSection(state, onRetry, onOpenCourse, onOpenGoal, onToggleDemo, onOpenPlace)
                }
            }
        } else {
            LazyColumn(
                Modifier.fillMaxSize(),
                contentPadding = PaddingValues(horizontal = NarrowGutter, vertical = 24.dp),
            ) {
                item(key = "summary") {
                    Column(Modifier.padding(bottom = 32.dp)) {
                        SummaryPanel(state, onSelectLevel, onOpenGoal, onOpenHistory, onOpenSettings, onOpenPtDemo)
                    }
                }
                courseSection(state, onRetry, onOpenCourse, onOpenGoal, onToggleDemo, onOpenPlace)
            }
        }
    }
}

/** 브랜드 머리 → 흑연 단계 블록(화면의 유일한 흑연 면) → 목표 경로·지난 주행·설정 메뉴 행. */
@Composable
private fun SummaryPanel(
    state: HomeUiState,
    onSelectLevel: (Int) -> Unit,
    onOpenGoal: () -> Unit,
    onOpenHistory: () -> Unit,
    onOpenSettings: () -> Unit,
    onOpenPtDemo: () -> Unit = {},
) {
    BrandLockup()
    Spacer(Modifier.height(32.dp))
    if (!state.progressLoaded) {
        SkeletonBlock(320.dp)
    } else if (state.progress != null) {
        LevelBlock(state.progress, state.level, onSelectLevel)
    }
    Spacer(Modifier.height(16.dp))
    if (state.goalLoaded) GoalRow(state.goal, onOpenGoal) else SkeletonBlock(160.dp, Modifier.padding(vertical = 16.dp))
    NavRow(Icons.Outlined.History, stringResource(R.string.home_history), onClick = onOpenHistory)
    NavRow(Icons.Outlined.Settings, stringResource(R.string.home_settings), onClick = onOpenSettings)
    // 발표 5분 시연: 하이라이트 로그가 붙은 코스 상세로 바로 간다(가는 선 행, 주 버튼 아님). 로그가 없으면 숨긴다.
    if (state.ptDemoCourseId != null) {
        NavRow(
            Icons.Outlined.Slideshow,
            stringResource(R.string.home_pt_demo),
            subtitle = listOf(stringResource(R.string.home_pt_demo_sub)),
            onClick = onOpenPtDemo,
        )
    }
}

@Composable
private fun LevelBlock(progress: LevelProgress, level: Int, onSelectLevel: (Int) -> Unit) {
    GraphiteBlock(Modifier.fillMaxWidth(), contentPadding = PaddingValues(horizontal = 32.dp, vertical = 40.dp)) {
        Text(
            stringResource(R.string.home_level_title, progress.currentLevel, Format.levelName(progress.currentLevel)),
            style = TaraangDisplay.Hero.koreanPhrase,
            color = White,
        )
        Spacer(Modifier.height(8.dp))
        Text(
            when {
                // 4단계(내 길)는 졸업 개념이 없어 "N / 3 완료" 대신 달린 횟수만 센다.
                progress.currentLevel >= LevelProgress.MAX_LEVEL -> stringResource(R.string.home_level_goal_count, progress.completedCoursesAtLevel)
                progress.canAdvance -> stringResource(R.string.home_level_can_advance)
                else -> stringResource(R.string.home_level_count, progress.completedCoursesAtLevel, progress.requiredToAdvance)
            },
            style = TaraangDisplay.RowSub.tabular.koreanPhrase,
            color = White,
        )
        Spacer(Modifier.height(32.dp))
        LevelStepper(progress, selectedLevel = level, onSelect = onSelectLevel)
        // 미리 보기 줄은 자리를 늘 잡아 둔다(단계 탭을 바꿔도 아래 메뉴가 밀리지 않게). 흑연 위라 면 없이 글자만.
        Spacer(Modifier.height(8.dp))
        Text(
            if (level > progress.currentLevel) stringResource(R.string.home_level_preview, level) else "",
            style = MaterialTheme.typography.bodyMedium,
            fontWeight = FontWeight.SemiBold,
            color = OnGraphite2,
            modifier = Modifier.fillMaxWidth(),
        )
    }
}

@Composable
private fun GoalRow(goal: GoalRoute?, onOpenGoal: () -> Unit) {
    val details = if (goal == null) {
        emptyList()
    } else {
        listOfNotNull(
            Format.skillLine(goal.skills).takeIf { it.isNotEmpty() }?.let { stringResource(R.string.home_goal_skills, it) },
            goal.hardSpots.takeIf { it.isNotEmpty() }?.let { spots ->
                stringResource(R.string.home_goal_hard_spots, spots.joinToString(", ") { it.label })
            },
        )
    }
    NavRow(
        Icons.Outlined.PinDrop,
        goal?.name ?: stringResource(R.string.home_goal_empty_title),
        subtitle = details,
        onClick = onOpenGoal,
    )
}

private fun LazyListScope.courseSection(
    state: HomeUiState,
    onRetry: () -> Unit,
    onOpenCourse: (String) -> Unit,
    onOpenGoal: () -> Unit,
    onToggleDemo: () -> Unit,
    onOpenPlace: (String) -> Unit,
) {
    item(key = "header") {
        Column(Modifier.padding(bottom = 16.dp)) {
            Text(stringResource(R.string.home_courses_title), style = TaraangDisplay.Hero, color = Graphite)
            // 단계와 출발지 기준을 한 줄로(같은 자리, 줄 수는 그대로).
            val level = stringResource(R.string.home_courses_level, state.level, Format.levelName(state.level))
            val basis = if (state.demoView) stringResource(R.string.home_courses_basis_demo) else state.origin?.source?.let { originLabel(it) }
            Text(
                listOfNotNull(level, basis).joinToString(" · "),
                style = TaraangDisplay.RowSub,
                color = Graphite2,
            )
        }
    }
    // 1단계: 장소(내 단지 → 연습 장소)를 순환 코스보다 먼저(공식 연습 순서는 빈 주차장부터). 받지 못했으면 묶음째 숨긴다.
    if (state.showPlaces) {
        item(key = "placesHeader") {
            Text(stringResource(R.string.home_places_title), style = TaraangDisplay.RowTitle, color = Graphite, modifier = Modifier.padding(top = 8.dp))
        }
        state.homeArea?.let {
            item(key = "homeArea") {
                NavRow(Icons.Outlined.Home, stringResource(R.string.home_home_area), onClick = { onOpenPlace(PlaceDetailRoute.HOME_AREA) })
            }
        }
        items(state.places, key = { "place:${it.id}" }) { place ->
            PlaceRow(place, onClick = { onOpenPlace(place.id) })
        }
        item(key = "placesGap") { Spacer(Modifier.height(32.dp)) }
    }
    when (val courses = state.courses) {
        CoursesState.Loading -> item(key = "skeleton") { SkeletonList(count = 3) }
        is CoursesState.Error -> item(key = "error") { ErrorState(courses.message, onRetry) }
        // 4단계(내 길): 목표가 없거나 아직 코스로 만들지 않았다. 목표 경로 화면으로 보낸다.
        is CoursesState.NeedsGoal -> item(key = "needsGoal") {
            if (courses.hasGoal) {
                EmptyState(
                    title = stringResource(R.string.home_goal_needs_course_title),
                    body = stringResource(R.string.home_goal_needs_course_body),
                    icon = Icons.Outlined.PinDrop,
                    action = { PrimaryButton(stringResource(R.string.home_goal_open), onOpenGoal, size = ButtonSize.Large) },
                )
            } else {
                EmptyState(
                    title = stringResource(R.string.home_goal_none_title),
                    body = stringResource(R.string.home_goal_none_body),
                    icon = Icons.Outlined.PinDrop,
                    action = { PrimaryButton(stringResource(R.string.home_goal_register), onOpenGoal, size = ButtonSize.Large) },
                )
            }
        }
        is CoursesState.Empty -> item(key = "empty") {
            EmptyState(
                title = courses.message ?: stringResource(R.string.home_courses_empty_title),
                body = stringResource(R.string.home_courses_empty_body),
                action = { SecondaryButton(stringResource(R.string.action_retry), onRetry) },
            )
        }
        is CoursesState.Loaded -> {
            if (state.levelLocked) {
                item(key = "locked") {
                    NoteBox(
                        listOf(stringResource(R.string.home_level_locked_notice)),
                        icon = Icons.Outlined.Lock,
                        modifier = Modifier.padding(bottom = 12.dp),
                    )
                }
            }
            if (state.showingDemoFar) {
                item(key = "demoFar") {
                    NoteBox(
                        listOf(stringResource(R.string.home_demo_far_notice)),
                        icon = Icons.Outlined.Info,
                        modifier = Modifier.padding(bottom = 12.dp),
                    )
                }
            }
            if (state.showingSavedCourses) {
                item(key = "saved") {
                    NoteBox(
                        listOf(stringResource(R.string.home_saved_courses_notice)),
                        icon = Icons.Outlined.CloudOff,
                        modifier = Modifier.padding(bottom = 12.dp),
                    )
                }
            }
            items(courses.courses, key = { "course:${it.id}" }) { course ->
                CourseRow(
                    course,
                    onClick = { onOpenCourse(course.id) },
                    // 4단계 코스는 목표 경로 그 자체라 "목표 경로의 기술을 연습하는 코스" 안내가 중복이다.
                    goalSkills = if (state.level == LevelProgress.MAX_LEVEL) emptyList() else state.goalSkillsIn(course),
                    hasDemoReplay = state.hasDemoReplay(course),
                    showSource = !state.demoView,
                )
            }
            item(key = "note") {
                Text(
                    // 4단계 코스는 "고른" 연습 코스가 아니라 내 길 그 자체다.
                    stringResource(R.string.course_disclaimer),
                    style = MaterialTheme.typography.bodySmall,
                    color = Graphite2,
                    modifier = Modifier.padding(top = 24.dp),
                )
            }
        }
    }
    // 시연 코스 전환: 코스 목록 아래 보조 행 하나. 서버가 살아 있고 부산이 아니어도 1~3단계 시연 주행을 시작할 수 있게.
    if (state.showDemoToggle) {
        item(key = "demoToggle") {
            NavRow(
                if (state.demoView) Icons.Outlined.MyLocation else Icons.Outlined.PlayCircle,
                stringResource(if (state.demoView) R.string.home_demo_courses_back else R.string.home_demo_courses_show),
                subtitle = if (state.demoView) emptyList() else listOf(stringResource(R.string.home_demo_courses_show_sub)),
                onClick = onToggleDemo,
                modifier = Modifier.padding(top = 16.dp),
            )
        }
    }
}

/**
 * 코스 행(A안): 왼쪽 경로 그림 → 코스 이름(굵게, 2줄까지) → 거리·회전 수(더 크게 굵게) → 기술 한 줄 → 조용한 배지·안내 → chevron.
 * 코스 경고 전문은 상세 화면에 있고, 여기서는 건수만 짧게 알린다.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun CourseRow(
    course: Course,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    goalSkills: List<Skill> = emptyList(),
    hasDemoReplay: Boolean = false,
    /** 출처 배지. 목록 머리 기준 줄이 이미 출처를 말하면(시연 코스 보기) 끈다(같은 정보 두 번 금지). */
    showSource: Boolean = true,
) {
    val turns = remember(course) { course.maneuvers.map { it.position } }
    BoxWithConstraints(modifier.fillMaxWidth()) {
    // 좁은 열에서는 경로 그림을 숨겨 이름·거리 칸이 접히지 않게 한다.
        val showThumbnail = maxWidth >= CourseRowThumbnailMinWidth
        LineRow(onClick = onClick, onClickLabel = stringResource(R.string.course_open), verticalPadding = 24.dp) {
            if (showThumbnail) {
                RouteThumbnail(course.path, turns)
                Spacer(Modifier.width(32.dp))
            }
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text(
                    Format.courseDisplayName(course.title),
                    style = TaraangDisplay.RowName.koreanPhrase,
                    color = Graphite,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    stringResource(R.string.course_meta, Format.distance(course.distanceM), course.maneuvers.size),
                    style = TaraangDisplay.RowTitle.tabular,
                    color = Graphite,
                )
                SkillLine(course.skillCounts, style = TaraangDisplay.RowSub, color = Graphite)
                val sourceLabel = if (showSource) courseSourceLabel(course.source) else null
                if (hasDemoReplay || sourceLabel != null || course.warnings.isNotEmpty()) {
                    MetaFlowRow(Modifier.padding(top = 4.dp)) {
                        if (hasDemoReplay) Badge(stringResource(R.string.course_demo_replay_available), emphasized = true)
                        sourceLabel?.let { Badge(it) }
                        if (course.warnings.isNotEmpty()) {
                            Text(
                                stringResource(R.string.course_warnings_count, course.warnings.size),
                                style = MaterialTheme.typography.bodyMedium.tabular,
                                color = OrangeText,
                                modifier = Modifier.align(Alignment.CenterVertically),
                            )
                        }
                    }
                }
                if (goalSkills.isNotEmpty()) {
                    val names = goalSkills.joinToString("·") { it.label }
                    Text(
                        stringResource(R.string.home_course_goal_focus, names + Format.objectParticle(names)),
                        style = MaterialTheme.typography.bodyMedium,
                        color = OrangeText,
                    )
                }
            }
            Spacer(Modifier.width(24.dp))
            RowChevron()
        }
    }
}

/** 이 폭보다 좁으면 코스 행의 경로 그림을 숨긴다(그림 200 + 간격 32 + 글자 칸 최소 약 360). */
private val CourseRowThumbnailMinWidth = 600.dp

@Preview(widthDp = 1680, heightDp = 1210)
@Composable
private fun HomeWidePreview() {
    TaraangTheme {
        HomeScreen(
            state = HomeUiState(
                progress = PreviewData.progress,
                progressLoaded = true,
                level = 2,
                goal = PreviewData.goal,
                goalLoaded = true,
                courses = CoursesState.Loaded(listOf(PreviewData.course, PreviewData.course.copy(id = "b", source = CourseSource.BUNDLED))),
            ),
            onRetry = {}, onOpenCourse = {}, onOpenHistory = {}, onOpenGoal = {}, onOpenSettings = {},
        )
    }
}

@Preview(widthDp = 720, heightDp = 1200)
@Composable
private fun HomeNarrowLoadingPreview() {
    TaraangTheme {
        HomeScreen(
            state = HomeUiState(progress = PreviewData.progress, progressLoaded = true, level = 2, goal = null, goalLoaded = true, courses = CoursesState.Loading),
            onRetry = {}, onOpenCourse = {}, onOpenHistory = {}, onOpenGoal = {}, onOpenSettings = {},
        )
    }
}

/** 출발지 기준 한마디(홈 코스 제목 아래). */
@Composable
private fun originLabel(source: OriginSource): String = when (source) {
    OriginSource.CURRENT -> stringResource(R.string.origin_current)
    OriginSource.GOAL -> stringResource(R.string.origin_goal)
    OriginSource.DEMO -> stringResource(R.string.origin_demo)
}
