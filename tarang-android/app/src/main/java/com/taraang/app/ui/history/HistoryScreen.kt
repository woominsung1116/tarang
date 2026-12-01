package com.taraang.app.ui.history

import androidx.compose.foundation.lazy.rememberLazyListState
import com.taraang.app.ui.components.fadeBottomEdge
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
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.History
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import androidx.lifecycle.ViewModel
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewModelScope
import com.taraang.app.R
import com.taraang.app.core.getOrNull
import com.taraang.app.core.userMessage
import com.taraang.app.di.AppContainer
import com.taraang.app.domain.model.Course
import com.taraang.app.domain.model.PRACTICE_COURSE_ID_PREFIX
import com.taraang.app.domain.model.isPracticeArea
import com.taraang.app.domain.model.DriveEventType
import com.taraang.app.domain.model.DriveSession
import com.taraang.app.domain.model.SignalMode
import com.taraang.app.ui.Format
import com.taraang.app.ui.ReadFailure
import com.taraang.app.ui.UiConfig
import com.taraang.app.ui.components.Badge
import com.taraang.app.ui.components.EmptyState
import com.taraang.app.ui.components.ErrorState
import com.taraang.app.ui.components.GraphiteBlock
import com.taraang.app.ui.components.LineRow
import com.taraang.app.ui.components.MetaFlowRow
import com.taraang.app.ui.components.NarrowGutter
import com.taraang.app.ui.components.RouteThumbnail
import com.taraang.app.ui.components.RowChevron
import com.taraang.app.ui.components.ScreenGutter
import com.taraang.app.ui.components.ScreenScaffold
import com.taraang.app.ui.components.SkeletonList
import com.taraang.app.ui.containerViewModel
import com.taraang.app.ui.guard
import com.taraang.app.ui.preview.PreviewData
import com.taraang.app.ui.theme.Graphite
import com.taraang.app.ui.theme.Graphite2
import com.taraang.app.ui.theme.OnGraphite2
import com.taraang.app.ui.theme.OrangeText
import com.taraang.app.ui.theme.TaraangDisplay
import com.taraang.app.ui.theme.TaraangTheme
import com.taraang.app.ui.theme.WarningRed
import com.taraang.app.ui.theme.White
import com.taraang.app.ui.theme.koreanPhrase
import com.taraang.app.ui.theme.tabular
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.catch
import kotlinx.coroutines.flow.flatMapLatest
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.onStart
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update

sealed interface HistoryUiState {
    data object Loading : HistoryUiState
    data class Loaded(val items: List<HistoryItem>) : HistoryUiState
    data class Error(val message: String) : HistoryUiState
}

@OptIn(ExperimentalCoroutinesApi::class)
class HistoryViewModel(private val container: AppContainer) : ViewModel() {
    /** courseId → 코스. 코스를 못 찾으면 null을 기억해 다시 묻지 않는다(코스마다 한 번). */
    private val courses = mutableMapOf<String, Course?>()

    /** 값이 바뀔 때마다 sessions를 다시 구독한다(오류 후 재시도). */
    private val attempt = MutableStateFlow(0)

