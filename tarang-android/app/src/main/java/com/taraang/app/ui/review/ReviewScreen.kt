package com.taraang.app.ui.review

import androidx.compose.ui.text.withStyle

import androidx.compose.ui.text.buildAnnotatedString

import androidx.compose.ui.text.SpanStyle

import androidx.compose.ui.text.AnnotatedString

import com.taraang.app.ui.components.fadingVerticalScroll
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.tween
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Replay
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.navigation.toRoute
import com.taraang.app.R
import com.taraang.app.domain.model.DriveEventType
import com.taraang.app.domain.model.DriveSummary
import com.taraang.app.domain.model.Feeling
import com.taraang.app.domain.model.HardSpot
import com.taraang.app.domain.model.LevelProgress
import com.taraang.app.domain.model.SignalMode
import com.taraang.app.domain.model.isPracticeArea
import com.taraang.app.ui.Format
import com.taraang.app.ui.ManeuverLabel
import com.taraang.app.ui.UiConfig
import com.taraang.app.ui.components.Badge
import com.taraang.app.ui.components.ButtonSize
import com.taraang.app.ui.components.ErrorState
import com.taraang.app.ui.components.GraphiteBlock
import com.taraang.app.ui.components.Hairline
import com.taraang.app.ui.components.LineRow
import com.taraang.app.ui.components.MapLegend
import com.taraang.app.ui.components.MetaFlowRow
import com.taraang.app.ui.components.NarrowGutter
import com.taraang.app.ui.components.NoteBox
import com.taraang.app.ui.components.PrimaryButton
import com.taraang.app.ui.components.RouteCanvas
import com.taraang.app.ui.components.RoutePin
import com.taraang.app.ui.components.ScreenGutter
import com.taraang.app.ui.components.ScreenScaffold
import com.taraang.app.ui.components.SecondaryButton
import com.taraang.app.ui.components.SegmentedChoice
import com.taraang.app.ui.components.SkeletonBlock
import com.taraang.app.ui.components.VerticalRule
import com.taraang.app.ui.containerViewModel
import com.taraang.app.ui.navigation.ReviewRoute
import com.taraang.app.ui.preview.PreviewData
import com.taraang.app.ui.theme.Divider
import com.taraang.app.ui.theme.Graphite
import com.taraang.app.ui.theme.Graphite2
import com.taraang.app.ui.theme.MutedIcon
import com.taraang.app.ui.theme.OnGraphite2
import com.taraang.app.ui.theme.Orange
import com.taraang.app.ui.theme.OrangeText
import com.taraang.app.ui.theme.TaraangDisplay
import com.taraang.app.ui.theme.TaraangTheme
import com.taraang.app.ui.theme.WarningRed
import com.taraang.app.ui.theme.White
import com.taraang.app.ui.theme.koreanPhrase
import com.taraang.app.ui.theme.tabular
import kotlinx.coroutines.launch

@Composable
fun ReviewDestination(onBack: () -> Unit, onPracticeLevel: (Int) -> Unit) {
    val vm = containerViewModel { c, h -> ReviewViewModel(c, h.toRoute<ReviewRoute>().sessionId) }
    val state by vm.state.collectAsStateWithLifecycle()
    ReviewScreen(state, onBack, onRetry = vm::load, onFeeling = vm::setFeeling, onPracticeLevel = onPracticeLevel)
}

@Composable
fun ReviewScreen(
    state: ReviewUiState,
    onBack: () -> Unit,
    onRetry: () -> Unit,
    onFeeling: (Int, Feeling) -> Unit,
    onPracticeLevel: (Int) -> Unit,
) {
    ScreenScaffold(title = stringResource(R.string.review_title), onBack = onBack) {
        val summary = state.summary
        when {
            state.loading -> Column(Modifier.padding(horizontal = ScreenGutter), verticalArrangement = Arrangement.spacedBy(16.dp)) {
                SkeletonBlock(120.dp)
                SkeletonBlock(320.dp)
            }
            summary == null -> ErrorState(
                state.loadError ?: stringResource(R.string.review_load_failed),
                onRetry,
                Modifier.padding(horizontal = ScreenGutter),
            )
            // 장소 연습(연습 장소·내 단지)은 경로·회전이 없어 따로 그린다: 연습 시간·최고 속도·급제동과 지난번.
            // 주차 연습은 그 숫자(전후진 전환·걸린 시간·후진 중 정지·멈춘 채 핸들)와 지난번, 문장은 가장 크게 달라진 것 하나.
            summary.parking != null -> ParkingReviewBody(summary, onPracticeLevel)
            summary.course?.isPracticeArea == true -> PlaceReviewBody(summary, state, onPracticeLevel)
            else -> ReviewBody(summary, state, onFeeling, onPracticeLevel)
        }
    }
}

