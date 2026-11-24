package com.taraang.app.ui.history

import com.taraang.app.domain.model.DriveEventType
import com.taraang.app.ui.history.HistoryRows.Highlight
import com.taraang.app.ui.preview.PreviewData
import org.junit.Assert.assertEquals
import org.junit.Test

class HistoryRowsTest {
    private val done = HistoryItem(PreviewData.session, PreviewData.course)

    @Test
    fun `totals count completed, partial and interrupted drives from the list only`() {
        val partial = done.copy(session = done.session.copy(id = "p", drivenM = 100.0))
        val interrupted = done.copy(session = done.session.copy(id = "i", interrupted = true))
        val open = done.copy(session = done.session.copy(id = "o", endedAtMs = null))
        assertEquals(
            HistoryRows.Totals(all = 4, completed = 1, partial = 1, interrupted = 1, replay = 4),
            HistoryRows.totals(listOf(done, partial, interrupted, open)),
        )
    }

    @Test
    fun `highlights show the turn signal share first, then the most important record, and nothing when clean`() {
        val counts = mapOf(
            DriveEventType.TURN_SIGNAL_OK to 2,
            DriveEventType.TURN_SIGNAL_MISSED to 1,
            DriveEventType.HARD_BRAKE to 3,
            DriveEventType.NEW_WARNING to 1,
        )
        assertEquals(listOf(Highlight.TurnSignal(2, 3), Highlight.Event(DriveEventType.NEW_WARNING, 1)), HistoryRows.highlights(counts))
        assertEquals(
            listOf(Highlight.Event(DriveEventType.SPEEDING, 1), Highlight.Event(DriveEventType.HARD_BRAKE, 2)),
            HistoryRows.highlights(mapOf(DriveEventType.HARD_BRAKE to 2, DriveEventType.SPEEDING to 1)),
        )
        assertEquals(emptyList<Highlight>(), HistoryRows.highlights(emptyMap()))
    }

    @Test
    fun `groups by day newest first`() {
        val a = done.copy(session = done.session.copy(id = "a", startedAtMs = 1_000))
        val b = done.copy(session = done.session.copy(id = "b", startedAtMs = 3_000))
        val c = done.copy(session = done.session.copy(id = "c", startedAtMs = 2_000))
        val groups = HistoryRows.byDay(listOf(a, b, c)) { if (it >= 2_000) "late" else "early" }
        assertEquals(listOf("late" to listOf(b, c), "early" to listOf(a)), groups)
    }
}
