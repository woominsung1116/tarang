package com.taraang.app.ui.review

import com.taraang.app.domain.model.DriveEvent
import com.taraang.app.domain.model.DriveEventType
import com.taraang.app.domain.model.DriveSummary
import com.taraang.app.domain.model.FacilityKind
import com.taraang.app.domain.model.FacilityPass
import kotlin.math.roundToInt

/**
 * 복기 화면 맨 위 요약을 만드는 화면 표시용 계산. 판정은 하지 않고, 이미 저장된 기록을 세고 지난번과 견줄 뿐이다.
 * "지난번과 비교"와 "이번 주행 기록"을 하나로 합친 것이라, 두 곳에 있던 항목이 모두 여기에 들어간다.
 */
object ReviewSummary {

    /** 0회여도 항상 보여 주는 항목. 0회도 의미 있는 기록이다. */
    val ALWAYS_SHOWN = listOf(DriveEventType.SPEEDING, DriveEventType.SCHOOL_ZONE_SPEEDING, DriveEventType.HARD_BRAKE)

    /** 방향지시등 두 종류는 한 지표("켠 횟수/회전 수")로 합친다. */
    private val TURN_SIGNAL_TYPES = setOf(DriveEventType.TURN_SIGNAL_OK, DriveEventType.TURN_SIGNAL_MISSED)

    /** 줄어들수록 나은 기록. 차량 경고는 운전자가 줄일 수 있는 기록이 아니라 좋고 나쁨을 말하지 않는다. */
    private val FEWER_IS_BETTER = setOf(
        DriveEventType.TURN_SIGNAL_MISSED,
        DriveEventType.SPEEDING,
        DriveEventType.PLACE_SPEEDING,
        DriveEventType.SCHOOL_ZONE_SPEEDING,
        DriveEventType.HARD_BRAKE,
        DriveEventType.OFF_COURSE,
    )

    sealed interface Value {
        data class Ratio(val ok: Int, val total: Int) : Value
        data class Count(val n: Int) : Value
    }

    enum class Trend { FIRST, SAME, BETTER, WORSE, NEUTRAL }

    /** [eventType]이 null이면 방향지시등 지표. */
    data class Metric(val eventType: DriveEventType?, val now: Value, val before: Value?, val trend: Trend)

    sealed interface Headline {
        data object FirstDrive : Headline
        /** 이번이나 지난번이 코스 일부만 달린 주행이라 견주지 않는다. */
        data class PartialComparison(val thisDrivePartial: Boolean) : Headline
        /** 모든 지표가 실제로 같다. */
        data object Same : Headline
        /** 나아지거나 늘어난 연습 기록은 없지만 견줄 수 없는 지표(차량 경고, 회전 없음)가 달라졌다. */
        data object NoPracticeChange : Headline
        data class Better(val improved: Int) : Headline
        data class Worse(val worse: Int) : Headline
        data class Mixed(val improved: Int, val worse: Int) : Headline
    }

    /** 요약 지표: 방향지시등(회전이 있었으면) → 항상 보여 주는 3개 → 이번이나 지난번에 있었던 나머지 기록. */
    fun metrics(summary: DriveSummary): List<Metric> {
        val previous = summary.previous
        // 코스 일부만 달린 주행끼리는 좋고 나쁨을 말하지 않는다(지난번 값만 보여 준다).
        val comparable = previous != null && !summary.partial && !previous.partial
        val result = mutableListOf<Metric>()
        if (summary.turnSignalTotal > 0 || (previous?.turnSignalTotal ?: 0) > 0) {
            val now = Value.Ratio(summary.turnSignalOk, summary.turnSignalTotal)
            val before = previous?.let { Value.Ratio(it.turnSignalOk, it.turnSignalTotal) }
            result += Metric(null, now, before, if (before != null && !comparable) Trend.NEUTRAL else ratioTrend(now, before))
        }
        val shown = ALWAYS_SHOWN + DriveEventType.entries.filter { type ->
            type !in ALWAYS_SHOWN && type !in TURN_SIGNAL_TYPES &&
                (summary.events.any { it.type == type } || previous?.events?.any { it.type == type } == true)
        }
        shown.forEach { type ->
            val now = summary.events.count { it.type == type }
            val before = previous?.events?.count { it.type == type }
            val trend = if (before != null && !comparable) Trend.NEUTRAL else countTrend(type, now, before)
            result += Metric(type, Value.Count(now), before?.let(Value::Count), trend)
        }
        return result
    }

