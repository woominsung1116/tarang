package com.taraang.app.feedback

import com.taraang.app.core.Geo
import com.taraang.app.core.LatLng
import com.taraang.app.domain.model.Facility
import com.taraang.app.domain.model.FacilityKind
import com.taraang.app.domain.model.FacilitySource
import com.taraang.app.domain.signal.Caution
import com.taraang.app.domain.signal.CautionType
import kotlin.math.abs
import kotlin.math.roundToInt

/**
 * 판정을 마친 시설 하나. 엔진이 세션 id·시각을 붙여 [com.taraang.app.domain.model.FacilityPass]로 넘긴다.
 * [seq]는 이 주행에서의 판정 순번(0부터), [limitKmh]는 판정에 쓴 기준, [position]은 판정기 안의 짝짓기에만 쓰고 저장하지 않는다.
 */
data class FacilityPassDraft(
    val seq: Int,
    val kind: FacilityKind,
    val position: LatLng?,
    val speedKmh: Double,
    val limitKmh: Int,
    val slowed: Boolean,
    val source: FacilitySource,
)

/**
 * 시설 앞 감속 판정(복기 코칭, ARCHITECTURE.md 5장). 말하지 않고 기록만 만든다.
 *
 * 지나는 속도: 시설 지점 앞 [FeedbackConfig.facilityPassBeforeM]부터 뒤 [FeedbackConfig.facilityPassAfterM]까지 받은 추정 속도(평활)의 최고값.
 * 위치가 드물게 와서(1초 주기 등) 한 걸음에 이 구간을 통째로 건너뛰면 건너뛴 앞뒤 두 틱의 속도 최고값을 쓴다. 한 걸음이
 * [FeedbackConfig.facilityMaxStepM]보다 길면 위치가 끊긴 것으로 보고 판정하지 않는다. 속도를 하나도 못 받아도 판정하지 않는다.
 *
 * 움직인 거리: 평활 속도가 정지 기준([FeedbackConfig.stationaryBelowKmh]) 아래면 쌓지 않는다(정차 중 위치 떨림으로 시설을 "지나지" 않게).
 * 속도를 모르면 위치로 쌓는다.
 *
 * 출처 둘:
 * - 내비 주의 지점 SPEED_BUMP(1순위): 위치가 없고 남은 거리만 오므로, 마지막 알림의 남은 거리에서 그 뒤 움직인 거리를 빼 시설까지 거리를 어림한다.
 *   코스 항목과 짝지은 지점은 코스 위에 있는 동안 움직인 거리를 위치 대신 코스 진행 거리로 잰다.
 *   주의 지점 목록은 콜백이 와야 바뀌므로(스냅샷이 남는다) 목록이 바뀐 틱만 새 알림으로 본다.
 * - 코스 `facilities`(공공데이터): 코스 위 진행 거리로 잰다. 코스에 올라 있을 때만(이탈 중에는 진행 거리가 멈춰 있다).
 *
 * 같은 시설 판단은 출처가 다를 때만, 일대일로 한다. 코스 항목끼리는 늘 다른 시설이다.
 * - 짝: 코스 위에 있을 때 내비 지점의 어림 거리와 코스 과속방지턱·고원식 횡단보도의 남은 진행 거리가 [FeedbackConfig.facilityPairM] 안이면
 *   가장 가까운 것 하나와 짝짓는다. 내비 지점 하나는 코스 항목 하나만 가진다.
 * - 짝지은 코스 항목이 먼저 끝나면 그 결과를 보류한다. 짝 내비가 판정을 내면 그것이 대신하고(종류·기준은 코스 항목의 것), 내비 지점이
 *   사라지거나 판정 없이 끝나면 보류한 코스 결과를 기록한다. 내비가 먼저 판정하면 코스 항목은 판정하지 않는다.
 * - 짝을 못 지은 판정끼리(코스 이탈 중 알린 내비 등)는 출처가 다르고 위치가 [FeedbackConfig.facilityPairM]·시간이
 *   [FeedbackConfig.facilityDedupMs] 안일 때 먼저 판정한 것 하나만 남긴다(역시 일대일).
 * 스레드 안전하지 않다. 엔진 틱에서만 부른다.
 */
class FacilityPassJudge(facilities: List<Facility>, private val config: FeedbackConfig = FeedbackConfig()) {

