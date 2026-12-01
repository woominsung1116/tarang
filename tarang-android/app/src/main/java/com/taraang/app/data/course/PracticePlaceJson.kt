package com.taraang.app.data.course

import com.taraang.app.core.AppError
import com.taraang.app.core.AppResult
import com.taraang.app.core.Geo
import com.taraang.app.core.LatLng
import com.taraang.app.core.runCatchingApp
import com.taraang.app.domain.model.PlaceApproach
import com.taraang.app.domain.model.PlaceKind
import com.taraang.app.domain.model.PracticePlace
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.doubleOrNull

/** [dropped]: 검증에 걸려 버린 장소 수(로그용). */
data class ParsedPlaces(val origin: LatLng, val places: List<PracticePlace>, val dropped: Int = 0)

/**
 * 연습 장소 응답(ARCHITECTURE.md 4.4) → 도메인. 서버·캐시 응답은 믿지 않는다(7장 6번).
 * - 응답 전체를 오류로: JSON이 아님, `origin`이 한국 밖·숫자 아님, `places`가 배열이 아니거나 [MAX_PLACES]개를 넘음(계약 위반).
 * - 그 장소만 버림(필수 필드): id(`pp-` + 영숫자·`-`·`_`, ≤[MAX_ID]자), 이름 1~[MAX_NAME]자(제어·서식 문자 없음), 모르는 `kind`,
 *   좌표가 한국 범위 밖이거나 숫자 아님, 거리 0~[MAX_DISTANCE_M]m 밖이거나 숫자 아님.
 * - 그 필드만 모름(null)으로(선택 필드, 장소는 남긴다): 입구 한국 범위 밖, 면수가 1~[MAX_CAPACITY] 정수가 아님, 불리언 자리에 다른 값,
 *   운영 시간 [MAX_HOURS]자 초과·제어·서식 문자, 접근 경로(`approach`) 모양이 틀림. 없거나 null이어도 모름이다.
 * - 서식 문자(Unicode Cf: 방향 제어·폭 없는 문자 등)는 화면에서 글자 순서를 뒤집거나 숨길 수 있어 이름·운영 시간에서 받지 않는다.
 * - 출처·접근 경고 문장은 [MAX_TEXT]자 넘는 것을 빼고 앞 [MAX_TEXTS]개만.
 * 모르는 필드는 무시한다(4.2 하위 호환).
 */
object PracticePlaceJson {
    const val MAX_PLACES = 5
    private const val MAX_ID = 64
    private const val MAX_NAME = 60
    private const val MAX_CAPACITY = 100_000
    private const val MAX_DISTANCE_M = 50_000
    private const val MAX_HOURS = 60
    private const val MAX_TEXT = 200
    private const val MAX_TEXTS = 10
    private val ID = Regex("pp-[A-Za-z0-9_-]{1,${MAX_ID - 3}}")

    fun parse(text: String): AppResult<ParsedPlaces> =
        runCatchingApp({ AppError.Server(200, "BAD_RESPONSE", "연습 장소 JSON 해석 실패: ${it.javaClass.simpleName}") }) {
            val root = CourseJson.json.parseToJsonElement(text) as JsonObject
            val origin = point(root.getValue("origin"))
            require(origin != null) { "origin" }
            val items = root.getValue("places") as JsonArray
            require(items.size <= MAX_PLACES) { "places ${items.size}" }
            val attributions = texts(root["attributions"])
            val places = items.mapNotNull { item -> runCatching { place(item as JsonObject, attributions) }.getOrNull() }
            ParsedPlaces(origin, places.distinctBy { it.id }, dropped = items.size - places.size)
        }

    private fun place(o: JsonObject, attributions: List<String>): PracticePlace {
        val id = string(o.getValue("id"))
        require(id.length <= MAX_ID && ID.matches(id))
        val name = string(o.getValue("name")).trim()
        require(name.length in 1..MAX_NAME && isPlainText(name))
        val kind = PlaceKind.fromWire(string(o.getValue("kind")))
        require(kind != null)
        val position = LatLng(number(o.getValue("lat")), number(o.getValue("lon")))
        require(isValidPoint(position))
        val distance = wholeNumber(o.getValue("distanceM"))
        require(distance in 0..MAX_DISTANCE_M)
        val entrance = optional(o["entrance"]) { requireNotNull(point(it)) }
        val capacity = optional(o["capacity"]) { wholeNumber(it).also { c -> require(c in 1..MAX_CAPACITY) } }
        val free = optional(o["free"], ::boolean)
        val openNow = optional(o["openNow"], ::boolean)
        val hours = optional(o["hours"]) { string(it).trim().also { h -> require(h.length <= MAX_HOURS && isPlainText(h)) } }?.ifEmpty { null }
        val approach = optional(o["approach"]) { a ->
            a as JsonObject
            val d = wholeNumber(a.getValue("distanceM"))
            require(d in 0..MAX_DISTANCE_M)
            PlaceApproach(d, boolean(a.getValue("levelOk")), texts(a["warnings"]))
        }
        return PracticePlace(id, name, kind, position, entrance, capacity, free, openNow, hours, distance, approach, attributions)
    }

    private fun JsonElement?.orNull(): JsonElement? = this?.takeUnless { it is JsonNull }

    /** 선택 필드: 없거나 null이거나 틀리면 null(장소는 남긴다). */
    private fun <T> optional(e: JsonElement?, read: (JsonElement) -> T): T? = e.orNull()?.let { runCatching { read(it) }.getOrNull() }

    /** 제어 문자(Cc)·서식 문자(Cf)가 없다. */
    private fun isPlainText(text: String): Boolean = text.none { it.isISOControl() || Character.getType(it) == Character.FORMAT.toInt() }

    private fun point(e: JsonElement): LatLng? = runCatching {
        val o = e as JsonObject
        LatLng(number(o.getValue("lat")), number(o.getValue("lon"))).takeIf(::isValidPoint)
    }.getOrNull()

    /** 문자열이 아닌 유한한 숫자만. */
    private fun number(e: JsonElement): Double {
        val p = e as JsonPrimitive
        require(!p.isString)
        return requireNotNull(p.doubleOrNull).also { require(it.isFinite()) }
    }

    /** 소수점 없는 숫자(120, 120.0). 120.5·"120"은 거부. */
    private fun wholeNumber(e: JsonElement): Int {
        val d = number(e)
        require(d == Math.floor(d) && d >= Int.MIN_VALUE && d <= Int.MAX_VALUE)
        return d.toInt()
    }

    private fun boolean(e: JsonElement): Boolean {
        val p = e as JsonPrimitive
        require(!p.isString)
        return requireNotNull(p.booleanOrNull)
    }

    private fun string(e: JsonElement): String {
        val p = e as JsonPrimitive
        require(p.isString)
        return p.content
    }

    /** 문장 목록: 문자열만, [MAX_TEXT]자 넘거나 제어·서식 문자가 든 것은 빼고 앞 [MAX_TEXTS]개. 모양이 틀리면 빈 목록(치명적이지 않다). */
    private fun texts(e: JsonElement?): List<String> = runCatching {
        (e.orNull() as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.takeIf { p -> p.isString }?.content }
            ?.filter { it.isNotBlank() && it.length <= MAX_TEXT && isPlainText(it) }?.take(MAX_TEXTS)
    }.getOrNull().orEmpty()

    private fun isValidPoint(p: LatLng): Boolean = !p.lat.isNaN() && !p.lon.isNaN() && Geo.isInKorea(p)
}
