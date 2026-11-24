package com.taraang.app.audio

/**
 * 문장 속 아라비아 숫자를 한자어 수사로 바꾼다("시속 30" → "시속 삼십", "1.2km" → "일 점 이 킬로미터", "300m" → "삼백 미터").
 * 음성 엔진이 숫자를 고유어("서른")로 읽거나 단위를 영어로 읽을 때만 켠다(기본 꺼짐, 귀로 확인한 뒤 결정).
 * 문장 자체(feedback/FeedbackMessages)는 화면에도 쓰이므로 바꾸지 않고, 음성으로 보내기 직전에만 쓴다.
 * 1억 이상은 그대로 둔다.
 */
object SpokenNumbers {
    private val NUMBER = Regex("""(?<![\d.,])(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?(?![\d,])(?:\s*(km/h|km|m)(?![A-Za-z]))?""")
    private val DIGITS = arrayOf("영", "일", "이", "삼", "사", "오", "육", "칠", "팔", "구")
    private val UNITS = mapOf("km/h" to "킬로미터", "km" to "킬로미터", "m" to "미터")

    fun normalize(text: String): String = NUMBER.replace(text) { m ->
        val whole = m.groupValues[1].replace(",", "").toLongOrNull() ?: return@replace m.value
        if (whole >= 100_000_000L) return@replace m.value
        val fraction = m.groupValues[2]
        val unit = m.groupValues[3]
        buildString {
            append(sinoKorean(whole))
            if (fraction.isNotEmpty()) append(" 점 ").append(fraction.map { DIGITS[it - '0'] }.joinToString(" "))
            if (unit.isNotEmpty()) append(' ').append(UNITS.getValue(unit))
        }
    }

    /** 0 ≤ n < 1억. 십·백·천·만 앞의 "일"은 읽지 않는다(십, 백오십, 천이백, 만). */
    fun sinoKorean(n: Long): String {
        require(n in 0 until 100_000_000L)
        if (n == 0L) return DIGITS[0]
        val man = n / 10_000
        val rest = n % 10_000
        return buildString {
            if (man > 0) append(if (man == 1L) "" else below10000(man.toInt())).append("만")
            if (rest > 0) append(below10000(rest.toInt()))
        }
    }

    private fun below10000(n: Int): String = buildString {
        for ((value, name) in listOf(1000 to "천", 100 to "백", 10 to "십")) {
            val d = n / value % 10
            if (d > 0) append(if (d == 1) "" else DIGITS[d]).append(name)
        }
        val ones = n % 10
        if (ones > 0) append(DIGITS[ones])
    }
}