/**
 * 복기(A안). 위에서 아래로: 코스·날짜(조용히) → 결론 한 줄(크게) → 지표 칸(첫 칸 흑연 블록, 같은 숫자는 여기 한 번만) →
 * 넓은 화면은 왼쪽 궤적 카드 / 오른쪽 구간 표. "다음 연습" 주황 버튼은 스크롤과 무관하게 화면 아래 고정.
 */
@Composable
private fun ReviewBody(
    summary: DriveSummary,
    state: ReviewUiState,
    onFeeling: (Int, Feeling) -> Unit,
    onPracticeLevel: (Int) -> Unit,
) {
    val metrics = remember(summary) { ReviewSummary.metrics(summary) }
    val headline = remember(summary, metrics) { ReviewSummary.headline(summary, metrics) }
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val wide = maxWidth >= UiConfig.WideLayoutMinWidth
        // 넓고 충분히 높은 화면(차량 화면)은 스크롤 없이 한 화면: 위 결론·지표는 고정, 아래 남는 높이를 궤적 카드(그림이 늘고 줄어
        // "궤적 재생"이 늘 보임)와 구간 표(이 표만 스크롤)가 나눠 쓴다. 그 밖은 전체가 한 번에 스크롤.
        val fixed = wide && maxHeight >= FixedLayoutMinHeight
        val gutter = if (wide) ScreenGutter else NarrowGutter
        val columns = (maxWidth / MetricCellMinWidth).toInt().coerceIn(1, metrics.size.coerceAtLeast(1))
        val compares = ReviewSummary.compares(headline)
        val top: @Composable () -> Unit = {
            SessionHeader(summary)
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                // 견주지 않을 때는 결론 줄에 이번 결과를 쓰고, 견주지 않는 이유는 그 아래 작게 한 번만.
                Text(
                    if (compares) headlineText(headline) else thisDriveText(ReviewSummary.thisDrive(summary)),
                    style = TaraangDisplay.Hero.koreanPhrase,
                    color = Graphite,
                )
                if (!compares) Text(headlineText(headline), style = MaterialTheme.typography.bodyMedium.koreanPhrase, color = Graphite2)
            }
            // 칸 수 = 지표 수와 폭 / 220dp 중 작은 것(좁으면 다음 줄로).
            MetricsRow(metrics, columns = columns, showTrend = compares)
            FacilityLines(ReviewSummary.facilityLines(summary, compares))
        }
        Column(Modifier.fillMaxSize()) {
            if (fixed) {
                Column(Modifier.fillMaxWidth().padding(horizontal = gutter), verticalArrangement = Arrangement.spacedBy(24.dp)) { top() }
                Row(Modifier.weight(1f).fillMaxWidth().padding(start = gutter, end = gutter, top = 24.dp)) {
                    RouteCard(summary, state.hardSpots, Modifier.weight(0.27f).fillMaxHeight(), fillHeight = true)
                    Spacer(Modifier.width(24.dp))
                    Segments(summary, state, onFeeling, Modifier.weight(0.73f).fillMaxHeight().fadingVerticalScroll())
                }
            } else {
                Column(
                    Modifier
                        .weight(1f)
                        .fillMaxWidth()
                        .fadingVerticalScroll()
                        .padding(start = gutter, end = gutter, bottom = 24.dp),
                    verticalArrangement = Arrangement.spacedBy(24.dp),
                ) {
                    top()
                    if (wide) {
                        Row {
                            RouteCard(summary, state.hardSpots, Modifier.weight(0.27f))
                            Spacer(Modifier.width(24.dp))
                            Segments(summary, state, onFeeling, Modifier.weight(0.73f))
                        }
                    } else {
                        RouteCard(summary, state.hardSpots, Modifier.fillMaxWidth())
                        Segments(summary, state, onFeeling, Modifier.fillMaxWidth())
                    }
                }
            }
            NextCourse(summary, state.progress, onPracticeLevel, Modifier.padding(start = gutter, end = gutter, top = 16.dp, bottom = 24.dp))
        }
    }
}

/**
 * 장소 연습 복기: 장소·날짜 → 결론 한 줄(첫 연습이면 그 안내) → 지표 칸 셋(연습 시간은 흑연 블록, 최고 속도, 급제동)과 칸마다 지난번 값
 * → 아래 고정 "같은 단계 다시 연습"(1단계 홈). 단계 진행에 세지 않으므로 다음 단계 제안은 하지 않는다.
 */
@Composable
private fun PlaceReviewBody(summary: DriveSummary, state: ReviewUiState, onPracticeLevel: (Int) -> Unit) {
    val review = remember(summary) { ReviewSummary.place(summary) }
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val gutter = if (maxWidth >= UiConfig.WideLayoutMinWidth) ScreenGutter else NarrowGutter
        Column(Modifier.fillMaxSize()) {
            Column(
                Modifier.weight(1f).fillMaxWidth().fadingVerticalScroll().padding(start = gutter, end = gutter, bottom = 24.dp),
                verticalArrangement = Arrangement.spacedBy(24.dp),
            ) {
                SessionHeader(summary, showDuration = false)
                Text(
                    if (review.before == null) stringResource(R.string.review_place_first) else headlineText(review.headline),
                    style = TaraangDisplay.Hero.koreanPhrase,
                    color = Graphite,
                )
                PlaceMetrics(review)
            }
            NextCourse(summary, null, onPracticeLevel, Modifier.padding(start = gutter, end = gutter, top = 16.dp, bottom = 24.dp))
        }
    }
}

