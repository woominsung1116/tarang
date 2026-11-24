package com.taraang.app.ui.review

import com.taraang.app.domain.model.DriveEvent
import com.taraang.app.domain.model.DriveEventType
import com.taraang.app.ui.preview.PreviewData
import com.taraang.app.ui.review.ReviewSummary.Headline
import com.taraang.app.ui.review.ReviewSummary.Metric
import com.taraang.app.ui.review.ReviewSummary.Trend
import com.taraang.app.ui.review.ReviewSummary.Value
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ReviewSummaryTest {
    private val summary = PreviewData.summary

    private fun event(type: DriveEventType, maneuver: Int? = null) =
        DriveEvent(summary.session.id, type, 0L, null, maneuver, "")

    @Test
    fun `metrics merge comparison and this drive's records into one list`() {
        val metrics = ReviewSummary.metrics(summary)
        assertEquals(
            listOf(
                Metric(null, Value.Ratio(2, 3), Value.Ratio(1, 3), Trend.BETTER),
                Metric(DriveEventType.SPEEDING, Value.Count(0), Value.Count(1), Trend.BETTER),
                Metric(DriveEventType.SCHOOL_ZONE_SPEEDING, Value.Count(0), Value.Count(0), Trend.SAME),
                Metric(DriveEventType.HARD_BRAKE, Value.Count(0), Value.Count(0), Trend.SAME),
                // 차량 경고는 줄일 수 있는 기록이 아니라 좋고 나쁨 없이 지난번 값만.
                Metric(DriveEventType.NEW_WARNING, Value.Count(1), Value.Count(0), Trend.NEUTRAL),
            ),
            metrics,
        )
        assertEquals(Headline.Better(2), ReviewSummary.headline(summary, metrics))
    }

    @Test
    fun `every event type of this drive appears in the summary`() {
        val all = summary.copy(events = DriveEventType.entries.map { event(it) })
        val shown = ReviewSummary.metrics(all).map { it.eventType }.toSet()
        // 방향지시등 두 종류는 null(켠 횟수/회전 수) 한 지표로 합쳐진다.
        val expected = DriveEventType.entries.toSet() - DriveEventType.TURN_SIGNAL_OK - DriveEventType.TURN_SIGNAL_MISSED + null
        assertEquals(expected, shown)
    }

    @Test
    fun `first drive has no comparison and turn signals hide when there were no turns`() {
        val first = summary.copy(previous = null, turnSignalOk = 0, turnSignalTotal = 0, events = emptyList())
        val metrics = ReviewSummary.metrics(first)
        assertEquals(ReviewSummary.ALWAYS_SHOWN, metrics.map { it.eventType })
        assertTrue(metrics.all { it.trend == Trend.FIRST && it.before == null })
        assertEquals(Headline.FirstDrive, ReviewSummary.headline(first, metrics))
    }

    @Test
    fun `more mistakes are worse, mixed results count both sides`() {
        val worse = summary.copy(events = summary.events + event(DriveEventType.HARD_BRAKE) + event(DriveEventType.SPEEDING) + event(DriveEventType.SPEEDING))
        val metrics = ReviewSummary.metrics(worse)
        assertEquals(Trend.WORSE, metrics.first { it.eventType == DriveEventType.SPEEDING }.trend)
        assertEquals(Trend.WORSE, metrics.first { it.eventType == DriveEventType.HARD_BRAKE }.trend)
        assertEquals(Headline.Mixed(improved = 1, worse = 2), ReviewSummary.headline(worse, metrics))

        val same = summary.copy(turnSignalOk = 1, events = listOf(event(DriveEventType.SPEEDING)))
        assertEquals(Headline.Same, ReviewSummary.headline(same))

        val onlyWorse = summary.copy(turnSignalOk = 0, events = listOf(event(DriveEventType.SPEEDING)))
        assertEquals(Headline.Worse(1), ReviewSummary.headline(onlyWorse))
    }

    @Test
    fun `turn signal ratio cannot be compared when either drive had no turns`() {
        val noTurnsBefore = summary.copy(previous = summary.previous!!.copy(turnSignalOk = 0, turnSignalTotal = 0))
        assertEquals(Trend.NEUTRAL, ReviewSummary.metrics(noTurnsBefore).first().trend)
    }

    @Test
    fun `segment events are counted per maneuver in enum order and mistakes are flagged`() {
        val events = listOf(
            event(DriveEventType.HARD_BRAKE, 1),
            event(DriveEventType.TURN_SIGNAL_MISSED, 1),
            event(DriveEventType.HARD_BRAKE, 1),
            event(DriveEventType.SPEEDING, 2),
        )
        assertEquals(
            listOf(DriveEventType.TURN_SIGNAL_MISSED to 1, DriveEventType.HARD_BRAKE to 2),
            ReviewSummary.segmentEvents(events, 1),
        )
        assertEquals(emptyList<Pair<DriveEventType, Int>>(), ReviewSummary.segmentEvents(events, 0))
        assertTrue(ReviewSummary.isToReview(DriveEventType.TURN_SIGNAL_MISSED))
        assertFalse(ReviewSummary.isToReview(DriveEventType.TURN_SIGNAL_OK))
        assertFalse(ReviewSummary.isToReview(DriveEventType.NEW_WARNING))
    }

    @Test
    fun `turn signal ratio compares the share, not the count, across different turn totals`() {
        // 지난번 1/1, 이번 2/3: 켠 횟수는 늘었지만 켠 비율은 낮아졌다 → 나빠짐, 결론은 방향 중립 "다시 볼 항목".
        val s = summary.copy(
            turnSignalOk = 2, turnSignalTotal = 3, events = emptyList(),
            previous = summary.previous!!.copy(turnSignalOk = 1, turnSignalTotal = 1, events = emptyList()),
        )
        val turn = ReviewSummary.metrics(s).first()
        assertEquals(Value.Ratio(2, 3), turn.now)
        assertEquals(Trend.WORSE, turn.trend)
        assertEquals(Headline.Worse(1), ReviewSummary.headline(s))
    }

    @Test
    fun `a vehicle warning alone does not read as the same result`() {
        val s = summary.copy(
            turnSignalOk = 1, events = listOf(event(DriveEventType.SPEEDING), event(DriveEventType.NEW_WARNING)),
        )
        assertEquals(Headline.NoPracticeChange, ReviewSummary.headline(s))
    }

    @Test
    fun `partial drives are shown without better or worse`() {
        val partialSession = summary.session.copy(drivenM = 100.0)
        val partialNow = summary.copy(session = partialSession)
        assertTrue(partialNow.partial)
        val metrics = ReviewSummary.metrics(partialNow)
        assertTrue(metrics.all { it.trend == Trend.NEUTRAL })
        assertEquals(Headline.PartialComparison(thisDrivePartial = true), ReviewSummary.headline(partialNow, metrics))

        val partialBefore = summary.copy(previous = summary.previous!!.copy(session = summary.previous!!.session.copy(drivenM = 50.0)))
        assertEquals(Headline.PartialComparison(thisDrivePartial = false), ReviewSummary.headline(partialBefore))
    }

    @Test
    fun `this drive result counts turn signals and mistakes other than missed signals`() {
        val s = summary.copy(events = summary.events + event(DriveEventType.HARD_BRAKE) + event(DriveEventType.TURN_SIGNAL_MISSED))
        assertEquals(ReviewSummary.ThisDrive(turnOk = 2, turnTotal = 3, toReview = 1), ReviewSummary.thisDrive(s))
        assertFalse(ReviewSummary.compares(Headline.FirstDrive))
        assertFalse(ReviewSummary.compares(Headline.PartialComparison(true)))
        assertTrue(ReviewSummary.compares(Headline.Same))
    }
}
