package com.taraang.app.demo

import com.taraang.app.core.Logger
import com.taraang.app.domain.repository.CourseRepository
import com.taraang.app.domain.repository.DriveController
import com.taraang.app.ui.navigation.CourseDetailRoute
import com.taraang.app.ui.navigation.HomeRoute
import kotlinx.coroutines.CancellationException

/**
 * 발표 준비용: 시연 고르기 창에 내놓지 않는 주행 로그를 노트북에서 여는 길(docs/PT_DEMO_5MIN.md 준비 6번).
 * 로그 이름을 받아 그 로그의 코스 상세로 가는 화면 이동을 돌려준다. 주행은 시작하지 않는다: 상세의 "시연 모드로 주행"을
 * 사람이 눌러야 그 로그가 재생된다(밖에서 온 Intent로는 화면 이동만 한다. gleo/GleoActionHandler와 같은 원칙).
 * 이름은 앱에 든 로그 목록에 있는 것만 받는다(그 밖은 null). 순수 Kotlin.
 */
class DemoReplayOpener(
    private val driveController: DriveController,
    private val courseRepository: CourseRepository,
    private val logger: Logger = Logger.Noop,
) {
    suspend fun routes(rawName: String?): List<Any>? = try {
        find(rawName)
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        logger.w(TAG, "시연 로그 열기 실패", e)
        null
    }

    private suspend fun find(rawName: String?): List<Any>? {
        val name = rawName?.trim()?.removeSuffix(".json")?.takeIf { NAME.matches(it) } ?: return null
        // 주행 중에는 화면을 바꾸지 않는다.
        if (driveController.state.value.let { it.session != null && !it.finished }) return null
        for (courseId in driveController.demoCourseIds()) {
            val asset = driveController.replayAssets(courseId).firstOrNull { it.substringAfterLast('/') == "$name.json" } ?: continue
            val course = courseRepository.get(courseId) ?: return null
            // 그 단계의 시연 코스로 다시 기억시켜 상세가 시연 모드로 열리게 한다(홈 "발표용 5분 시연"과 같다). 4단계는 목표 코스라 해당 없다.
            courseRepository.demoCourses(course.level)
            return listOf(HomeRoute(course.level), CourseDetailRoute(courseId, replay = asset))
        }
        return null
    }

    companion object {
        /** `adb shell am start -a com.taraang.app.OPEN_DEMO_REPLAY -p com.taraang.app --es replay <이름>` */
        const val ACTION_SUFFIX = "OPEN_DEMO_REPLAY"
        const val EXTRA_REPLAY = "replay"
        private const val TAG = "DemoReplay"

        /** 로그 파일 이름(확장자 제외) 형식. 목록과 견주기 전에 길이와 글자를 먼저 거른다. */
        private val NAME = Regex("[a-z0-9_]{1,64}")
    }
}
