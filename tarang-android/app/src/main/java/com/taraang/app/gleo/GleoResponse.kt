package com.taraang.app.gleo

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/**
 * Gleo Callback(action_callback 가이드). `message`는 영어 완결 문장, `data`는 객체 배열 JSON을 문자열로 넣는다.
 * 이 응답은 받을 앱을 지정하지 않는 브로드캐스트라(문서 방식) 같은 action을 듣는 앱은 누구나 받는다.
 * 그래서 위치 좌표·목표의 출발/도착·사용자가 적은 이름은 넣지 않는다(코스 이름과 횟수만).
 */
data class GleoResponse(
    val function: GleoFunction,
    val status: Status,
    val message: String,
    val data: List<JsonObject>? = null,
    val mode: Mode = Mode.VOICE,
) {
    enum class Status(val wire: String) { SUCCESS("success"), ASKING("asking"), FAIL("fail") }
    enum class Mode(val wire: String) { VOICE("voice"), BEEP("beep"), SILENT("silent") }

    fun toJson(): String = buildJsonObject {
        put("functionName", function.name)
        put("status", status.wire)
        put("message", message)
        data?.let { put("data", JsonArray(it).toString()) }
        put("mode", mode.wire)
    }.toString()
}
