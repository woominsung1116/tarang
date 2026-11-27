package com.taraang.app.ui.home

import com.taraang.app.domain.model.Skill
import com.taraang.app.core.AppError
import com.taraang.app.core.AppResult
import com.taraang.app.domain.model.CourseSource
import com.taraang.app.domain.model.GoalRoute
import com.taraang.app.domain.repository.GoalRepository
import com.taraang.app.ui.EmptyGoalRepository
import com.taraang.app.ui.MainDispatcherRule
import com.taraang.app.ui.RecordingCourseRepository
import com.taraang.app.ui.ScriptedDriveController
import com.taraang.app.ui.ScriptedDriveRepository
import com.taraang.app.ui.TestContainer
import com.taraang.app.ui.preview.PreviewData
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test

class HomeViewModelTest {
    @get:Rule val main = MainDispatcherRule()

    private val courses = RecordingCourseRepository()

    @Test
    fun `recommends from the goal origin at the current level`() {
        val vm = HomeViewModel(TestContainer(courseRepository = courses), requestedLevel = 0)
        assertEquals(listOf(PreviewData.goal.origin to PreviewData.progress.currentLevel), courses.calls)
        assertEquals(CoursesState.Loaded(listOf(PreviewData.course)), vm.state.value.courses)
        assertTrue(vm.state.value.progressLoaded)
        assertFalse(vm.state.value.showingSavedCourses)
    }

    @Test
    fun `requested level overrides progress only when in range`() {
        HomeViewModel(TestContainer(courseRepository = courses), requestedLevel = 3)
        HomeViewModel(TestContainer(courseRepository = courses), requestedLevel = 9)
        assertEquals(listOf(3, PreviewData.progress.currentLevel), courses.calls.map { it.second })
    }

    @Test
    fun `without a goal it uses the demo origin`() {
        HomeViewModel(TestContainer(courseRepository = courses, goalRepository = EmptyGoalRepository()), 0)
        assertEquals(courses.demoOrigin(), courses.calls.single().first)
    }

    @Test
    fun `failing goal flow falls back to the demo origin`() {
        val broken = object : GoalRepository by EmptyGoalRepository() {
            override val goals: Flow<List<GoalRoute>> = flow { throw IllegalStateException("db") }
        }
        val vm = HomeViewModel(TestContainer(courseRepository = courses, goalRepository = broken), 0)
        assertNull(vm.state.value.goal)
        assertEquals(courses.demoOrigin(), courses.calls.single().first)
    }

    @Test
    fun `progress read failure still shows level 1 courses`() {
        val drive = ScriptedDriveRepository(progress = { throw IllegalStateException("db") })
        val vm = HomeViewModel(TestContainer(courseRepository = courses, driveRepository = drive), 0)
        assertNull(vm.state.value.progress)
        assertTrue(vm.state.value.progressLoaded)
        assertEquals(1, vm.state.value.level)
        assertTrue(vm.state.value.courses is CoursesState.Loaded)
    }

    @Test
    fun `no course is empty with a message, other errors are retryable errors`() {
        courses.result = AppResult.Err(AppError.NoCourse("none"))
        val vm = HomeViewModel(TestContainer(courseRepository = courses), 0)
        assertTrue((vm.state.value.courses as CoursesState.Empty).message != null)

        courses.result = AppResult.Err(AppError.Server(500, "INTERNAL", "boom"))
        vm.retry()
        assertTrue(vm.state.value.courses is CoursesState.Error)

        courses.result = AppResult.Ok(listOf(PreviewData.course))
        vm.retry()
        assertTrue(vm.state.value.courses is CoursesState.Loaded)
    }

    @Test
    fun `empty list is empty without a message`() {
        courses.result = AppResult.Ok(emptyList())
        val vm = HomeViewModel(TestContainer(courseRepository = courses), 0)
        assertEquals(CoursesState.Empty(null), vm.state.value.courses)
    }

