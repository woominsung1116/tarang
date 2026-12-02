package com.taraang.app.demo

import com.taraang.app.domain.repository.LiveDriveState
import com.taraang.app.ui.RecordingCourseRepository
import com.taraang.app.ui.ScriptedDriveController
import com.taraang.app.ui.navigation.CourseDetailRoute
import com.taraang.app.ui.navigation.HomeRoute
import com.taraang.app.ui.preview.PreviewData
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class DemoReplayOpenerTest {
    private val course = PreviewData.course
    private val courses = RecordingCourseRepository()
    private val controller = ScriptedDriveController(
        assets = { listOf("demo_l1_signal_miss.json", "demo_pt_highlight.json") },
        demoIds = { setOf(course.id) },
    )
    private val opener = DemoReplayOpener(controller, courses)

    @Test
    fun `a bundled replay name opens its course with that replay, remembered as a demo course`() = runBlocking {
        val expected = listOf(HomeRoute(course.level), CourseDetailRoute(course.id, replay = "demo_l1_signal_miss.json"))
        assertEquals(expected, opener.routes("demo_l1_signal_miss"))
        assertEquals(expected, opener.routes(" demo_l1_signal_miss.json "))
        assertEquals(listOf(course.level, course.level), courses.demoCalls)
        // 화면 이동만 한다: 주행은 시작하지 않는다.
        assertTrue(controller.starts.isEmpty())
    }

    @Test
    fun `names outside the bundled list are refused`() = runBlocking {
        for (name in listOf(null, "", "nope", "../demo_l1_signal_miss", "demo_l1_signal_miss.expected", "DEMO_L1_SIGNAL_MISS", "a".repeat(65))) {
            assertNull("$name", opener.routes(name))
        }
        assertTrue(courses.demoCalls.isEmpty())
    }

    @Test
    fun `nothing opens during a drive, or when the listing fails`() = runBlocking {
        val driving = ScriptedDriveController(
            assets = { listOf("demo_l1_signal_miss.json") },
            demoIds = { setOf(course.id) },
            live = MutableStateFlow(LiveDriveState(session = PreviewData.session.copy(endedAtMs = null))),
        )
        assertNull(DemoReplayOpener(driving, courses).routes("demo_l1_signal_miss"))
        controller.demoIds = { throw java.io.IOException("assets") }
        assertNull(opener.routes("demo_l1_signal_miss"))
    }
}