    fun headline(summary: DriveSummary, metrics: List<Metric> = metrics(summary)): Headline {
        val previous = summary.previous ?: return Headline.FirstDrive
        if (summary.partial || previous.partial) return Headline.PartialComparison(thisDrivePartial = summary.partial)
        val improved = metrics.count { it.trend == Trend.BETTER }
        val worse = metrics.count { it.trend == Trend.WORSE }
        return when {
            improved > 0 && worse > 0 -> Headline.Mixed(improved, worse)
            improved > 0 -> Headline.Better(improved)
            worse > 0 -> Headline.Worse(worse)
            metrics.all { it.trend == Trend.SAME || (it.trend == Trend.NEUTRAL && it.now == it.before) } -> Headline.Same
            else -> Headline.NoPracticeChange
        }
    }

    /** 지난번과 견주지 않을 때(첫 주행·코스 일부만 주행) 결론 줄에 쓰는 이번 주행 결과. */
    data class ThisDrive(val turnOk: Int, val turnTotal: Int, val toReview: Int)

    fun thisDrive(summary: DriveSummary): ThisDrive = ThisDrive(
        turnOk = summary.turnSignalOk,
        turnTotal = summary.turnSignalTotal,
        // 방향지시등 미사용은 turnOk/turnTotal이 이미 말하므로 빼고 센다.
        toReview = summary.events.count { it.type in FEWER_IS_BETTER && it.type != DriveEventType.TURN_SIGNAL_MISSED },
    )

    /** 지난번과 견주는 결론인지. 아니면 결론 줄은 이번 결과로 쓰고 칸마다 "지난번" 줄을 숨긴다. */
    fun compares(headline: Headline): Boolean = headline !is Headline.FirstDrive && headline !is Headline.PartialComparison

    /** 구간 행에 강조 배지로 보여 줄 기록인지(운전자가 다시 볼 기록). 나머지는 조용한 배지. */
    fun isToReview(type: DriveEventType): Boolean = type in FEWER_IS_BETTER

    /** 한 구간에 남은 기록: 종류별 횟수, 종류 순서는 [DriveEventType] 순서. */
    fun segmentEvents(events: List<DriveEvent>, maneuverIndex: Int): List<Pair<DriveEventType, Int>> {
        val counts = events.filter { it.maneuverIndex == maneuverIndex }.groupingBy { it.type }.eachCount()
        return DriveEventType.entries.mapNotNull { type -> counts[type]?.let { type to it } }
    }

    /**
     * 시설 앞 감속 한 줄: 이번 주행에서 지난 [kind] 시설 [total]곳 중 기준 [limitKmh] 이하로 지난 [slowed]곳. [before]는 지난번과 견줄 때만
     * (지난번에도 그 시설을 지났을 때) (지난번 slowed, total). 판정은 주행 중에 끝났고 여기서는 센다. 기준은 판정 때 기록한 값(종류마다 같다).
     */
    data class FacilityLine(val kind: FacilityKind, val slowed: Int, val total: Int, val limitKmh: Int, val before: FacilityBefore?)

    /** 지난번 같은 종류: [total]곳 중 그때의 기준 [limitKmh] 이하로 지난 [slowed]곳. 이번 줄과 같은 꼴로 보여 준다. */
    data class FacilityBefore(val slowed: Int, val total: Int, val limitKmh: Int)

