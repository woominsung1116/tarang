package com.taraang.app.ui.course

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.Info
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.TipsAndUpdates
import com.taraang.app.domain.model.Skill
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.navigation.toRoute
import com.taraang.app.R
import com.taraang.app.domain.model.Course
import com.taraang.app.domain.model.CourseSource
import com.taraang.app.domain.model.DataConfidence
import com.taraang.app.ui.Format
import com.taraang.app.ui.UiConfig
import com.taraang.app.ui.components.ButtonSize
import com.taraang.app.ui.components.CourseCredit
import com.taraang.app.ui.components.CourseMap
import com.taraang.app.ui.components.courseSourceLabel
import com.taraang.app.ui.components.EmptyState
import com.taraang.app.ui.components.GraphiteBlock
import com.taraang.app.ui.components.LineRow
import com.taraang.app.ui.components.ManeuverStepRow
import com.taraang.app.ui.components.MapLegend
import com.taraang.app.ui.components.MetaFlowRow
import com.taraang.app.ui.components.NarrowGutter
import com.taraang.app.ui.components.NoteBox
import com.taraang.app.ui.components.PrimaryButton
import com.taraang.app.ui.components.QuietButton
import com.taraang.app.ui.components.RoutePin
import com.taraang.app.ui.components.RowChevron
import com.taraang.app.ui.components.ScreenGutter
import com.taraang.app.ui.components.ScreenScaffold
import com.taraang.app.ui.components.SecondaryButton
import com.taraang.app.ui.components.SkeletonBlock
import com.taraang.app.ui.components.TaraangDialog
import com.taraang.app.ui.containerViewModel
import com.taraang.app.ui.navigation.CourseDetailRoute
import com.taraang.app.ui.preview.PreviewData
import com.taraang.app.ui.theme.Graphite
import com.taraang.app.ui.theme.Graphite2
import com.taraang.app.ui.theme.OnGraphite2
import com.taraang.app.ui.theme.Orange
import com.taraang.app.ui.theme.OrangeText
import com.taraang.app.ui.theme.TaraangDisplay
import com.taraang.app.ui.theme.TaraangTheme
import com.taraang.app.ui.theme.White
import com.taraang.app.ui.theme.koreanPhrase
import com.taraang.app.ui.theme.tabular

@Composable
fun CourseDetailDestination(onBack: () -> Unit, onDriveStarted: () -> Unit) {
    val vm = containerViewModel { c, h -> CourseDetailViewModel(c, h.toRoute<CourseDetailRoute>().courseId) }
    val state by vm.state.collectAsStateWithLifecycle()
    val started by rememberUpdatedState(onDriveStarted)
    LaunchedEffect(vm) {
        vm.events.collect { event ->
            when (event) {
                CourseDetailEvent.DriveStarted -> started()
            }
        }
    }
    CourseDetailScreen(
        state = state,
        onBack = onBack,
        onStartNavi = vm::startWithNavigation,
        onStartReplay = vm::startReplay,
        onFallbackReplay = vm::startFallbackReplay,
        onChooseReplay = vm::chooseReplay,
        onDismissReplay = vm::dismissReplayChoices,
        onDismissError = vm::dismissError,
    )
}

@Composable
fun CourseDetailScreen(
    state: CourseDetailUiState,
    onBack: () -> Unit,
    onStartNavi: () -> Unit,
    onStartReplay: () -> Unit,
    onFallbackReplay: () -> Unit,
    onChooseReplay: (String) -> Unit,
    onDismissReplay: () -> Unit,
    onDismissError: () -> Unit,
) {
    val course = state.course
    ScreenScaffold(title = course?.title?.let(Format::courseDisplayName) ?: stringResource(R.string.course_title), onBack = onBack) {
        when {
            state.loading -> Column(Modifier.padding(horizontal = ScreenGutter), verticalArrangement = Arrangement.spacedBy(16.dp)) {
                SkeletonBlock(320.dp)
                SkeletonBlock(120.dp)
            }
            course == null -> EmptyState(
                modifier = Modifier.padding(horizontal = ScreenGutter),
                title = stringResource(R.string.course_not_found),
                body = stringResource(R.string.course_not_found_body),
                action = { SecondaryButton(stringResource(R.string.action_back_home), onBack) },
            )
            else -> CourseBody(course, state, onStartNavi, onStartReplay, onFallbackReplay, onDismissError)
        }
    }
    if (state.replayChoices.isNotEmpty()) {
        ReplayPicker(state.replayChoices, onChooseReplay, onDismissReplay)
    }
}

