package com.taraang.app.ui.place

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
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.DarkMode
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.Navigation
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
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.navigation.toRoute
import com.taraang.app.R
import com.taraang.app.domain.model.Course
import com.taraang.app.domain.model.PracticePlace
import com.taraang.app.ui.Format
import com.taraang.app.ui.UiConfig
import com.taraang.app.ui.components.Badge
import com.taraang.app.ui.components.ButtonSize
import com.taraang.app.ui.components.CourseMap
import com.taraang.app.ui.components.EmptyState
import com.taraang.app.ui.components.GraphiteBlock
import com.taraang.app.ui.components.LineRow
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
import com.taraang.app.ui.components.fadingVerticalScroll
import com.taraang.app.ui.containerViewModel
import com.taraang.app.ui.navigation.PlaceDetailRoute
import com.taraang.app.ui.theme.Graphite
import com.taraang.app.ui.theme.Graphite2
import com.taraang.app.ui.theme.OnGraphite2
import com.taraang.app.ui.theme.Orange
import com.taraang.app.ui.theme.TaraangDisplay
import com.taraang.app.ui.theme.White
import com.taraang.app.ui.theme.koreanPhrase
import com.taraang.app.ui.theme.tabular

@Composable
fun PlaceDetailDestination(onBack: () -> Unit, onDriveStarted: () -> Unit, onEditHomeArea: () -> Unit) {
    val homeTitle = stringResource(R.string.home_home_area)
    val vm = containerViewModel { c, h -> PlaceDetailViewModel(c, h.toRoute<PlaceDetailRoute>().placeId, homeTitle) }
    val state by vm.state.collectAsStateWithLifecycle()
    val started by rememberUpdatedState(onDriveStarted)
    LaunchedEffect(vm) {
        vm.events.collect { event ->
            when (event) {
                PlaceDetailEvent.DriveStarted -> started()
            }
        }
    }
    PlaceDetailScreen(state, onBack, vm::startPractice, vm::sendEntranceToNavi, vm::dismissError, onEditHomeArea)
}

/**
 * 장소 상세(코스 상세와 같은 배치): 넓은 화면은 왼쪽 지도(장소 범위 원 + 입구) / 오른쪽 흑연 띠(이름·거리) → 태그 → 운영 시간·접근 경고 → 아래 고정 버튼.
 * 주 버튼은 "여기서 연습 시작" 하나, 입구 안내는 외곽선 버튼.
 */
@Composable
fun PlaceDetailScreen(
    state: PlaceDetailUiState,
    onBack: () -> Unit,
    onStart: () -> Unit,
    onSendToNavi: () -> Unit,
    onDismissError: () -> Unit,
    onEditHomeArea: () -> Unit = {},
) {
    val course = state.course
    ScreenScaffold(title = course?.title ?: stringResource(R.string.place_title), onBack = onBack) {
        when {
            state.loading -> Column(Modifier.padding(horizontal = ScreenGutter), verticalArrangement = Arrangement.spacedBy(16.dp)) {
                SkeletonBlock(320.dp)
                SkeletonBlock(120.dp)
            }
            course == null -> EmptyState(
                modifier = Modifier.padding(horizontal = ScreenGutter),
                title = stringResource(R.string.place_not_found),
                body = stringResource(R.string.place_not_found_body),
                action = { SecondaryButton(stringResource(R.string.action_back_home), onBack) },
            )
            else -> PlaceBody(course, state, onStart, onSendToNavi, onDismissError, onEditHomeArea)
        }
    }
}

@Composable
private fun PlaceBody(
    course: Course,
    state: PlaceDetailUiState,
    onStart: () -> Unit,
    onSendToNavi: () -> Unit,
    onDismissError: () -> Unit,
    onEditHomeArea: () -> Unit,
) {
    val area = course.area ?: return
    val ring = remember(area) { area.ring() }
    val entrance = state.place?.entrance
    val pins = remember(course, entrance) { listOfNotNull(RoutePin(area.center, Graphite), entrance?.let { RoutePin(it, Orange) }) }
    val description = stringResource(R.string.place_map_a11y, course.title)
    val map: @Composable (Modifier) -> Unit = { m ->
        Column(m) {
            CourseMap(ring, pins, description, Modifier.weight(1f).fillMaxWidth(), showStart = false)
            if (entrance != null) MapLegend(Orange, stringResource(R.string.place_legend_entrance), Modifier.padding(top = 8.dp))
        }
    }
    BoxWithConstraints(Modifier.fillMaxSize()) {
        if (maxWidth >= UiConfig.WideLayoutMinWidth) {
            Row(Modifier.fillMaxSize().padding(start = ScreenGutter, end = ScreenGutter, bottom = 24.dp)) {
                map(Modifier.weight(0.42f).fillMaxHeight())
                Spacer(Modifier.width(48.dp))
                Column(Modifier.weight(0.58f).fillMaxHeight()) {
                    Column(Modifier.weight(1f).fadingVerticalScroll()) { PlaceInfo(state, onEditHomeArea) }
                    StartPanel(state, onStart, onSendToNavi, onDismissError)
                }
            }
        } else {
            Column(Modifier.fillMaxSize().padding(start = NarrowGutter, end = NarrowGutter, bottom = 16.dp)) {
                Column(Modifier.weight(1f).fadingVerticalScroll()) {
                    map(Modifier.fillMaxWidth().height(360.dp))
                    Spacer(Modifier.height(24.dp))
                    PlaceInfo(state, onEditHomeArea)
                }
                StartPanel(state, onStart, onSendToNavi, onDismissError)
            }
        }
    }
}