    private class CourseTarget(val facility: Facility) {
        var maxKmh: Double? = null
        var heldAtOdometerM = 0.0
        var navi: NaviTarget? = null
        var everPaired = false
        var consumed = false
    }

    private class NaviTarget(val id: String, var remainAtObsM: Double, var odometerAtObsM: Double) {
        var maxKmh: Double? = null
        var crossedAt: LatLng? = null
        var seen = true
        var prevEstM: Double? = null
        var course: CourseTarget? = null

        /** 짝 코스 결과를 이미 기록했다(보류 상한·주행 끝). 이 지점의 판정은 같은 시설이라 버린다. */
        var suppressed = false
    }

    /** 짝 없이 판정한 것(출처가 다른 짝 없는 판정과 같은 시설인지 볼 때). */
    private class Unpaired(val source: FacilitySource, val kind: FacilityKind, val position: LatLng?, val atMs: Long) {
        var consumed = false
    }

    private val pending = ArrayDeque(facilities.sortedBy { it.alongM }.map(::CourseTarget))
    private val held = ArrayList<CourseTarget>()
    private val navi = ArrayList<NaviTarget>()
    private val finishedNaviIds = HashSet<String>()
    private val unpaired = ArrayList<Unpaired>()
    private var odometerM = 0.0
    private var lastPosition: LatLng? = null
    private var lastCautions: List<Caution>? = null
    private var lastCourseProgressM: Double? = null
    private var lastSpeedKmh: Double? = null
    private var nextSeq = 0
    private var lastNowMs = 0L

    /** [onCourse]: 코스 선 위에 있어 [progressM]이 지금 위치를 말하는가(이탈 확정·선 밖이면 false). */
    fun update(
        nowMs: Long,
        position: LatLng?,
        progressM: Double?,
        onCourse: Boolean,
        speedKmh: Double?,
        cautions: List<Caution>,
    ): List<FacilityPassDraft> {
        val courseProgress = progressM?.takeIf { onCourse }
        if (pending.isEmpty() && held.isEmpty() && navi.isEmpty() && cautions.none { it.type == CautionType.SPEED_BUMP }) {
            remember(position, courseProgress, speedKmh)
            return emptyList()
        }
        // 서 있는 동안 위치가 떨려도 움직인 거리로 치지 않는다(속도를 모르면 위치로 쌓는다).
        val stepM = if (speedKmh != null && speedKmh < config.stationaryBelowKmh) 0.0
        else position?.let { p -> lastPosition?.let { Geo.distanceM(it, p) } } ?: 0.0
        odometerM += stepM
        unpaired.removeAll { nowMs - it.atMs > config.facilityDedupMs }
        val out = ArrayList<FacilityPassDraft>(1)
        updateNaviList(cautions, nowMs, out)
        if (courseProgress != null) {
            pair(courseProgress)
            // 짝지은 내비 지점은 이번 틱에 움직인 거리를 위치 거리 대신 코스 진행 거리로 친다(이번 틱에 내비가 새로 알린 것은 그대로).
            lastCourseProgressM?.let { last ->
                val moved = courseProgress - last
                navi.forEach { t -> if (t.course != null && t.odometerAtObsM != odometerM) t.remainAtObsM += stepM - moved }
            }
        }
        advanceNavi(nowMs, position, speedKmh, out)
        if (courseProgress != null) advanceCourse(nowMs, courseProgress, speedKmh, out)
        // 보조 상한: 보류한 뒤 [FeedbackConfig.facilityPairM]보다 더 갔는데 짝 내비가 판정하지 않으면 코스 결과를 기록한다.
        held.filter { odometerM - it.heldAtOdometerM > config.facilityPairM }.forEach { releaseHeld(it, nowMs, out) }
        remember(position, courseProgress, speedKmh)
        lastNowMs = nowMs
        return out
    }

    /**
     * 주행이 끝났다: 짝 내비를 기다리며 보류한 코스 결과를 기록한다(목적지에 서서 내비가 판정하지 못한 경우 등). 엔진이 주행 종료 때 한 번 부르고,
     * 다시 불러도 이미 낸 것은 내지 않는다.
     */
    fun finish(): List<FacilityPassDraft> {
        if (held.isEmpty()) return emptyList()
        val out = ArrayList<FacilityPassDraft>(held.size)
        held.toList().forEach { releaseHeld(it, lastNowMs, out) }
        return out
    }

