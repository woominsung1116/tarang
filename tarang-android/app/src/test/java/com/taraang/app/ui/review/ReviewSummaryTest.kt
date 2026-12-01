package com.taraang.app.ui.review

import com.taraang.app.domain.model.DriveEvent
import com.taraang.app.domain.model.DriveEventType
import com.taraang.app.domain.model.FacilityKind
import com.taraang.app.domain.model.FacilityPass
import com.taraang.app.domain.model.FacilitySource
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

    private fun pass(kind: FacilityKind, slowed: Boolean) =
        FacilityPass(summary.session.id, 0, kind, 0L, if (slowed) 20.0 else 40.0, if (kind == FacilityKind.SPEED_BUMP) 30 else 20, slowed, FacilitySource.COURSE)

    @Test
    fun `facility lines count slowed passes per kind and compare only when the drives compare`() {
        val now = listOf(
            pass(FacilityKind.UNSIGNALIZED_CROSSING, false),
            pass(FacilityKind.SPEED_BUMP, true), pass(FacilityKind.SPEED_BUMP, false), pass(FacilityKind.SPEED_BUMP, true),
        )
        val before = listOf(pass(FacilityKind.SPEED_BUMP, false), pass(FacilityKind.SPEED_BUMP, true))
        val s = summary.copy(facilityPasses = now, previous = summary.previous!!.copy(facilityPasses = before))
        assertEquals(
            listOf(
                ReviewSummary.FacilityLine(FacilityKind.SPEED_BUMP, slowed = 2, total = 3, limitKmh = 30, before = ReviewSummary.FacilityBefore(slowed = 1, total = 2, limitKmh = 30)),
                // 지난번에 지나지 않은 종류는 견주지 않는다.
                ReviewSummary.FacilityLine(FacilityKind.UNSIGNALIZED_CROSSING, slowed = 0, total = 1, limitKmh = 20, before = null),
            ),
            ReviewSummary.facilityLines(s, compares = true),
        )
        assertTrue(ReviewSummary.facilityLines(s, compares = false).all { it.before == null })
        // 시설을 지나지 않은 주행은 아무 줄도 없다(시설이 없다고 말하지 않는다).
        assertEquals(emptyList<ReviewSummary.FacilityLine>(), ReviewSummary.facilityLines(summary.copy(facilityPasses = emptyList()), compares = true))
    }

    @Test
    fun `facility passes do not change the existing metrics or headline`() {
        val s = summary.copy(facilityPasses = listOf(pass(FacilityKind.SPEED_BUMP, false)))
        assertEquals(ReviewSummary.metrics(summary), ReviewSummary.metrics(s))
        assertEquals(ReviewSummary.headline(summary), ReviewSummary.headline(s))
    }

    @Test
    fun `facility sentences say only what was measured, never a pedestrian violation`() {
        val strings = java.io.File("src/main/res/values/strings.xml").readText()
        val facility = Regex("""<string name="review_facility_[a-z_]+">([^<]*)</string>""").findAll(strings).map { it.groupValues[1] }.toList()
        assertEquals(6, facility.size)
        assertTrue(facility.none { "보행자" in it || "위반" in it || "충분히" in it })
        // 기준 속도를 말하는 문장은 모두 "시속 N" 형식이다(보호구역 안내와 같은 표기).
        assertTrue(facility.filter { "시속" in it }.size == 6)
        // 지난번 줄도 이번 줄과 같은 꼴(기준 속도 포함).
        assertTrue(Regex("""<string name="review_facility_before">[^<]*시속[^<]*</string>""").containsMatchIn(strings))
    }
}
