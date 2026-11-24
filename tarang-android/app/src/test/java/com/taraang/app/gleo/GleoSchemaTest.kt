package com.taraang.app.gleo

import com.taraang.app.BuildConfig
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.w3c.dom.Element
import java.io.File
import javax.xml.parsers.DocumentBuilderFactory

/**
 * `assets/schema.json`(App Schema 작성 가이드)과 매니페스트·빌드 설정이 어긋나지 않게 고정한다.
 * 단위 테스트의 작업 디렉터리는 모듈(app/)이다.
 */
class GleoSchemaTest {

    private val schema: JsonObject = Json.parseToJsonElement(File("src/main/assets/schema.json").readText()).jsonObject
    private val calls = schema.getValue("actionCalls").jsonArray.map { it.jsonObject }
    private val functions = calls.map { it.getValue("function").jsonObject }

    private fun string(obj: JsonObject, key: String) = obj.getValue(key).jsonPrimitive.also { assertTrue(key, it.isString) }.content

    /** 영어(ASCII 인쇄 문자), 1~2문장, 길이 제한. */
    private fun assertDescription(text: String) {
        assertTrue(text, text.isNotBlank() && text.length <= 200)
        assertTrue(text, text.all { it.code in 0x20..0x7E })
        val sentences = text.split(Regex("""[.!?](\s|$)""")).filter { it.isNotBlank() }
        assertTrue(text, sentences.size in 1..2)
        assertTrue(text, text.endsWith("."))
        // 구체적 예시·Gleo 동작 조작 문구 금지(가이드 4장)
        listOf("e.g.", "for example", "such as \"", "always call", "do not use other", "instead of other").forEach {
            assertTrue("$text: $it", !text.contains(it, ignoreCase = true))
        }
    }

    @Test
    fun `최상위 필드가 빌드 설정과 같다`() {
        assertEquals(BuildConfig.APPLICATION_ID, string(schema, "packageName"))
        assertEquals(BuildConfig.VERSION_NAME, string(schema, "version"))
        assertDescription(string(schema, "appDescription"))
    }

    @Test
    fun `함수는 3개 이하, 이름은 대문자_밑줄이고 고유하며 코드와 같다`() {
        assertTrue(calls.size in 1..3)
        calls.forEach { assertEquals("function", string(it, "type")) }
        val names = functions.map { string(it, "name") }
        names.forEach { assertTrue(it, it.matches(Regex("[A-Z]+(_[A-Z]+)+"))) }
        assertEquals(names.size, names.toSet().size)
        assertEquals(GleoFunction.entries.map { it.name }, names)
        functions.forEach { f ->
            assertEquals(GleoFunction.valueOf(string(f, "name")).component.wire, string(f, "component"))
            assertDescription(string(f, "description"))
        }
    }

    @Test
    fun `파라미터는 가이드의 JSON Schema 부분집합만 쓴다`() {
        functions.forEach { f ->
            val params = f.getValue("parameters").jsonObject
            assertEquals("object", string(params, "type"))
            val properties = params.getValue("properties").jsonObject
            properties.forEach { (name, value) ->
                val p = value.jsonObject
                val type = p.getValue("type")
                assertTrue("$name: type은 문자열 하나", type is JsonPrimitive && type.isString)
                assertTrue(name, type.jsonPrimitive.content in setOf("string", "number", "boolean", "array"))
                assertDescription(string(p, "description"))
                p["enum"]?.let { e ->
                    assertEquals("$name: enum은 string 타입에만", "string", type.jsonPrimitive.content)
                    e.jsonArray.forEach { v -> assertTrue("$name: enum 값은 문자열만", v is JsonPrimitive && v.isString) }
                }
            }
            params["required"]?.jsonArray?.forEach { assertTrue(it.jsonPrimitive.content in properties.keys) }
        }
    }

    @Test
    fun `level enum이 파서 화이트리스트와 같다`() {
        val start = functions.single { string(it, "name") == GleoFunction.START_DRIVING_PRACTICE.name }
        val level = start.getValue("parameters").jsonObject.getValue("properties").jsonObject.getValue(GleoContract.EXTRA_LEVEL).jsonObject
        assertEquals(GleoParams.ALLOWED_LEVELS, level.getValue("enum").jsonArray.map { it.jsonPrimitive.content })
    }

    @Test
    fun `매니페스트 intent-filter가 함수 이름·컴포넌트와 정확히 일치한다`() {
        val doc = DocumentBuilderFactory.newInstance().apply { isNamespaceAware = true }
            .newDocumentBuilder().parse(File("src/main/AndroidManifest.xml"))
        val ns = "http://schemas.android.com/apk/res/android"
        fun actionsOf(tag: String, name: String): Set<String> {
            val nodes = doc.getElementsByTagName(tag)
            val component = (0 until nodes.length).map { nodes.item(it) as Element }.single { it.getAttributeNS(ns, "name") == name }
            assertEquals("$name exported", "true", component.getAttributeNS(ns, "exported"))
            val filters = component.getElementsByTagName("action")
            return (0 until filters.length).map { (filters.item(it) as Element).getAttributeNS(ns, "name") }.toSet()
        }
        val pkg = BuildConfig.APPLICATION_ID
        fun expected(component: GleoComponent) = GleoFunction.entries.filter { it.component == component }
            .flatMap { GleoFunction.manifestActions(it, pkg) }.toSet()
        assertEquals(expected(GleoComponent.ACTIVITY), actionsOf("activity", ".gleo.GleoActionActivity"))
        assertEquals(expected(GleoComponent.SERVICE), actionsOf("receiver", ".gleo.GleoActionReceiver"))
        // Gleo 함수 action은 이 두 컴포넌트에만 있다(MainActivity 등 다른 exported 컴포넌트가 받지 않는다).
        val all = doc.getElementsByTagName("action")
        val gleoActions = (0 until all.length).map { (all.item(it) as Element).getAttributeNS(ns, "name") }
            .filter { a -> GleoFunction.entries.any { a.endsWith(it.name) } }
        assertEquals(expected(GleoComponent.ACTIVITY).size + expected(GleoComponent.SERVICE).size, gleoActions.size)
    }
}