    /** 보류한 코스 결과를 기록하고 짝 내비의 이후 판정은 버린다(같은 시설을 두 번 세지 않게). */
    private fun releaseHeld(c: CourseTarget, nowMs: Long, out: MutableList<FacilityPassDraft>) {
        held.remove(c)
        c.navi?.let {
            it.suppressed = true
            it.course = null
        }
        c.navi = null
        recordCourse(c, nowMs, out)
    }

    private fun remember(position: LatLng?, courseProgress: Double?, speedKmh: Double?) {
        if (position != null) lastPosition = position
        lastCourseProgressM = courseProgress
        lastSpeedKmh = speedKmh
    }

    private fun estimateM(t: NaviTarget): Double = t.remainAtObsM - (odometerM - t.odometerAtObsM)

    private fun updateNaviList(cautions: List<Caution>, nowMs: Long, out: MutableList<FacilityPassDraft>) {
        if (cautions == lastCautions) return
        lastCautions = cautions
        val bumps = cautions.filter { it.type == CautionType.SPEED_BUMP }
        finishedNaviIds.retainAll(bumps.mapTo(HashSet()) { it.id })
        navi.forEach { it.seen = false }
        for (c in bumps) {
            val target = navi.firstOrNull { t ->
                !t.seen && if (c.id.isNotEmpty()) t.id == c.id else t.id.isEmpty() && abs(estimateM(t) - c.remainM) <= config.facilityNaviMatchM
            } ?: if (c.id.isNotEmpty() && c.id in finishedNaviIds) null else NaviTarget(c.id, c.remainM.toDouble(), odometerM).also(navi::add)
            target?.apply {
                remainAtObsM = c.remainM.toDouble()
                odometerAtObsM = odometerM
                seen = true
            }
        }
        // 목록에서 빠졌는데 아직 멀었으면 지나지 않은 것(경로가 바뀜). 가까우면 지나는 중이라 어림으로 마저 잰다.
        val iterator = navi.iterator()
        while (iterator.hasNext()) {
            val t = iterator.next()
            if (t.seen || estimateM(t) <= config.facilityNaviLostM) continue
            iterator.remove()
            releaseCourse(t, nowMs, out)
        }
    }

    /** 짝 없는 내비 지점마다 남은 진행 거리가 가장 가까운 짝 없는 코스 과속방지턱·고원식 하나와 짝짓는다. */
    private fun pair(progressM: Double) {
        for (t in navi) {
            if (t.course != null) continue
            val e = estimateM(t)
            val c = pending.filter { isBumpLike(it.facility.kind) && it.navi == null && !it.consumed }
                .minByOrNull { abs(it.facility.alongM - progressM - e) }
                ?.takeIf { abs(it.facility.alongM - progressM - e) <= config.facilityPairM } ?: continue
            t.course = c
            c.navi = t
            c.everPaired = true
        }
    }

    private fun advanceNavi(nowMs: Long, position: LatLng?, speedKmh: Double?, out: MutableList<FacilityPassDraft>) {
        val iterator = navi.iterator()
        while (iterator.hasNext()) {
            val t = iterator.next()
            val e = estimateM(t)
            val prev = t.prevEstM
            if (e <= config.facilityPassBeforeM && e >= -config.facilityPassAfterM) {
                speedKmh?.let { t.maxKmh = maxOf(t.maxKmh ?: 0.0, it) }
            } else if (prev != null && prev > config.facilityPassBeforeM && e < -config.facilityPassAfterM && prev - e <= config.facilityMaxStepM) {
                listOfNotNull(lastSpeedKmh, speedKmh).maxOrNull()?.let { t.maxKmh = maxOf(t.maxKmh ?: 0.0, it) }
            }
            if (t.crossedAt == null && e <= 0) t.crossedAt = position
            t.prevEstM = e
            if (e >= -config.facilityPassAfterM) continue
            iterator.remove()
            if (t.id.isNotEmpty()) finishedNaviIds += t.id
            finishNavi(t, position, nowMs, out)
        }
    }

    private fun advanceCourse(nowMs: Long, progressM: Double, speedKmh: Double?, out: MutableList<FacilityPassDraft>) {
        val prevP = lastCourseProgressM
        for (t in pending) {
            val start = t.facility.alongM - config.facilityPassBeforeM
            if (start > progressM) break
            if (progressM <= t.facility.alongM + config.facilityPassAfterM) {
                speedKmh?.let { t.maxKmh = maxOf(t.maxKmh ?: 0.0, it) }
            } else if (t.maxKmh == null && prevP != null && prevP < start && progressM - prevP <= config.facilityMaxStepM) {
                val step = listOfNotNull(lastSpeedKmh, speedKmh).maxOrNull()
                if (step != null) t.maxKmh = step
            }
        }
        while (pending.isNotEmpty() && progressM > pending.first().facility.alongM + config.facilityPassAfterM) {
            finishCourse(pending.removeFirst(), nowMs, out)
        }
    }