    @Test
    fun `courses with a demo replay come first and are marked, the rest keep the recommended order`() {
        val a = PreviewData.course.copy(id = "L1-a")
        val b = PreviewData.course.copy(id = "L1-b")
        val demo = PreviewData.course.copy(id = "L1-demo")
        val c = PreviewData.course.copy(id = "L1-c")
        courses.result = AppResult.Ok(listOf(a, b, demo, c))
        val controller = ScriptedDriveController(demoIds = { setOf("L1-demo", "L4-elsewhere") })
        val vm = HomeViewModel(TestContainer(courseRepository = courses, driveController = controller), 0)
        assertEquals(listOf(demo, a, b, c), (vm.state.value.courses as CoursesState.Loaded).courses)
        assertTrue(vm.state.value.hasDemoReplay(demo))
        assertFalse(vm.state.value.hasDemoReplay(a))
    }

    @Test
    fun `demo replay lookup failure still shows the courses`() {
        val controller = ScriptedDriveController(demoIds = { throw IllegalStateException("assets") })
        val vm = HomeViewModel(TestContainer(courseRepository = courses, driveController = controller), 0)
        assertEquals(CoursesState.Loaded(listOf(PreviewData.course)), vm.state.value.courses)
        assertFalse(vm.state.value.hasDemoReplay(PreviewData.course))
    }

    @Test
    fun `tapping a level tab shows that level, a locked level is marked browse-only`() {
        val vm = HomeViewModel(TestContainer(courseRepository = courses), 0) // 진행: 2단계
        vm.selectLevel(3)
        assertEquals(3, vm.state.value.level)
        assertEquals(3, courses.calls.last().second)
        assertTrue(vm.state.value.levelLocked)
        vm.selectLevel(1)
        assertEquals(1, courses.calls.last().second)
        assertFalse(vm.state.value.levelLocked)
        val calls = courses.calls.size
        vm.selectLevel(1) // 같은 단계는 다시 부르지 않는다
        vm.selectLevel(9)
        assertEquals(calls, courses.calls.size)
    }

    @Test
    fun `duplicate course ids are dropped`() {
        courses.result = AppResult.Ok(listOf(PreviewData.course, PreviewData.course.copy(title = "dup")))
        val vm = HomeViewModel(TestContainer(courseRepository = courses), 0)
        assertEquals(1, (vm.state.value.courses as CoursesState.Loaded).courses.size)
    }

    @Test
    fun `cached or bundled courses raise the saved courses notice`() {
        courses.result = AppResult.Ok(listOf(PreviewData.course.copy(source = CourseSource.BUNDLED)))
        val vm = HomeViewModel(TestContainer(courseRepository = courses), 0)
        assertTrue(vm.state.value.showingSavedCourses)
    }

    @Test
    fun `goal skills are passed as the recommendation focus`() {
        HomeViewModel(TestContainer(courseRepository = courses), 0)
        assertEquals(listOf(PreviewData.goal.skills.keys), courses.focuses)
    }

    @Test
    fun `without a goal the focus is empty`() {
        HomeViewModel(TestContainer(courseRepository = courses, goalRepository = EmptyGoalRepository()), 0)
        assertEquals(listOf(emptySet<Skill>()), courses.focuses)
    }

    @Test
    fun `changing goal skills reloads with the new focus, renaming does not`() {
        val goals = EmptyGoalRepository().apply { state.value = listOf(PreviewData.goal) }
        HomeViewModel(TestContainer(courseRepository = courses, goalRepository = goals), 0)
        goals.state.value = listOf(PreviewData.goal.copy(name = "다른 이름"))
        assertEquals(1, courses.focuses.size)
        goals.state.value = listOf(PreviewData.goal.copy(skills = mapOf(Skill.U_TURN to 1, Skill.MERGE to 0)))
        assertEquals(setOf(Skill.U_TURN), courses.focuses.last())
    }

    @Test
    fun `goalSkillsIn lists the goal skills the course practises in screen order`() {
        val vm = HomeViewModel(TestContainer(courseRepository = courses), 0)
        // 목표: 신호 좌회전·합류·지하주차장 / 코스: 신호 좌회전·우회전·어린이보호구역
        assertEquals(listOf(Skill.LEFT_TURN_SIGNALIZED), vm.state.value.goalSkillsIn(PreviewData.course))
        assertTrue(HomeUiState().goalSkillsIn(PreviewData.course).isEmpty())
    }

