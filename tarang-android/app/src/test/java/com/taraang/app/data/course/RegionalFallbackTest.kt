package com.taraang.app.data.course

import com.taraang.app.core.AppError
import com.taraang.app.core.AppResult
import com.taraang.app.core.Clock
import com.taraang.app.core.LatLng
import com.taraang.app.core.Logger
import com.taraang.app.domain.model.CourseSource
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** 전국 대응: 서버를 못 쓸 때 다른 지역의 캐시·번들을 "근처 코스"로 내놓지 않는다. 시연 출발지에서는 번들 그대로. */
class RegionalFallbackTest {

    private val busan = LatLng(35.2310, 129.0840) // 번들(sample.json) 출발지 = 시연 출발지
    private val seoul = LatLng(37.41, 127.09)
    private val sample = fixture("courses/sample.json")
    private val now = 1_000_000_000L

    private class MemoryCache(val stored: MutableMap<Int, CachedCourses> = mutableMapOf()) : CourseCacheStore {
        override suspend fun read(level: Int): CachedCourses? = stored[level]
        override suspend fun write(level: Int, entry: CachedCourses) {
            stored[level] = entry
        }
    }

    private val serverDown = CourseRemote { _, _, _ -> AppResult.Err(AppError.Network("down")) }
    private val disabled = object : CourseRemote {
        override suspend fun fetch(origin: LatLng, level: Int, focus: Set<com.taraang.app.domain.model.Skill>) = error("호출 안 함")
        override suspend fun isEnabled() = false
    }

    private fun repo(remote: CourseRemote = serverDown, cache: CourseCacheStore = MemoryCache(), bundled: String? = sample) =
        CourseRepositoryImpl(remote, cache, { bundled }, Logger.Noop, Clock { now })

    private fun busanCache() = MemoryCache(mutableMapOf(1 to CachedCourses(sample, now)))

    @Test
    fun `in Seoul a failed server does not offer the Busan cache, and the Busan bundle comes back marked as a far demo`() = runBlocking {
        listOf(serverDown, disabled).forEach { remote ->
            val courses = (repo(remote, busanCache()).recommend(seoul, 1) as AppResult.Ok).value
            assertEquals(listOf("L1-35.2310-129.0840-s3"), courses.map { it.id })
            assertTrue(courses.all { it.source == CourseSource.DEMO_FAR })
        }
        // 번들도 없으면 서버 오류 그대로(먼 캐시로 채우지 않는다).
        assertTrue((repo(cache = busanCache(), bundled = null).recommend(seoul, 1) as AppResult.Err).error is AppError.Network)
    }

    @Test
    fun `at the demo origin the fallback is exactly as before`() = runBlocking {
        val fromBundle = (repo().recommend(busan, 2) as AppResult.Ok).value
        assertEquals(listOf("L2-35.2310-129.0840-s7"), fromBundle.map { it.id })
        assertTrue(fromBundle.all { it.source == CourseSource.BUNDLED })
        assertTrue((repo(cache = busanCache()).recommend(busan, 1) as AppResult.Ok).value.all { it.source == CourseSource.CACHE })
        // 같은 동네(5km 안)도 근처로 본다.
        val nearby = LatLng(busan.lat + 0.03, busan.lon) // 약 3.3km
        assertTrue((repo(cache = busanCache()).recommend(nearby, 1) as AppResult.Ok).value.all { it.source == CourseSource.CACHE })
        val beyond = LatLng(busan.lat + 0.05, busan.lon) // 약 5.6km
        assertTrue((repo(cache = busanCache()).recommend(beyond, 1) as AppResult.Ok).value.all { it.source == CourseSource.DEMO_FAR })
    }

    @Test
    fun `a cache saved in Seoul is used in Seoul, and get still finds far cached courses by id`() = runBlocking {
        // 응답 출발지만 서울로 바꾼 캐시(경로 좌표는 검증만 통과하면 된다).
        val seoulBody = sample.replace("\"origin\": {\"lat\": 35.2310, \"lon\": 129.0840}", "\"origin\": {\"lat\": 37.41, \"lon\": 127.09}")
        check(seoulBody != sample)
        val cache = MemoryCache(mutableMapOf(1 to CachedCourses(seoulBody, now)))
        assertTrue((repo(cache = cache).recommend(seoul, 1) as AppResult.Ok).value.all { it.source == CourseSource.CACHE })
        // id로 찾기(코스 상세·복기)는 거리와 무관하다.
        assertEquals(CourseSource.CACHE, repo(cache = cache).get("L1-35.2310-129.0840-s3")?.source)
    }