@Composable
private fun ParkingReviewBody(summary: DriveSummary, onPracticeLevel: (Int) -> Unit) {
    val review = remember(summary) { ReviewSummary.parking(summary) } ?: return
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val gutter = if (maxWidth >= UiConfig.WideLayoutMinWidth) ScreenGutter else NarrowGutter
        val columns = if (maxWidth >= UiConfig.WideLayoutMinWidth) 4 else 2
        Column(Modifier.fillMaxSize()) {
            Column(
                Modifier.weight(1f).fillMaxWidth().fadingVerticalScroll().padding(start = gutter, end = gutter, bottom = 24.dp),
                verticalArrangement = Arrangement.spacedBy(24.dp),
            ) {
                SessionHeader(summary, showDuration = false)
                Text(parkingHeadline(review), style = TaraangDisplay.Hero.koreanPhrase, color = Graphite)
                if (review.endStraight == false) {
                    Text(stringResource(R.string.review_parking_center), style = MaterialTheme.typography.bodyLarge.koreanPhrase, color = Graphite2)
                }
                // 신호를 못 받았으면 잰 숫자가 없다: 0을 잰 값처럼 보이지 않는다.
                if (review.headline != ReviewSummary.ParkingHeadline.NO_SIGNAL) review.cells.chunked(columns).forEachIndexed { rowIndex, row ->
                    Row(Modifier.fillMaxWidth().height(IntrinsicSize.Min)) {
                        row.forEachIndexed { i, cell ->
                            if (i > 0) VerticalRule(Modifier.fillMaxHeight().padding(vertical = 8.dp))
                            val body: @Composable ColumnScope.(Boolean) -> Unit = { onGraphite ->
                                val center = Modifier.align(Alignment.CenterHorizontally)
                                Text(parkingLabel(cell.metric), style = TaraangDisplay.RowSub.koreanPhrase, fontWeight = FontWeight.SemiBold, color = if (onGraphite) White else Graphite, modifier = center)
                                Text(parkingValue(cell.metric, cell.now), style = TaraangDisplay.Metric.tabular, color = if (onGraphite) White else Graphite, modifier = center.padding(vertical = 4.dp))
                                if (review.hasBefore) {
                                    Text(
                                        stringResource(R.string.review_compare_before, parkingValue(cell.metric, cell.before)),
                                        style = MaterialTheme.typography.bodyMedium.tabular.koreanPhrase,
                                        color = if (onGraphite) OnGraphite2 else Graphite2,
                                        modifier = center,
                                    )
                                }
                            }
                            if (rowIndex == 0 && i == 0) {
                                GraphiteBlock(Modifier.weight(1f).fillMaxHeight(), contentPadding = PaddingValues(horizontal = 16.dp, vertical = 20.dp)) { body(true) }
                            } else {
                                Column(Modifier.weight(1f).padding(horizontal = 16.dp, vertical = 20.dp)) { body(false) }
                            }
                        }
                        repeat(columns - row.size) { Spacer(Modifier.weight(1f)) }
                    }
                }
            }
            NextCourse(summary, null, onPracticeLevel, Modifier.padding(start = gutter, end = gutter, top = 16.dp, bottom = 24.dp))
        }
    }
}

@Composable
private fun parkingLabel(metric: ReviewSummary.ParkingMetric): String = stringResource(
    when (metric) {
        ReviewSummary.ParkingMetric.SHUTTLES -> R.string.review_parking_shuttles
        ReviewSummary.ParkingMetric.TIME -> R.string.review_parking_time
        ReviewSummary.ParkingMetric.REVERSE_STOPS -> R.string.review_parking_reverse_stops
        ReviewSummary.ParkingMetric.STOPPED_STEERS -> R.string.review_parking_stopped_steers
    },
)

@Composable
private fun parkingValue(metric: ReviewSummary.ParkingMetric, value: Int?): String = when {
    value == null -> "–"
    metric == ReviewSummary.ParkingMetric.TIME -> stringResource(R.string.review_parking_seconds, value)
    else -> stringResource(R.string.count_times, value)
}