    @Test
    fun `level 1 rows never say they practise the goal route, levels 2 and 3 still do`() {
        // 1단계(출발·정지)는 목표 경로 기술을 연습하는 단계가 아니라 이 줄이 단계 이름과 어긋난다.
        val vm = HomeViewModel(TestContainer(courseRepository = courses), 0)
        assertTrue(vm.state.value.goalSkillsIn(PreviewData.course.copy(level = 1)).isEmpty())
        assertEquals(listOf(Skill.LEFT_TURN_SIGNALIZED), vm.state.value.goalSkillsIn(PreviewData.course.copy(level = 2)))
        assertEquals(listOf(Skill.LEFT_TURN_SIGNALIZED), vm.state.value.goalSkillsIn(PreviewData.course.copy(level = 3)))
    }

    @Test
    fun `level 4 never asks for recommendations and shows the goal stage`() {
        val goals = EmptyGoalRepository()
        val vm = HomeViewModel(TestContainer(courseRepository = courses, goalRepository = goals), requestedLevel = 4)
        assertEquals(CoursesState.NeedsGoal(hasGoal = false), vm.state.value.courses)

        kotlinx.coroutines.runBlocking { goals.save(PreviewData.goal) }
        assertEquals(CoursesState.NeedsGoal(hasGoal = true), vm.state.value.courses)

        kotlinx.coroutines.runBlocking { goals.save(PreviewData.goal.copy(course = PreviewData.goalCourse)) }
        assertEquals(CoursesState.Loaded(listOf(PreviewData.goalCourse)), vm.state.value.courses)
        assertTrue(courses.calls.isEmpty())
    }

    @Test
    fun `switching to level 4 tab skips recommend, back to level 1 recommends again`() {
        val vm = HomeViewModel(TestContainer(courseRepository = courses), requestedLevel = 1)
        assertEquals(1, courses.calls.size)
        vm.selectLevel(4)
        assertEquals(1, courses.calls.size)
        assertEquals(CoursesState.NeedsGoal(hasGoal = true), vm.state.value.courses)
        vm.selectLevel(1)
        assertEquals(2, courses.calls.size)
    }

    private val seoul = com.taraang.app.core.LatLng(37.41, 127.09)
    private fun located(p: com.taraang.app.core.LatLng?) = com.taraang.app.domain.signal.CurrentLocationSource { p }

    @Test
    fun `the list appears at once from the goal origin, then moves to the current location when it arrives`() {
        val vm = HomeViewModel(TestContainer(courseRepository = courses, location = located(seoul)), 0)
        // 첫 값은 기다리지 않는 목표 출발지, 현재 위치가 확인되면 그 좌표로 한 번 더.
        assertEquals(listOf(PreviewData.goal.origin, seoul), courses.calls.map { it.first })
        assertEquals(com.taraang.app.domain.model.ResolvedOrigin(seoul, com.taraang.app.domain.model.OriginSource.CURRENT), vm.state.value.origin)
    }

    @Test
    fun `a recent current fix is used immediately without a second request`() {
        val container = TestContainer(courseRepository = courses, location = located(seoul))
        kotlinx.coroutines.runBlocking { container.originResolver.warmUp() }
        HomeViewModel(container, 0)
        assertEquals(listOf(seoul), courses.calls.map { it.first })
    }

    @Test
    fun `a slow location check is cancelled by a tab switch and cannot overwrite the new tab`() {
        val gate = kotlinx.coroutines.CompletableDeferred<com.taraang.app.core.LatLng?>()
        val vm = HomeViewModel(
            TestContainer(courseRepository = courses, location = com.taraang.app.domain.signal.CurrentLocationSource { gate.await() }),
            1,
        )
        assertEquals(listOf(PreviewData.goal.origin), courses.calls.map { it.first })
        vm.selectLevel(4)
        gate.complete(seoul)
        assertEquals(listOf(PreviewData.goal.origin), courses.calls.map { it.first })
        assertEquals(4, vm.state.value.level)
        assertEquals(CoursesState.NeedsGoal(hasGoal = true), vm.state.value.courses)
        assertNull(vm.state.value.origin)
    }

    @Test
    fun `while the second request runs the first list stays on screen`() {
        val gate = kotlinx.coroutines.CompletableDeferred<com.taraang.app.core.LatLng?>()
        val vm = HomeViewModel(
            TestContainer(courseRepository = courses, location = com.taraang.app.domain.signal.CurrentLocationSource { gate.await() }),
            0,
        )
        assertTrue(vm.state.value.courses is CoursesState.Loaded)
        assertEquals(com.taraang.app.domain.model.OriginSource.GOAL, vm.state.value.origin?.source)
        gate.complete(seoul)
        assertEquals(com.taraang.app.domain.model.OriginSource.CURRENT, vm.state.value.origin?.source)
        assertTrue(vm.state.value.courses is CoursesState.Loaded)
    }

