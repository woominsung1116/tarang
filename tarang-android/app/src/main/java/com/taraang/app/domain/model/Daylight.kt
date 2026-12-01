package com.taraang.app.domain.model

import com.taraang.app.core.LatLng
import kotlin.math.abs
import kotlin.math.acos
import kotlin.math.asin
import kotlin.math.cos
import kotlin.math.roundToLong
import kotlin.math.sin

/**
 * 일출·일몰(외부 데이터 없이 앱 안에서 계산). 시간대 안내(ARCHITECTURE.md 8장 "시간대 안내")의 단일 출처.
 * 계산식: 일출 방정식(태양 평균 근점이각·중심차·황경으로 남중 시각과 시간각을 구한다, 대기 굴절·태양 반지름 −0.833°).
 * 한국 위도에서 오차는 분 단위다(단위 시험이 공표 시각과 ±3분으로 본다).
 */
object Daylight {
    /** 해가 지고 이만큼 뒤부터 해 뜨기 이만큼 전까지를 "어두운 시간"으로 본다(조사 문서 5.3, 코칭 가설값). */
    const val NIGHT_MARGIN_MS = 30 * 60 * 1000L

    data class SunTimes(val sunriseMs: Long, val sunsetMs: Long)

    /**
     * [nowMs]에 가장 가까운 태양 남중을 기준으로 한 그날의 일출·일몰(UTC 밀리초). 해가 뜨지 않는 날은 null(극야·백야, 한국에는 없다).
     * 가까운 남중을 쓰면 밤 11시는 그날 일몰 뒤, 새벽 2시는 다음 날 일출 전으로 잡힌다.
     */
    fun sunTimes(at: LatLng, nowMs: Long): SunTimes? {
        val jdNow = nowMs / DAY_MS + UNIX_EPOCH_JD
        // 남중 ≈ J2000 + n − 경도/360(동경 양수, JD 정수는 UTC 정오). 지금에 가장 가까운 남중의 n.
        val n = (jdNow - J2000 + at.lon / 360.0).roundToLong()
        val meanSolarTime = n - at.lon / 360.0
        val m = norm(357.5291 + 0.98560028 * meanSolarTime)
        val mRad = Math.toRadians(m)
        val c = 1.9148 * sin(mRad) + 0.0200 * sin(2 * mRad) + 0.0003 * sin(3 * mRad)
        val lambda = Math.toRadians(norm(m + c + 180.0 + 102.9372))
        val transit = J2000 + meanSolarTime + 0.0053 * sin(mRad) - 0.0069 * sin(2 * lambda)
        val declination = asin(sin(lambda) * sin(Math.toRadians(OBLIQUITY_DEG)))
        val phi = Math.toRadians(at.lat)
        val cosHour = (sin(Math.toRadians(-0.833)) - sin(phi) * sin(declination)) / (cos(phi) * cos(declination))
        if (abs(cosHour) > 1.0) return null
        val halfDay = Math.toDegrees(acos(cosHour)) / 360.0
        return SunTimes(toMs(transit - halfDay), toMs(transit + halfDay))
    }

    /** 일몰 30분 뒤 ~ 일출 30분 전이면 true. 계산할 수 없으면(위경도가 이상함) false: 문장을 띄우지 않는 쪽. */
    fun isDark(at: LatLng, nowMs: Long): Boolean {
        if (at.lat.isNaN() || at.lon.isNaN()) return false
        val sun = sunTimes(at, nowMs) ?: return false
        return nowMs >= sun.sunsetMs + NIGHT_MARGIN_MS || nowMs < sun.sunriseMs - NIGHT_MARGIN_MS
    }

    private fun norm(deg: Double): Double = ((deg % 360.0) + 360.0) % 360.0
    private fun toMs(jd: Double): Long = ((jd - UNIX_EPOCH_JD) * DAY_MS).roundToLong()

    private const val DAY_MS = 86_400_000.0
    private const val UNIX_EPOCH_JD = 2440587.5
    private const val J2000 = 2451545.0
    private const val OBLIQUITY_DEG = 23.4397
}
