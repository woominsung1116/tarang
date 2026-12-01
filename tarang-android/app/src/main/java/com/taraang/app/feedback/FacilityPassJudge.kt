package com.taraang.app.feedback

import com.taraang.app.core.Geo
import com.taraang.app.core.LatLng
import com.taraang.app.domain.model.Facility
import com.taraang.app.domain.model.FacilityKind
import com.taraang.app.domain.model.FacilitySource
import com.taraang.app.domain.signal.Caution
import com.taraang.app.domain.signal.CautionType
import kotlin.math.abs

/** 판정을 마친 시설 하나. 엔진이 세션 id·시각을 붙여 [com.taraang.app.domain.model.FacilityPass]로 넘긴다. */
data class FacilityPassDraft(
    val kind: FacilityKind,
    val position: LatLng?,
    val speedKmh: Double,
    val slowed: Boolean,
    val source: FacilitySource,
)

/**
 * 시설 앞 감속 판정(복기 코칭, ARCHITECTURE.md 5장). 말하지 않고 기록만 만든다.
 *
 * 지나는 속도: 시설 지점 앞 [FeedbackConfig.facilityPassBeforeM]부터 뒤 [FeedbackConfig.facilityPassAfterM]까지 받은 추정 속도(평활)의 최고값.
 * 그 구간에서 속도를 하나도 못 받았으면(위치 끊김·진행 거리 건너뜀) 판정하지 않는다.
 *
 * 출처 둘:
 * - 내비 주의 지점 SPEED_BUMP(1순위): 위치가 없고 남은 거리만 오므로, 마지막 알림의 남은 거리에서 그 뒤 움직인 거리를 빼 시설까지 거리를 어림한다.
 *   주의 지점 목록은 콜백이 와야 바뀌므로(스냅샷이 남는다) 목록이 바뀐 틱만 새 알림으로 본다.
 * - 코스 `facilities`(공공데이터): 코스 위 진행 거리로 잰다. 코스에 올라 있을 때만(이탈 중에는 진행 거리가 멈춰 있다).
 *
 * 같은 시설은 한 번만 센다: 판정한 시설과 [FeedbackConfig.facilityDedupM]·[FeedbackConfig.facilityDedupMs] 안에서 겹치면 버리고, 코스 시설을 판정할 때
 * 같은 자리를 내비가 아직 재고 있으면 내비 쪽에 맡긴다. 과속방지턱과 고원식 횡단보도는 같은 종류로 본다(내비는 고원식도 과속방지턱으로 알릴 수 있다).
 * 스레드 안전하지 않다. 엔진 틱에서만 부른다.
 */
class FacilityPassJudge(facilities: List<Facility>, private val config: FeedbackConfig = FeedbackConfig()) {

    private class CourseTarget(val facility: Facility) {
        var maxKmh: Double? = null
    }

    private class NaviTarget(val id: String, var remainAtObsM: Double, var odometerAtObsM: Double) {
        var maxKmh: Double? = null
        var crossedAt: LatLng? = null
        var seen = true
    }

    private class Judged(val kind: FacilityKind, val position: LatLng?, val atMs: Long)

    private val course = ArrayDeque(facilities.sortedBy { it.alongM }.map(::CourseTarget))
    private val navi = ArrayList<NaviTarget>()
    private val finishedNaviIds = HashSet<String>()
    private val judged = ArrayList<Judged>()
    private var odometerM = 0.0
    private var lastPosition: LatLng? = null
    private var lastCautions: List<Caution>? = null