    val state: StateFlow<HistoryUiState> = attempt
        .flatMapLatest {
            container.driveRepository.sessions
                .map { sessions -> HistoryUiState.Loaded(toItems(sessions)) as HistoryUiState }
                .onStart { emit(HistoryUiState.Loading) }
                .catch { e ->
                    container.logger.w(TAG, "sessions flow failed", e)
                    emit(HistoryUiState.Error(ReadFailure.userMessage()))
                }
        }
        .stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), HistoryUiState.Loading)

    fun retry() = attempt.update { it + 1 }

    // 같은 id가 두 번 오면 목록 key가 충돌하므로 첫 번째만 남긴다.
    // 결과 요약용 기록 수는 목록마다 한 번에 읽는다(세션마다 묻지 않는다). 읽기에 실패하면 요약 없이 보여 준다.
    private suspend fun toItems(sessions: List<DriveSession>): List<HistoryItem> {
        val counts = container.logger.guard(TAG, "eventCounts") { container.driveRepository.eventCounts() }.getOrNull()
            ?.getOrNull().orEmpty()
        return sessions.distinctBy { it.id }.sortedByDescending { it.startedAtMs }.map { s ->
            val course = courses.getOrPut(s.courseId) {
                // 장소 연습 세션은 코스 저장소에 없어 그 세션의 스냅샷으로 이름을 찾는다(같은 id는 같은 장소).
                if (s.courseId.startsWith(PRACTICE_COURSE_ID_PREFIX)) {
                    container.logger.guard(TAG, "session course") { container.driveRepository.sessionCourse(s.id) }.getOrNull()
                } else {
                    container.logger.guard(TAG, "course get") { container.courseRepository.get(s.courseId) }.getOrNull()
                }
            }
            HistoryItem(s, course, counts[s.id].orEmpty())
        }
    }

    private companion object {
        const val TAG = "HistoryVM"
    }
}

@Composable
fun HistoryDestination(onBack: () -> Unit, onOpenSession: (String) -> Unit) {
    val vm = containerViewModel { c, _ -> HistoryViewModel(c) }
    val state by vm.state.collectAsStateWithLifecycle()
    HistoryScreen(state, onBack, onOpenSession, onRetry = vm::retry)
}

/**
 * 지난 주행(홈 A안과 같은 문법): 왼쪽 흑연 블록에 목록에서 바로 세는 요약, 오른쪽에 날짜별로 묶은 주행 행.
 * 행은 시각을 크게, 코스 이름·거리·시간은 보조, 오른쪽에 그 주행의 결과 요약과 상태 배지.
 */
@Composable
fun HistoryScreen(state: HistoryUiState, onBack: () -> Unit, onOpenSession: (String) -> Unit, onRetry: () -> Unit) {
    ScreenScaffold(title = stringResource(R.string.history_title), onBack = onBack) {
        BoxWithConstraints(Modifier.fillMaxSize()) {
            val wide = maxWidth >= UiConfig.WideLayoutMinWidth
            val gutter = if (wide) ScreenGutter else NarrowGutter
            val items = (state as? HistoryUiState.Loaded)?.items
            if (wide) {
                Row(Modifier.fillMaxSize().padding(horizontal = gutter)) {
                    Column(Modifier.weight(0.32f).fillMaxHeight().verticalScroll(rememberScrollState()).padding(bottom = 32.dp)) {
                        if (items != null) TotalsBlock(HistoryRows.totals(items))
                    }
                    Spacer(Modifier.width(48.dp))
                    val list = rememberLazyListState()
                    LazyColumn(Modifier.weight(0.68f).fillMaxHeight().fadeBottomEdge(list), state = list, contentPadding = PaddingValues(bottom = 32.dp)) {
                        listContent(state, onOpenSession, onRetry)
                    }
                }
            } else {
                val list = rememberLazyListState()
                LazyColumn(Modifier.fillMaxSize().fadeBottomEdge(list), state = list, contentPadding = PaddingValues(start = gutter, end = gutter, bottom = 32.dp)) {
                    if (items != null && items.isNotEmpty()) item(key = "totals") { TotalsBlock(HistoryRows.totals(items), Modifier.padding(bottom = 24.dp)) }
                    listContent(state, onOpenSession, onRetry)
                }
            }
        }
    }
}

private fun LazyListScope.listContent(state: HistoryUiState, onOpenSession: (String) -> Unit, onRetry: () -> Unit) {
    when (state) {
        HistoryUiState.Loading -> item(key = "loading") { SkeletonList(count = 4) }
        is HistoryUiState.Error -> item(key = "error") { ErrorState(state.message, onRetry = onRetry) }
        is HistoryUiState.Loaded -> if (state.items.isEmpty()) {
            item(key = "empty") {
                EmptyState(
                    title = stringResource(R.string.history_empty_title),
                    body = stringResource(R.string.history_empty_body),
                    icon = Icons.Outlined.History,
                )
            }
        } else {
            // 묶음 키는 연도까지 포함한 날짜(작년 같은 날과 섞이지 않게).
            HistoryRows.byDay(state.items) { Format.dayKey(it) }.forEach { (day, rows) ->
                item(key = "day:$day") { DayHeader(rows.first().session.startedAtMs) }
                items(rows, key = { it.session.id }) { item -> HistoryRow(item) { onOpenSession(item.session.id) } }
            }
        }
    }
}

