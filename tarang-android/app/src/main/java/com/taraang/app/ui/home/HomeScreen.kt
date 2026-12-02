package com.taraang.app.ui.home

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.shape.CircleShape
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
import androidx.compose.material.icons.outlined.Add
import androidx.compose.material.icons.outlined.CloudOff
import androidx.compose.material.icons.outlined.History
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.MyLocation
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
import com.taraang.app.ui.components.CourseMap
import com.taraang.app.ui.components.LargeIconButton
import com.taraang.app.ui.components.LevelStepper
import com.taraang.app.ui.components.QuietButton
import com.taraang.app.ui.theme.Divider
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
        onRelocate = vm::relocate,
        onOpenPtDemo = { vm.openPtDemo(onOpenCourse) },
        onOpenCourse = onOpenCourse,
        onOpenHistory = onOpenHistory,
        onOpenGoal = onOpenGoal,
        onOpenSettings = onOpenSettings,
    )
}

/**
 * A안 홈: 왼쪽 = 브랜드 머리 → 흑연 단계 블록 → 메뉴 행, 오른쪽 = 내 위치 지도 → "오늘의 연습 코스" 큰 제목 → 코스 행(경로 그림 + 이름 + 거리·회전 수).
 * 내 길(목표 경로)은 단계 블록의 4단계 탭으로만 들어간다. 좁은 화면은 한 줄로 쌓는다.
 */
@Composable
fun HomeScreen(
    state: HomeUiState,
    onRetry: () -> Unit,
    onSelectLevel: (Int) -> Unit = {},
    onRelocate: () -> Unit = {},
    onOpenPtDemo: () -> Unit = {},
    onOpenCourse: (String) -> Unit,
    onOpenHistory: () -> Unit,
    onOpenGoal: () -> Unit,
    onOpenSettings: () -> Unit,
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
                    SummaryPanel(state, onSelectLevel, onOpenHistory, onOpenSettings, onOpenPtDemo)
                }
                Spacer(Modifier.width(48.dp))
                Column(Modifier.weight(0.58f).fillMaxHeight().padding(vertical = 32.dp)) {
                    if (state.showMap) HomeMap(state, onRelocate, Modifier.padding(bottom = 24.dp).fillMaxWidth().height(HomeMapHeight))
                    LazyColumn(Modifier.weight(1f)) {
                        courseSection(state, onRetry, onOpenCourse, onOpenGoal)
                    }
                }
            }
        } else {
            LazyColumn(
                Modifier.fillMaxSize(),
                contentPadding = PaddingValues(horizontal = NarrowGutter, vertical = 24.dp),
            ) {
                item(key = "summary") {
                    Column(Modifier.padding(bottom = 32.dp)) {
                        SummaryPanel(state, onSelectLevel, onOpenHistory, onOpenSettings, onOpenPtDemo)
                    }
                }
                if (state.showMap) {
                    item(key = "map") { HomeMap(state, onRelocate, Modifier.padding(bottom = 24.dp).fillMaxWidth().height(HomeMapHeight)) }
                }
                courseSection(state, onRetry, onOpenCourse, onOpenGoal)
            }
        }
    }
}

/**
 * 홈 지도 높이(단계 탭을 바꿔도 제목 자리가 움직이지 않게 고정). 넓은 화면(앱 영역 약 1700×1160dp)에서 코스가 하나인 1단계가
 * 지도 아래로 스크롤 없이 다 보이는 높이다(코스 행 하나가 약 330~380dp). 코스가 3개인 단계는 지도가 없어도 한 화면에 다 들지 않아
 * 목록을 스크롤한다(HomeScreenRenderTest가 그림으로 남긴다).
 */
private val HomeMapHeight = 340.dp

/**
 * 내 위치 지도: 목록 1위 코스(주황, 코스 상세 지도와 같은 그림)와 내 위치 점이 함께 들어오게 맞춘다. 움직이지 않는 지도.
 * 오른쪽 아래 버튼 하나로 현재 위치를 새로 받아 코스를 다시 찾는다(위치를 옮겨도 앱을 다시 켜지 않게).
 */
@Composable
private fun HomeMap(state: HomeUiState, onRelocate: () -> Unit, modifier: Modifier = Modifier) {
    val course = state.mapCourse
    CourseMap(
        path = course?.path.orEmpty(),
        pins = emptyList(),
        contentDescription = course?.let { stringResource(R.string.course_map_a11y, it.title, it.maneuvers.size) }.orEmpty(),
        modifier = modifier,
        here = state.myLocation,
        interactive = false,
        action = if (state.canRelocate) {
            {
                LargeIconButton(
                    Icons.Outlined.MyLocation,
                    stringResource(R.string.home_relocate),
                    onRelocate,
                    Modifier.background(White, CircleShape).border(1.dp, Divider, CircleShape),
                )
            }
        } else {
            null
        },
    )
}

/** 브랜드 머리 → 흑연 단계 블록(화면의 유일한 흑연 면) → 지난 주행·설정 메뉴 행. */
@Composable
private fun SummaryPanel(
    state: HomeUiState,
    onSelectLevel: (Int) -> Unit,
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

private fun LazyListScope.courseSection(
    state: HomeUiState,
    onRetry: () -> Unit,
    onOpenCourse: (String) -> Unit,
    onOpenGoal: () -> Unit,
) {
    item(key = "header") {
        Column(Modifier.padding(bottom = 16.dp)) {
            Text(stringResource(R.string.home_courses_title), style = TaraangDisplay.Hero, color = Graphite)
            // 단계와 출발지 기준을 한 줄로(같은 자리, 줄 수는 그대로).
            val level = stringResource(R.string.home_courses_level, state.level, Format.levelName(state.level))
            val basis = state.origin?.source?.let { originLabel(it) }
            Text(
                listOfNotNull(level, basis).joinToString(" · "),
                style = TaraangDisplay.RowSub,
                color = Graphite2,
            )
        }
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
                    action = { PrimaryButton(stringResource(R.string.home_goal_register), onOpenGoal, icon = Icons.Outlined.Add, size = ButtonSize.Large) },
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
                )
            }
            // 4단계: 내 길을 바꾸는 진입 하나(목표 경로 화면). 목표는 하나만 쓰므로 추가는 목표가 없을 때만 있다.
            if (state.level == LevelProgress.MAX_LEVEL) {
                item(key = "changeGoal") {
                    QuietButton(stringResource(R.string.home_goal_change), onOpenGoal, Modifier.padding(top = 8.dp), icon = Icons.Outlined.PinDrop)
                }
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
                val sourceLabel = courseSourceLabel(course.source)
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
            state = HomeUiState(progress = PreviewData.progress, progressLoaded = true, level = 2, goal = null, courses = CoursesState.Loading),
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