/** 결론 한 줄([ReviewSummary.ParkingHeadline]): 잰 것만 말한다. 가장 크게 달라진 지표는 "다시 넣은 전후진 4회 → 2회". */
@Composable
private fun parkingHeadline(review: ReviewSummary.ParkingReview): String {
    val change = review.change
    return when (review.headline) {
        ReviewSummary.ParkingHeadline.NO_SIGNAL -> stringResource(R.string.review_parking_no_signal)
        ReviewSummary.ParkingHeadline.SIGNAL_LOST -> stringResource(R.string.review_parking_signal_lost)
        ReviewSummary.ParkingHeadline.NOT_COMPLETED -> stringResource(R.string.review_parking_not_completed)
        ReviewSummary.ParkingHeadline.FIRST -> stringResource(R.string.review_parking_first)
        ReviewSummary.ParkingHeadline.CHANGE -> change?.let {
            stringResource(R.string.review_parking_change, parkingLabel(it.metric), parkingValue(it.metric, it.before), parkingValue(it.metric, it.now))
        } ?: stringResource(R.string.review_parking_same)
        ReviewSummary.ParkingHeadline.SAME -> stringResource(R.string.review_parking_same)
    }
}

@Composable
private fun PlaceMetrics(review: ReviewSummary.PlaceReview) {
    val unknown = "–"
    val minutes: @Composable (ReviewSummary.PlaceNumbers) -> String = { n -> n.minutes?.let { stringResource(R.string.review_place_minutes, it) } ?: unknown }
    val speed: @Composable (ReviewSummary.PlaceNumbers) -> String = { n -> n.maxSpeedKmh?.let { stringResource(R.string.review_place_speed, it) } ?: unknown }
    val brakes: @Composable (ReviewSummary.PlaceNumbers) -> String = { n -> stringResource(R.string.count_times, n.hardBrakes) }
    val cells = listOf(
        stringResource(R.string.review_place_time) to minutes,
        stringResource(R.string.review_place_max_speed) to speed,
        DriveEventType.HARD_BRAKE.label to brakes,
    )
    Row(Modifier.fillMaxWidth().height(IntrinsicSize.Min)) {
        cells.forEachIndexed { i, (label, value) ->
            if (i > 0) VerticalRule(Modifier.fillMaxHeight().padding(vertical = 8.dp))
            val body: @Composable ColumnScope.(Boolean) -> Unit = { onGraphite ->
                val center = Modifier.align(Alignment.CenterHorizontally)
                Text(label, style = TaraangDisplay.RowSub.koreanPhrase, fontWeight = FontWeight.SemiBold, color = if (onGraphite) White else Graphite, modifier = center)
                Text(value(review.now), style = TaraangDisplay.Metric.tabular, color = if (onGraphite) White else Graphite, modifier = center.padding(vertical = 4.dp))
                review.before?.let { before ->
                    Text(
                        stringResource(R.string.review_compare_before, value(before)),
                        style = MaterialTheme.typography.bodyMedium.tabular.koreanPhrase,
                        color = if (onGraphite) OnGraphite2 else Graphite2,
                        modifier = center,
                    )
                }
            }
            if (i == 0) {
                GraphiteBlock(Modifier.weight(1f).fillMaxHeight(), contentPadding = PaddingValues(horizontal = 16.dp, vertical = 20.dp)) { body(true) }
            } else {
                Column(Modifier.weight(1f).padding(horizontal = 16.dp, vertical = 20.dp)) { body(false) }
            }
        }
    }
}

/** 스크롤 없는 한 화면 배치를 쓰는 최소 높이(궤적 그림 약 240dp + 재생 버튼 + 범례가 들어가는 높이). */
private val FixedLayoutMinHeight = 900.dp

/** 코스 이름·날짜·시간·주행 시간과 상태 배지. 결론보다 조용하게. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun SessionHeader(summary: DriveSummary, showDuration: Boolean = true) {
    MetaFlowRow(horizontalSpacing = 16.dp) {
        Text(
            summary.course?.title?.let(Format::courseDisplayName) ?: stringResource(R.string.review_unknown_course),
            style = TaraangDisplay.RowSub.koreanPhrase,
            fontWeight = FontWeight.Bold,
            color = Graphite,
            modifier = Modifier.align(Alignment.CenterVertically),
        )
        // 장소 연습은 연습 시간이 지표 칸에 있어 여기서 되풀이하지 않는다(같은 숫자는 한 번만).
        val duration = Format.durationMin(summary.session.startedAtMs, summary.session.endedAtMs).takeIf { showDuration }
        Text(
            listOfNotNull(Format.dateTime(summary.session.startedAtMs), duration).joinToString(" · "),
            style = TaraangDisplay.RowSub.tabular,
            color = Graphite2,
            modifier = Modifier.align(Alignment.CenterVertically),
        )
        if (summary.session.mode == SignalMode.REPLAY) Badge(stringResource(R.string.session_mode_replay), Modifier.align(Alignment.CenterVertically))
        if (summary.session.interrupted) Badge(stringResource(R.string.session_interrupted), Modifier.align(Alignment.CenterVertically))
        if (summary.partial) Badge(stringResource(R.string.review_partial), Modifier.align(Alignment.CenterVertically))
    }
}

/** 시설 앞 감속 코칭(지난 시설이 있을 때만). 종류마다 한 줄, 지난번과 견줄 때는 그 아래 지난번 결과를 조용히. */
@Composable
private fun FacilityLines(lines: List<ReviewSummary.FacilityLine>) {
    if (lines.isEmpty()) return
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        lines.forEach { line ->
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                val kind = line.kind.label
                // 잰 사실만 말한다: 몇 곳을 기준 속도 이하로 지났는지. 1곳이면 따로 쓴다.
                Text(
                    when {
                        line.total == 1 && line.slowed == 1 -> stringResource(R.string.review_facility_one_slow, kind, line.limitKmh)
                        line.total == 1 -> stringResource(R.string.review_facility_one_fast, kind, line.limitKmh)
                        line.slowed == line.total -> stringResource(R.string.review_facility_all, kind, line.total, line.limitKmh)
                        line.slowed == 0 -> stringResource(R.string.review_facility_none, kind, line.total, line.limitKmh)
                        else -> stringResource(R.string.review_facility_some, kind, line.total, line.slowed, line.limitKmh)
                    },
                    style = MaterialTheme.typography.bodyLarge.koreanPhrase,
                    color = Graphite,
                )
                line.before?.let { b ->
                    Text(stringResource(R.string.review_facility_before, b.total, b.slowed, b.limitKmh), style = MaterialTheme.typography.bodyMedium.tabular, color = Graphite2)
                }
            }
        }
    }
}