@Composable
private fun CourseBody(
    course: Course,
    state: CourseDetailUiState,
    onStartNavi: () -> Unit,
    onStartReplay: () -> Unit,
    onFallbackReplay: () -> Unit,
    onDismissError: () -> Unit,
) {
    // 내 길 코스면 사용자가 찍은 지점을 번호 없는 흑연 점으로 더한다(빨강은 차량 경고 전용이라 쓰지 않는다).
    val pins = remember(course, state.hardSpots) {
        course.maneuvers.map { RoutePin(it.position, Orange, "${it.index + 1}") } + state.hardSpots.map { RoutePin(it.position, Graphite) }
    }
    val mapDescription = stringResource(R.string.course_map_a11y, course.title, course.maneuvers.size)
    BoxWithConstraints(Modifier.fillMaxSize()) {
        if (maxWidth >= UiConfig.WideLayoutMinWidth) {
            Row(Modifier.fillMaxSize().padding(start = ScreenGutter, end = ScreenGutter, bottom = 24.dp)) {
                Column(Modifier.weight(0.42f).fillMaxHeight()) {
                    CourseMap(course.path, pins, mapDescription, Modifier.weight(1f).fillMaxWidth(), showAttribution = false)
                    if (state.hardSpots.isNotEmpty()) MapLegend(Graphite, stringResource(R.string.map_legend_my_spot), Modifier.padding(top = 8.dp))
                    CourseCredit(course)
                }
                Spacer(Modifier.width(48.dp))
                Column(Modifier.weight(0.58f).fillMaxHeight()) {
                    Column(Modifier.weight(1f).verticalScroll(rememberScrollState())) {
                        CourseInfo(course)
                    }
                    StartPanel(state, onStartNavi, onStartReplay, onFallbackReplay, onDismissError)
                }
            }
        } else {
            Column(Modifier.fillMaxSize().padding(start = NarrowGutter, end = NarrowGutter, bottom = 16.dp)) {
                Column(Modifier.weight(1f).verticalScroll(rememberScrollState())) {
                    CourseMap(course.path, pins, mapDescription, Modifier.fillMaxWidth().height(360.dp), showAttribution = false)
                    if (state.hardSpots.isNotEmpty()) MapLegend(Graphite, stringResource(R.string.map_legend_my_spot), Modifier.padding(top = 8.dp))
                    CourseCredit(course)
                    Spacer(Modifier.height(24.dp))
                    CourseInfo(course)
                }
                StartPanel(state, onStartNavi, onStartReplay, onFallbackReplay, onDismissError)
            }
        }
    }
}

/** 흑연 띠(거리·회전 수 + 단계·저장 배지) → 기술 한 줄 → 출발 전 확인 메모 → 회전 지점 행 → 면책 문구. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun CourseInfo(course: Course) {
    GraphiteBlock(Modifier.fillMaxWidth(), contentPadding = PaddingValues(horizontal = 32.dp, vertical = 24.dp)) {
        MetaFlowRow(horizontalSpacing = 16.dp) {
            Text(
                stringResource(R.string.course_meta, Format.distance(course.distanceM), course.maneuvers.size),
                style = TaraangDisplay.Hero.tabular,
                color = White,
                modifier = Modifier.align(Alignment.CenterVertically),
            )
            // 흑연 위에는 면을 겹치지 않는다: 단계·저장 여부는 면 없는 OnGraphite2 글자(7.5:1)로.
            Text(
                listOfNotNull(
                    stringResource(R.string.course_level_badge, course.level, Format.levelName(course.level)),
                    courseSourceLabel(course.source),
                ).joinToString(" · "),
                style = TaraangDisplay.RowSub,
                fontWeight = FontWeight.SemiBold,
                color = OnGraphite2,
                modifier = Modifier.align(Alignment.CenterVertically),
            )
        }
    }
    // 기술 요약 줄은 아래 회전 지점 행과 같은 정보라 두지 않는다(같은 정보는 한 번만).
    if (course.warnings.isNotEmpty()) {
        Spacer(Modifier.height(16.dp))
        NoteBox(course.warnings, title = stringResource(R.string.course_warnings_title))
    }
    Spacer(Modifier.height(8.dp))
    if (course.maneuvers.isEmpty()) {
        Text(
            stringResource(R.string.course_maneuvers_empty),
            style = MaterialTheme.typography.bodyMedium,
            color = Graphite2,
            modifier = Modifier.padding(top = 16.dp),
        )
    }
    val unnamed = stringResource(R.string.course_unnamed_street)
    course.maneuvers.sortedBy { it.index }.forEachIndexed { i, m ->
        // 첫 행만 "출발 후 270m"로 뜻을 밝히고, 아래 행은 같은 열의 거리만 둔다(A안).
        val distance = Format.distance(m.distanceFromStartM)
        ManeuverStepRow(
            Format.maneuverLabel(m, unnamed),
            m.skill,
            distance = if (i == 0) stringResource(R.string.course_maneuver_at, distance) else distance,
            // 데이터 근거 수준은 행마다 반복되므로 조용한 글자로만 둔다.
            note = when (m.confidence) {
                DataConfidence.VERIFIED -> null
                DataConfidence.ESTIMATED -> stringResource(R.string.confidence_estimated)
                DataConfidence.UNKNOWN -> stringResource(R.string.confidence_unknown)
            },
        )
    }
    // 서버가 붙인 지역 안내(출처·부족한 정보)는 서버 문구 그대로, 면책 문구와 한 덩어리로 조용히.
    Column(Modifier.padding(top = 16.dp, bottom = 16.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        course.dataNotes.distinct().forEach {
            Text(it, style = MaterialTheme.typography.bodySmall.koreanPhrase, color = Graphite2)
        }
        Text(stringResource(R.string.course_disclaimer), style = MaterialTheme.typography.bodySmall.koreanPhrase, color = Graphite2)
    }
}

/**
 * 아래 고정 영역. 주황 채움 버튼은 하나만: 보통은 "내비로 코스 시작", 내비 시작이 실패해 시연 대체를 권할 때는 그 대체 버튼,
 * 잠긴 단계(내비 불가)에서는 "시연 모드로 주행"이 주 행동이다. 시연 기록이 없는 코스면 시연 버튼을 두지 않는다.
 */