    @Test
    fun `data notes reach every course, from the server and from fallbacks`() = runBlocking {
        val notes = (CourseJson.parse(sample, CourseSource.SERVER) as AppResult.Ok).value.dataNotes
        assertTrue(notes.isNotEmpty())
        val server = CourseRemote { _, _, _ -> AppResult.Ok(CourseFetch(sample, (CourseJson.parse(sample, CourseSource.SERVER) as AppResult.Ok).value)) }
        assertTrue((repo(server).recommend(busan, 1) as AppResult.Ok).value.all { it.dataNotes == notes })
        assertTrue((repo().recommend(seoul, 1) as AppResult.Ok).value.all { it.dataNotes == notes })
        // 서버 문구는 그대로, 한도(200자·10개)는 유지.
        val long = sample.replaceFirst(Regex("\"dataNotes\"\\s*:\\s*\\["), "\"dataNotes\":[\"${"가".repeat(201)}\",\"이 지역은 도로 제한속도 정보가 부족해요\",")
        val parsed = (CourseJson.parse(long, CourseSource.SERVER) as AppResult.Ok).value
        assertEquals("이 지역은 도로 제한속도 정보가 부족해요", parsed.courses.first().dataNotes.first())
    }
}

/** 4.1 `attributions`(출처 표기)와 `dataNotes`(사용자 안내)를 따로 받는다. */
class AttributionsTest {
    private val sample = fixture("courses/sample.json")
    private fun withAttributions(list: String) = sample.replaceFirst(Regex("\"dataNotes\"\\s*:"), "\"attributions\":$list,\"dataNotes\":")
    private fun parse(text: String) = (CourseJson.parse(text, CourseSource.SERVER) as AppResult.Ok).value

    @Test
    fun `attributions reach every course, separate from data notes`() {
        val osm = "도로 데이터 © OpenStreetMap contributors (ODbL)"
        val parsed = parse(withAttributions("""["신호 데이터: 부산광역시, 공공데이터포털(data.go.kr)","$osm"]"""))
        assertEquals(osm, parsed.attributions.last())
        assertTrue(parsed.courses.all { it.attributions == parsed.attributions && it.dataNotes == parsed.dataNotes })
        assertTrue(parsed.dataNotes.none { it.contains("OpenStreetMap") })
    }

    @Test
    fun `the bundled demo goal course carries its sources in attributions, ending with OSM`() {
        val parsed = (CourseJson.parse(java.io.File("src/main/assets/courses/demo_goal.json").readText(), CourseSource.BUNDLED) as AppResult.Ok).value
        val course = parsed.courses.single()
        assertTrue(course.attributions.last().contains("OpenStreetMap"))
        assertTrue(course.dataNotes.none { it.contains("OpenStreetMap") })
    }

    @Test
    fun `old responses without attributions keep sources inside data notes`() {
        val parsed = parse(sample)
        assertTrue(parsed.attributions.isEmpty())
        assertTrue(parsed.courses.all { it.attributions.isEmpty() && it.dataNotes == parsed.dataNotes })
    }

    @Test
    fun `attributions over the limits are trimmed, not fatal`() {
        val many = (1..12).joinToString(",", "[", "]") { "\"출처 $it\"" }
        assertEquals((1..10).map { "출처 $it" }, parse(withAttributions(many)).attributions)
        assertEquals(listOf("짧음"), parse(withAttributions("""["${"가".repeat(201)}","짧음"]""")).attributions)
    }

    @Test
    fun `snapshot round trips attributions and reads old rows`() {
        val course = parse(withAttributions("""["출처 A","OSM"]""")).courses.first()
        assertEquals(course, com.taraang.app.data.db.CourseSnapshot.decode(com.taraang.app.data.db.CourseSnapshot.encode(course)))
        val old = com.taraang.app.data.db.CourseSnapshot.encode(course.copy(attributions = emptyList())).replace(",\"attributions\":[]", "")
        assertEquals(emptyList<String>(), com.taraang.app.data.db.CourseSnapshot.decode(old)?.attributions)
    }
}