/** 지표 칸 하나의 최소 폭. */
private val MetricCellMinWidth = 220.dp

@Composable
private fun thisDriveText(d: ReviewSummary.ThisDrive): String = when {
    d.turnTotal > 0 && d.toReview > 0 -> stringResource(R.string.review_this_turns_and_review, d.turnTotal, d.turnOk, d.toReview)
    d.turnTotal > 0 -> stringResource(R.string.review_this_turns, d.turnTotal, d.turnOk)
    d.toReview > 0 -> stringResource(R.string.review_this_review, d.toReview)
    else -> stringResource(R.string.review_this_clean)
}

@Composable
private fun headlineText(headline: ReviewSummary.Headline): String = when (headline) {
    ReviewSummary.Headline.FirstDrive -> stringResource(R.string.review_compare_first)
    is ReviewSummary.Headline.PartialComparison ->
        stringResource(if (headline.thisDrivePartial) R.string.review_headline_partial_now else R.string.review_headline_partial_before)
    ReviewSummary.Headline.Same -> stringResource(R.string.review_headline_same)
    ReviewSummary.Headline.NoPracticeChange -> stringResource(R.string.review_headline_no_practice_change)
    is ReviewSummary.Headline.Better -> stringResource(R.string.review_headline_better, headline.improved)
    is ReviewSummary.Headline.Worse -> stringResource(R.string.review_headline_worse, headline.worse)
    is ReviewSummary.Headline.Mixed -> stringResource(R.string.review_headline_mixed, headline.improved, headline.worse)
}

/**
 * 지표 칸(A안): 첫 칸은 흑연 블록(흰 글자), 나머지는 가는 세로 선으로 나눈 칸. 칸마다 이름 / 큰 값 / 지난번 대비 한마디.
 * 좋아짐·나빠짐은 문장이 말하고 색은 보조. 차량 경고 값은 1회 이상일 때 빨강(차량 경고 전용 색).
 */
@Composable
private fun MetricsRow(metrics: List<ReviewSummary.Metric>, columns: Int, showTrend: Boolean) {
    Column(verticalArrangement = Arrangement.spacedBy(24.dp)) {
        metrics.chunked(columns.coerceAtLeast(1)).forEachIndexed { rowIndex, row ->
            Row(Modifier.fillMaxWidth().height(IntrinsicSize.Min)) {
                row.forEachIndexed { i, metric ->
                    val first = rowIndex == 0 && i == 0
                    if (i > 0) VerticalRule(Modifier.fillMaxHeight().padding(vertical = 8.dp))
                    if (first) {
                        GraphiteBlock(
                            Modifier.weight(1f).fillMaxHeight(),
                            contentPadding = PaddingValues(horizontal = 16.dp, vertical = 20.dp),
                        ) { MetricCell(metric, onGraphite = true, showTrend) }
                    } else {
                        Column(Modifier.weight(1f).padding(horizontal = 16.dp, vertical = 20.dp)) { MetricCell(metric, onGraphite = false, showTrend) }
                    }
                }
                repeat(columns - row.size) { Spacer(Modifier.weight(1f)) }
            }
        }
    }
}