/** 흑연 띠(거리 또는 단지 범위) → 태그 → 운영 시간 → 가는 길 경고(서버 문구 그대로) → 안전 고지. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun PlaceInfo(state: PlaceDetailUiState, onEditHomeArea: () -> Unit) {
    val place = state.place
    val home = state.homeArea
    GraphiteBlock(Modifier.fillMaxWidth(), contentPadding = PaddingValues(horizontal = 32.dp, vertical = 24.dp)) {
        Text(
            when {
                place != null -> Format.distance(place.distanceM)
                home != null -> stringResource(R.string.home_area_radius_value, home.radiusM)
                else -> ""
            },
            style = TaraangDisplay.Hero.tabular,
            color = White,
        )
        Text(stringResource(R.string.course_level_badge, 1, Format.levelName(1)), style = TaraangDisplay.RowSub, color = OnGraphite2)
    }
    if (place != null) {
        val tags = place.tags()
        if (tags.isNotEmpty()) {
            MetaFlowRow(Modifier.padding(top = 16.dp)) { tags.forEach { Badge(placeTagText(it), emphasized = it == PlaceTag.OPEN_NOW) } }
        }
        place.hours?.let {
            Text(stringResource(R.string.place_hours, it), style = TaraangDisplay.RowSub, color = Graphite, modifier = Modifier.padding(top = 16.dp))
        }
        val warnings = place.approach?.warnings.orEmpty()
        if (warnings.isNotEmpty()) {
            Spacer(Modifier.height(16.dp))
            NoteBox(warnings, title = stringResource(R.string.course_warnings_title))
        }
    }
    if (home != null) {
        LineRow(onClick = onEditHomeArea, modifier = Modifier.padding(top = 8.dp)) {
            Text(stringResource(R.string.home_area_edit), style = TaraangDisplay.RowTitle, color = Graphite, modifier = Modifier.weight(1f))
            RowChevron()
        }
    }
    Column(Modifier.padding(top = 16.dp, bottom = 16.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Text(stringResource(R.string.course_disclaimer), style = MaterialTheme.typography.bodySmall.koreanPhrase, color = Graphite2)
    }
}

/** 아래 고정: 오류 → 시간대 안내(어두울 때만) → 주차 중 한 줄 → [내비로 입구까지 안내] [여기서 연습 시작]. */
@Composable
private fun StartPanel(state: PlaceDetailUiState, onStart: () -> Unit, onSendToNavi: () -> Unit, onDismissError: () -> Unit) {
    Column(Modifier.padding(top = 16.dp, bottom = 8.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        state.errorMessage?.let { message ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                NoteBox(listOf(message), icon = Icons.Outlined.ErrorOutline, modifier = Modifier.weight(1f))
                QuietButton(stringResource(R.string.action_ok), onDismissError)
            }
        }
        if (state.night) NoteBox(listOf(stringResource(R.string.night_notice)), icon = Icons.Outlined.DarkMode)
        Text(stringResource(R.string.place_hint), style = MaterialTheme.typography.bodySmall.koreanPhrase, color = Graphite2)
        Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
            if (state.canSendToNavi) {
                SecondaryButton(
                    stringResource(R.string.place_send_entrance),
                    onSendToNavi,
                    Modifier.weight(1f),
                    icon = Icons.Outlined.Navigation,
                    enabled = !state.starting,
                    loading = state.sendingToNavi,
                    size = ButtonSize.Large,
                )
            }
            PrimaryButton(
                stringResource(R.string.place_start),
                onStart,
                Modifier.weight(1f),
                enabled = !state.sendingToNavi,
                loading = state.starting,
                size = ButtonSize.Large,
            )
        }
    }
}

@Composable
fun placeTagText(tag: PlaceTag): String = stringResource(
    when (tag) {
        PlaceTag.OPEN_NOW -> R.string.place_open_now
        PlaceTag.CLOSED_NOW -> R.string.place_closed_now
        PlaceTag.FREE -> R.string.place_free
        PlaceTag.PAID -> R.string.place_paid
        PlaceTag.UNDERGROUND -> R.string.place_underground
    },
)

/** 홈 1단계 "연습 장소" 행: 이름(굵게) → 거리 → 아는 태그만 → chevron. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun PlaceRow(place: PracticePlace, onClick: () -> Unit, modifier: Modifier = Modifier) {
    LineRow(modifier, onClick = onClick, onClickLabel = stringResource(R.string.place_open), verticalPadding = 24.dp) {
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(place.name, style = TaraangDisplay.RowName.koreanPhrase, color = Graphite, maxLines = 2, overflow = TextOverflow.Ellipsis)
            Text(Format.distance(place.distanceM), style = TaraangDisplay.RowTitle.tabular, color = Graphite)
            val tags = place.tags()
            if (tags.isNotEmpty()) {
                MetaFlowRow(Modifier.padding(top = 4.dp)) { tags.forEach { Badge(placeTagText(it), emphasized = it == PlaceTag.OPEN_NOW) } }
            }
        }
        Spacer(Modifier.width(24.dp))
        RowChevron()
    }
}