    @Test
    fun `no location falls back to the goal origin, then the demo origin`() {
        val withGoal = HomeViewModel(TestContainer(courseRepository = courses, location = located(null)), 0)
        assertEquals(PreviewData.goal.origin, courses.calls.last().first)
        assertEquals(com.taraang.app.domain.model.OriginSource.GOAL, withGoal.state.value.origin?.source)

        val noGoal = HomeViewModel(TestContainer(courseRepository = courses, goalRepository = EmptyGoalRepository()), 0)
        assertEquals(courses.demoOrigin(), courses.calls.last().first)
        assertEquals(com.taraang.app.domain.model.OriginSource.DEMO, noGoal.state.value.origin?.source)
    }

    @Test
    fun `a far demo course says so instead of the saved courses notice`() {
        courses.result = AppResult.Ok(listOf(PreviewData.course.copy(source = CourseSource.DEMO_FAR)))
        val vm = HomeViewModel(TestContainer(courseRepository = courses, location = located(seoul)), 0)
        assertTrue(vm.state.value.showingDemoFar)
        assertFalse(vm.state.value.showingSavedCourses)

        courses.result = AppResult.Ok(listOf(PreviewData.course.copy(source = CourseSource.BUNDLED)))
        vm.retry()
        assertFalse(vm.state.value.showingDemoFar)
        assertTrue(vm.state.value.showingSavedCourses)
    }

    @Test
    fun `coming back without moving does not ask for courses again`() {
        val vm = HomeViewModel(TestContainer(courseRepository = courses, location = located(seoul)), 0)
        val before = courses.calls.size
        vm.refreshProgress()
        assertEquals(before, courses.calls.size)
    }

    @Test
    fun `coming back after moving far reloads from the new position`() {
        var here = seoul
        val vm = HomeViewModel(TestContainer(courseRepository = courses, location = com.taraang.app.domain.signal.CurrentLocationSource { here }), 0)
        here = com.taraang.app.core.LatLng(37.50, 127.00)
        vm.refreshProgress()
        assertEquals(listOf(PreviewData.goal.origin, seoul, here), courses.calls.map { it.first })
    }

    @Test
    fun `retry forgets the remembered server failure before asking again`() {
        val vm = HomeViewModel(TestContainer(courseRepository = courses), 0)
        val before = courses.calls.size
        assertEquals(0, courses.forgotServerFailure)
        vm.retry()
        assertEquals(1, courses.forgotServerFailure)
        assertEquals(before + 1, courses.calls.size)
    }

    @Test
    fun `granting location reloads from the current position without clearing the list`() {
        var here: com.taraang.app.core.LatLng? = null
        val vm = HomeViewModel(TestContainer(courseRepository = courses, location = com.taraang.app.domain.signal.CurrentLocationSource { here }), 0)
        assertEquals(com.taraang.app.domain.model.OriginSource.GOAL, vm.state.value.origin?.source)
        here = seoul
        vm.onLocationGranted()
        assertEquals(seoul, courses.calls.last().first)
        assertEquals(com.taraang.app.domain.model.OriginSource.CURRENT, vm.state.value.origin?.source)
    }

    @Test
    fun `demo view shows the bundled demo courses without asking for a location, and goes back to the current position`() {
        // 서울 근처 서버 코스(재생 기록 없음)가 보이는 상태에서 시작한다.
        val vm = HomeViewModel(TestContainer(courseRepository = courses, driveController = ScriptedDriveController(), location = located(seoul)), 0)
        assertTrue(vm.state.value.showDemoToggle)
        val nearbyCalls = courses.calls.size

        vm.showDemoCourses()
        val demo = vm.state.value
        assertTrue(demo.demoView)
        assertEquals(listOf(PreviewData.progress.currentLevel), courses.demoCalls)
        assertEquals(nearbyCalls, courses.calls.size)
        assertEquals("demo-1", (demo.courses as CoursesState.Loaded).courses.single().id)
        assertNull(demo.origin)
        // 고른 시연 코스라 "근처 코스를 못 받았다"는 안내도, 저장된 코스 안내도 띄우지 않는다. 돌아가기 행은 남는다.
        assertFalse(demo.showingDemoFar)
        assertFalse(demo.showingSavedCourses)
        assertTrue(demo.showDemoToggle)

        vm.showNearbyCourses()
        assertFalse(vm.state.value.demoView)
        assertEquals(seoul, courses.calls.last().first)
        assertEquals(com.taraang.app.domain.model.OriginSource.CURRENT, vm.state.value.origin?.source)
        assertEquals(PreviewData.course.id, (vm.state.value.courses as CoursesState.Loaded).courses.single().id)
    }

