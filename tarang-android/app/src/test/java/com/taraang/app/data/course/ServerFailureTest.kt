package com.taraang.app.data.course

import com.taraang.app.core.AppError
import com.taraang.app.core.AppResult
import com.taraang.app.core.Clock
import com.taraang.app.core.LatLng
import com.taraang.app.core.Logger
import com.taraang.app.core.userMessage
import com.taraang.app.domain.model.CourseSource
import com.taraang.app.domain.model.Skill
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import okhttp3.Interceptor
import okhttp3.OkHttpClient
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.net.ConnectException
import java.net.SocketTimeoutException
import java.util.concurrent.atomic.AtomicInteger

/** 홈 첫 화면 지연: 연결 거부는 재시도하지 않고, 최근 서버 실패는 잠시 기억해 탭마다 서버를 다시 두드리지 않는다. */
class ServerFailureTest {

    private val origin = LatLng(35.2310, 129.0840)

    // --- CourseApiClient: 재시도 ---

    private fun clientThrowing(error: () -> Exception, calls: AtomicInteger) = CourseApiClient(
        client = OkHttpClient.Builder().addInterceptor(Interceptor { calls.incrementAndGet(); throw error() }).build(),
        baseUrl = { "http://localhost:9" },
        logger = Logger.Noop,
        backoffBaseMs = 1,
        allowCleartext = true,
    )

    @Test
    fun `connection refused is tried once`() = runBlocking {
        val calls = AtomicInteger()
        val result = clientThrowing({ ConnectException("refused") }, calls).fetchCourses(origin, 1)
        assertTrue((result as AppResult.Err).error is AppError.Network)
        assertEquals(1, calls.get())
    }

    @Test
    fun `a timeout before the connection is made is tried once`() = runBlocking {
        // 연결 단계 시간 초과(망이 막힘). 연결된 뒤의 시간 초과(느린 서버)는 CourseApiClientTest의 "slow server"가 3회로 고정한다.
        val calls = AtomicInteger()
        val result = clientThrowing({ SocketTimeoutException("connect timed out") }, calls).fetchCourses(origin, 1)
        assertTrue((result as AppResult.Err).error is AppError.Timeout)
        assertEquals(1, calls.get())
    }

    @Test
    fun `a name that cannot be resolved is tried once`() = runBlocking {
        val calls = AtomicInteger()
        val result = clientThrowing({ java.net.UnknownHostException("tarang.example") }, calls).fetchCourses(origin, 1)
        assertTrue((result as AppResult.Err).error is AppError.Network)
        assertEquals(1, calls.get())
    }

    // --- CourseRepositoryImpl: 서버 실패 기억 ---

    private var now = 1_000_000_000L
    private val sample = fixture("courses/sample.json")

    private inner class Remote : CourseRemote {
        var calls = 0
        var key = "http://10.0.2.2:8000"
        var answer: () -> AppResult<CourseFetch> = { AppResult.Err(AppError.Network("refused")) }
        override suspend fun fetch(origin: LatLng, level: Int, focus: Set<Skill>): AppResult<CourseFetch> {
            calls++
            return answer()
        }
        override suspend fun endpointKey() = key
    }

    private fun ok(): AppResult<CourseFetch> = AppResult.Ok(CourseFetch(sample, (CourseJson.parse(sample, CourseSource.SERVER) as AppResult.Ok).value))

    private fun repo(remote: CourseRemote) = CourseRepositoryImpl(
        remote,
        cache = object : CourseCacheStore {
            override suspend fun read(level: Int): CachedCourses? = null
            override suspend fun write(level: Int, entry: CachedCourses) = Unit
        },
        bundled = { sample }, logger = Logger.Noop, clock = Clock { now },
    )

    @Test
    fun `after a server failure the next minute goes straight to the fallback`() = runBlocking {
        val remote = Remote()
        val r = repo(remote)
        assertTrue((r.recommend(origin, 1) as AppResult.Ok).value.all { it.source == CourseSource.BUNDLED })
        assertTrue((r.recommend(origin, 2) as AppResult.Ok).value.all { it.source == CourseSource.BUNDLED })
        assertEquals(1, remote.calls)
        // 대체가 없으면 기억한 오류를 그대로 준다(4단계는 번들을 섞지 않는다).
        assertTrue((r.recommend(origin, 4) as AppResult.Err).error is AppError.Network)
        assertEquals(1, remote.calls)
        now += CourseRepositoryImpl.SERVER_FAILURE_MEMORY_MS
        r.recommend(origin, 1)
        assertEquals(2, remote.calls)
    }

