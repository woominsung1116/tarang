package com.taraang.app.ui

import com.taraang.app.core.LatLng
import com.taraang.app.domain.model.Maneuver
import com.taraang.app.domain.model.Skill
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale
import kotlin.math.roundToInt

object Format {
    private val dateTime = DateTimeFormatter.ofPattern("M월 d일 (E) a h:mm", Locale.KOREAN)
    private val timeOfDay = DateTimeFormatter.ofPattern("a h:mm", Locale.KOREAN)
    private val dayOfYear = DateTimeFormatter.ofPattern("M월 d일 (E)", Locale.KOREAN)

    /** 음수·NaN·무한대는 "–"로 보여준다(잘못된 신호 값으로 화면이 죽지 않게). */
    fun distance(meters: Double): String {
        if (!meters.isFinite() || meters < 0) return "–"
        // 10m 단위로 먼저 반올림해 995m가 "1000m"로 보이지 않게 km 경계를 반올림 뒤에 판단한다.
        val rounded = if (meters >= 100) (meters / 10).roundToInt() * 10 else meters.roundToInt()
        return if (rounded >= 1000) "%.1fkm".format(Locale.US, meters / 1000) else "${rounded}m"
    }

    fun distance(meters: Int): String = distance(meters.toDouble())

    fun dateTime(epochMs: Long): String =
        dateTime.format(Instant.ofEpochMilli(epochMs).atZone(ZoneId.systemDefault()))

    /** 좌표가 실제로 그릴 수 있는 값인지. API·리플레이에서 온 NaN·범위 밖 값을 걸러낸다. */
    fun isDrawable(p: LatLng): Boolean =
        p.lat.isFinite() && p.lon.isFinite() && p.lat in -90.0..90.0 && p.lon in -180.0..180.0

    /** 주행 시간. 1분이 안 되면 "1분"으로 올리지 않고 "1분 미만". */
    fun durationMin(startMs: Long, endMs: Long?): String? {
        if (endMs == null || endMs < startMs) return null
        if (endMs - startMs < 60_000) return "1분 미만"
        val min = ((endMs - startMs) / 60_000.0).roundToInt()
        return "${min}분"
    }

    /** "오전 3:53" */
    fun time(epochMs: Long, zone: ZoneId = ZoneId.systemDefault()): String = timeOfDay.format(Instant.ofEpochMilli(epochMs).atZone(zone))

    /** "11월 23일 (월)" */
    fun date(epochMs: Long, zone: ZoneId = ZoneId.systemDefault()): String = dayOfYear.format(Instant.ofEpochMilli(epochMs).atZone(zone))

    /** 날짜 묶음 키(연도 포함). */
    fun dayKey(epochMs: Long, zone: ZoneId = ZoneId.systemDefault()): java.time.LocalDate =
        Instant.ofEpochMilli(epochMs).atZone(zone).toLocalDate()

    fun sameDay(a: Long, b: Long, zone: ZoneId = ZoneId.systemDefault()): Boolean =
        Instant.ofEpochMilli(a).atZone(zone).toLocalDate() == Instant.ofEpochMilli(b).atZone(zone).toLocalDate()

    /**
     * 목록·제목에 보일 코스 이름: 바로 옆 메타 줄("1.4km · 회전 4곳")과 겹치는 거리 표기만 뗀다. 그 밖의 축약은 하지 않는다.
     * "…순환 1.4km" → "…순환", "…순환 2.7km · 신호 좌회전 2곳" → "…순환 · 신호 좌회전 2곳". 지우고 나서 비면 원래 제목.
     */
    fun courseDisplayName(title: String): String =
        title.replace(DISTANCE_TOKEN, "").trim().ifEmpty { title.trim() }

    private val DISTANCE_TOKEN = Regex("""\s+\d+(?:\.\d+)?\s?k?m(?=\s*(?:·|$))""")

    /**
     * 회전 지점 표기: 동작 이름이 먼저, 꼬리표와 도로명은 보조. 코스 상세와 복기가 같은 표기를 쓴다.
     * "좌회전(신호 미확인)" → 동작 "좌회전", 꼬리표 "신호 미확인". 도로명이 비면 [unnamedStreet](strings.xml 값을 넘긴다).
     */
    fun maneuverLabel(m: Maneuver, unnamedStreet: String): ManeuverLabel {
        val label = m.skill.label
        val tag = label.substringAfter('(', "").substringBeforeLast(')').trim().ifEmpty { null }
        return ManeuverLabel(
            number = m.index + 1,
            action = label.substringBefore('(').trim(),
            tag = tag,
            street = m.street.ifBlank { unnamedStreet },
        )
    }

    fun levelName(level: Int): String = when (level) {
        1 -> "출발·정지"
        2 -> "기술 하나"
        3 -> "기술 조합"
        4 -> "내 길"
        else -> ""
    }

    /** 위험·난도 순서와 무관하게 화면에서 항상 같은 순서로 보여준다. */
    fun sortedSkills(skills: Map<Skill, Int>): List<Pair<Skill, Int>> =
        Skill.entries.mapNotNull { s -> skills[s]?.takeIf { it > 0 }?.let { s to it } }

    /** 기술 묶음을 한 줄로: "우회전 3곳 · 좌회전(신호 미확인) 1곳". 메타 줄("회전 4곳")과 같은 단위로 센다. 순서는 [sortedSkills]. */
    fun skillLine(skills: Map<Skill, Int>): String =
        sortedSkills(skills).joinToString(" · ") { (skill, n) -> "${skill.label} ${n}곳" }

    /** 목적격 조사 "을/를". 마지막 한글 글자의 받침으로 고른다("좌회전(신호 미확인)" → "인" → 을). 한글이 없으면 "을". */
    fun objectParticle(word: String): String {
        val last = word.lastOrNull { it in '가'..'힣' } ?: return "을"
        return if ((last - '가') % 28 == 0) "를" else "을"
    }

    /** 리플레이 에셋 경로를 사람이 읽을 이름으로. "replay/demo_l1.json" → "demo_l1" */
    fun assetName(asset: String): String = asset.substringAfterLast('/').substringBeforeLast('.')
}

/** [Format.maneuverLabel]의 결과. number는 화면에 보이는 1부터의 번호. */
data class ManeuverLabel(val number: Int, val action: String, val tag: String?, val street: String)
