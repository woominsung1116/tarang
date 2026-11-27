package com.taraang.app.ui

import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/**
 * 화면 본문에는 데이터 출처·라이선스 표기를 두지 않는다(ARCHITECTURE.md 8장 표기 규칙): 출처는 설정 > 데이터 출처(`data_source_*`)와
 * 지도 안 "© OpenStreetMap"(`osm_attribution`)에만 있다. 다른 문구에 출처 낱말이 들어오면 실패한다.
 */
class UserTextTest {
    private val strings = File("src/main/res/values/strings.xml").readText()
    private val entries = Regex("""<string name="([^"]+)">([^<]*)</string>""").findAll(strings).map { it.groupValues[1] to it.groupValues[2] }.toList()

    @Test
    fun `source and licence wording lives only in the data source strings and the map label`() {
        assertTrue(entries.size > 100)
        val sourceWords = listOf("data.go.kr", "공공데이터", "OpenStreetMap", "ODbL", "국토교통부", "표준노드링크", "Protomaps", "MapLibre")
        val allowed = { key: String -> key.startsWith("data_source_") || key == "osm_attribution" }
        val leaks = entries.filter { (key, text) -> !allowed(key) && sourceWords.any { it in text } }
        assertTrue("출처 표기가 본문 문구에 있음: $leaks", leaks.isEmpty())
    }

    @Test
    fun `engine-internal explanations are not shown as user text`() {
        // 엔진 사정 설명(어림 범위, 정보 부족, 추정)은 운전자가 할 일이 아니다.
        val internal = listOf("어림", "추정", "정보가 부족", "어려운 쪽으로")
        val leaks = entries.filter { (_, text) -> internal.any { it in text } }
        assertTrue("엔진 내부 설명이 문구에 있음: $leaks", leaks.isEmpty())
    }
}
