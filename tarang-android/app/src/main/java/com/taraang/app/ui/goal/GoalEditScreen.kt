package com.taraang.app.ui.goal

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.AutoFixHigh
import androidx.compose.material.icons.filled.MyLocation
import androidx.compose.material.icons.filled.Remove
import androidx.compose.material.icons.filled.Route
import androidx.compose.material.icons.outlined.Delete
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.taraang.app.R
import com.taraang.app.core.LatLng
import com.taraang.app.domain.model.Course
import com.taraang.app.domain.model.Skill
import com.taraang.app.ui.Format
import com.taraang.app.ui.UiConfig
import com.taraang.app.ui.components.ButtonSize
import com.taraang.app.ui.components.ConfirmDialog
import com.taraang.app.ui.components.CourseCredit
import com.taraang.app.ui.components.CourseMap
import com.taraang.app.ui.components.Hairline
import com.taraang.app.ui.components.LargeIconButton
import com.taraang.app.ui.components.LineRow
import com.taraang.app.ui.components.ManeuverStepRow
import com.taraang.app.ui.components.MapLegend
import com.taraang.app.ui.components.NarrowGutter
import com.taraang.app.ui.components.NoteBox
import com.taraang.app.ui.components.PrimaryButton
import com.taraang.app.ui.components.QuietButton
import com.taraang.app.ui.components.RoutePin
import com.taraang.app.ui.components.ScreenGutter
import com.taraang.app.ui.components.ScreenScaffold
import com.taraang.app.ui.components.SecondaryButton
import com.taraang.app.ui.components.SectionHeader
import com.taraang.app.ui.components.SkeletonList
import com.taraang.app.ui.components.TouchTarget
import com.taraang.app.ui.containerViewModel
import com.taraang.app.ui.theme.Graphite
import com.taraang.app.ui.theme.Graphite2
import com.taraang.app.ui.theme.Orange
import com.taraang.app.ui.theme.OrangeText
import com.taraang.app.ui.theme.TaraangDisplay
import com.taraang.app.ui.theme.TaraangTheme
import com.taraang.app.ui.theme.koreanPhrase
import com.taraang.app.ui.theme.tabular

@Composable
fun GoalEditDestination(onBack: () -> Unit, onSaved: () -> Unit) {
    val vm = containerViewModel { c, h -> GoalEditViewModel(c, h) }
    val state by vm.state.collectAsStateWithLifecycle()
    val done by rememberUpdatedState(onSaved)
    LaunchedEffect(vm) {
        vm.events.collect { event ->
            when (event) {
                GoalEditEvent.Done -> done()
            }
        }
    }
    val fallbackSpotLabel = stringResource(R.string.goal_spot_default)
    GoalEditScreen(
        state = state,
        actions = GoalEditActions(
            onTapMap = { vm.addSpotAt(it, fallbackSpotLabel) },
            onManeuverSpot = vm::addSpotFromManeuver,
            onFillCurrentOrigin = vm::fillOriginFromCurrent,
            onBack = onBack,
            onEdit = vm::edit,
            onSkillCount = vm::setSkillCount,
            onAddSpot = vm::addHardSpot,
            onRemoveSpot = vm::removeHardSpot,
            onEditSpot = vm::updateHardSpot,
            onFillDemo = vm::fillDemo,
            onAnalyze = vm::analyzeRoute,
            onSave = vm::save,
            onDelete = vm::delete,
            onDismissError = vm::dismissError,
        ),
    )
}

