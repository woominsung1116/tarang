package com.taraang.app.ui.course

import com.taraang.app.core.AppError
import com.taraang.app.core.AppResult
import com.taraang.app.core.LatLng
import com.taraang.app.core.userMessage
import com.taraang.app.domain.model.LevelProgress
import com.taraang.app.domain.model.SignalMode
import com.taraang.app.domain.repository.LiveStart
import com.taraang.app.domain.signal.NaviStart
import com.taraang.app.domain.signal.NavigationLauncher
import com.taraang.app.ui.MainDispatcherRule
import com.taraang.app.ui.ScriptedDriveController
import com.taraang.app.ui.ScriptedDriveRepository
import com.taraang.app.ui.TestContainer
import com.taraang.app.ui.navi
import com.taraang.app.ui.naviOk
import com.taraang.app.ui.preview.FakeCourseRepository
import com.taraang.app.ui.preview.PreviewData
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test

class CourseDetailViewModelTest {
    @get:Rule val main = MainDispatcherRule()

    private val controller = ScriptedDriveController()
    private val courseId = PreviewData.course.id

    private fun vm(navi: NavigationLauncher = navi { _, _, _ -> naviOk() }) =
        CourseDetailViewModel(TestContainer(driveController = controller, navigationLauncher = navi), courseId, main.dispatcher)

    @Test
    fun `loads the course or reports not found`() {
        assertEquals(PreviewData.course, vm().state.value.course)
        val missing = CourseDetailViewModel(TestContainer(), "nope", main.dispatcher)
        assertFalse(missing.state.value.loading)
        assertNull(missing.state.value.course)
    }

    @Test
    fun `knows whether this course has a demo replay, and stays unknown when the listing fails`() {
        controller.demoIds = { setOf(courseId) }
        assertEquals(true, vm().state.value.hasDemoReplay)
        controller.demoIds = { setOf("other") }
        assertEquals(false, vm().state.value.hasDemoReplay)
        controller.demoIds = { throw java.io.IOException("assets") }
        assertNull(vm().state.value.hasDemoReplay)
    }

    @Test
    fun `navigation start sends the course and starts a live drive`() = runTest {
        var sent: List<LatLng>? = null
        val vm = vm(navi { _, waypoints, _ -> sent = waypoints; naviOk() })
        vm.startWithNavigation()
        assertEquals(PreviewData.course.waypoints, sent)
        assertEquals(listOf(Triple(courseId, SignalMode.LIVE, null)), controller.starts)
        assertEquals(CourseDetailEvent.DriveStarted, vm.events.first())
        assertNull(vm.state.value.starting)
    }

    @Test
    fun `round trip course still sends its origin as the navi destination`() = runTest {
        // Course.destination의 기본값이 origin이라 1~3단계 순환 코스의 내비 요청은 이전과 같아야 한다.
        assertEquals(PreviewData.course.origin, PreviewData.course.destination)
        val sent = mutableListOf<Triple<LatLng, List<LatLng>, String>>()
        vm(navi { destination, waypoints, title -> sent += Triple(destination, waypoints, title); naviOk() }).startWithNavigation()
        assertEquals(listOf(Triple(PreviewData.course.origin, PreviewData.course.waypoints, PreviewData.course.title)), sent)
    }

    @Test
    fun `one way course sends its destination to the navi`() = runTest {
        val arrival = LatLng(35.2205, 129.0868)
        val oneWay = PreviewData.course.copy(destination = arrival)
        var sent: LatLng? = null
        val vm = CourseDetailViewModel(
            TestContainer(
                courseRepository = FakeCourseRepository(AppResult.Ok(listOf(oneWay))),
                driveController = controller,
                navigationLauncher = navi { destination, _, _ -> sent = destination; naviOk() },
            ),
            courseId, main.dispatcher,
        )
        vm.startWithNavigation()
        assertEquals(arrival, sent)
    }

