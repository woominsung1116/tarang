package com.taraang.app.gleo

import com.taraang.app.core.AppError
import com.taraang.app.core.AppResult
import com.taraang.app.domain.model.DriveEvent
import com.taraang.app.domain.model.DriveEventType
import com.taraang.app.domain.model.DriveSession
import com.taraang.app.domain.model.DriveSummary
import com.taraang.app.domain.model.GoalRoute
import com.taraang.app.domain.model.LevelProgress
import com.taraang.app.domain.model.SignalMode
import com.taraang.app.domain.repository.DriveController
import com.taraang.app.domain.repository.DriveRepository
import com.taraang.app.domain.repository.GoalRepository
import com.taraang.app.domain.repository.LiveDriveState
import com.taraang.app.ui.navigation.CourseDetailRoute
import com.taraang.app.ui.navigation.GoalEditRoute
import com.taraang.app.ui.navigation.HomeRoute
import com.taraang.app.ui.preview.FakeDriveController
import com.taraang.app.ui.preview.FakeDriveRepository
import com.taraang.app.ui.preview.FakeGoalRepository
import com.taraang.app.ui.preview.PreviewData
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.boolean
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.ZoneId

class GleoActionHandlerTest {

    private val zone = ZoneId.of("Asia/Seoul")

    private class Controller(state: LiveDriveState) : DriveController by FakeDriveController() {
        override val state: StateFlow<LiveDriveState> = MutableStateFlow(state)
    }

    private val idle = Controller(LiveDriveState())
    private val driving = Controller(LiveDriveState(session = PreviewData.session))

    private class Drives(
        private val list: Flow<List<DriveSession>> = MutableStateFlow(listOf(PreviewData.session)),
        private val result: (String) -> AppResult<DriveSummary> = { AppResult.Ok(PreviewData.summary) },
        private val progress: suspend () -> LevelProgress = { PreviewData.progress },
    ) : DriveRepository by FakeDriveRepository() {
        override val sessions: Flow<List<DriveSession>> = list
        override suspend fun summary(sessionId: String): AppResult<DriveSummary> = result(sessionId)
        override suspend fun levelProgress(): LevelProgress = progress()
    }

    private class Goals(list: List<GoalRoute>) : GoalRepository by FakeGoalRepository() {
        override val goals: Flow<List<GoalRoute>> = MutableStateFlow(list)
    }

    private fun handler(
        controller: DriveController = idle,
        drives: DriveRepository = Drives(),
        goals: GoalRepository = Goals(emptyList()),
    ) = GleoActionHandler(controller, drives, goals, zone = zone, readTimeoutMs = 200, handleTimeoutMs = 1_000)

    private fun request(function: GleoFunction, raw: String? = null) = GleoRequest(function, raw)

    private fun response(outcome: GleoOutcome): JsonObject = Json.parseToJsonElement(outcome.response.toJson()).jsonObject

    private fun data(outcome: GleoOutcome): List<JsonObject> =
        Json.parseToJsonElement(response(outcome).getValue("data").jsonPrimitive.content).jsonArray.map { it.jsonObject }

    /** Gleo 규격 필드와 영어 완결 문장. */
    private fun assertWellFormed(outcome: GleoOutcome, function: GleoFunction, status: String) {
        val json = response(outcome)
        assertEquals(function.name, json.getValue("functionName").jsonPrimitive.content)
        assertEquals(status, json.getValue("status").jsonPrimitive.content)
        assertEquals("voice", json.getValue("mode").jsonPrimitive.content)
        val message = json.getValue("message").jsonPrimitive.content
        assertTrue(message, message.all { it.code in 0x20..0x7E })
        assertTrue(message, message.first().isUpperCase() && message.endsWith("."))
        json["data"]?.let { assertTrue(Json.parseToJsonElement(it.jsonPrimitive.content) is JsonArray) }
    }

    @Test
    fun `연습 시작 - 단계를 받으면 그 단계 홈으로, 주행은 시작하지 않는다`() = runTest {
        val outcome = handler().handle(request(GleoFunction.START_DRIVING_PRACTICE, """{"level":"2"}"""))
        assertWellFormed(outcome, GleoFunction.START_DRIVING_PRACTICE, "success")
        assertEquals("Tarang opened the level 2 practice courses.", outcome.response.message)
        assertEquals(listOf<Any>(HomeRoute(2)), outcome.routes)
        assertFalse(data(outcome).single().getValue("drivingStarted").jsonPrimitive.boolean)
    }

    @Test
    fun `연습 시작 - 단계가 없으면 현재 단계, 진행 읽기가 늦으면 단계 없이 연다`() = runTest {
        val current = handler().handle(request(GleoFunction.START_DRIVING_PRACTICE))
        assertEquals("Tarang opened the level 2 practice courses.", current.response.message)
        assertEquals(listOf<Any>(HomeRoute(0)), current.routes)

        val slow = handler(drives = Drives(progress = { awaitCancellation() })).handle(request(GleoFunction.START_DRIVING_PRACTICE))
        assertWellFormed(slow, GleoFunction.START_DRIVING_PRACTICE, "success")
        assertEquals("Tarang opened the practice courses for your current level.", slow.response.message)
        assertEquals(listOf<Any>(HomeRoute(0)), slow.routes)
    }