class GoalEditActions(
    /** 코스 지도에서 누른 곳을 어려운 지점으로(코스 선 40m 안만). */
    val onTapMap: (LatLng) -> Unit = {},
    /** 회전 지점 행을 눌러 그 지점을 어려운 지점으로(지도 탭의 접근성 대안). */
    val onManeuverSpot: (Int) -> Unit = {},
    /** 출발 칸을 차량 현재 위치로 채운다. */
    val onFillCurrentOrigin: () -> Unit = {},
    val onBack: () -> Unit,
    val onEdit: ((GoalForm) -> GoalForm) -> Unit,
    val onSkillCount: (Skill, Int) -> Unit,
    val onAddSpot: () -> Unit,
    val onRemoveSpot: (String) -> Unit,
    val onEditSpot: (String, (HardSpotForm) -> HardSpotForm) -> Unit,
    val onFillDemo: () -> Unit,
    val onAnalyze: () -> Unit,
    val onSave: () -> Unit,
    val onDelete: () -> Unit,
    val onDismissError: () -> Unit,
)

@Composable
fun GoalEditScreen(state: GoalEditUiState, actions: GoalEditActions) {
    var confirmDelete by rememberSaveable { mutableStateOf(false) }
    var confirmLeave by rememberSaveable { mutableStateOf(false) }
    // 바꾼 내용이 있으면 뒤로 갈 때 한 번 묻는다(입력이 말없이 사라지지 않게). 시스템 뒤로 가기도 같다.
    val back = { if (state.dirty && !state.saving) confirmLeave = true else actions.onBack() }
    BackHandler(enabled = state.dirty && !state.saving) { confirmLeave = true }
    ScreenScaffold(
        title = stringResource(if (state.existingId == null) R.string.goal_title_new else R.string.goal_title_edit),
        onBack = back,
        actions = {
            QuietButton(stringResource(R.string.goal_fill_demo), actions.onFillDemo, icon = Icons.Filled.AutoFixHigh)
        },
    ) {
        BoxWithConstraints(Modifier.fillMaxSize()) {
            val wide = maxWidth >= UiConfig.WideLayoutMinWidth
            val gutter = if (wide) ScreenGutter else NarrowGutter
            if (state.loading) {
                SkeletonList(count = 3, modifier = Modifier.padding(horizontal = gutter))
            } else {
                GoalFormBody(state, actions, wide, gutter, onDelete = { confirmDelete = true })
            }
        }
    }
    if (confirmLeave) {
        ConfirmDialog(
            title = stringResource(R.string.goal_leave_confirm_title),
            body = stringResource(R.string.goal_leave_confirm_body),
            confirmText = stringResource(R.string.goal_leave),
            dismissText = stringResource(R.string.goal_keep_editing),
            destructive = true,
            onConfirm = {
                confirmLeave = false
                actions.onBack()
            },
            onDismiss = { confirmLeave = false },
        )
    }
    if (confirmDelete) {
        ConfirmDialog(
            destructive = true,
            title = stringResource(R.string.goal_delete_confirm_title),
            body = stringResource(R.string.goal_delete_confirm_body),
            confirmText = stringResource(R.string.goal_delete),
            dismissText = stringResource(R.string.action_cancel),
            onConfirm = {
                confirmDelete = false
                actions.onDelete()
            },
            onDismiss = { confirmDelete = false },
        )
    }
}

/**
 * 목표 경로(A안 문법): 맨 위에 이 화면이 하는 일을 한 문장으로 크게 → 넓은 화면은 두 열
 * (왼쪽: 이름·출발·도착 입력과 "경로 분석하기" / 오른쪽: 이 길에 있는 기술 결과와 어려운 지점) → 아래 고정 저장(주황 하나).
 */