/** 흑연 블록 요약: "주행 N회" 크게, 그 아래 완주·코스 일부만·중단 수. 목록에서 바로 세는 값만. */
@Composable
private fun TotalsBlock(totals: HistoryRows.Totals, modifier: Modifier = Modifier) {
    GraphiteBlock(modifier.fillMaxWidth()) {
        Text(stringResource(R.string.history_total, totals.all), style = TaraangDisplay.Hero.tabular, color = White)
        Spacer(Modifier.height(24.dp))
        TotalLine(stringResource(R.string.history_total_completed), totals.completed, emphasized = true)
        TotalLine(stringResource(R.string.review_partial), totals.partial)
        TotalLine(stringResource(R.string.session_interrupted), totals.interrupted)
        TotalLine(stringResource(R.string.history_total_replay), totals.replay)
    }
    Text(
        stringResource(R.string.settings_history_hint),
        style = MaterialTheme.typography.bodySmall,
        color = Graphite2,
        modifier = Modifier.padding(top = 16.dp),
    )
}

@Composable
private fun TotalLine(label: String, count: Int, emphasized: Boolean = false) {
    Row(Modifier.fillMaxWidth().padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(label, style = TaraangDisplay.RowSub, color = if (emphasized) White else OnGraphite2, modifier = Modifier.weight(1f))
        Text(
            stringResource(R.string.count_times, count),
            style = TaraangDisplay.RowName.tabular,
            color = if (emphasized) White else OnGraphite2,
        )
    }
}

@Composable
private fun DayHeader(epochMs: Long) {
    // 화면을 연 채 자정을 넘기면 "오늘"이 바뀌도록 1분마다 다시 본다.
    val now by produceState(System.currentTimeMillis()) {
        while (true) {
            delay(60_000)
            value = System.currentTimeMillis()
        }
    }
    Text(
        if (Format.sameDay(epochMs, now)) stringResource(R.string.history_today) else Format.date(epochMs),
        style = TaraangDisplay.RowName,
        color = Graphite,
        modifier = Modifier.padding(top = 24.dp, bottom = 4.dp).semantics { heading() },
    )
}

