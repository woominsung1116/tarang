package com.taraang.app.ui.history

import com.taraang.app.domain.model.Course
import com.taraang.app.domain.model.DriveEventType
import com.taraang.app.domain.model.DriveSession
import com.taraang.app.domain.model.SignalMode

/** 지난 주행 한 줄에 필요한 것. 코스를 못 찾으면 [course]는 null. [counts]는 그 주행의 종류별 기록 수. */
data class HistoryItem(
    val session: DriveSession,
    val course: Course?,
    val counts: Map<DriveEventType, Int> = emptyMap(),
) {
    val partial: Boolean get() = session.isPartial()
}

/** 지난 주행 화면의 표시용 계산. 판정은 하지 않고 저장된 세션·기록을 셀 뿐이다. */
object HistoryRows {

    /**
     * 왼쪽 흑연 블록 숫자: 전체, 끝까지 달림(정상 종료·일부 아님, 시연 포함), 코스 일부만, 중단, 그중 시연 주행.
     * 단계 진행("N / 3 완료")은 실차만 세므로 "완주"라는 같은 말을 쓰지 않는다.
     */
    data class Totals(val all: Int, val completed: Int, val partial: Int, val interrupted: Int, val replay: Int = 0)

    fun totals(items: List<HistoryItem>): Totals = Totals(
        all = items.size,
        completed = items.count { it.session.endedAtMs != null && !it.session.interrupted && !it.partial },
        partial = items.count { it.partial },
        interrupted = items.count { it.session.interrupted },
        replay = items.count { it.session.mode == SignalMode.REPLAY },
    )

    sealed interface Highlight {
        data class TurnSignal(val ok: Int, val total: Int) : Highlight
        data class Event(val type: DriveEventType, val count: Int) : Highlight
    }

    /** 다시 볼 기록 중 먼저 보여 줄 순서. */
    private val MISTAKE_ORDER = listOf(
        DriveEventType.NEW_WARNING,
        DriveEventType.SCHOOL_ZONE_SPEEDING,
        DriveEventType.SPEEDING,
        DriveEventType.PLACE_SPEEDING,
        DriveEventType.HARD_BRAKE,
        DriveEventType.OFF_COURSE,
    )

    /**
     * 행 오른쪽 결과 요약 두 개까지: 회전이 있었으면 방향지시등 "켠 수/회전 수", 그다음 남은 기록 중 가장 중요한 것.
     * 아무 기록도 없으면 빈 목록(조용히).
     */
    fun highlights(counts: Map<DriveEventType, Int>, max: Int = 2): List<Highlight> {
        val ok = counts[DriveEventType.TURN_SIGNAL_OK] ?: 0
        val total = ok + (counts[DriveEventType.TURN_SIGNAL_MISSED] ?: 0)
        val turn = if (total > 0) listOf(Highlight.TurnSignal(ok, total)) else emptyList()
        val mistakes = MISTAKE_ORDER.mapNotNull { type -> counts[type]?.takeIf { it > 0 }?.let { Highlight.Event(type, it) } }
        return (turn + mistakes).take(max)
    }

    /** 시작 시각 기준 날짜별 묶음(최근 날짜 먼저, 묶음 안도 최근 먼저). [dayKey]는 같은 날이면 같은 값을 돌려준다. */
    fun <K> byDay(items: List<HistoryItem>, dayKey: (Long) -> K): List<Pair<K, List<HistoryItem>>> =
        items.sortedByDescending { it.session.startedAtMs }
            .groupBy { dayKey(it.session.startedAtMs) }
            .toList()
}
