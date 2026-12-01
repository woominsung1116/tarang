package com.taraang.app.data.course

import com.taraang.app.core.AppError
import com.taraang.app.core.AppResult
import com.taraang.app.core.Clock
import com.taraang.app.core.LatLng
import com.taraang.app.core.Logger
import com.taraang.app.domain.model.PlaceKind
import com.taraang.app.domain.model.Skill
import kotlinx.coroutines.runBlocking
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.nio.file.Files

/** 연습 장소(ARCHITECTURE.md 4.4): 응답 검증, 요청 모양과 오류, 서버 → 근처 캐시 대체와 서버 실패 기억. */
class PracticePlacesTest {

    private val origin = LatLng(35.2310, 129.0840)

    private fun place(id: String = "pp-a1", extra: String = "") =
        """{"id":"$id","name":"OO공영주차장","kind":"surface_lot","lat":35.232,"lon":129.085,
            "entrance":{"lat":35.2321,"lon":129.0851},"capacity":120,"free":true,"openNow":true,"hours":"평일 09:00-18:00",
            "distanceM":850,"approach":{"distanceM":1020,"levelOk":true,"warnings":["입구 앞 비보호 좌회전"]}$extra}"""

    private fun body(vararg places: String, origin: String = """{"lat":35.231,"lon":129.084}""") =
        """{"origin":$origin,"places":[${places.joinToString(",")}],"attributions":["주차장: 공공데이터포털(data.go.kr)"]}"""

    private fun parsed(text: String) = (PracticePlaceJson.parse(text) as AppResult.Ok).value

    // --- 검증 ---

    @Test
    fun `a full place parses every field`() {
        val p = parsed(body(place())).places.single()
        assertEquals("pp-a1", p.id)
        assertEquals(PlaceKind.SURFACE_LOT, p.kind)
        assertEquals(LatLng(35.2321, 129.0851), p.entrance)
        assertEquals(120, p.capacity)
        assertEquals(true, p.free)
        assertEquals(true, p.openNow)
        assertEquals("평일 09:00-18:00", p.hours)
        assertEquals(850, p.distanceM)
        assertEquals(listOf("입구 앞 비보호 좌회전"), p.approach?.warnings)
        assertEquals(listOf("주차장: 공공데이터포털(data.go.kr)"), p.attributions)
    }

    @Test
    fun `unknown optional values are null, not guessed`() {
        val minimal = """{"id":"pp-b","name":"지하공영주차장","kind":"underground_lot","lat":35.232,"lon":129.085,"distanceM":0,
            "entrance":null,"capacity":null,"free":null,"openNow":null,"hours":null,"approach":null,"unknownField":[1]}"""
        val p = parsed(body(minimal)).places.single()
        assertEquals(PlaceKind.UNDERGROUND_LOT, p.kind)
        listOf(p.entrance, p.capacity, p.free, p.openNow, p.hours, p.approach).forEach { assertNull(it) }
        // 필드가 아예 없어도 같다.
        val absent = """{"id":"pp-c","name":"x","kind":"surface_lot","lat":35.232,"lon":129.085,"distanceM":10}"""
        assertNull(parsed(body(absent)).places.single().capacity)
    }

