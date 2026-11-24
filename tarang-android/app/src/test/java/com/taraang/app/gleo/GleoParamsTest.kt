package com.taraang.app.gleo

import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class GleoParamsTest {

    private fun ok(raw: String?, levelExtra: String? = null) =
        GleoParams.parse(raw, levelExtra) as? GleoParams.Result.Ok ?: error("expected Ok for input")

    private fun level(raw: String?, levelExtra: String? = null) = GleoParams.level(ok(raw, levelExtra).values)

    @Test
    fun `정상 객체`() {
        assertEquals(GleoParams.Level.Given(2), level("""{"level":"2"}"""))
    }

    @Test
    fun `JSON 문자열로 한 번 더 감싼 객체`() {
        assertEquals(GleoParams.Level.Given(3), level(""""{\"level\":\"3\"}""""))
    }

    @Test
    fun `문서 예제처럼 바깥 따옴표만 붙인 객체`() {
        assertEquals(GleoParams.Level.Given(1), level(""""{"level":"1", "x":"y"}""""))
    }

    @Test
    fun `인자가 없으면 현재 단계`() {
        assertEquals(GleoParams.Level.Current, level(null))
        assertEquals(GleoParams.Level.Current, level("   "))
        assertEquals(GleoParams.Level.Current, level("{}"))
        assertEquals(GleoParams.Level.Current, level("null"))
        assertEquals(GleoParams.Level.Current, level("""{"level":null}"""))
    }

    @Test
    fun `모르는 필드는 무시`() {
        assertEquals(GleoParams.Level.Given(4), level("""{"level":"4","startDrive":true,"courseId":"L1-x"}"""))
    }

    @Test
    fun `숫자 단계도 1~4 정수만`() {
        assertEquals(GleoParams.Level.Given(2), level("""{"level":2}"""))
        assertEquals(GleoParams.Level.Rejected, level("""{"level":2.5}"""))
        assertEquals(GleoParams.Level.Rejected, level("""{"level":1e300}"""))
    }

    @Test
    fun `enum 밖 값은 거절`() {
        listOf("\"0\"", "\"5\"", "\"-1\"", "\"two\"", "\"2; DROP\"", "\"\"", "true", "[1]", "{\"a\":1}").forEach { v ->
            val parsed = GleoParams.parse("{\"level\":$v}")
            assertTrue(v, parsed is GleoParams.Result.Ok)
            assertEquals(v, GleoParams.Level.Rejected, GleoParams.level((parsed as GleoParams.Result.Ok).values))
        }
    }

    @Test
    fun `깨진 JSON은 Invalid`() {
        listOf("{", "{\"level\":", "level=2", "[1,2]", "\"just text\"", "42", "\"{broken}\"").forEach { raw ->
            assertTrue(raw, GleoParams.parse(raw) is GleoParams.Result.Invalid)
        }
    }

    @Test
    fun `과도한 길이와 중첩은 Invalid`() {
        val long = """{"level":"2","pad":"${"x".repeat(GleoParams.MAX_LENGTH)}"}"""
        assertTrue(GleoParams.parse(long) is GleoParams.Result.Invalid)
        val deep = "{\"a\":".repeat(40) + "1" + "}".repeat(40)
        assertTrue(GleoParams.parse(deep) is GleoParams.Result.Invalid)
    }

    @Test
    fun `ACTION_PARAM이 없을 때만 개별 extra를 본다`() {
        assertEquals(GleoParams.Level.Given(2), level(null, levelExtra = "2"))
        assertEquals(GleoParams.Level.Given(3), level("""{"level":"3"}""", levelExtra = "2"))
        assertEquals(GleoParams.Level.Rejected, level(null, levelExtra = "9"))
        assertTrue(GleoParams.parse(null, "1".repeat(100)) is GleoParams.Result.Invalid)
    }

    @Test
    fun `함수 이름은 두 형식만 받는다`() {
        val pkg = "com.taraang.app"
        assertEquals(GleoFunction.START_DRIVING_PRACTICE, GleoFunction.fromAction("START_DRIVING_PRACTICE", pkg))
        assertEquals(GleoFunction.GET_LAST_DRIVE_SUMMARY, GleoFunction.fromAction("$pkg.GET_LAST_DRIVE_SUMMARY", pkg))
        listOf(null, "", "start_driving_practice", "other.app.START_DRIVING_PRACTICE", "DELETE_HISTORY", "X".repeat(200))
            .forEach { assertEquals(it, null, GleoFunction.fromAction(it, pkg)) }
        assertEquals(JsonPrimitive("2"), ok("""{"level":"2"}""").values["level"])
    }
}