@Composable
private fun StartPanel(
    state: CourseDetailUiState,
    onStartNavi: () -> Unit,
    onStartReplay: () -> Unit,
    onFallbackReplay: () -> Unit,
    onDismissError: () -> Unit,
) {
    val replayAvailable = state.hasDemoReplay != false
    Column(Modifier.padding(top = 16.dp, bottom = 8.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        val notice = when {
            state.errorMessage != null -> state.errorMessage
            state.replayMissing -> stringResource(R.string.replay_missing)
            else -> null
        }
        if (notice != null) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                NoteBox(listOf(notice), icon = Icons.Outlined.ErrorOutline, modifier = Modifier.weight(1f))
                QuietButton(stringResource(R.string.action_ok), onDismissError)
            }
        }
        if (state.offerReplay && replayAvailable) {
            // 실차 신호·내비가 연결되지 않은 경우: 시연 로그로 같은 코스를 보여준다.
            PrimaryButton(
                stringResource(R.string.course_fallback_replay),
                onFallbackReplay,
                loading = state.starting == StartAction.REPLAY,
                enabled = state.starting == null,
                size = ButtonSize.Large,
                modifier = Modifier.fillMaxWidth(),
            )
        }
        if (state.demoFar) {
            NoteBox(listOf(stringResource(R.string.course_demo_far_notice)), icon = Icons.Outlined.Info)
        }
        if (state.locked) NoteBox(listOf(stringResource(R.string.course_locked_notice)), icon = Icons.Outlined.Lock)
        if (!state.naviAvailable && !replayAvailable) NoteBox(listOf(stringResource(R.string.replay_missing)), icon = Icons.Outlined.ErrorOutline)
        // 출발 전 점검 한 문장(지난 실수 → 없으면 연습 기술). 없으면 주차 중 안내.
        val tip = state.preDriveTip?.let { preDriveTipText(it) }
        if (tip != null) {
            NoteBox(listOf(tip), title = stringResource(R.string.pre_drive_tip_title), icon = Icons.Outlined.TipsAndUpdates)
        } else if (state.naviAvailable) {
            Text(stringResource(R.string.course_parked_hint), style = MaterialTheme.typography.bodySmall, color = Graphite2)
        }
        val navi: (@Composable (Modifier) -> Unit)? = if (!state.naviAvailable) null else { m ->
            StartButton(
                primary = !state.offerReplay || !replayAvailable,
                text = stringResource(R.string.course_start_navi),
                onClick = onStartNavi,
                loading = state.starting == StartAction.NAVI,
                enabled = state.starting == null,
                modifier = m,
            )
        }
        val replay: (@Composable (Modifier) -> Unit)? = if (!replayAvailable) null else { m ->
            StartButton(
                primary = !state.naviAvailable && !state.offerReplay,
                text = stringResource(R.string.course_start_replay),
                onClick = onStartReplay,
                loading = state.starting == StartAction.REPLAY,
                enabled = state.starting == null,
                modifier = m,
            )
        }
        // 두 버튼을 나란히 두면 글자가 두 줄로 접히는 폭에서는 위아래로 쌓는다.
        BoxWithConstraints(Modifier.fillMaxWidth()) {
            if (navi != null && replay != null && maxWidth >= StartButtonsSideBySideMinWidth) {
                Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                    navi(Modifier.weight(1f))
                    replay(Modifier.weight(1f))
                }
            } else {
                Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    navi?.invoke(Modifier.fillMaxWidth())
                    replay?.invoke(Modifier.fillMaxWidth())
                }
            }
        }
    }
}

