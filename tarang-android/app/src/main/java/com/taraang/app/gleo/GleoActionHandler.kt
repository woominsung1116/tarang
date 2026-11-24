package com.taraang.app.gleo

import com.taraang.app.core.AppResult
import com.taraang.app.core.Logger
import com.taraang.app.domain.model.DriveEventType
import com.taraang.app.domain.model.DriveSummary
import com.taraang.app.domain.model.GoalStage
import com.taraang.app.domain.model.LevelProgress
import com.taraang.app.domain.model.SignalMode
import com.taraang.app.domain.model.stage
import com.taraang.app.domain.repository.DriveController
import com.taraang.app.domain.repository.DriveRepository
import com.taraang.app.domain.repository.GoalRepository
import com.taraang.app.ui.navigation.CourseDetailRoute
import com.taraang.app.ui.navigation.GoalEditRoute
import com.taraang.app.ui.navigation.HomeRoute
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.time.Instant
import java.time.ZoneId

/** Gleo가 부른 함수 1건. 보낸 쪽을 확인할 수 없는 외부 입력이다. */
data class GleoRequest(
    val function: GleoFunction,
    val rawParam: String?,
    val levelExtra: String? = null,
    /** extras를 읽다 실패했다(알 수 없는 Parcelable 등). 인자 오류로 답한다. */
    val unreadableExtras: Boolean = false,
)

/**
 * [routes]: 화면 이동. 비어 있으면 화면을 바꾸지 않는다. 첫 항목은 [HomeRoute](홈부터 다시 쌓는다), 나머지는 그 위에 쌓는다.
 * 이동은 기존 내비게이션 경로(ui/navigation/Routes.kt)로만 한다.
 */
data class GleoOutcome(val response: GleoResponse, val routes: List<Any> = emptyList())

/**
 * Gleo 함수 처리(순수 Kotlin, JVM 테스트 대상). 저장소 인터페이스만 쓰고 읽기만 한다.
 * 일부러 하지 않는 것: 주행 시작, 기록·목표 삭제, 설정 변경. 음성 한마디로 차가 안내를 시작하거나 기록이 지워지면 안 된다.
 * 주행 중에는 화면을 바꾸지 않는다(주행 화면을 떠나게 하지 않는다).
 */
