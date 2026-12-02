package com.taraang.app.data.course

import com.taraang.app.core.AppError
import com.taraang.app.core.AppResult
import com.taraang.app.core.LatLng
import com.taraang.app.core.Logger
import com.taraang.app.domain.model.Course
import com.taraang.app.domain.model.CourseSource
import com.taraang.app.domain.model.DemoGoal
import com.taraang.app.domain.model.HardSpot
import com.taraang.app.domain.model.Skill
import kotlinx.coroutines.runBlocking
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

/** 4단계 목표 코스 데이터 계약(ARCHITECTURE.md 4.1·4.2): JSON 해석, `/v1/goal-course` 클라이언트, 저장소 대체 순서. */
class GoalCourseDataTest {

    private val origin = LatLng(35.2310, 129.0840)
    private val arrival = LatLng(35.2205, 129.0868)

    private fun maneuvers(n: Int) = (0 until n).joinToString(",", "[", "]") {
        """{"index":$it,"skill":"RIGHT_TURN","lat":35.225,"lon":129.085,"distanceFromStartM":${it.toDouble()}}"""
    }

    private fun goalCourse(
        id: String = "L4-G-35.231-129.084-35.221-129.087-1a2b3c4d",
        level: Int = 4,
        destination: String? = """{"lat":35.2205,"lon":129.0868}""",
        maneuverCount: Int = 1,
    ) = """{"id":"$id","level":$level,"title":"목표 경로","distanceM":2350,
        "path":[[35.231,129.084],[35.2205,129.0868]],"waypoints":[[35.226,129.085]],
        "maneuvers":${maneuvers(maneuverCount)},"skillCounts":{"RIGHT_TURN":$maneuverCount},"warnings":[]
        ${destination?.let { ""","destination":$it""" } ?: ""}}"""

    private fun response(vararg courses: String, extra: String = "") =
        """{"schemaVersion":1,"origin":{"lat":35.231,"lon":129.084},"courses":[${courses.joinToString(",")}]$extra}"""

    private val demoGoalJson = ""","demoGoal":{"name":"회사 지하주차장 가기","destination":{"lat":35.2205,"lon":129.0868},
        "hardSpots":[{"label":"겁나는 좌회전","lat":35.226,"lon":129.085},{"label":"지하주차장 입구","lat":35.2206,"lon":129.0866}]}"""

    private fun parse(text: String) = (CourseJson.parse(text, CourseSource.SERVER) as AppResult.Ok).value

    // --- CourseJson ---

    @Test
    fun `destination is read when present and defaults to the origin when absent`() {
        assertEquals(arrival, parse(response(goalCourse())).courses.single().destination)
        val loop = parse(response(goalCourse(destination = null))).courses.single()
        assertEquals(loop.origin, loop.destination)
        // 옛 형식(1~3단계 번들 픽스처)은 destination이 없고 그대로 통과한다.
        assertTrue(parse(fixture("courses/sample.json")).courses.all { it.destination == it.origin })
    }

    @Test
    fun `destination outside Korea drops that course`() {
        val parsed = parse(response(goalCourse(destination = """{"lat":10.0,"lon":10.0}""")))
        assertEquals(0, parsed.courses.size)
        assertEquals(1, parsed.dropped)
    }

    @Test
    fun `level 4 courses allow up to 500 maneuvers, other levels stay at 200`() {
        assertEquals(1, parse(response(goalCourse(maneuverCount = 500))).courses.size)
        assertEquals(0, parse(response(goalCourse(maneuverCount = 501))).courses.size)
        assertEquals(1, parse(response(goalCourse(id = "L3-a", level = 3, maneuverCount = 200))).courses.size)
        assertEquals(0, parse(response(goalCourse(id = "L3-a", level = 3, maneuverCount = 201))).courses.size)
    }

    @Test
    fun `demo goal is parsed with generated spot ids, broken or missing demo goal is null`() {
        val goal = CourseJson.parseDemoGoal(response(goalCourse(), extra = demoGoalJson))
        assertEquals(
            DemoGoal(
                "회사 지하주차장 가기", LatLng(35.231, 129.084), arrival,
                listOf(HardSpot("demo-0", LatLng(35.226, 129.085), "겁나는 좌회전"), HardSpot("demo-1", LatLng(35.2206, 129.0866), "지하주차장 입구")),
            ),
            goal,
        )
        assertNull(CourseJson.parseDemoGoal(response(goalCourse())))
        assertNull(CourseJson.parseDemoGoal(response(goalCourse(), extra = demoGoalJson.replace("겁나는 좌회전", " "))))
        assertNull(CourseJson.parseDemoGoal(response(goalCourse(), extra = demoGoalJson.replace("\"lat\":35.226", "\"lat\":10.0"))))
        assertNull(CourseJson.parseDemoGoal(response(goalCourse(), extra = demoGoalJson.replace("회사 지하주차장 가기", "가".repeat(41)))))
        // 출발지는 파일의 origin이다: 한국 밖이면 시연 목표로 쓰지 않는다
        assertNull(CourseJson.parseDemoGoal(response(goalCourse(), extra = demoGoalJson).replace("\"origin\":{\"lat\":35.231", "\"origin\":{\"lat\":10.0")))
        assertNull(CourseJson.parseDemoGoal("not json"))
    }