@Composable
private fun ColumnScope.MetricCell(metric: ReviewSummary.Metric, onGraphite: Boolean, showTrend: Boolean) {
    val label = metric.eventType?.label ?: stringResource(R.string.review_turn_signal)
    val warningShown = metric.eventType == DriveEventType.NEW_WARNING && (metric.now as? ReviewSummary.Value.Count)?.n?.let { it > 0 } == true
    val moved = metric.trend == ReviewSummary.Trend.BETTER || metric.trend == ReviewSummary.Trend.WORSE
    val center = Modifier.align(Alignment.CenterHorizontally)
    Text(
        label,
        style = TaraangDisplay.RowSub.koreanPhrase,
        fontWeight = FontWeight.SemiBold,
        color = if (onGraphite) White else Graphite,
        textAlign = TextAlign.Center,
        modifier = center,
    )
    val now = metric.now
    val noTurns = now is ReviewSummary.Value.Ratio && now.total == 0
    Text(
        valueText(now),
        style = if (noTurns) TaraangDisplay.RowTitle else TaraangDisplay.Metric.tabular,
        color = when {
            onGraphite -> White
            warningShown -> WarningRed
            else -> Graphite
        },
        textAlign = TextAlign.Center,
        modifier = center.padding(vertical = 4.dp),
    )
    // 견주지 않는 주행이면 "지난번" 줄을 칸마다 반복하지 않는다(이유는 결론 아래 한 번).
    if (showTrend) Text(
        trendText(metric),
        style = MaterialTheme.typography.bodyMedium.tabular.koreanPhrase,
        fontWeight = if (moved) FontWeight.Bold else FontWeight.Normal,
        color = when {
            onGraphite -> if (moved) White else OnGraphite2
            metric.trend == ReviewSummary.Trend.WORSE -> OrangeText
            moved -> Graphite
            else -> Graphite2
        },
        textAlign = TextAlign.Center,
        modifier = center,
    )
}

@Composable
private fun valueText(value: ReviewSummary.Value): String = when (value) {
    is ReviewSummary.Value.Ratio -> if (value.total == 0) stringResource(R.string.review_no_turns) else "${value.ok}/${value.total}"
    is ReviewSummary.Value.Count -> stringResource(R.string.count_times, value.n)
}

@Composable
private fun trendText(metric: ReviewSummary.Metric): String {
    val before = metric.before
    return when (metric.trend) {
        ReviewSummary.Trend.FIRST -> stringResource(R.string.review_trend_first)
        ReviewSummary.Trend.SAME -> stringResource(R.string.review_trend_same)
        ReviewSummary.Trend.NEUTRAL -> stringResource(R.string.review_compare_before, before?.let { valueText(it) }.orEmpty())
        ReviewSummary.Trend.BETTER, ReviewSummary.Trend.WORSE -> {
            val better = metric.trend == ReviewSummary.Trend.BETTER
            when {
                // 비율은 "켠 비율"로 말한다(1/1 → 2/3은 켠 횟수는 늘었지만 비율은 낮아졌다).
                before is ReviewSummary.Value.Ratio ->
                    stringResource(if (better) R.string.review_trend_ratio_up else R.string.review_trend_ratio_down, valueText(before))
                before is ReviewSummary.Value.Count && metric.now is ReviewSummary.Value.Count -> {
                    val diff = kotlin.math.abs(metric.now.n - before.n)
                    stringResource(if (better) R.string.review_trend_count_down else R.string.review_trend_count_up, diff)
                }
                else -> ""
            }
        }
    }
}