@Composable
private fun preDriveTipText(tip: PreDriveTip): String = when (tip) {
    is PreDriveTip.MissedSignals -> stringResource(R.string.pre_drive_missed_signals, tip.count)
    is PreDriveTip.HardBrakes -> stringResource(R.string.pre_drive_hard_brakes, tip.count)
    is PreDriveTip.FeltHard -> stringResource(R.string.pre_drive_felt_hard, tip.count)
    is PreDriveTip.Practice -> when (tip.skill) {
        Skill.SCHOOL_ZONE -> stringResource(R.string.pre_drive_practice_school)
        Skill.RIGHT_TURN, Skill.LEFT_TURN_SIGNALIZED, Skill.LEFT_TURN_UNKNOWN, Skill.U_TURN, Skill.ROUNDABOUT ->
            stringResource(R.string.pre_drive_practice_turn, tip.skill.label)
        Skill.MERGE, Skill.UNDERGROUND_PARKING -> stringResource(R.string.pre_drive_practice_other, tip.skill.label)
    }
}

/** 시작 버튼 두 개를 한 줄에 둘 최소 폭: 34sp 굵은 9글자("내비로 코스 시작", 약 300) + 좌우 여백 48 = 약 350씩 둘 + 간격 16. */
private val StartButtonsSideBySideMinWidth = 720.dp

/** 시작 버튼 하나(큰 버튼). 화면의 주 행동이면 주황 채움, 아니면 외곽선 보조 버튼. */
@Composable
private fun StartButton(
    primary: Boolean,
    text: String,
    onClick: () -> Unit,
    loading: Boolean,
    enabled: Boolean,
    modifier: Modifier,
) {
    if (primary) {
        PrimaryButton(text, onClick, modifier, enabled = enabled, loading = loading, size = ButtonSize.Large)
    } else {
        SecondaryButton(text, onClick, modifier, enabled = enabled, loading = loading, size = ButtonSize.Large)
    }
}

/** 시연 로그 파일 이름 → 화면에 보일 이름. 모르는 파일은 확장자만 뗀 파일 이름을 그대로 쓴다. */
private val ReplayNames = mapOf(
    "demo_l1_signal_miss" to R.string.replay_name_l1_signal_miss,
    "demo_l2_warning_brake" to R.string.replay_name_l2_warning_brake,
    "demo_l4_goal_run1" to R.string.replay_name_l4_run1,
    "demo_l4_goal_run2" to R.string.replay_name_l4_run2,
)

@Composable
private fun replayDisplayName(asset: String): String {
    val base = Format.assetName(asset)
    return ReplayNames[base]?.let { stringResource(it) } ?: base
}

@Composable
private fun ReplayPicker(choices: List<String>, onChoose: (String) -> Unit, onDismiss: () -> Unit) {
    TaraangDialog(
        title = stringResource(R.string.replay_pick_title),
        onDismiss = onDismiss,
        buttons = { SecondaryButton(stringResource(R.string.action_cancel), onDismiss, Modifier.weight(1f)) },
    ) {
        Column(Modifier.heightIn(max = 480.dp).verticalScroll(rememberScrollState())) {
            choices.forEach { asset ->
                LineRow(onClick = { onChoose(asset) }) {
                    Icon(Icons.Filled.PlayArrow, contentDescription = null, tint = OrangeText, modifier = Modifier.size(40.dp))
                    Spacer(Modifier.width(16.dp))
                    Text(
                        replayDisplayName(asset),
                        style = TaraangDisplay.RowSub,
                        fontWeight = FontWeight.Bold,
                        color = Graphite,
                        modifier = Modifier.weight(1f),
                    )
                    RowChevron()
                }
            }
        }
    }
}

@Preview(widthDp = 1408, heightDp = 792)
@Composable
private fun CourseDetailPreview() {
    TaraangTheme {
        CourseDetailScreen(
            state = CourseDetailUiState(
                loading = false,
                course = PreviewData.course,
                errorMessage = "내비게이션에 코스를 보내지 못했어요.",
                offerReplay = true,
            ),
            onBack = {}, onStartNavi = {}, onStartReplay = {}, onFallbackReplay = {}, onChooseReplay = {},
            onDismissReplay = {}, onDismissError = {},
        )
    }
}

@Preview(widthDp = 720, heightDp = 1200)
@Composable
private fun CourseDetailNotFoundPreview() {
    TaraangTheme {
        CourseDetailScreen(
            state = CourseDetailUiState(loading = false, course = null),
            onBack = {}, onStartNavi = {}, onStartReplay = {}, onFallbackReplay = {}, onChooseReplay = {},
            onDismissReplay = {}, onDismissError = {},
        )
    }
}