    private fun finishCourse(t: CourseTarget, nowMs: Long, out: MutableList<FacilityPassDraft>) {
        if (t.consumed) return
        val partner = t.navi
        if (t.maxKmh == null) {
            // 속도를 못 받았다. 짝 내비가 있으면 그쪽이 혼자 판정한다.
            partner?.course = null
            return
        }
        if (partner != null && partner in navi) {
            t.heldAtOdometerM = odometerM
            held += t
            return
        }
        recordCourse(t, nowMs, out)
    }

    private fun recordCourse(t: CourseTarget, nowMs: Long, out: MutableList<FacilityPassDraft>) {
        val max = t.maxKmh ?: return
        val f = t.facility
        if (!t.everPaired && consumeUnpaired(FacilitySource.NAVI, f.kind, f.position, nowMs)) return
        if (!t.everPaired) unpaired += Unpaired(FacilitySource.COURSE, f.kind, f.position, nowMs)
        out += draft(f.kind, f.position, max, FacilitySource.COURSE)
    }

    private fun finishNavi(t: NaviTarget, position: LatLng?, nowMs: Long, out: MutableList<FacilityPassDraft>) {
        if (t.suppressed) return
        val max = t.maxKmh
        if (max == null) {
            releaseCourse(t, nowMs, out)
            return
        }
        val c = t.course
        val at = t.crossedAt ?: position
        if (c != null) {
            // 짝지은 코스 항목의 종류·기준으로 판정한다(내비는 고원식도 과속방지턱으로 알린다).
            c.consumed = true
            held.remove(c)
            out += draft(c.facility.kind, at, max, FacilitySource.NAVI)
            return
        }
        if (consumeUnpaired(FacilitySource.COURSE, FacilityKind.SPEED_BUMP, at, nowMs)) return
        unpaired += Unpaired(FacilitySource.NAVI, FacilityKind.SPEED_BUMP, at, nowMs)
        out += draft(FacilityKind.SPEED_BUMP, at, max, FacilitySource.NAVI)
    }

    /** 내비 지점이 판정 없이 끝났다(사라짐·속도 없음): 짝 코스 항목을 풀고, 결과를 보류 중이었으면 기록한다. */
    private fun releaseCourse(t: NaviTarget, nowMs: Long, out: MutableList<FacilityPassDraft>) {
        val c = t.course ?: return
        t.course = null
        c.navi = null
        if (held.remove(c)) recordCourse(c, nowMs, out)
    }

    /** 출처가 [source]인 짝 없는 판정 중 같은 시설로 볼 것이 있으면 하나를 써서 없앤다(일대일). */
    private fun consumeUnpaired(source: FacilitySource, kind: FacilityKind, position: LatLng?, nowMs: Long): Boolean {
        val match = unpaired.firstOrNull { u ->
            !u.consumed && u.source == source && nowMs - u.atMs <= config.facilityDedupMs && isBumpLike(u.kind) && isBumpLike(kind) &&
                u.position != null && position != null && Geo.distanceM(u.position, position) <= config.facilityPairM
        } ?: return false
        match.consumed = true
        return true
    }

    private fun draft(kind: FacilityKind, position: LatLng?, maxKmh: Double, source: FacilitySource): FacilityPassDraft {
        val limit = slowKmh(kind)
        return FacilityPassDraft(nextSeq++, kind, position, maxKmh, limit.roundToInt(), slowed = maxKmh <= limit, source = source)
    }

    private fun slowKmh(kind: FacilityKind): Double = when (kind) {
        FacilityKind.SPEED_BUMP -> config.facilityBumpSlowKmh
        FacilityKind.RAISED_CROSSING, FacilityKind.UNSIGNALIZED_CROSSING -> config.facilityCrossingSlowKmh
    }

    private companion object {
        fun isBumpLike(kind: FacilityKind): Boolean = kind == FacilityKind.SPEED_BUMP || kind == FacilityKind.RAISED_CROSSING
    }
}