/**
 * 궤적 카드(A안 복기 왼쪽): 지도풍 바탕 위 주황 경로 + 흰 바탕 구간 번호 표지(가까운 표지는 서로 비켜 그린다) +
 * 카드 아래 "궤적 재생" 외곽선 버튼과 범례. 차량 경고 범례는 그 기록이 있을 때만.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun RouteCard(summary: DriveSummary, hardSpots: List<HardSpot>, modifier: Modifier, fillHeight: Boolean = false) {
    val path = summary.course?.path.orEmpty()
    if (path.size < 2) return
    val hasWarning = summary.events.any { it.type == DriveEventType.NEW_WARNING }
    val hasTurnOk = summary.events.any { it.type == DriveEventType.TURN_SIGNAL_OK && it.position != null }
    // 그리는 순서: 내가 찍은 지점(흑연 점) → 기록 점 → 구간 번호(흰 원 + 흑연 테두리) → 차량 경고("!"를 붙여 색만으로 구분하지 않는다).
    val pins = remember(summary, hardSpots) {
        val events = summary.events.mapNotNull { e -> e.position?.let { e.type to it } }
        hardSpots.map { RoutePin(it.position, Graphite) } +
            events.filter { it.first != DriveEventType.NEW_WARNING }.map { (type, p) -> RoutePin(p, eventColor(type)) } +
            summary.course?.maneuvers.orEmpty().map { RoutePin(it.position, Graphite, "${it.index + 1}") } +
            events.filter { it.first == DriveEventType.NEW_WARNING }.map { (_, p) -> RoutePin(p, WarningRed, "!") }
    }
    val progress = remember { Animatable(0f) }
    var playing by remember { mutableStateOf(false) }
    var played by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val description = stringResource(R.string.review_map_a11y, summary.events.size)
    Column(
        modifier
            .clip(RoundedCornerShape(16.dp))
            .border(1.dp, Divider, RoundedCornerShape(16.dp)),
    ) {
        RouteCanvas(
            path,
            // fillHeight: 남는 높이에 맞춰 그림이 줄고, 아래 재생 버튼·범례는 늘 온전히 보인다.
            if (fillHeight) Modifier.fillMaxWidth().weight(1f) else Modifier.fillMaxWidth().height(480.dp),
            pins = pins,
            progress = if (played || playing) progress.value else null,
            contentDescription = description,
        )
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            SecondaryButton(
                stringResource(if (played) R.string.review_replay_again else R.string.review_replay),
                onClick = {
                    scope.launch {
                        playing = true
                        progress.snapTo(0f)
                        progress.animateTo(1f, tween(UiConfig.REPLAY_MS, easing = LinearEasing))
                        playing = false
                        played = true
                    }
                },
                icon = if (played) Icons.Filled.Replay else Icons.Filled.PlayArrow,
                enabled = !playing,
                size = ButtonSize.Large,
                modifier = Modifier.fillMaxWidth(),
            )
            // 범례 색은 한 뜻만: 흑연 고리 = 구간 번호, 회색 점 = 방향지시등 켬, 주황 점 = 다시 볼 기록, 흑연 점 = 내가 찍은 지점.
            MetaFlowRow(horizontalSpacing = 16.dp) {
                MapLegend(Graphite, stringResource(R.string.review_legend_segment), ring = true)
                if (hasTurnOk) MapLegend(MutedIcon, stringResource(R.string.review_legend_turn_ok))
                MapLegend(Orange, stringResource(R.string.review_legend_event))
                if (hardSpots.isNotEmpty()) MapLegend(Graphite, stringResource(R.string.map_legend_my_spot))
                if (hasWarning) MapLegend(WarningRed, stringResource(R.string.review_legend_warning))
            }
        }
    }
}

private fun eventColor(type: DriveEventType): Color = when (type) {
    DriveEventType.NEW_WARNING -> WarningRed
    DriveEventType.TURN_SIGNAL_OK -> MutedIcon
    else -> Orange
}

/** 구간 표(A안): 안내 한 줄 → 행마다 번호·동작 | 도로명·그 구간 기록 | 느낌 3칸. 열이 위아래로 줄을 맞춘다. */
@Composable
private fun Segments(summary: DriveSummary, state: ReviewUiState, onFeeling: (Int, Feeling) -> Unit, modifier: Modifier) {
    val maneuvers = summary.course?.maneuvers.orEmpty().sortedBy { it.index }
    if (maneuvers.isEmpty()) return
    val unnamed = stringResource(R.string.course_unnamed_street)
    Column(modifier) {
        Text(stringResource(R.string.review_segments_hint), style = MaterialTheme.typography.bodySmall, color = Graphite2)
        if (state.saveError != null) {
            Spacer(Modifier.height(12.dp))
            NoteBox(listOf(state.saveError))
        }
        Spacer(Modifier.height(8.dp))
        Hairline()
        BoxWithConstraints(Modifier.fillMaxWidth()) {
            val sideBySide = maxWidth >= SegmentSideBySideMinWidth
            Column {
                maneuvers.forEach { m ->
                    SegmentRow(
                        label = Format.maneuverLabel(m, unnamed),
                        events = ReviewSummary.segmentEvents(summary.events, m.index),
                        selected = state.feelings[m.index],
                        onFeeling = { onFeeling(m.index, it) },
                        sideBySide = sideBySide,
                    )
                }
            }
        }
    }
}

/** 느낌 3칸 폭. 칸당 약 180: 체크 28 + 4 + 30sp 굵은 4글자(약 118) + 좌우 8씩. */
private val FeelingChoiceWidth = 564.dp

private val SegmentNameWidth = 300.dp

/** 도로·기록 칸의 최소 폭: 28sp 기록 한 개("방향지시등 미사용 1회", 약 11자 ≈ 280)가 한 줄에 들어가는 폭. */
private val SegmentDetailMinWidth = 280.dp

/**
 * 이 폭 이상이면 한 행에 세 열(이름 300 + 선 1 + 여백 24 + 도로·기록 최소 280 + 여백 16 + 느낌 564 = 1185)을 둔다.
 * 더 좁으면 느낌을 아래 줄로 내려 기록 칸이 좁아지지 않게 한다(이름 칸은 가장 긴 이름 때문에 줄이지 않는다).
 */
private val SegmentSideBySideMinWidth = SegmentNameWidth + 1.dp + 24.dp + SegmentDetailMinWidth + 16.dp + FeelingChoiceWidth