    @Test
    fun `연습 시작 - enum 밖 단계는 화면을 바꾸지 않고 asking`() = runTest {
        val outcome = handler().handle(request(GleoFunction.START_DRIVING_PRACTICE, """{"level":"7"}"""))
        assertWellFormed(outcome, GleoFunction.START_DRIVING_PRACTICE, "asking")
        assertTrue(outcome.routes.isEmpty())
    }

    @Test
    fun `깨진 인자는 fail, 화면 이동 없음`() = runTest {
        listOf("{level:", "x".repeat(5_000)).forEach { raw ->
            val outcome = handler().handle(request(GleoFunction.START_DRIVING_PRACTICE, raw))
            assertWellFormed(outcome, GleoFunction.START_DRIVING_PRACTICE, "fail")
            assertTrue(outcome.routes.isEmpty())
        }
        val unreadable = handler().handle(GleoRequest(GleoFunction.OPEN_MY_ROUTE_PRACTICE, null, unreadableExtras = true))
        assertWellFormed(unreadable, GleoFunction.OPEN_MY_ROUTE_PRACTICE, "fail")
        assertTrue(unreadable.routes.isEmpty())
    }

    @Test
    fun `주행 중이면 화면 이동 함수는 거절한다`() = runTest {
        listOf(GleoFunction.START_DRIVING_PRACTICE, GleoFunction.OPEN_MY_ROUTE_PRACTICE).forEach { function ->
            val outcome = handler(controller = driving, goals = Goals(listOf(PreviewData.goal.copy(course = PreviewData.goalCourse))))
                .handle(request(function, """{"level":"1"}"""))
            assertWellFormed(outcome, function, "fail")
            assertTrue(outcome.response.message.contains("drive is in progress"))
            assertTrue(outcome.routes.isEmpty())
        }
        // 끝난 주행(finished)은 주행 중이 아니다.
        val finished = Controller(LiveDriveState(session = PreviewData.session, finished = true))
        assertEquals(1, handler(controller = finished).handle(request(GleoFunction.START_DRIVING_PRACTICE)).routes.size)
    }

    @Test
    fun `내 길 - 목표 없음, 코스 없음, 준비됨`() = runTest {
        val none = handler(goals = Goals(emptyList())).handle(request(GleoFunction.OPEN_MY_ROUTE_PRACTICE))
        assertWellFormed(none, GleoFunction.OPEN_MY_ROUTE_PRACTICE, "success")
        assertEquals(listOf(HomeRoute(4), GoalEditRoute), none.routes)
        assertEquals("needs_goal", data(none).single().getValue("myRouteState").jsonPrimitive.content)

        val needsCourse = handler(goals = Goals(listOf(PreviewData.goal))).handle(request(GleoFunction.OPEN_MY_ROUTE_PRACTICE))
        assertEquals(listOf(HomeRoute(4), GoalEditRoute), needsCourse.routes)
        assertEquals("needs_course", data(needsCourse).single().getValue("myRouteState").jsonPrimitive.content)

        val ready = handler(goals = Goals(listOf(PreviewData.goal.copy(course = PreviewData.goalCourse))))
            .handle(request(GleoFunction.OPEN_MY_ROUTE_PRACTICE))
        assertWellFormed(ready, GleoFunction.OPEN_MY_ROUTE_PRACTICE, "success")
        assertEquals(listOf(HomeRoute(4), CourseDetailRoute(PreviewData.goalCourse.id)), ready.routes)
        assertNoSensitive(ready.response.toJson())
    }

    @Test
    fun `내 길 - 목표 읽기가 늦으면 fail`() = runTest {
        val slowGoals = object : GoalRepository by FakeGoalRepository() {
            override val goals: Flow<List<GoalRoute>> = flow { awaitCancellation() }
        }
        val outcome = handler(goals = slowGoals).handle(request(GleoFunction.OPEN_MY_ROUTE_PRACTICE))
        assertWellFormed(outcome, GleoFunction.OPEN_MY_ROUTE_PRACTICE, "fail")
        assertTrue(outcome.routes.isEmpty())
    }