    @Test
    fun `navigation failure does not start a drive and offers replay`() {
        val vm = vm(navi { _, _, _ -> AppResult.Err(AppError.Navigation("NO_NAVI", "x")) })
        vm.startWithNavigation()
        assertTrue(controller.starts.isEmpty())
        assertTrue(vm.state.value.offerReplay)
        assertNotNull(vm.state.value.errorMessage)

        vm.startFallbackReplay()
        assertEquals(listOf(Triple(courseId, SignalMode.REPLAY, "replay/demo_l2.json")), controller.starts)
    }

    @Test
    fun `navigation that never answers still starts the drive and tells the driver to check the navi`() = runTest {
        val vm = vm(navi { _, _, _ -> AppResult.Err(AppError.Navigation(AppError.Navigation.NO_RESPONSE, "timeout")) })
        vm.startWithNavigation()
        assertEquals(listOf(Triple(courseId, SignalMode.LIVE, null)), controller.starts)
        // 안내는 토스트가 아니라 주행 화면이 보여 준다(내비가 앞에 있는 동안 토스트는 안 보인다).
        assertEquals(listOf(LiveStart(naviUnconfirmed = true)), controller.liveStarts)
        assertEquals(CourseDetailEvent.DriveStarted, vm.events.first())
        assertNull(vm.state.value.errorMessage)
    }

    @Test
    fun `foreground service is held before handing off to the navi, and released if no drive starts`() = runTest {
        var callsAtNavi: List<String>? = null
        val vm = vm(navi { _, _, _ -> callsAtNavi = controller.keepAliveCalls.toList(); naviOk() })
        vm.startWithNavigation()
        // 내비가 앞에 오기 전(앱이 아직 앞에 있을 때) 서비스를 켠다.
        assertEquals(listOf("prepare"), callsAtNavi)
        assertEquals(listOf("prepare", "cancel"), controller.keepAliveCalls) // 시작 성공 뒤 cancel은 컨트롤러에서 아무 일도 안 한다

        val failing = ScriptedDriveController()
        val vm2 = CourseDetailViewModel(
            TestContainer(driveController = failing, navigationLauncher = navi { _, _, _ -> AppResult.Err(AppError.Navigation("NO_NAVI", "x")) }),
            courseId, main.dispatcher,
        )
        vm2.startWithNavigation()
        assertEquals(listOf("prepare", "cancel"), failing.keepAliveCalls)
        assertTrue(failing.starts.isEmpty())
    }

    @Test
    fun `the navi's current position is handed to the drive as a hint for the far-start notice`() = runTest {
        val here = LatLng(PreviewData.course.origin.lat + 0.05, PreviewData.course.origin.lon)
        val vm = vm(navi { _, _, _ -> naviOk(here) })
        vm.startWithNavigation()
        assertEquals(CourseDetailEvent.DriveStarted, vm.events.first())
        assertEquals(listOf(LiveStart(positionHint = here)), controller.liveStarts)
    }

    @Test
    fun `locked level course can be browsed and replayed but not driven live`() = runTest {
        val drive = ScriptedDriveRepository(progress = { LevelProgress(1, 0, 3) }) // 코스는 2단계
        var naviCalls = 0
        val vm = CourseDetailViewModel(
            TestContainer(driveController = controller, driveRepository = drive, navigationLauncher = navi { _, _, _ -> naviCalls++; naviOk() }),
            courseId, main.dispatcher,
        )
        assertTrue(vm.state.value.locked)
        vm.startWithNavigation()
        assertEquals(0, naviCalls)
        assertTrue(controller.starts.isEmpty())
        vm.startReplay()
        assertEquals(SignalMode.REPLAY, controller.starts.single().second)

        val ready = ScriptedDriveRepository(progress = { LevelProgress(1, 3, 3) }) // 올라갈 준비가 되면 다음 단계는 열린다
        assertFalse(CourseDetailViewModel(TestContainer(driveRepository = ready), courseId, main.dispatcher).state.value.locked)
    }

