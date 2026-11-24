package com.taraang.app.feedback

import com.taraang.app.core.LatLng
import com.taraang.app.domain.model.Course
import com.taraang.app.domain.model.CourseMemory
import com.taraang.app.domain.model.KNOWN_SPOT_ON_PATH_M
import com.taraang.app.domain.model.Maneuver
import com.taraang.app.domain.model.PastMistakeKind
import kotlin.math.abs

/** 내 길 지점 종류. 앞이 우선이다(같은 곳에 겹치면 앞 종류 하나만 남긴다). */
enum class KnownSpotKind { USER_MARKED, PAST_SIGNAL_MISS, PAST_MISTAKE, PAST_HARD_BRAKE, PAST_TENSE }

/** 코스 선 위의 "내 길 지점" 하나. [alongM]은 출발점부터 코스 선을 따라 간 거리, [id]는 앞에서부터 0, 1, 2…. */
data class KnownSpot(val id: Int, val alongM: Double, val kind: KnownSpotKind, val label: String?, val maneuver: Maneuver?)

data class KnownSpotProgress(val spot: KnownSpot, val distanceM: Double)

/**
 * 주행 시작 때 한 번 [CourseMemory]를 코스 선 위 지점 목록으로 바꾼다(ARCHITECTURE.md 5장).
 * - 위치: 회전 지점 번호가 있고 그 지점이 코스 선 위 제자리에 있으면 그 지점의 distanceFromStartM.
 *   아니면 위치(없으면 그 회전 지점 위치)를 코스 선에 투영해 선까지 [KNOWN_SPOT_ON_PATH_M] 안일 때만. 그 밖은 버린다.
 * - 선을 따라 [FeedbackConfig.knownSpotMergeM] 안의 지점은 하나로 합치고 우선 종류 하나만 남긴다.
 * - 지점에 회전이 없으면 합친 지점의 회전, 그것도 없으면 선을 따라 합치는 거리 안의 회전을 붙인다.
 *   붙은 회전과 합쳐진 지점의 회전은 [claimedManeuverIndices]로 연습 기술 예고에서 뺀다.
 */
object KnownSpots {

    data class Built(val spots: List<KnownSpot>, val claimedManeuverIndices: Set<Int>)

    private data class Raw(val alongM: Double, val kind: KnownSpotKind, val label: String?, val maneuver: Maneuver?)

    fun build(course: Course, path: CoursePath, memory: CourseMemory, config: FeedbackConfig): Built {
        if (!path.isUsable || (memory.hardSpots.isEmpty() && memory.lastMistakes.isEmpty())) return EMPTY
        val trusted = course.maneuvers.filter { isOnPathAt(path, it, config) }
        val byIndex = course.maneuvers.associateBy { it.index }

        fun alongOf(position: LatLng): Double? =
            path.project(position)?.takeIf { it.offsetM <= KNOWN_SPOT_ON_PATH_M }?.alongM

        val raws = buildList {
            memory.hardSpots.forEach { spot ->
                alongOf(spot.position)?.let { add(Raw(it, KnownSpotKind.USER_MARKED, spot.label, null)) }
            }
            memory.lastMistakes.forEach { mistake ->
                val m = mistake.maneuverIndex?.let(byIndex::get)
                val along = when {
                    m != null && m in trusted -> m.distanceFromStartM
                    mistake.position != null -> alongOf(mistake.position)
                    m != null -> alongOf(m.position)
                    else -> null
                } ?: return@forEach
                add(Raw(along, kindOf(mistake.kind), null, m))
            }
        }.sortedBy { it.alongM }

        val spots = mutableListOf<KnownSpot>()
        val claimed = mutableSetOf<Int>()
        var i = 0
        while (i < raws.size) {
            val anchor = raws[i].alongM
            var j = i
            while (j < raws.size && raws[j].alongM - anchor <= config.knownSpotMergeM) j++
            val group = raws.subList(i, j)
            val kept = group.minWith(compareBy<Raw> { it.kind.ordinal }.thenBy { it.alongM })
            val maneuver = kept.maneuver
                ?: group.firstNotNullOfOrNull { it.maneuver }
                ?: trusted.filter { abs(it.distanceFromStartM - kept.alongM) <= config.knownSpotMergeM }.minByOrNull { abs(it.distanceFromStartM - kept.alongM) }
            group.forEach { r -> r.maneuver?.let { claimed += it.index } }
            maneuver?.let { claimed += it.index }
            spots += KnownSpot(spots.size, kept.alongM, kept.kind, kept.label, maneuver)
            i = j
        }
        return Built(spots, claimed)
    }

    private fun kindOf(kind: PastMistakeKind): KnownSpotKind = when (kind) {
        PastMistakeKind.SIGNAL_MISSED -> KnownSpotKind.PAST_SIGNAL_MISS
        PastMistakeKind.FELT_MISTAKE -> KnownSpotKind.PAST_MISTAKE
        PastMistakeKind.HARD_BRAKE -> KnownSpotKind.PAST_HARD_BRAKE
        PastMistakeKind.FELT_TENSE -> KnownSpotKind.PAST_TENSE
    }

    /** [ManeuverTracker]와 같은 기준: 지점 위치가 코스 선 위 distanceFromStartM 근처에 실제로 있는가. */
    private fun isOnPathAt(path: CoursePath, m: Maneuver, config: FeedbackConfig): Boolean {
        val window = config.maneuverMatchM
        val proj = path.project(m.position, m.distanceFromStartM - window, m.distanceFromStartM + window) ?: return false
        return proj.offsetM <= config.maneuverReachedM && abs(proj.alongM - m.distanceFromStartM) <= window
    }

    val EMPTY = Built(emptyList(), emptySet())
}

/**
 * 코스 진행 거리로 다음 지점을 따라간다. 창 끝([FeedbackConfig.knownSpotPreviewMinM])보다 가까워진 지점은 넘긴다
 * (그 안에서는 예고하지 않으므로 창을 놓친 지점은 포기한다). 진행 거리는 줄지 않아 넘긴 지점으로 돌아가지 않는다.
 */
class KnownSpotTracker(private val spots: List<KnownSpot>, private val config: FeedbackConfig = FeedbackConfig()) {

    private var cursor = 0

    /** [progressM]이 없으면(아직 코스 밖) null. */
    fun update(progressM: Double?): KnownSpotProgress? {
        if (progressM == null) return null
        while (cursor < spots.size && spots[cursor].alongM - progressM < config.knownSpotPreviewMinM) cursor++
        val next = spots.getOrNull(cursor) ?: return null
        return KnownSpotProgress(next, next.alongM - progressM)
    }
}