@Composable
private fun SegmentRow(
    label: ManeuverLabel,
    events: List<Pair<DriveEventType, Int>>,
    selected: Feeling?,
    onFeeling: (Feeling) -> Unit,
    sideBySide: Boolean,
) {
    val name: @Composable (Modifier) -> Unit = { m ->
        Column(m) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("${label.number}", style = TaraangDisplay.RowTitle.tabular, color = Graphite)
                Spacer(Modifier.width(16.dp))
                // 가장 긴 이름("어린이보호구역")도 한 줄에 들어가게 폭을 잡았다. 그래도 넘치면 줄을 바꾸지 않고 줄인다.
                Text(label.action, style = TaraangDisplay.RowTitle.koreanPhrase, color = Graphite, maxLines = 1, softWrap = false, overflow = TextOverflow.Ellipsis)
            }
            if (label.tag != null) Text(label.tag, style = MaterialTheme.typography.bodySmall, color = Graphite2)
        }
    }
    val detail: @Composable (Modifier) -> Unit = { m ->
        val parts = events.map { (type, n) -> ReviewSummary.isToReview(type) to stringResource(R.string.review_segment_event_count, type.label, n) }
        Column(m) {
            Text(label.street, style = TaraangDisplay.RowSub.koreanPhrase, color = Graphite, maxLines = 2, overflow = TextOverflow.Ellipsis)
            // 다시 볼 기록만 주황 굵게, 잘한 기록(회전 전 방향지시등 등)은 보통 색. 기록 줄은 2줄까지.
            Text(
                if (events.isEmpty()) {
                    AnnotatedString(stringResource(R.string.review_segment_none))
                } else {
                    buildAnnotatedString {
                        parts.forEachIndexed { k, (toReview, text) ->
                            if (k > 0) append(" · ")
                            withStyle(if (toReview) SpanStyle(color = OrangeText, fontWeight = FontWeight.SemiBold) else SpanStyle(color = Graphite2)) { append(text) }
                        }
                    }
                },
                style = TaraangDisplay.RowSub.tabular.koreanPhrase,
                color = Graphite2,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
    val choice: @Composable (Modifier) -> Unit = { m ->
        SegmentedChoice(Feeling.entries, selected, label = { it.label }, onSelect = onFeeling, modifier = m)
    }
    if (sideBySide) {
        LineRow(Modifier.height(IntrinsicSize.Min), verticalPadding = 12.dp) {
            name(Modifier.width(SegmentNameWidth))
            VerticalRule(Modifier.fillMaxHeight().padding(vertical = 4.dp))
            Spacer(Modifier.width(24.dp))
            detail(Modifier.weight(1f))
            Spacer(Modifier.width(16.dp))
            choice(Modifier.width(FeelingChoiceWidth))
        }
    } else {
        LineRow(verticalPadding = 16.dp) {
            Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Row(Modifier.height(IntrinsicSize.Min)) {
                    name(Modifier.width(SegmentNameWidth))
                    VerticalRule(Modifier.fillMaxHeight())
                    Spacer(Modifier.width(16.dp))
                    detail(Modifier.weight(1f))
                }
                choice(Modifier.fillMaxWidth())
            }
        }
    }
}

/** 화면 아래 고정 "다음 연습". 주 행동 주황 버튼은 하나, 다음 단계가 열렸으면 같은 단계 연습은 외곽선 버튼. */
@Composable
private fun NextCourse(summary: DriveSummary, progress: LevelProgress?, onPracticeLevel: (Int) -> Unit, modifier: Modifier) {
    val current = progress?.currentLevel ?: summary.course?.level ?: 1
    val sameLevel = summary.course?.level ?: current
    Column(modifier, verticalArrangement = Arrangement.spacedBy(12.dp)) {
        if (progress?.canAdvance == true) {
            Text(stringResource(R.string.review_next_can_advance), style = MaterialTheme.typography.bodyMedium, color = Graphite2)
            Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                PrimaryButton(
                    stringResource(R.string.review_next_level, current + 1, Format.levelName(current + 1)),
                    { onPracticeLevel(current + 1) },
                    size = ButtonSize.Large,
                    modifier = Modifier.weight(1f),
                )
                SecondaryButton(
                    stringResource(R.string.review_same_level),
                    { onPracticeLevel(sameLevel) },
                    size = ButtonSize.Large,
                    modifier = Modifier.weight(1f),
                )
            }
        } else {
            PrimaryButton(
                stringResource(R.string.review_same_level),
                { onPracticeLevel(sameLevel) },
                size = ButtonSize.Large,
                modifier = Modifier.fillMaxWidth(),
            )
        }
    }
}

@Preview(widthDp = 1680, heightDp = 1210)
@Composable
private fun ReviewPreview() {
    TaraangTheme {
        ReviewScreen(
            state = ReviewUiState(
                loading = false,
                summary = PreviewData.summary,
                feelings = mapOf(1 to Feeling.TENSE),
                progress = PreviewData.progress.copy(completedCoursesAtLevel = 3),
            ),
            onBack = {}, onRetry = {}, onFeeling = { _, _ -> }, onPracticeLevel = {},
        )
    }
}
