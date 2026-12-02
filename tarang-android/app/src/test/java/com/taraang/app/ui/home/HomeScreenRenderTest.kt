package com.taraang.app.ui.home

import android.app.Application
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.platform.LocalInspectionMode
import com.github.takahirom.roborazzi.captureRoboImage
import com.taraang.app.core.AppResult
import com.taraang.app.data.course.CourseJson
import com.taraang.app.domain.model.Course
import com.taraang.app.domain.model.CourseSource
import com.taraang.app.domain.model.LevelProgress
import com.taraang.app.domain.model.OriginSource
import com.taraang.app.domain.model.ResolvedOrigin
import com.taraang.app.ui.preview.PreviewData
import com.taraang.app.ui.theme.TaraangTheme
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.File

/**
 * 홈 화면을 차량 앱 영역 크기로 그려 PNG로 남긴다(에뮬레이터 없이). 출력: app/build/outputs/home-render/.
 * 코스는 앱에 든 부산대 번들 그대로다. 지도 엔진은 JVM에서 뜨지 않으므로 지도 자리는 타일 없는 그림(RouteCanvas, 실제 앱의 대체 경로)이다.
 */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
// 앱 클래스(TaraangApp)는 차량 서비스에 붙으므로 빈 Application으로 띄운다.
@Config(sdk = [35], qualifiers = "w1700dp-h1100dp-land-mdpi", application = Application::class)
class HomeScreenRenderTest {
    private val bundled: List<Course> =
        (CourseJson.parse(File("src/main/assets/courses/demo_pnu.json").readText(), CourseSource.SERVER) as AppResult.Ok).value.courses

    private fun render(name: String, state: HomeUiState) {
        val file = File("build/outputs/home-render/$name.png")
        file.parentFile.mkdirs()
        captureRoboImage(file.path) {
            CompositionLocalProvider(LocalInspectionMode provides true) {
                TaraangTheme {
                    HomeScreen(state, onRetry = {}, onOpenCourse = {}, onOpenHistory = {}, onOpenGoal = {}, onOpenSettings = {})
                }
            }
        }
        assertTrue(file.length() > 0)
    }

    private fun state(level: Int, courses: List<Course>, here: Boolean = true) = HomeUiState(
        progress = LevelProgress(currentLevel = level.coerceAtMost(2), completedCoursesAtLevel = 1, requiredToAdvance = 3),
        progressLoaded = true,
        level = level,
        goal = PreviewData.goal,
        courses = CoursesState.Loaded(courses),
        demoCourseIds = setOf(courses.first().id),
        origin = if (here) ResolvedOrigin(PreviewData.origin, OriginSource.CURRENT) else null,
        ptDemoCourseId = "pt",
    )

    @Test
    fun `level 1 with one course`() = render("home_level1", state(1, bundled.filter { it.level == 1 }.take(1)))

    @Test
    fun `level 2 with three courses`() = render("home_level2", state(2, bundled.filter { it.level == 2 }.take(3)))

    @Test
    fun `level 2 offline with the saved courses notice`() =
        render("home_level2_offline", state(2, bundled.filter { it.level == 2 }.take(3).map { it.copy(source = CourseSource.BUNDLED) }))

    @Test
    fun `level 4 with a goal course`() = render("home_level4", state(4, listOf(PreviewData.goalCourse), here = false))

    @Test
    fun `loading keeps the my location dot`() = render("home_loading", state(2, bundled.take(1)).copy(courses = CoursesState.Loading))
}