    // --- CourseApiClient.goalCourse ---

    private lateinit var server: MockWebServer

    @Before
    fun setUp() {
        server = MockWebServer().apply { start() }
    }

    @After
    fun tearDown() {
        runCatching { server.shutdown() }
    }

    private fun client() = CourseApiClient(
        client = CourseApiClient.defaultHttpClient(),
        baseUrl = { server.url("/").toString() },
        logger = Logger.Noop,
        backoffBaseMs = 1,
        allowCleartext = true,
    )

    @Test
    fun `goal course sends both points rounded and returns the single level 4 course`() = runBlocking {
        server.enqueue(MockResponse().setBody(response(goalCourse())))
        val fetched = (client().goalCourse(LatLng(35.231049, 129.084372), LatLng(35.22051, 129.08679)) as AppResult.Ok).value
        assertEquals("L4-G-35.231-129.084-35.221-129.087-1a2b3c4d", fetched.parsed.courses.single().id)
        val url = server.takeRequest().requestUrl!!
        assertEquals("/v1/goal-course", url.encodedPath)
        assertEquals(listOf("35.231", "129.084", "35.221", "129.087"), listOf("fromLat", "fromLon", "toLat", "toLon").map { url.queryParameter(it) })
    }

    @Test
    fun `goal course response breaking the contract is BAD_RESPONSE without retry`() = runBlocking {
        val bad = listOf(
            response(),
            response(goalCourse(), goalCourse(id = "L4-G-other")),
            response(goalCourse(id = "L4-35.231-129.084-s1")),
            response(goalCourse(id = "L3-G-x", level = 3)),
            // 버려진 코스가 있으면 남은 하나도 믿지 않는다.
            response(goalCourse(), goalCourse(id = "L4-G-broken", destination = """{"lat":10.0,"lon":10.0}""")),
        )
        bad.forEach { body ->
            server.enqueue(MockResponse().setBody(body))
            val err = (client().goalCourse(origin, arrival) as AppResult.Err).error
            assertEquals(body, "BAD_RESPONSE", (err as AppError.Server).code)
        }
        assertEquals(bad.size, server.requestCount)
    }

    @Test
    fun `goal course maps server errors and rejects points outside Korea without a request`() = runBlocking {
        server.enqueue(MockResponse().setResponseCode(404).setBody("""{"error":{"code":"NO_COURSE","message":"m"}}"""))
        assertTrue((client().goalCourse(origin, arrival) as AppResult.Err).error is AppError.NoCourse)
        assertTrue((client().goalCourse(origin, LatLng(0.0, 0.0)) as AppResult.Err).error is AppError.InvalidInput)
        assertEquals(1, server.requestCount)
    }

    // --- CourseRepositoryImpl ---

    private val demoFile = response(goalCourse(id = "L4-G-demo"), extra = demoGoalJson)

    private class FakeRemote(val enabled: Boolean = true, val body: String? = null) : CourseRemote {
        var goalCalls = 0
        override suspend fun fetch(origin: LatLng, level: Int, focus: Set<Skill>): AppResult<CourseFetch> = AppResult.Err(AppError.Network("down"))
        override suspend fun goalCourse(origin: LatLng, destination: LatLng): AppResult<CourseFetch> {
            goalCalls++
            val b = body ?: return AppResult.Err(AppError.Network("down"))
            return AppResult.Ok(CourseFetch(b, (CourseJson.parse(b, CourseSource.SERVER) as AppResult.Ok).value))
        }
        override suspend fun isEnabled() = enabled
    }

    private fun repo(remote: CourseRemote, demo: String? = demoFile, saved: List<Course> = emptyList()) = CourseRepositoryImpl(
        remote, cache = object : CourseCacheStore {
            override suspend fun read(level: Int): CachedCourses? = null
            override suspend fun write(level: Int, entry: CachedCourses) = Unit
        },
        bundled = { fixture("courses/sample.json") }, logger = Logger.Noop,
        demoGoalBundle = { demo }, goalCourses = { saved },
    )