    @Test
    fun `demo view survives level tabs, level 4 has no toggle`() {
        val vm = HomeViewModel(TestContainer(courseRepository = courses, location = located(seoul)), 1)
        vm.showDemoCourses()
        vm.selectLevel(2)
        assertTrue(vm.state.value.demoView)
        assertEquals(listOf(1, 2), courses.demoCalls)

        vm.selectLevel(4)
        assertFalse(vm.state.value.showDemoToggle)
        vm.showDemoCourses()
        assertEquals(listOf(1, 2), courses.demoCalls)

        vm.selectLevel(3)
        assertEquals(listOf(1, 2, 3), courses.demoCalls)
        assertTrue(vm.state.value.showDemoToggle)
    }

    @Test
    fun `demo view ignores coming back and location grants`() {
        val vm = HomeViewModel(TestContainer(courseRepository = courses, location = located(seoul)), 0)
        vm.showDemoCourses()
        val calls = courses.calls.size
        vm.refreshProgress()
        vm.onLocationGranted()
        assertEquals(calls, courses.calls.size)
        assertTrue(vm.state.value.demoView)
    }

    @Test
    fun `the toggle hides only when a course with a demo replay is already on screen`() {
        val withReplay = ScriptedDriveController(demoIds = { setOf(PreviewData.course.id) })
        fun vm(controller: ScriptedDriveController = ScriptedDriveController(), goals: GoalRepository? = null) = HomeViewModel(
            if (goals == null) TestContainer(courseRepository = courses, driveController = controller, location = located(seoul))
            else TestContainer(courseRepository = courses, driveController = controller, goalRepository = goals),
            0,
        )
        // 재생 기록이 있는 코스가 보이면(부산 근처 번들, 서버 실패로 대신 보인 시연 코스) 같은 정보라 숨긴다.
        listOf(CourseSource.BUNDLED, CourseSource.DEMO_FAR, CourseSource.SERVER).forEach { source ->
            courses.result = AppResult.Ok(listOf(PreviewData.course.copy(source = source)))
            assertFalse("$source", vm(withReplay).state.value.showDemoToggle)
        }
        // 위치를 몰라 시연 출발지로 골랐어도 서버가 만든 코스(재생 기록 없음)면 시연에 닿을 길이 있어야 한다.
        courses.result = AppResult.Ok(listOf(PreviewData.course))
        val demoOrigin = vm(goals = EmptyGoalRepository())
        assertEquals(com.taraang.app.domain.model.OriginSource.DEMO, demoOrigin.state.value.origin?.source)
        assertTrue(demoOrigin.state.value.showDemoToggle)
        // 오프라인 캐시 코스(재생 기록 없음)도 보인다.
        courses.result = AppResult.Ok(listOf(PreviewData.course.copy(source = CourseSource.CACHE)))
        assertTrue(vm().state.value.showDemoToggle)
        // 서버 오류·빈 목록에서도 보인다.
        courses.result = AppResult.Err(AppError.Server(500, "INTERNAL", "boom"))
        assertTrue(vm(withReplay).state.value.showDemoToggle)
        courses.result = AppResult.Ok(emptyList())
        assertTrue(vm(withReplay).state.value.showDemoToggle)
    }