@Composable
private fun GoalFormBody(state: GoalEditUiState, actions: GoalEditActions, wide: Boolean, gutter: Dp, onDelete: () -> Unit) {
    val f = state.form
    val errors = state.errors
    val inputs: @Composable () -> Unit = {
        Column(verticalArrangement = Arrangement.spacedBy(24.dp)) {
            Field(
                label = stringResource(R.string.goal_name),
                value = f.name,
                error = errors["name"],
                onChange = { v -> actions.onEdit { it.copy(name = v) } },
                numeric = false,
            )
            PointFields(
                title = stringResource(R.string.goal_origin),
                lat = f.originLat, lon = f.originLon,
                latError = errors["originLat"], lonError = errors["originLon"],
                onLat = { v -> actions.onEdit { it.copy(originLat = v) } },
                onLon = { v -> actions.onEdit { it.copy(originLon = v) } },
                trailing = {
                    SecondaryButton(
                        stringResource(R.string.goal_fill_current),
                        actions.onFillCurrentOrigin,
                        icon = Icons.Filled.MyLocation,
                        loading = state.locating,
                    )
                },
            )
            if (state.locationUnavailable) {
                NoteBox(
                    listOf(stringResource(R.string.goal_location_unavailable)),
                    icon = Icons.Outlined.ErrorOutline,
                    modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite },
                )
            }
            PointFields(
                title = stringResource(R.string.goal_destination),
                lat = f.destLat, lon = f.destLon,
                latError = errors["destLat"], lonError = errors["destLon"],
                onLat = { v -> actions.onEdit { it.copy(destLat = v) } },
                onLon = { v -> actions.onEdit { it.copy(destLon = v) } },
            )
            SecondaryButton(
                stringResource(if (state.analysis == RouteAnalysis.NotRun) R.string.goal_analyze else R.string.goal_analyze_again),
                actions.onAnalyze,
                icon = Icons.Filled.Route,
                loading = state.analysis == RouteAnalysis.Running,
                size = ButtonSize.Large,
                modifier = Modifier.fillMaxWidth(),
            )
        }
    }
    val results: @Composable () -> Unit = {
        Column(verticalArrangement = Arrangement.spacedBy(16.dp)) {
            SectionHeader(stringResource(R.string.goal_skills))
            AnalysisResult(state, actions)
            state.course?.let { GoalCourse(it, f.hardSpots, state, actions) }
            Spacer(Modifier.height(16.dp))
            SectionHeader(stringResource(R.string.goal_hard_spots)) {
                SecondaryButton(
                    stringResource(R.string.goal_add_spot),
                    actions.onAddSpot,
                    icon = Icons.Filled.Add,
                    enabled = state.canAddSpot,
                )
            }
            if (f.hardSpots.isEmpty()) {
                Text(stringResource(R.string.goal_hard_spots_empty), style = MaterialTheme.typography.bodyMedium, color = Graphite2)
            }
            f.hardSpots.forEach { spot ->
                HardSpotFields(spot, errors, actions, withCoordinates = state.course == null)
            }
        }
    }
    val scroll = rememberScrollState()
    // 저장을 눌렀는데 고칠 칸이 있으면 맨 위(입력 칸)로 올린다. 오류가 화면 밖에 있어도 반응이 보이게.
    LaunchedEffect(state.errors.keys) { if (state.errors.isNotEmpty()) scroll.animateScrollTo(0) }
    Column(Modifier.fillMaxSize()) {
        Column(
            Modifier.weight(1f).fillMaxWidth().verticalScroll(scroll).padding(start = gutter, end = gutter, top = 8.dp, bottom = 24.dp),
            verticalArrangement = Arrangement.spacedBy(32.dp),
        ) {
            Text(stringResource(R.string.goal_intro), style = TaraangDisplay.RowName.koreanPhrase, color = Graphite)
            if (wide) {
                Row {
                    Column(Modifier.weight(1f)) { inputs() }
                    Spacer(Modifier.width(64.dp))
                    Column(Modifier.weight(1f)) { results() }
                }
            } else {
                inputs()
                results()
            }
        }
        Column(Modifier.padding(start = gutter, end = gutter, top = 16.dp, bottom = 24.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            if (state.errorMessage != null) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    NoteBox(listOf(state.errorMessage), icon = Icons.Outlined.ErrorOutline, modifier = Modifier.weight(1f))
                    QuietButton(stringResource(R.string.action_ok), actions.onDismissError)
                }
            }
            if (state.errors.isNotEmpty()) {
                NoteBox(
                    listOf(stringResource(R.string.goal_errors_summary, state.errors.size)),
                    icon = Icons.Outlined.ErrorOutline,
                    modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite },
                )
            }
            Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                PrimaryButton(
                    stringResource(R.string.action_save),
                    actions.onSave,
                    loading = state.saving,
                    size = ButtonSize.Large,
                    modifier = Modifier.weight(1f),
                )
                if (state.existingId != null) {
                    SecondaryButton(
                        stringResource(R.string.goal_delete),
                        onDelete,
                        icon = Icons.Outlined.Delete,
                        enabled = !state.saving,
                        size = ButtonSize.Large,
                    )
                }
            }
        }
    }
}