    @Test
    fun `bundled demo goal wins within 200 m even when the server is up`() = runBlocking {
        val remote = FakeRemote(body = response(goalCourse(id = "L4-G-server")))
        val r = repo(remote)
        assertEquals("L4-G-demo", (r.goalCourse(LatLng(35.2315, 129.0845), LatLng(35.2210, 129.0870)) as AppResult.Ok).value.id)
        assertEquals(0, remote.goalCalls)
        // 도착이 200m 넘게 다르면 서버.
        assertEquals("L4-G-server", (r.goalCourse(origin, LatLng(35.2250, 129.0868)) as AppResult.Ok).value.id)
        assertEquals(1, remote.goalCalls)
    }

    @Test
    fun `without a demo match the server is used, and failures are errors`() = runBlocking {
        val far = LatLng(35.25, 129.10)
        assertEquals(CourseRemote.SERVER_DISABLED, ((repo(FakeRemote(enabled = false)).goalCourse(origin, far) as AppResult.Err).error as AppError.Server).code)
        assertTrue((repo(FakeRemote()).goalCourse(origin, far) as AppResult.Err).error is AppError.Network)
        assertTrue(repo(FakeRemote(enabled = false), demo = null).goalCourse(origin, arrival) is AppResult.Err)
        val throwing = object : CourseRemote by FakeRemote() {
            override suspend fun goalCourse(origin: LatLng, destination: LatLng): AppResult<CourseFetch> = error("boom")
        }
        assertTrue((repo(throwing).goalCourse(origin, far) as AppResult.Err).error is AppError.Unexpected)
    }

    @Test
    fun `demo goal comes from the second bundle, missing or broken bundle is null`() = runBlocking {
        assertEquals("회사 지하주차장 가기", repo(FakeRemote()).demoGoal()?.name)
        assertNull(repo(FakeRemote(), demo = null).demoGoal())
        assertNull(repo(FakeRemote(), demo = "{broken").demoGoal())
    }

    @Test
    fun `get finds saved goal courses, the demo goal course, and goal courses fetched this session`() = runBlocking {
        val saved = (CourseJson.parse(response(goalCourse(id = "L4-G-saved")), CourseSource.CACHE) as AppResult.Ok).value.courses
        val r = repo(FakeRemote(body = response(goalCourse(id = "L4-G-server"))), saved = saved)
        assertEquals("L4-G-saved", r.get("L4-G-saved")?.id)
        assertEquals(CourseSource.BUNDLED, r.get("L4-G-demo")?.source)
        assertNull(r.get("L4-G-server"))
        r.goalCourse(origin, LatLng(35.25, 129.10))
        assertEquals("L4-G-server", r.get("L4-G-server")?.id)
        // 1~3단계 번들은 그대로 찾는다.
        assertEquals(CourseSource.BUNDLED, r.get("L2-35.2310-129.0840-s7")?.source)
    }

    @Test
    fun `a saved goal course wins over the demo bundle and the pre-save copy with the same id`() = runBlocking {
        var saved = emptyList<Course>()
        val r = CourseRepositoryImpl(
            FakeRemote(), cache = object : CourseCacheStore {
                override suspend fun read(level: Int): CachedCourses? = null
                override suspend fun write(level: Int, entry: CachedCourses) = Unit
            },
            bundled = { fixture("courses/sample.json") }, logger = Logger.Noop,
            demoGoalBundle = { demoFile }, goalCourses = { saved },
        )
        // 분석: 번들 시연 코스가 known에 들어간다(번들 제목).
        val analysed = (r.goalCourse(origin, arrival) as AppResult.Ok).value
        assertEquals("목표 경로", r.get("L4-G-demo")?.title)
        // 저장: 화면이 제목·도착을 목표 값으로 덮어써 목표에 붙인다. 그 뒤 조회는 저장본, 출처는 대체 코스가 아닌 SERVER.
        val exact = LatLng(35.22051, 129.08679)
        saved = listOf(analysed.copy(title = "회사 지하주차장 가기", destination = exact))
        val found = r.get("L4-G-demo")!!
        assertEquals("회사 지하주차장 가기", found.title)
        assertEquals(exact, found.destination)
        assertEquals(CourseSource.SERVER, found.source)
        // 목표를 지우면 번들판으로 돌아간다.
        saved = emptyList()
        assertEquals("목표 경로", r.get("L4-G-demo")?.title)
    }

    @Test
    fun `level 4 recommend does not mix in level 1 to 3 bundled courses`() = runBlocking {
        assertTrue((repo(FakeRemote()).recommend(origin, 4) as AppResult.Err).error is AppError.Network)
        // 다른 단계는 이전처럼 번들 전체로 대체한다.
        assertEquals(2, (repo(FakeRemote()).recommend(origin, 3) as AppResult.Ok).value.size)
    }
}