    /** 이번 주행에 지난 시설 종류마다 한 줄([FacilityKind] 순서). 지난 시설이 없으면 빈 목록(시설이 없다고 말하지 않는다). */
    fun facilityLines(summary: DriveSummary, compares: Boolean): List<FacilityLine> {
        fun tally(passes: List<FacilityPass>, kind: FacilityKind): FacilityBefore? =
            passes.filter { it.kind == kind }.takeIf { it.isNotEmpty() }?.let { list -> FacilityBefore(list.count { it.slowed }, list.size, list.first().limitKmh) }
        return FacilityKind.entries.mapNotNull { kind ->
            val now = tally(summary.facilityPasses, kind) ?: return@mapNotNull null
            val before = summary.previous?.takeIf { compares }?.let { tally(it.facilityPasses, kind) }
            FacilityLine(kind, now.slowed, now.total, now.limitKmh, before)
        }
    }

    /**
     * 장소 연습 복기(연습 장소·내 단지, ARCHITECTURE.md 5장)의 숫자: 연습 시간(분, 반올림), 최고 추정 속도(km/h, 반올림), 급제동 횟수.
     * 모르는 값(끝나지 않은 세션·최고 속도 없는 옛 행)은 null.
     */
    data class PlaceNumbers(val minutes: Int?, val maxSpeedKmh: Int?, val hardBrakes: Int)

    /** [before]는 같은 장소·같은 방식의 직전 정상 종료 연습("지난번과 비교"). 없으면 첫 연습. */
    data class PlaceReview(val now: PlaceNumbers, val before: PlaceNumbers?, val headline: Headline)

    fun placeNumbers(summary: DriveSummary): PlaceNumbers = PlaceNumbers(
        minutes = summary.session.endedAtMs?.let { end -> ((end - summary.session.startedAtMs).coerceAtLeast(0) / 60_000.0).roundToInt() },
        maxSpeedKmh = summary.session.maxSpeedKmh?.roundToInt(),
        hardBrakes = summary.events.count { it.type == DriveEventType.HARD_BRAKE },
    )

    /**
     * 결론: 최고 속도는 낮을수록, 급제동은 적을수록 나은 것으로 센다(장소 안은 천천히가 연습 목표). 연습 시간은 좋고 나쁨이 없다.
     * 어느 한쪽 최고 속도를 모르면 그 항목은 견주지 않는다.
     */
    fun place(summary: DriveSummary): PlaceReview {
        val now = placeNumbers(summary)
        val before = summary.previous?.let(::placeNumbers) ?: return PlaceReview(now, null, Headline.FirstDrive)
        val speed = if (now.maxSpeedKmh != null && before.maxSpeedKmh != null) now.maxSpeedKmh.compareTo(before.maxSpeedKmh) else 0
        val brakes = now.hardBrakes.compareTo(before.hardBrakes)
        val improved = listOf(speed, brakes).count { it < 0 }
        val worse = listOf(speed, brakes).count { it > 0 }
        val headline = when {
            improved > 0 && worse > 0 -> Headline.Mixed(improved, worse)
            improved > 0 -> Headline.Better(improved)
            worse > 0 -> Headline.Worse(worse)
            else -> Headline.Same
        }
        return PlaceReview(now, before, headline)
    }

    /**
     * 주차 연습 복기 지표(조사 문서 5.3). 다시 넣은 전후진·시간·멈춘 채 핸들은 적을수록 나은 쪽이다. 후진 중 정지(브레이크 다시 밟기)는
     * 나눠 밟기가 권하는 동작이라 좋고 나쁨이 없어 결론으로 고르지 않는다(값과 지난번 값만 보인다).
     */
    enum class ParkingMetric(val judged: Boolean = true) { SHUTTLES, TIME, REVERSE_STOPS(judged = false), STOPPED_STEERS }