/**
 * 분석으로 만든 내 길 코스: 지도(경로 + 회전 번호 + 내가 찍은 지점) → 찍는 방법 안내 → 회전 지점 행(누르면 그 지점을 어려운 지점으로).
 */
@Composable
private fun GoalCourse(course: Course, spots: List<HardSpotForm>, state: GoalEditUiState, actions: GoalEditActions) {
    val spotPins = spots.mapNotNull { s ->
        val la = GoalEditViewModel.parseCoordinate(s.lat)
        val lo = GoalEditViewModel.parseCoordinate(s.lon)
        if (la != null && lo != null) RoutePin(LatLng(la, lo), Graphite) else null
    }
    val pins = remember(course, spotPins) { course.maneuvers.map { RoutePin(it.position, Orange, "${it.index + 1}") } + spotPins }
    val unnamed = stringResource(R.string.course_unnamed_street)
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        CourseMap(
            course.path,
            pins,
            stringResource(R.string.course_map_a11y, course.title, course.maneuvers.size),
            Modifier.fillMaxWidth().height(360.dp),
            onTap = if (state.canAddSpot) actions.onTapMap else null,
            showAttribution = false,
        )
        CourseCredit(course)
        MapLegend(Graphite, stringResource(R.string.map_legend_my_spot))
        Text(stringResource(R.string.goal_spot_how), style = MaterialTheme.typography.bodyMedium.koreanPhrase, color = Graphite2)
        if (state.spotTooFar) {
            NoteBox(
                listOf(stringResource(R.string.goal_spot_too_far)),
                icon = Icons.Outlined.ErrorOutline,
                modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite },
            )
        }
        course.maneuvers.sortedBy { it.index }.forEachIndexed { i, m ->
            val distance = Format.distance(m.distanceFromStartM)
            ManeuverStepRow(
                Format.maneuverLabel(m, unnamed),
                m.skill,
                distance = if (i == 0) stringResource(R.string.course_maneuver_at, distance) else distance,
                note = null,
                onClick = if (state.canAddSpot) ({ actions.onManeuverSpot(m.index) }) else null,
                onClickLabel = stringResource(R.string.goal_spot_add_turn),
            )
        }
    }
}

@Composable
private fun AnalysisResult(state: GoalEditUiState, actions: GoalEditActions) {
    val skills = state.form.skills.filterValues { it > 0 }
    val analysis = state.analysis
    Column(
        verticalArrangement = Arrangement.spacedBy(12.dp),
        modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite },
    ) {
        when {
            analysis == RouteAnalysis.Running ->
                Text(stringResource(R.string.goal_analyzing), style = MaterialTheme.typography.bodyMedium, color = Graphite2)
            analysis is RouteAnalysis.Failed ->
                NoteBox(listOf(analysis.message, stringResource(R.string.goal_analyze_failed_manual)), icon = Icons.Outlined.ErrorOutline)
            analysis == RouteAnalysis.NotRun && skills.isEmpty() ->
                Text(stringResource(R.string.goal_skills_hint), style = MaterialTheme.typography.bodyMedium, color = Graphite2)
            skills.isEmpty() ->
                Text(stringResource(R.string.goal_analyze_none), style = MaterialTheme.typography.bodyMedium, color = Graphite)
            else -> {
                val parts = Format.sortedSkills(skills).map { (skill, n) -> stringResource(R.string.goal_skill_count, skill.label, n) }
                Text(
                    stringResource(R.string.goal_analyze_summary, parts.joinToString(", ")),
                    style = MaterialTheme.typography.bodyLarge.tabular,
                    color = Graphite,
                )
            }
        }
        if (state.analysisStale) {
            Text(stringResource(R.string.goal_analyze_stale), style = MaterialTheme.typography.bodyMedium, color = OrangeText)
        }
        if (state.manualSkillsEnabled) {
            Skill.entries.chunked(2).forEach { pair ->
                Row(horizontalArrangement = Arrangement.spacedBy(24.dp)) {
                    pair.forEach { skill ->
                        SkillStepper(skill, state.form.skills[skill] ?: 0, { actions.onSkillCount(skill, it) }, Modifier.weight(1f))
                    }
                    if (pair.size == 1) Spacer(Modifier.weight(1f))
                }
            }
        }
    }
}