    /** [onCourse]: 코스 선 위에 있어 [progressM]이 지금 위치를 말하는가(이탈 확정·선 밖이면 false). */
    fun update(
        nowMs: Long,
        position: LatLng?,
        progressM: Double?,
        onCourse: Boolean,
        speedKmh: Double?,
        cautions: List<Caution>,
    ): List<FacilityPassDraft> {
        if (course.isEmpty() && navi.isEmpty() && cautions.none { it.type == CautionType.SPEED_BUMP }) return emptyList()
        position?.let { p ->
            lastPosition?.let { odometerM += Geo.distanceM(it, p) }
            lastPosition = p
        }
        judged.removeAll { nowMs - it.atMs > config.facilityDedupMs }
        val out = ArrayList<FacilityPassDraft>(1)
        updateNavi(nowMs, position, speedKmh, cautions, out)
        if (onCourse && progressM != null) updateCourse(nowMs, progressM, speedKmh, out)
        return out
    }

    private fun estimateM(t: NaviTarget): Double = t.remainAtObsM - (odometerM - t.odometerAtObsM)

    private fun updateNavi(nowMs: Long, position: LatLng?, speedKmh: Double?, cautions: List<Caution>, out: MutableList<FacilityPassDraft>) {
        if (cautions != lastCautions) {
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
            navi.removeAll { !it.seen && estimateM(it) > config.facilityNaviLostM }
        }
        val iterator = navi.iterator()
        while (iterator.hasNext()) {
            val t = iterator.next()
            val e = estimateM(t)
            if (speedKmh != null && e <= config.facilityPassBeforeM && e >= -config.facilityPassAfterM) t.maxKmh = maxOf(t.maxKmh ?: 0.0, speedKmh)
            if (t.crossedAt == null && e <= 0) t.crossedAt = position
            if (e >= -config.facilityPassAfterM) continue
            iterator.remove()
            if (t.id.isNotEmpty()) finishedNaviIds += t.id
            t.maxKmh?.let { record(FacilityKind.SPEED_BUMP, t.crossedAt ?: position, it, FacilitySource.NAVI, nowMs, out) }
        }
    }

    private fun updateCourse(nowMs: Long, progressM: Double, speedKmh: Double?, out: MutableList<FacilityPassDraft>) {
        for (t in course) {
            if (t.facility.alongM - config.facilityPassBeforeM > progressM) break
            if (speedKmh != null && progressM <= t.facility.alongM + config.facilityPassAfterM) t.maxKmh = maxOf(t.maxKmh ?: 0.0, speedKmh)
        }
        while (course.isNotEmpty() && progressM > course.first().facility.alongM + config.facilityPassAfterM) {
            val t = course.removeFirst()
            val max = t.maxKmh ?: continue
            val f = t.facility
            // 같은 자리를 내비가 재고 있으면 내비 판정(1순위)에 맡긴다.
            val aheadM = f.alongM - progressM
            if (isBumpLike(f.kind) && navi.any { abs(estimateM(it) - aheadM) <= config.facilityDedupM }) continue
            record(f.kind, f.position, max, FacilitySource.COURSE, nowMs, out)
        }
    }

    private fun record(kind: FacilityKind, position: LatLng?, maxKmh: Double, source: FacilitySource, nowMs: Long, out: MutableList<FacilityPassDraft>) {
        val duplicate = judged.any { j ->
            sameKind(j.kind, kind) && (j.position == null || position == null || Geo.distanceM(j.position, position) <= config.facilityDedupM)
        }
        if (duplicate) return
        judged += Judged(kind, position, nowMs)
        out += FacilityPassDraft(kind, position, maxKmh, slowed = maxKmh <= slowKmh(kind), source = source)
    }

    private fun slowKmh(kind: FacilityKind): Double = when (kind) {
        FacilityKind.SPEED_BUMP -> config.facilityBumpSlowKmh
        FacilityKind.RAISED_CROSSING, FacilityKind.UNSIGNALIZED_CROSSING -> config.facilityCrossingSlowKmh
    }

    private companion object {
        fun isBumpLike(kind: FacilityKind): Boolean = kind == FacilityKind.SPEED_BUMP || kind == FacilityKind.RAISED_CROSSING
        fun sameKind(a: FacilityKind, b: FacilityKind): Boolean = a == b || (isBumpLike(a) && isBumpLike(b))
    }
}