    /** 한 지표의 이번 값과 지난번 값(지난번이 없거나 견주지 않으면 null). */
    data class ParkingCell(val metric: ParkingMetric, val now: Int?, val before: Int?)

    /**
     * [change]: 지난번과 가장 크게 달라진 지표 하나(복기 문장은 하나만). 둘 다 마지막 단계까지 왔고 신호가 끊기지 않았을 때만.
     * [signalLost]: 이번 기록은 신호가 끊겨 일부만 잰 것(표시하고 지난번과 견주지 않는다). 지난번이 끊긴 기록이어도 견주지 않는다.
     */
    data class ParkingReview(
        val cells: List<ParkingCell>,
        val hasBefore: Boolean,
        val change: ParkingCell?,
        val endStraight: Boolean?,
        val signalLost: Boolean,
        val headline: ParkingHeadline,
    )

    /**
     * 주차 복기 결론 한 줄. 잰 것만 말한다: 신호를 못 받았으면 그 사실, 끊겼으면 일부만 쟀다는 것, 끝까지 못 갔으면 그것,
     * 첫 기록, 가장 크게 달라진 지표, 같은 결과 순.
     */
    enum class ParkingHeadline { NO_SIGNAL, SIGNAL_LOST, NOT_COMPLETED, FIRST, CHANGE, SAME }

    fun parking(summary: DriveSummary): ParkingReview? {
        val now = summary.parking ?: return null
        val before = summary.previous?.parking?.takeIf { !it.signalLost && !now.signalLost }
        fun values(r: com.taraang.app.domain.model.ParkingResult) = mapOf(
            ParkingMetric.SHUTTLES to r.shuttles,
            ParkingMetric.TIME to r.durationMs?.let { (it / 1000.0).roundToInt() },
            ParkingMetric.REVERSE_STOPS to r.reverseStops,
            ParkingMetric.STOPPED_STEERS to r.stoppedSteers,
        )
        val n = values(now)
        val b = before?.let(::values)
        val cells = ParkingMetric.entries.map { ParkingCell(it, n[it], b?.get(it)) }
        // 가장 크게 달라진 것: 지난번 대비 변화 비율(지난번 0이면 변화량), 같으면 지표 순서가 앞선 것.
        val change = if (before != null && now.completed && before.completed) {
            cells.filter { it.metric.judged && it.now != null && it.before != null && it.now != it.before }
                .maxByOrNull { c -> kotlin.math.abs(c.now!! - c.before!!).toDouble() / maxOf(c.before, 1) }
        } else {
            null
        }
        val headline = when {
            now.noSignal -> ParkingHeadline.NO_SIGNAL
            now.signalLost -> ParkingHeadline.SIGNAL_LOST
            !now.completed -> ParkingHeadline.NOT_COMPLETED
            before == null -> ParkingHeadline.FIRST
            change != null -> ParkingHeadline.CHANGE
            else -> ParkingHeadline.SAME
        }
        return ParkingReview(cells, before != null, change, now.endStraight, now.signalLost, headline)
    }

    private fun countTrend(type: DriveEventType, now: Int, before: Int?): Trend = when {
        before == null -> Trend.FIRST
        type !in FEWER_IS_BETTER -> Trend.NEUTRAL
        now < before -> Trend.BETTER
        now > before -> Trend.WORSE
        else -> Trend.SAME
    }

    /** 켠 비율로 견준다. 어느 한쪽이라도 회전이 없었으면 견줄 수 없어 지난번 값만 보여 준다. */
    private fun ratioTrend(now: Value.Ratio, before: Value.Ratio?): Trend {
        if (before == null) return Trend.FIRST
        if (now.total == 0 || before.total == 0) return Trend.NEUTRAL
        val a = now.ok.toLong() * before.total
        val b = before.ok.toLong() * now.total
        return when {
            a > b -> Trend.BETTER
            a < b -> Trend.WORSE
            else -> Trend.SAME
        }
    }
}