    @Test
    fun `the toggle stays hidden while the list is loading`() {
        val gate = kotlinx.coroutines.CompletableDeferred<AppResult<List<com.taraang.app.domain.model.Course>>>()
        val slow = object : com.taraang.app.domain.repository.CourseRepository by courses {
            override suspend fun recommend(origin: com.taraang.app.core.LatLng, level: Int, focus: Set<Skill>) = gate.await()
        }
        val vm = HomeViewModel(TestContainer(courseRepository = slow, driveController = ScriptedDriveController()), 0)
        assertTrue(vm.state.value.courses is CoursesState.Loading)
        assertFalse(vm.state.value.showDemoToggle)
        gate.complete(AppResult.Ok(listOf(PreviewData.course)))
        assertTrue(vm.state.value.showDemoToggle)
    }

    @Test
    fun `coming back to an error list asks again instead of hanging on loading`() {
        courses.result = AppResult.Err(AppError.Server(500, "INTERNAL", "boom"))
        val vm = HomeViewModel(TestContainer(courseRepository = courses, location = located(seoul)), 0)
        assertTrue(vm.state.value.courses is CoursesState.Error)
        val before = courses.calls.size
        vm.refreshProgress()
        assertTrue(vm.state.value.courses.toString(), vm.state.value.courses is CoursesState.Error)
        assertEquals(before + 1, courses.calls.size)
        // 빈 목록도 같다.
        courses.result = AppResult.Ok(emptyList())
        vm.refreshProgress()
        assertTrue(vm.state.value.courses.toString(), vm.state.value.courses is CoursesState.Empty)
    }

    @Test
    fun `granting location without getting one keeps an error list retryable, not loading`() {
        courses.result = AppResult.Err(AppError.Server(500, "INTERNAL", "boom"))
        val vm = HomeViewModel(TestContainer(courseRepository = courses, location = located(null)), 0)
        assertTrue(vm.state.value.courses is CoursesState.Error)
        vm.onLocationGranted()
        assertTrue(vm.state.value.courses.toString(), vm.state.value.courses is CoursesState.Error)
        // 같은 탭을 눌러도 다시 받는다.
        courses.result = AppResult.Ok(listOf(PreviewData.course))
        vm.selectLevel(vm.state.value.level)
        assertTrue(vm.state.value.courses is CoursesState.Loaded)
    }

    @Test
    fun `the goal row knows when the goal has been read, even when there is none`() {
        assertFalse(HomeUiState().goalLoaded)
        assertTrue(HomeViewModel(TestContainer(courseRepository = courses), 0).state.value.goalLoaded)
        val none = HomeViewModel(TestContainer(courseRepository = courses, goalRepository = EmptyGoalRepository()), 0)
        assertTrue(none.state.value.goalLoaded)
        assertNull(none.state.value.goal)
    }

    @Test
    fun `the presentation demo row opens the course that carries the highlight log, remembered as a demo course`() {
        val id = PreviewData.course.id
        courses.demoResult = AppResult.Ok(listOf(PreviewData.course.copy(source = CourseSource.DEMO_FAR)))
        val controller = ScriptedDriveController(
            assets = { listOf("demo_l1_signal_miss.json", com.taraang.app.ui.UiConfig.PT_HIGHLIGHT_REPLAY) },
            demoIds = { setOf(id) },
        )
        val vm = HomeViewModel(TestContainer(courseRepository = courses, driveController = controller), 0)
        assertEquals(id, vm.state.value.ptDemoCourseId)
        assertTrue(courses.demoCalls.isEmpty())
        // 누르는 순간 그 단계 시연 코스를 다시 기억시킨 뒤(상세가 시연 모드로 열리게) 연다
        val opened = mutableListOf<String>()
        vm.openPtDemo { opened += it }
        assertEquals(listOf(PreviewData.course.level), courses.demoCalls)
        assertEquals(listOf(id), opened)
    }

    @Test
    fun `without the highlight log the presentation demo row is hidden`() {
        val controller = ScriptedDriveController(assets = { listOf("demo_l1_signal_miss.json") }, demoIds = { setOf(PreviewData.course.id) })
        val vm = HomeViewModel(TestContainer(courseRepository = courses, driveController = controller), 0)
        assertNull(vm.state.value.ptDemoCourseId)
        vm.openPtDemo { throw AssertionError("열면 안 됨") }
        val failing = ScriptedDriveController(demoIds = { throw IllegalStateException("assets") })
        assertNull(HomeViewModel(TestContainer(courseRepository = courses, driveController = failing), 0).state.value.ptDemoCourseId)
    }
}