@Composable
private fun PointFields(
    title: String,
    lat: String,
    lon: String,
    latError: GoalFieldError?,
    lonError: GoalFieldError?,
    onLat: (String) -> Unit,
    onLon: (String) -> Unit,
    trailing: (@Composable () -> Unit)? = null,
) {
    // 위도·경도 두 칸은 제목 하나 아래 한 묶음으로. 제목 줄 오른쪽에 보조 동작(현재 위치로 채우기)을 둔다.
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(title, style = TaraangDisplay.RowSub, fontWeight = FontWeight.Bold, color = Graphite, modifier = Modifier.weight(1f))
            trailing?.invoke()
        }
        Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
            Field(stringResource(R.string.goal_lat), lat, latError, onLat, numeric = true, modifier = Modifier.weight(1f))
            Field(stringResource(R.string.goal_lon), lon, lonError, onLon, numeric = true, modifier = Modifier.weight(1f))
        }
    }
}

/** 어려운 지점 하나: 이름 + 삭제, 위도·경도. 면 없이 아래 가는 선으로 지점끼리 나눈다. */
@Composable
private fun HardSpotFields(spot: HardSpotForm, errors: Map<String, GoalFieldError>, actions: GoalEditActions, withCoordinates: Boolean) {
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Field(
                stringResource(R.string.goal_spot_label),
                spot.label,
                errors["spot:${spot.key}:label"],
                { v -> actions.onEditSpot(spot.key) { it.copy(label = v) } },
                numeric = false,
                modifier = Modifier.weight(1f),
            )
            Spacer(Modifier.width(8.dp))
            LargeIconButton(Icons.Outlined.Delete, stringResource(R.string.goal_remove_spot), { actions.onRemoveSpot(spot.key) })
        }
        // 코스가 있으면 지점은 지도·회전 지점으로 찍으므로 좌표 칸은 코스가 없을 때의 대체 수단으로만 둔다.
        if (withCoordinates) Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
            Field(
                stringResource(R.string.goal_lat), spot.lat, errors["spot:${spot.key}:lat"],
                { v -> actions.onEditSpot(spot.key) { it.copy(lat = v) } },
                numeric = true, modifier = Modifier.weight(1f),
            )
            Field(
                stringResource(R.string.goal_lon), spot.lon, errors["spot:${spot.key}:lon"],
                { v -> actions.onEditSpot(spot.key) { it.copy(lon = v) } },
                numeric = true, modifier = Modifier.weight(1f),
            )
        }
        Hairline(Modifier.padding(top = 12.dp))
    }
}

/** 기술 하나의 횟수 조절 행. 면 없이 선으로 나눈다. */
@Composable
private fun SkillStepper(skill: Skill, count: Int, onCount: (Int) -> Unit, modifier: Modifier) {
    LineRow(modifier, verticalPadding = 0.dp) {
        Text(skill.label, style = MaterialTheme.typography.bodyMedium.koreanPhrase, color = Graphite, modifier = Modifier.weight(1f))
        LargeIconButton(Icons.Filled.Remove, stringResource(R.string.goal_skill_less, skill.label), { onCount(count - 1) })
        Text(
            "$count",
            style = MaterialTheme.typography.titleLarge.tabular,
            color = if (count > 0) OrangeText else Graphite2,
            textAlign = TextAlign.Center,
            modifier = Modifier.widthIn(min = 32.dp),
        )
        LargeIconButton(Icons.Filled.Add, stringResource(R.string.goal_skill_more, skill.label), {
            if (count < UiConfig.SKILL_COUNT_MAX) onCount(count + 1)
        })
    }
}