    @Test
    fun `a broken required field drops the place and the others stay`() {
        val bad = listOf(
            place("pp-n", ""","distanceM":-1"""),
            place("pp-d", ""","distanceM":"850""""), // 숫자 자리에 문자열
            place("pp-l", ""","lat":"35.23""""),
            place("pp-k", ""","kind":"rooftop""""), // 모르는 종류
            place("x1"), // id 규칙(pp-)
            place("pp-m", ""","name":"""""), // 빈 이름
            place("pp-w", ""","name":"${"가".repeat(61)}""""), // 이름 60자 초과
            place("pp-c", ""","name":"주차\u200b장""""), // 서식 문자(Unicode Cf)
        )
        // 뒤의 같은 키가 앞의 값을 덮는다(JSON 해석기 동작): 각 장소는 위 하나만 어긴다.
        val result = parsed(body(*bad.take(4).toTypedArray(), place("pp-ok")))
        assertEquals(listOf("pp-ok"), result.places.map { it.id })
        assertEquals(4, result.dropped)
        bad.forEach { assertTrue(it, parsed(body(it)).places.isEmpty()) }
        assertEquals("가".repeat(60), parsed(body(place("pp-60", ""","name":"${"가".repeat(60)}""""))).places.single().name)
    }

    @Test
    fun `a broken optional field becomes unknown and the place stays`() {
        fun one(extra: String) = parsed(body(place("pp-x", extra))).places.single()
        assertNull(one(""","capacity":"120"""").capacity) // 숫자 자리에 문자열
        assertNull(one(""","capacity":12.5""").capacity) // 소수 면수
        assertNull(one(""","capacity":0""").capacity)
        assertNull(one(""","free":"true"""").free) // 불리언 자리에 문자열
        assertNull(one(""","openNow":1""").openNow)
        assertNull(one(""","entrance":{"lat":48.85,"lon":2.35}""").entrance) // 입구가 한국 밖
        assertNull(one(""","approach":{"distanceM":10}""").approach) // levelOk 없음
        assertNull(one(""","hours":"${"가".repeat(61)}"""").hours) // 60자 초과
        assertNull(one(""","hours":"평일\u2066 09:00"""").hours) // 서식 문자
        // 실제 운영 시간 문구(41~60자)는 그대로 받는다(서버와 같은 상한 60자).
        val long = "평일 09:00-18:00, 토요일 09:00-13:00, 일요일·공휴일 휴무(설·추석 연휴 제외)"
        assertTrue(long.length in 41..60)
        assertEquals(long, one(""","hours":"$long"""").hours)
        // 선택 필드가 틀려도 다른 값은 그대로다.
        assertEquals(850, one(""","free":"true"""").distanceM)
    }

    @Test
    fun `whole response is refused for a foreign origin, too many places or non json`() {
        assertTrue(PracticePlaceJson.parse(body(place(), origin = """{"lat":48.85,"lon":2.35}""")) is AppResult.Err)
        assertTrue(PracticePlaceJson.parse(body(*(1..6).map { place("pp-$it") }.toTypedArray())) is AppResult.Err)
        assertEquals(5, parsed(body(*(1..5).map { place("pp-$it") }.toTypedArray())).places.size)
        assertTrue(PracticePlaceJson.parse("<html>") is AppResult.Err)
        assertTrue(PracticePlaceJson.parse("""{"origin":{"lat":35.2,"lon":129.0},"places":{}}""") is AppResult.Err)
    }

    @Test
    fun `long or non text attributions and warnings are trimmed, not fatal`() {
        val text = """{"origin":{"lat":35.231,"lon":129.084},"places":[${place(extra = ""","approach":{"distanceM":1,"levelOk":false,"warnings":[1,"${"x".repeat(201)}","ok"]}""")}],"attributions":"x"}"""
        val p = parsed(text).places.single()
        assertEquals(listOf("ok"), p.approach?.warnings)
        assertEquals(false, p.approach?.levelOk)
        assertTrue(p.attributions.isEmpty())
    }

    @Test
    fun `warnings and attributions with control or format characters are dropped`() {
        // 독립 리뷰 L2: 이름·운영 시간과 같이 서식 문자(Unicode Cf)·제어 문자가 든 문장은 받지 않는다.
        val warnings = ""","approach":{"distanceM":1,"levelOk":true,"warnings":["좌회전\u202e 주의","줄\n바꿈","ok"]}"""
        val text = """{"origin":{"lat":35.231,"lon":129.084},"places":[${place(extra = warnings)}],"attributions":["출처\u200b","공공데이터"]}"""
        val p = parsed(text).places.single()
        assertEquals(listOf("ok"), p.approach?.warnings)
        assertEquals(listOf("공공데이터"), p.attributions)
    }

    // --- 클라이언트 ---

    @Test
    fun `client sends rounded coordinates and limit, maps NO_PLACE to no course`() = runBlocking {
        val server = MockWebServer().apply { start() }
        try {
            val client = CourseApiClient(
                client = CourseApiClient.defaultHttpClient(), baseUrl = { server.url("/").toString() }, logger = Logger.Noop,
                backoffBaseMs = 1, allowCleartext = true,
            )
            server.enqueue(MockResponse().setBody(body(place())))
            val ok = client.practicePlaces(LatLng(35.231449, 129.084551), 3) as AppResult.Ok
            assertEquals(1, ok.value.parsed.places.size)
            val path = server.takeRequest().path!!
            assertEquals("/v1/practice-places?lat=35.231&lon=129.085&limit=3", path)

            server.enqueue(MockResponse().setResponseCode(404).setBody("""{"error":{"code":"NO_PLACE","message":"m"}}"""))
            assertTrue((client.practicePlaces(origin, 3) as AppResult.Err).error is AppError.NoCourse)
            assertEquals(2, server.requestCount) // 404는 다시 보내지 않는다

            assertTrue((client.practicePlaces(origin, 6) as AppResult.Err).error is AppError.InvalidInput)
            assertTrue((client.practicePlaces(LatLng(48.85, 2.35), 3) as AppResult.Err).error is AppError.InvalidInput)
            assertEquals(2, server.requestCount)
        } finally {
            runCatching { server.shutdown() }
        }
    }

    // --- 저장소: 서버 → 근처 캐시, 실패 기억 ---

    private var now = 1_000_000_000L

    private inner class Remote : CourseRemote {
        var calls = 0
        var placeCalls = 0
        var answer: () -> AppResult<PlaceFetch> = { AppResult.Err(AppError.Network("refused")) }
        override suspend fun fetch(origin: LatLng, level: Int, focus: Set<Skill>): AppResult<CourseFetch> {
            calls++
            return AppResult.Err(AppError.Network("refused"))
        }
        override suspend fun practicePlaces(origin: LatLng, limit: Int): AppResult<PlaceFetch> {
            placeCalls++
            assertEquals(3, limit)
            return answer()
        }
        override suspend fun endpointKey() = "http://server"
    }

    private fun ok(text: String = body(place())): AppResult<PlaceFetch> = AppResult.Ok(PlaceFetch(text, parsed(text)))

    private val dir: File = Files.createTempDirectory("places").toFile()

    private fun repo(remote: CourseRemote, cache: PlaceCacheStore = FileCourseCache(dir).places) = CourseRepositoryImpl(
        remote,
        cache = object : CourseCacheStore {
            override suspend fun read(level: Int): CachedCourses? = null
            override suspend fun write(level: Int, entry: CachedCourses) = Unit
        },
        bundled = { null }, logger = Logger.Noop, clock = Clock { now }, placeCache = cache,
    )

    @Test
    fun `server places are remembered for the detail screen and cached`() = runBlocking {
        val remote = Remote().apply { answer = { ok() } }
        val r = repo(remote)
        val places = (r.practicePlaces(origin) as AppResult.Ok).value
        assertEquals("pp-a1", r.practicePlace("pp-a1")?.id)
        assertNull(r.practicePlace("pp-zz"))
        assertEquals(true, places.single().openNow)
        assertTrue(File(dir, "places.json").exists())
    }

    @Test
    fun `server failure falls back to a nearby cache without the open now value`() = runBlocking {
        val remote = Remote().apply { answer = { ok() } }
        val r = repo(remote)
        r.practicePlaces(origin)
        remote.answer = { AppResult.Err(AppError.Timeout("t")) }
        val cached = (r.practicePlaces(LatLng(35.2320, 129.0850)) as AppResult.Ok).value.single()
        assertNull("캐시의 운영 여부는 지난 사실", cached.openNow)
        assertEquals(true, cached.free)
        // 거리는 지금 출발지에서 다시 잰다(약 140m → 장소까지 직선).
        assertTrue(cached.distanceM in 0..200)
        // 실패를 기억해 1분 안에는 서버를 부르지 않는다(코스와 같은 기억).
        val before = remote.placeCalls
        assertTrue(r.practicePlaces(origin) is AppResult.Ok)
        assertTrue(r.recommend(origin, 1) is AppResult.Err)
        assertEquals(before, remote.placeCalls)
        assertEquals(0, remote.calls)
        // 다시 시도는 기억을 지운다.
        r.forgetServerFailure()
        r.practicePlaces(origin)
        assertEquals(before + 1, remote.placeCalls)
    }

    @Test
    fun `a busy places service is remembered for places only, not for course recommendations`() = runBlocking {
        // 독립 리뷰 L6: 장소 503은 장소 기억에만 남는다. 코스 추천은 그 때문에 서버를 건너뛰지 않는다.
        val remote = Remote().apply { answer = { AppResult.Err(AppError.Server(503, "BUSY", "busy")) } }
        val r = repo(remote)
        assertTrue(r.practicePlaces(origin) is AppResult.Err)
        r.recommend(origin, 1)
        assertEquals("코스 추천은 서버로 간다", 1, remote.calls)
        // 장소는 바쁨 기억 동안 서버를 다시 부르지 않는다.
        assertTrue(r.practicePlaces(origin) is AppResult.Err)
        assertEquals(1, remote.placeCalls)
        r.forgetServerFailure()
        r.practicePlaces(origin)
        assertEquals(2, remote.placeCalls)
    }

    @Test
    fun `cache from another area or older than seven days is not used`() = runBlocking {
        val remote = Remote().apply { answer = { ok() } }
        repo(remote).practicePlaces(origin)
        remote.answer = { AppResult.Err(AppError.Network("down")) }
        // 서울(약 320km)에서는 부산 캐시를 쓰지 않는다.
        assertTrue(repo(remote).practicePlaces(LatLng(37.5665, 126.978)) is AppResult.Err)
        now += CourseRepositoryImpl.CACHE_MAX_AGE_MS + 1
        assertTrue(repo(remote).practicePlaces(origin) is AppResult.Err)
    }

    @Test
    fun `no place answer is final, not covered by an old cache, and not remembered as a failure`() = runBlocking {
        val remote = Remote().apply { answer = { ok() } }
        val r = repo(remote)
        r.practicePlaces(origin)
        remote.answer = { AppResult.Err(AppError.NoCourse("NO_PLACE")) }
        assertTrue((r.practicePlaces(origin) as AppResult.Err).error is AppError.NoCourse)
        // 기억하지 않아 다음 요청도 서버로 간다.
        remote.answer = { ok() }
        assertTrue(r.practicePlaces(origin) is AppResult.Ok)
        assertEquals(3, remote.placeCalls)
    }

    @Test
    fun `an empty validated list is no place, and a disabled server uses only the cache`() = runBlocking {
        val remote = Remote().apply { answer = { ok(body(place("bad"))) } }
        assertTrue((repo(remote).practicePlaces(origin) as AppResult.Err).error is AppError.NoCourse)
        val disabled = object : CourseRemote {
            override suspend fun fetch(origin: LatLng, level: Int, focus: Set<Skill>): AppResult<CourseFetch> = error("호출 금지")
            override suspend fun practicePlaces(origin: LatLng, limit: Int): AppResult<PlaceFetch> = error("호출 금지")
            override suspend fun isEnabled() = false
        }
        assertTrue(repo(disabled).practicePlaces(origin) is AppResult.Err)
    }
}