    @Test
    fun `retry, a changed server address and a success clear the memory`() = runBlocking {
        val remote = Remote()
        val r = repo(remote)
        r.recommend(origin, 1)
        r.forgetServerFailure()
        r.recommend(origin, 1)
        assertEquals(2, remote.calls)

        remote.key = "http://192.168.0.5:8000"
        r.recommend(origin, 1)
        assertEquals(3, remote.calls)

        // 기억이 있는 동안에는 성공도 못 보므로, 다시 시도로 지운 뒤 성공하면 다음 실패 전까지 매번 서버를 쓴다.
        remote.answer = { ok() }
        r.forgetServerFailure()
        assertTrue((r.recommend(origin, 1) as AppResult.Ok).value.all { it.source == CourseSource.SERVER })
        assertTrue((r.recommend(origin, 2) as AppResult.Ok).value.all { it.source == CourseSource.SERVER })
        assertEquals(5, remote.calls)
    }

    @Test
    fun `a busy server (5xx) is remembered only briefly`() = runBlocking {
        listOf(503, 500).forEach { status ->
            val remote = Remote().apply { answer = { AppResult.Err(AppError.Server(status, "BUSY", "잠시 후 다시")) } }
            val r = repo(remote)
            r.recommend(origin, 1)
            r.recommend(origin, 2)
            assertEquals("$status", 1, remote.calls)
            now += CourseRepositoryImpl.SERVER_BUSY_MEMORY_MS
            r.recommend(origin, 1)
            assertEquals("$status", 2, remote.calls)
        }
        // 서버에 닿지 못한 실패는 그보다 길다.
        val down = Remote()
        val r = repo(down)
        r.recommend(origin, 1)
        now += CourseRepositoryImpl.SERVER_BUSY_MEMORY_MS
        r.recommend(origin, 1)
        assertEquals(1, down.calls)
    }

    private fun rateLimited(): AppResult<CourseFetch> = AppResult.Err(AppError.Server(429, "RATE_LIMITED", "요청이 많아요"))

    @Test
    fun `429 is not remembered, the next level still asks the server`() = runBlocking {
        val remote = Remote().apply { answer = { rateLimited() } }
        val r = repo(remote)
        // 접속 한도는 서버가 정상이라는 답이다: 저장·번들 코스("서버에 연결되지 않아")로 바꾸지 않고 그대로 알린다.
        val first = r.recommend(origin, 1)
        assertEquals(429, ((first as AppResult.Err).error as AppError.Server).httpStatus)
        assertTrue(first.error.userMessage().startsWith("요청이 많아요"))
        remote.answer = { ok() }
        assertTrue((r.recommend(origin, 2) as AppResult.Ok).value.all { it.source == CourseSource.SERVER })
        assertEquals(2, remote.calls)
    }

    @Test
    fun `levels asked at the same time go to the server one at a time`() = runBlocking {
        // 서버처럼 접속자당 코스 생성 하나만 받는다: 겹치면 429.
        val inFlight = AtomicInteger()
        val calls = AtomicInteger()
        val remote = CourseRemote { _, _, _ ->
            calls.incrementAndGet()
            if (inFlight.incrementAndGet() > 1) {
                inFlight.decrementAndGet()
                rateLimited()
            } else {
                delay(50)
                inFlight.decrementAndGet()
                ok()
            }
        }
        val r = repo(remote)
        val results = listOf(2, 1, 2, 1).map { level -> async(Dispatchers.Default) { r.recommend(origin, level) } }.awaitAll()
        results.forEach { result -> assertTrue((result as AppResult.Ok).value.all { it.source == CourseSource.SERVER }) }
        assertEquals(4, calls.get())
    }

    @Test
    fun `answers from a live server are not remembered as failures`() = runBlocking {
        val remote = Remote().apply { answer = { AppResult.Err(AppError.NoCourse("none")) } }
        val r = repo(remote)
        r.recommend(origin, 1)
        r.recommend(origin, 1)
        assertEquals(2, remote.calls)
    }

    @Test
    fun `goal analysis always tries the server, even right after a failure`() = runBlocking {
        var goalCalls = 0
        val remote = object : CourseRemote by Remote() {
            override suspend fun goalCourse(origin: LatLng, destination: LatLng): AppResult<CourseFetch> {
                goalCalls++
                return AppResult.Err(AppError.Timeout("slow"))
            }
        }
        val r = repo(remote)
        r.recommend(origin, 1)
        val far = LatLng(35.25, 129.10)
        assertTrue(r.goalCourse(origin, far) is AppResult.Err)
        assertTrue(r.goalCourse(origin, far) is AppResult.Err)
        assertEquals(2, goalCalls)
    }
}