class GleoActionHandler(
    private val driveController: DriveController,
    private val driveRepository: DriveRepository,
    private val goalRepository: GoalRepository,
    private val logger: Logger = Logger.Noop,
    private val zone: ZoneId = ZoneId.systemDefault(),
    private val readTimeoutMs: Long = GleoContract.READ_TIMEOUT_MS,
    private val handleTimeoutMs: Long = GleoContract.HANDLE_TIMEOUT_MS,
) {

    suspend fun handle(request: GleoRequest): GleoOutcome {
        val outcome = try {
            withTimeoutOrNull(handleTimeoutMs) { dispatch(request) }
                ?: fail(request.function, "A timeout occurred while processing the request in Tarang.")
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            logger.w(TAG, "${request.function.name} 처리 실패", e)
            fail(request.function, "An unexpected internal error occurred in Tarang.")
        }
        logger.d(TAG, "${request.function.name} -> ${outcome.response.status.wire}, 화면 이동 ${outcome.routes.size}")
        return outcome
    }

    private suspend fun dispatch(request: GleoRequest): GleoOutcome {
        val function = request.function
        if (request.unreadableExtras) return invalidParams(function, "unreadable extras")
        val values = when (val parsed = GleoParams.parse(request.rawParam, request.levelExtra)) {
            is GleoParams.Result.Ok -> parsed.values
            is GleoParams.Result.Invalid -> return invalidParams(function, parsed.reason)
        }
        return when (function) {
            GleoFunction.START_DRIVING_PRACTICE -> startPractice(values)
            GleoFunction.OPEN_MY_ROUTE_PRACTICE -> openMyRoute()
            GleoFunction.GET_LAST_DRIVE_SUMMARY -> lastDriveSummary()
        }
    }

    private suspend fun startPractice(values: JsonObject): GleoOutcome {
        val function = GleoFunction.START_DRIVING_PRACTICE
        val requested = when (val level = GleoParams.level(values)) {
            GleoParams.Level.Current -> null
            is GleoParams.Level.Given -> level.value
            GleoParams.Level.Rejected -> return GleoOutcome(
                GleoResponse(
                    function, GleoResponse.Status.ASKING, "The practice level must be 1, 2, 3, or 4.",
                    listOf(buildJsonObject { put("allowedLevels", GleoParams.ALLOWED_LEVELS.joinToString(",")) }),
                ),
            )
        }
        if (isDriving()) return drivingInProgress(function)
        // 주행은 시작하지 않는다. 코스 선택과 시작은 화면에서 사용자가 한다.
        val level = requested ?: read { driveRepository.levelProgress() }?.currentLevel?.coerceIn(1, LevelProgress.MAX_LEVEL)
        val message = if (level != null) {
            "Tarang opened the level $level practice courses."
        } else {
            "Tarang opened the practice courses for your current level."
        }
        val data = buildJsonObject {
            level?.let { put("level", it) }
            put("drivingStarted", false)
        }
        return GleoOutcome(
            GleoResponse(function, GleoResponse.Status.SUCCESS, message, listOf(data)),
            listOf(HomeRoute(requested ?: 0)),
        )
    }

    private suspend fun openMyRoute(): GleoOutcome {
        val function = GleoFunction.OPEN_MY_ROUTE_PRACTICE
        if (isDriving()) return drivingInProgress(function)
        val goals = read { goalRepository.goals.first() }
            ?: return fail(function, "Tarang could not read the My Route goal.")
        val home = HomeRoute(LevelProgress.MAX_LEVEL)
        return when (val stage = goals.firstOrNull().stage()) {
            GoalStage.NoGoal -> GleoOutcome(
                GleoResponse(
                    function, GleoResponse.Status.SUCCESS,
                    "Tarang opened the goal screen because no My Route goal is registered yet.",
                    listOf(stateData("needs_goal")),
                ),
                listOf(home, GoalEditRoute),
            )
            is GoalStage.NeedsCourse -> GleoOutcome(
                GleoResponse(
                    function, GleoResponse.Status.SUCCESS,
                    "Tarang opened the goal screen because the My Route course has not been built yet.",
                    listOf(stateData("needs_course")),
                ),
                listOf(home, GoalEditRoute),
            )
            is GoalStage.Ready -> GleoOutcome(
                GleoResponse(
                    function, GleoResponse.Status.SUCCESS,
                    "Tarang opened your My Route practice course.",
                    listOf(stateData("ready")),
                ),
                listOf(home, CourseDetailRoute(stage.course.id)),
            )
        }
    }

    private suspend fun lastDriveSummary(): GleoOutcome {
        val function = GleoFunction.GET_LAST_DRIVE_SUMMARY
        val sessions = read { driveRepository.sessions.first() }
            ?: return fail(function, "Tarang could not read the drive record.")
        // 정상 종료한 주행만. 중단된 주행(시작 중 취소·오류)은 단계 진행·비교에서처럼 뺀다.
        val last = sessions.filter { it.endedAtMs != null && !it.interrupted }.maxByOrNull { it.endedAtMs ?: 0L }
            ?: return GleoOutcome(
                GleoResponse(
                    function, GleoResponse.Status.SUCCESS, "There is no finished drive in Tarang yet.",
                    listOf(buildJsonObject { put("hasDrive", false) }),
                ),
            )
        val summary = when (val result = read { driveRepository.summary(last.id) }) {
            null -> return fail(function, "Tarang could not read the drive record.")
            is AppResult.Err -> {
                logger.w(TAG, "주행 요약 읽기 실패: ${result.error.debugMessage}")
                return fail(function, "Tarang could not read the last drive record.")
            }
            is AppResult.Ok -> result.value
        }
        return GleoOutcome(GleoResponse(function, GleoResponse.Status.SUCCESS, summaryMessage(summary), listOf(summaryData(summary))))
    }

    private fun summaryData(summary: DriveSummary): JsonObject = buildJsonObject {
        put("hasDrive", true)
        put("courseName", courseName(summary))
        summary.course?.level?.let { put("level", it) }
        put("date", date(summary))
        put("demoReplay", summary.session.mode == SignalMode.REPLAY)
        put("turnSignalUsed", summary.turnSignalOk)
        put("turnsChecked", summary.turnSignalTotal)
        put("hardBrakes", summary.count(DriveEventType.HARD_BRAKE))
        put("speeding", summary.count(DriveEventType.SPEEDING))
        put("schoolZoneSpeeding", summary.count(DriveEventType.SCHOOL_ZONE_SPEEDING))
        put("vehicleWarnings", summary.count(DriveEventType.NEW_WARNING))
        put("partialCourse", summary.partial)
    }

    private fun summaryMessage(summary: DriveSummary): String {
        val kind = if (summary.session.mode == SignalMode.REPLAY) "demo drive" else "drive"
        val course = summary.course?.level?.let { "the level $it course" } ?: "a practice course"
        val signal = if (summary.turnSignalTotal > 0) {
            "the turn signal used at ${summary.turnSignalOk} of ${plural(summary.turnSignalTotal, "turn", "turns")}"
        } else {
            "no turns checked for the turn signal"
        }
        val counts = listOf(
            plural(summary.count(DriveEventType.HARD_BRAKE), "hard brake", "hard brakes"),
            plural(summary.count(DriveEventType.SPEEDING), "speeding event", "speeding events"),
            plural(summary.count(DriveEventType.SCHOOL_ZONE_SPEEDING), "school zone speeding event", "school zone speeding events"),
            plural(summary.count(DriveEventType.NEW_WARNING), "vehicle warning", "vehicle warnings"),
        )
        val base = "Your last $kind in Tarang was $course on ${date(summary)}, with $signal, " +
            counts.dropLast(1).joinToString(", ") + ", and " + counts.last() + "."
        return if (summary.partial) "$base Only part of the course was driven." else base
    }

    /**
     * 1~3단계 코스 이름은 서버·번들이 만든 이름이라 그대로 준다. 4단계 목표 코스 이름은 사용자가 적은 목표 이름(집·회사 등)이라
     * 받는 앱을 정할 수 없는 브로드캐스트에 싣지 않는다.
     */
    private fun courseName(summary: DriveSummary): String {
        val course = summary.course ?: return "Unknown course"
        if (course.level == LevelProgress.MAX_LEVEL) return "My Route course"
        return course.title.filterNot { it.isISOControl() }.trim().take(MAX_NAME_LENGTH).ifEmpty { "Practice course" }
    }

    private fun date(summary: DriveSummary): String =
        Instant.ofEpochMilli(summary.session.endedAtMs ?: summary.session.startedAtMs).atZone(zone).toLocalDate().toString()

    private fun DriveSummary.count(type: DriveEventType): Int = events.count { it.type == type }

    /** 화면 이동 함수는 주행 중이면 이동하지 않는다. 시작 중(세션 전)은 내비 화면이 상태를 지킨다(TaraangNavHost가 주행 화면에서는 이동하지 않는다). */
    private fun isDriving(): Boolean = driveController.state.value.let { it.session != null && !it.finished }

    private fun drivingInProgress(function: GleoFunction) = GleoOutcome(
        GleoResponse(
            function, GleoResponse.Status.FAIL,
            "A drive is in progress in Tarang, so the screen was not changed.",
            listOf(buildJsonObject { put("drivingInProgress", true) }),
        ),
    )

    private fun invalidParams(function: GleoFunction, reason: String): GleoOutcome {
        logger.w(TAG, "${function.name} 인자 거절: $reason")
        return fail(function, "The request parameters were not valid for Tarang.")
    }

    private fun fail(function: GleoFunction, message: String) = GleoOutcome(GleoResponse(function, GleoResponse.Status.FAIL, message))

    private fun stateData(state: String) = buildJsonObject { put("myRouteState", state) }

    /** 저장소 읽기 1회. 시간 안에 못 끝내거나 실패하면 null(원인은 한 번 기록). */
    private suspend fun <T> read(block: suspend () -> T): T? = try {
        withTimeoutOrNull(readTimeoutMs) { block() }.also { if (it == null) logger.w(TAG, "저장소 읽기 시간 초과") }
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        logger.w(TAG, "저장소 읽기 실패", e)
        null
    }

    private fun plural(n: Int, one: String, many: String) = "$n ${if (n == 1) one else many}"

    private companion object {
        const val TAG = "Gleo"
        const val MAX_NAME_LENGTH = 40
    }
}