    @Test
    fun `second tap while starting is ignored`() {
        val gate = CompletableDeferred<AppResult<NaviStart>>()
        val vm = vm(navi { _, _, _ -> gate.await() })
        vm.startWithNavigation()
        assertEquals(StartAction.NAVI, vm.state.value.starting)
        vm.startWithNavigation()
        vm.startReplay()
        gate.complete(naviOk())
        assertEquals(1, controller.starts.size)
    }

    @Test
    fun `replay with one asset starts, several assets ask, none says missing`() {
        val vm = vm()
        vm.startReplay()
        assertEquals(SignalMode.REPLAY, controller.starts.single().second)
        assertEquals(listOf(courseId), controller.replayQueries)

        controller.assets = { listOf("replay/a.json", "replay/b.json") }
        vm.startReplay()
        assertEquals(listOf("replay/a.json", "replay/b.json"), vm.state.value.replayChoices)
        vm.chooseReplay("replay/b.json")
        assertEquals("replay/b.json", controller.starts.last().third)
        assertTrue(vm.state.value.replayChoices.isEmpty())

        controller.assets = { emptyList() }
        vm.startReplay()
        assertTrue(vm.state.value.replayMissing)
        assertNull(vm.state.value.starting)
    }

    @Test
    fun `asset listing failure counts as no replay instead of crashing`() {
        controller.assets = { throw IllegalStateException("assets") }
        val vm = vm()
        vm.startReplay()
        assertTrue(vm.state.value.replayMissing)
    }

    @Test
    fun `drive start failure that is not about the car does not offer replay`() {
        controller.startResult = AppResult.Err(AppError.Storage("db"))
        val vm = vm()
        vm.startReplay()
        assertNotNull(vm.state.value.errorMessage)
        assertFalse(vm.state.value.offerReplay)
        vm.dismissError()
        assertNull(vm.state.value.errorMessage)
    }

    @Test
    fun `a far demo course hides the navi start and never sends it`() = runTest {
        val far = PreviewData.course.copy(source = com.taraang.app.domain.model.CourseSource.DEMO_FAR)
        var naviCalls = 0
        val repo = object : com.taraang.app.domain.repository.CourseRepository by com.taraang.app.ui.preview.FakeCourseRepository(AppResult.Ok(listOf(far))) {}
        val vm = CourseDetailViewModel(
            TestContainer(courseRepository = repo, driveController = controller, navigationLauncher = navi { _, _, _ -> naviCalls++; naviOk() }),
            courseId, main.dispatcher,
        )
        assertTrue(vm.state.value.demoFar)
        assertFalse(vm.state.value.naviAvailable)
        vm.startWithNavigation()
        assertEquals(0, naviCalls)

        val near = vm(navi { _, _, _ -> naviOk() })
        assertTrue(near.state.value.naviAvailable)
    }

    @Test
    fun `the pre-drive tip uses the last drive's mistakes, else the course's main skill`() {
        assertEquals(PreDriveTip.Practice(com.taraang.app.domain.model.Skill.LEFT_TURN_SIGNALIZED), vm().state.value.preDriveTip)

        val withMistakes = object : com.taraang.app.domain.repository.DriveRepository by com.taraang.app.ui.preview.FakeDriveRepository() {
            override suspend fun lastDriveMistakes(courseId: String, mode: com.taraang.app.domain.model.SignalMode) =
                if (mode == com.taraang.app.domain.model.SignalMode.REPLAY) {
                    AppResult.Ok(List(2) { com.taraang.app.domain.model.PastMistake(com.taraang.app.domain.model.PastMistakeKind.SIGNAL_MISSED, null, 1) })
                } else {
                    AppResult.Ok(emptyList())
                }
        }
        val v = CourseDetailViewModel(TestContainer(driveController = controller, driveRepository = withMistakes), courseId, main.dispatcher)
        assertEquals(PreDriveTip.MissedSignals(2), v.state.value.preDriveTip)
    }
}
