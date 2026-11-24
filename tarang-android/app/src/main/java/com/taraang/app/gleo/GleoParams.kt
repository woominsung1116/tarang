package com.taraang.app.gleo

import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.doubleOrNull

/**
 * Gleo가 보낸 `ACTION_PARAM`(외부 입력) 검증. 어느 앱이나 같은 Intent를 보낼 수 있으므로 모든 값을 화이트리스트로 본다.
 * - 길이 상한 [MAX_LENGTH], 괄호 중첩 상한 [MAX_NESTING].
 * - 형식: JSON 객체, JSON 문자열로 한 번 더 감싼 객체, 문서 예제처럼 바깥 따옴표만 붙인 객체. 그 밖은 거절.
 * - 모르는 필드는 무시한다. 원문은 어디에도 남기지 않는다(로그는 [Result.Invalid.reason]의 고정 문구만).
 */
object GleoParams {
    const val MAX_LENGTH = 2_048
    const val MAX_NESTING = 16

    sealed interface Result {
        data class Ok(val values: JsonObject) : Result
        data class Invalid(val reason: String) : Result
    }

    private val json = Json

    /** [levelExtra]: ACTION_PARAM이 없을 때만 쓰는 개별 extra 값. */
    fun parse(raw: String?, levelExtra: String? = null): Result {
        if (raw == null || raw.isBlank()) {
            if (levelExtra == null) return Result.Ok(JsonObject(emptyMap()))
            if (levelExtra.length > MAX_LEVEL_EXTRA) return Result.Invalid("level extra too long")
            return Result.Ok(JsonObject(mapOf(GleoContract.EXTRA_LEVEL to JsonPrimitive(levelExtra))))
        }
        if (raw.length > MAX_LENGTH) return Result.Invalid("too long")
        if (raw.count { it == '{' || it == '[' } > MAX_NESTING) return Result.Invalid("too deep")
        val element = parseOrNull(raw) ?: return unquoted(raw.trim())
        return when {
            element is JsonObject -> Result.Ok(element)
            element is JsonNull -> Result.Ok(JsonObject(emptyMap()))
            element is JsonPrimitive && element.isString -> (parseOrNull(element.content) as? JsonObject)?.let { Result.Ok(it) }
                ?: Result.Invalid("not an object")
            else -> Result.Invalid("not an object")
        }
    }

    /** 문서 예제 `"{"title":"Meeting"}"`: 안쪽 따옴표를 이스케이프하지 않고 바깥에 따옴표만 붙인 형태. */
    private fun unquoted(trimmed: String): Result {
        if (trimmed.length >= 4 && trimmed.startsWith("\"{") && trimmed.endsWith("}\"")) {
            (parseOrNull(trimmed.substring(1, trimmed.length - 1)) as? JsonObject)?.let { return Result.Ok(it) }
        }
        return Result.Invalid("malformed json")
    }

    private fun parseOrNull(text: String): JsonElement? = try {
        json.parseToJsonElement(text)
    } catch (e: SerializationException) {
        null
    } catch (e: IllegalArgumentException) {
        null
    }

    /** level 인자: 없으면 [Level.Current], "1"~"4"(또는 숫자 1~4)면 그 단계, 그 밖은 [Level.Rejected]. */
    sealed interface Level {
        data object Current : Level
        data class Given(val value: Int) : Level
        data object Rejected : Level
    }

    fun level(values: JsonObject): Level {
        val element = values[GleoContract.EXTRA_LEVEL] ?: return Level.Current
        if (element is JsonNull) return Level.Current
        val primitive = element as? JsonPrimitive ?: return Level.Rejected
        val value = if (primitive.isString) {
            primitive.content.trim().takeIf { it in ALLOWED_LEVELS }?.toInt()
        } else {
            primitive.doubleOrNull?.takeIf { it % 1.0 == 0.0 }?.toInt()?.takeIf { it.toString() in ALLOWED_LEVELS }
        }
        return value?.let { Level.Given(it) } ?: Level.Rejected
    }

    /** schema.json의 level enum과 같다. */
    val ALLOWED_LEVELS = listOf("1", "2", "3", "4")

    private const val MAX_LEVEL_EXTRA = 16
}