/**
 * 주행 한 줄: 경로 그림(코스를 알 때) → 시각 크게 → 코스 이름·거리·주행 시간 → 오른쪽 결과 요약·상태 배지 → chevron.
 * 중단·코스 일부만 주행은 그림과 시각을 흐리게 해 덜 중요하게 보이게 한다(글자 대비는 그대로 지킨다).
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun HistoryRow(item: HistoryItem, onClick: () -> Unit) {
    val session = item.session
    val quiet = session.interrupted || item.partial
    val course = item.course
    BoxWithConstraints(Modifier.fillMaxWidth()) {
        // 폭이 모자라면 그림을 숨기고, 결과 요약·배지를 글자 아래 줄로 내린다(고정 폭 합이 열을 넘지 않게).
        val roomy = maxWidth >= HistoryRowRoomyWidth
        val showThumbnail = course != null && maxWidth >= HistoryRowThumbnailWidth
        val summary: @Composable (Modifier, Alignment.Horizontal) -> Unit = { m, align ->
            Column(m, horizontalAlignment = align, verticalArrangement = Arrangement.spacedBy(8.dp)) {
                HistoryRows.highlights(item.counts).forEach { HighlightText(it) }
                MetaFlowRow(horizontalSpacing = 8.dp) {
                    if (session.mode == SignalMode.REPLAY) Badge(stringResource(R.string.session_mode_replay))
                    if (session.interrupted) Badge(stringResource(R.string.session_interrupted))
                    if (item.partial) Badge(stringResource(R.string.review_partial))
                }
            }
        }
        LineRow(onClick = onClick, verticalPadding = 20.dp) {
            if (showThumbnail && course != null) {
                val turns = remember(course) { course.maneuvers.map { it.position } }
                RouteThumbnail(course.path, turns, Modifier.alpha(if (quiet) 0.4f else 1f), width = 160.dp, height = 108.dp)
                Spacer(Modifier.width(24.dp))
            }
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text(
                    Format.time(session.startedAtMs),
                    style = TaraangDisplay.RowTitle.tabular,
                    color = if (quiet) Graphite2 else Graphite,
                )
                Text(
                    course?.title?.let(Format::courseDisplayName)
                        // 내 단지를 지우면 지난 내 단지 세션의 스냅샷(좌표)을 비운다: 이름만 남긴다.
                        ?: stringResource(if (session.courseId.startsWith(com.taraang.app.domain.model.HOME_AREA_COURSE_ID)) R.string.home_area_title else R.string.review_unknown_course),
                    style = TaraangDisplay.RowSub.koreanPhrase,
                    color = Graphite,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                )
                // 장소 연습은 거리가 없다(0m를 보이지 않는다).
                val meta = listOfNotNull(course?.takeUnless { it.isPracticeArea }?.let { Format.distance(it.distanceM) }, Format.durationMin(session.startedAtMs, session.endedAtMs))
                if (meta.isNotEmpty()) Text(meta.joinToString(" · "), style = MaterialTheme.typography.bodyMedium.tabular, color = Graphite2)
                if (!roomy) summary(Modifier.padding(top = 8.dp), Alignment.Start)
            }
            if (roomy) {
                Spacer(Modifier.width(24.dp))
                summary(Modifier.widthIn(max = 340.dp), Alignment.End)
            }
            Spacer(Modifier.width(16.dp))
            RowChevron()
        }
    }
}

/** 이 폭 이상이면 결과 요약을 오른쪽 열에(글자 칸 약 360 + 요약 360 + 여백). */
private val HistoryRowRoomyWidth = 900.dp

/** 이 폭 이상이면 경로 그림을 둔다. */
private val HistoryRowThumbnailWidth = 1000.dp

@Composable
private fun HighlightText(highlight: HistoryRows.Highlight) {
    when (highlight) {
        is HistoryRows.Highlight.TurnSignal -> Text(
            stringResource(R.string.history_turn_signal, highlight.ok, highlight.total),
            style = TaraangDisplay.RowSub.tabular,
            fontWeight = FontWeight.Bold,
            color = Graphite,
            textAlign = TextAlign.End,
        )
        is HistoryRows.Highlight.Event -> Text(
            stringResource(R.string.review_segment_event_count, highlight.type.label, highlight.count),
            style = TaraangDisplay.RowSub.tabular.koreanPhrase,
            fontWeight = FontWeight.Bold,
            // 차량 경고는 경고 빨강(흰 위 4.77:1), 나머지 다시 볼 기록은 OrangeText.
            color = if (highlight.type == DriveEventType.NEW_WARNING) WarningRed else OrangeText,
            textAlign = TextAlign.End,
        )
    }
}

@Preview(widthDp = 1680, heightDp = 1210)
@Composable
private fun HistoryPreview() {
    TaraangTheme {
        HistoryScreen(
            HistoryUiState.Loaded(
                listOf(
                    HistoryItem(PreviewData.session, PreviewData.course, mapOf(DriveEventType.TURN_SIGNAL_OK to 2, DriveEventType.TURN_SIGNAL_MISSED to 1, DriveEventType.HARD_BRAKE to 3)),
                    HistoryItem(PreviewData.session.copy(id = "s-0", mode = SignalMode.LIVE, interrupted = true, endedAtMs = null), null),
                ),
            ),
            onBack = {}, onOpenSession = {}, onRetry = {},
        )
    }
}