@Composable
private fun Field(
    label: String,
    value: String,
    error: GoalFieldError?,
    onChange: (String) -> Unit,
    numeric: Boolean,
    modifier: Modifier = Modifier.fillMaxWidth(),
) {
    // 라벨은 입력란 안이 아니라 위에 굵게 둔다(입력하면 사라지지 않게).
    Column(modifier, verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(label, style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.Bold, color = Graphite)
        OutlinedTextField(
            value = value,
            onValueChange = onChange,
            modifier = Modifier.fillMaxWidth().heightIn(min = TouchTarget),
            textStyle = MaterialTheme.typography.bodyLarge,
            singleLine = true,
            isError = error != null,
            // 오류는 빨강(차량 경고 전용) 대신 OrangeText 테두리·글자 + 경고 아이콘 + 문구로 알린다.
            trailingIcon = error?.let { { Icon(Icons.Outlined.ErrorOutline, contentDescription = null, tint = OrangeText) } },
            supportingText = error?.let { { Text(errorText(it), style = MaterialTheme.typography.bodySmall) } },
            keyboardOptions = KeyboardOptions(
                keyboardType = if (numeric) KeyboardType.Decimal else KeyboardType.Text,
                imeAction = ImeAction.Next,
            ),
            shape = RoundedCornerShape(16.dp),
            colors = OutlinedTextFieldDefaults.colors(
                focusedBorderColor = Orange,
                cursorColor = Orange,
                errorBorderColor = OrangeText,
                errorCursorColor = OrangeText,
                errorSupportingTextColor = OrangeText,
                errorTrailingIconColor = OrangeText,
            ),
        )
    }
}

@Composable
private fun errorText(error: GoalFieldError): String = when (error) {
    GoalFieldError.NAME_REQUIRED -> stringResource(R.string.goal_error_name)
    GoalFieldError.TOO_LONG -> stringResource(R.string.goal_error_too_long)
    GoalFieldError.NOT_A_NUMBER -> stringResource(R.string.goal_error_number)
    GoalFieldError.OUTSIDE_KOREA -> stringResource(R.string.goal_error_korea)
    GoalFieldError.LABEL_REQUIRED -> stringResource(R.string.goal_error_label)
}

@Preview(widthDp = 1408, heightDp = 792)
@Composable
private fun GoalEditPreview() {
    TaraangTheme {
        GoalEditScreen(
            state = GoalEditUiState(
                loading = false,
                existingId = "g",
                form = GoalForm(
                    name = "회사 지하주차장 가기",
                    originLat = "35.231", originLon = "129.084",
                    destLat = "35.2205", destLon = "200",
                    skills = mapOf(Skill.LEFT_TURN_SIGNALIZED to 2, Skill.MERGE to 1),
                    hardSpots = listOf(HardSpotForm(key = "a", label = "지하주차장 입구", lat = "35.2205", lon = "129.0868")),
                ),
                errors = mapOf("destLon" to GoalFieldError.OUTSIDE_KOREA, "destLat" to GoalFieldError.OUTSIDE_KOREA),
                analysis = RouteAnalysis.Done,
            ),
            actions = GoalEditActions(onBack = {}, onEdit = {}, onSkillCount = { _, _ -> }, onAddSpot = {}, onRemoveSpot = {}, onEditSpot = { _, _ -> }, onFillDemo = {}, onAnalyze = {}, onSave = {}, onDelete = {}, onDismissError = {}),
        )
    }
}