    @Test
    fun `지난 주행 요약 - 횟수와 날짜, 화면 이동 없음`() = runTest {
        val summary = PreviewData.summary.copy(
            events = PreviewData.events + DriveEvent(PreviewData.session.id, DriveEventType.HARD_BRAKE, 0, PreviewData.origin, null, ""),
        )
        val outcome = handler(controller = driving, drives = Drives(result = { AppResult.Ok(summary) }))
            .handle(request(GleoFunction.GET_LAST_DRIVE_SUMMARY))
        assertWellFormed(outcome, GleoFunction.GET_LAST_DRIVE_SUMMARY, "success")
        assertTrue(outcome.routes.isEmpty())
        val d = data(outcome).single()
        assertEquals(PreviewData.course.title, d.getValue("courseName").jsonPrimitive.content)
        assertEquals(2, d.getValue("level").jsonPrimitive.int)
        assertEquals("2025-10-22", d.getValue("date").jsonPrimitive.content)
        assertEquals(2, d.getValue("turnSignalUsed").jsonPrimitive.int)
        assertEquals(3, d.getValue("turnsChecked").jsonPrimitive.int)
        assertEquals(1, d.getValue("hardBrakes").jsonPrimitive.int)
        assertEquals(0, d.getValue("speeding").jsonPrimitive.int)
        assertEquals(0, d.getValue("schoolZoneSpeeding").jsonPrimitive.int)
        assertEquals(1, d.getValue("vehicleWarnings").jsonPrimitive.int)
        assertTrue(d.getValue("demoReplay").jsonPrimitive.boolean)
        assertFalse(d.getValue("partialCourse").jsonPrimitive.boolean)
        assertEquals(
            "Your last demo drive in Tarang was the level 2 course on 2025-10-22, with the turn signal used at 2 of 3 turns, " +
                "1 hard brake, 0 speeding events, 0 school zone speeding events, and 1 vehicle warning.",
            outcome.response.message,
        )
        assertNoSensitive(outcome.response.toJson())
    }

    @Test
    fun `지난 주행 요약 - 가장 최근에 정상 종료한 주행, 일부 주행 표시`() = runTest {
        val old = PreviewData.session.copy(id = "old", endedAtMs = 1_000L)
        val newest = PreviewData.session.copy(id = "new", mode = SignalMode.LIVE, drivenM = 100.0)
        val interrupted = PreviewData.session.copy(id = "cut", endedAtMs = newest.endedAtMs!! + 1, interrupted = true)
        val running = PreviewData.session.copy(id = "run", endedAtMs = null)
        var asked: String? = null
        val drives = Drives(
            list = MutableStateFlow(listOf(old, interrupted, newest, running)),
            result = { id -> asked = id; AppResult.Ok(PreviewData.summary.copy(session = newest)) },
        )
        val outcome = handler(drives = drives).handle(request(GleoFunction.GET_LAST_DRIVE_SUMMARY))
        assertEquals("new", asked)
        assertTrue(outcome.response.message.startsWith("Your last drive in Tarang"))
        assertTrue(outcome.response.message.endsWith("Only part of the course was driven."))
        assertTrue(data(outcome).single().getValue("partialCourse").jsonPrimitive.boolean)
    }

    @Test
    fun `지난 주행 요약 - 4단계 목표 코스는 사용자가 적은 이름을 싣지 않는다`() = runTest {
        val summary = PreviewData.summary.copy(course = PreviewData.goalCourse)
        val outcome = handler(drives = Drives(result = { AppResult.Ok(summary) })).handle(request(GleoFunction.GET_LAST_DRIVE_SUMMARY))
        val json = outcome.response.toJson()
        assertEquals("My Route course", data(outcome).single().getValue("courseName").jsonPrimitive.content)
        assertFalse(json.contains(PreviewData.goal.name))
        assertNoSensitive(json)
    }

    @Test
    fun `지난 주행 요약 - 기록 없음은 success`() = runTest {
        val outcome = handler(drives = Drives(list = MutableStateFlow(emptyList()))).handle(request(GleoFunction.GET_LAST_DRIVE_SUMMARY))
        assertWellFormed(outcome, GleoFunction.GET_LAST_DRIVE_SUMMARY, "success")
        assertEquals("There is no finished drive in Tarang yet.", outcome.response.message)
        assertEquals(JsonPrimitive(false), data(outcome).single()["hasDrive"])
    }

    @Test
    fun `지난 주행 요약 - 저장소 오류·지연은 fail`() = runTest {
        val err = handler(drives = Drives(result = { AppResult.Err(AppError.Storage("db")) })).handle(request(GleoFunction.GET_LAST_DRIVE_SUMMARY))
        assertWellFormed(err, GleoFunction.GET_LAST_DRIVE_SUMMARY, "fail")
        assertFalse(err.response.toJson().contains("db"))

        val slow = handler(drives = Drives(list = flow { awaitCancellation() })).handle(request(GleoFunction.GET_LAST_DRIVE_SUMMARY))
        assertWellFormed(slow, GleoFunction.GET_LAST_DRIVE_SUMMARY, "fail")

        val thrown = handler(drives = Drives(list = flow { throw IllegalStateException("boom at 35.2310,129.0840") }))
            .handle(request(GleoFunction.GET_LAST_DRIVE_SUMMARY))
        assertWellFormed(thrown, GleoFunction.GET_LAST_DRIVE_SUMMARY, "fail")
        assertFalse(thrown.response.toJson().contains("boom"))
    }

    /** 좌표(코스·목표의 출발/도착/지점), 목표 이름·지점 이름, 세션·코스 id(좌표 포함)가 응답에 없다. */
    private fun assertNoSensitive(json: String) {
        val forbidden = listOf(
            "35.2", "129.0", "lat", "lon", PreviewData.goal.name, PreviewData.goal.hardSpots.first().label,
            PreviewData.course.id, PreviewData.goalCourse.id, PreviewData.session.id,
        )
        forbidden.forEach { assertFalse("응답에 $it", json.contains(it)) }
    }
}
