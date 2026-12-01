package com.taraang.app.ui.place

import com.taraang.app.core.AppError
import com.taraang.app.core.AppResult
import com.taraang.app.core.Clock
import com.taraang.app.core.LatLng
import com.taraang.app.domain.model.Course
import com.taraang.app.domain.model.DriveEvent
import com.taraang.app.domain.model.DriveEventType
import com.taraang.app.domain.model.DriveSession
import com.taraang.app.domain.model.DriveSummary
import com.taraang.app.domain.model.HOME_AREA_COURSE_ID
import com.taraang.app.domain.model.HomeArea
import com.taraang.app.domain.model.PlaceApproach
import com.taraang.app.domain.model.PlaceKind
import com.taraang.app.domain.model.PracticeAreaKind
import com.taraang.app.domain.model.PracticePlace
import com.taraang.app.domain.model.SignalMode
import com.taraang.app.domain.model.toPracticeCourse
import com.taraang.app.domain.repository.CourseRepository
import com.taraang.app.domain.repository.LiveDriveState
import com.taraang.app.domain.signal.CurrentLocationSource
import com.taraang.app.ui.BUSAN_NIGHT_MS
import com.taraang.app.ui.MainDispatcherRule
import com.taraang.app.ui.MemoryHomeAreaRepository
import com.taraang.app.ui.RecordingCourseRepository
import com.taraang.app.ui.ScriptedDriveController
import com.taraang.app.ui.TestContainer
import com.taraang.app.ui.course.CourseDetailViewModel
import com.taraang.app.ui.drive.DriveViewModel
import com.taraang.app.ui.drive.StartNotice
import com.taraang.app.ui.home.HomeViewModel
import com.taraang.app.ui.homearea.HomeAreaEditViewModel
import com.taraang.app.ui.navi
import com.taraang.app.ui.naviOk
import com.taraang.app.ui.navigation.PlaceDetailRoute
import com.taraang.app.ui.preview.FakeCourseRepository
import com.taraang.app.ui.preview.PreviewData
import com.taraang.app.ui.review.ReviewSummary
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test

/** 1단계 장소(연습 장소·내 단지) 화면 규칙: 홈 묶음, 장소 상세, 내 단지 등록, 시간대 안내, 주행 화면 안내, 장소 복기. */
class PlaceScreensTest {
    @get:Rule val main = MainDispatcherRule()

    private val busan = LatLng(35.2310, 129.0840)
    private val place = PracticePlace(
        "pp-1", "OO공영주차장", PlaceKind.UNDERGROUND_LOT, LatLng(35.232, 129.085), LatLng(35.2321, 129.0851),
        capacity = 120, free = true, openNow = null, hours = "평일 09:00-18:00", distanceM = 850,
        approach = PlaceApproach(1020, true, listOf("입구 앞 비보호 좌회전")),
    )
    private val courses = RecordingCourseRepository().apply { placesResult = AppResult.Ok(listOf(place)) }

    // --- 홈 ---

    @Test
    fun `level one shows places before courses, other levels and failures hide the group`() {
        val vm = HomeViewModel(TestContainer(courseRepository = courses), requestedLevel = 1)
        assertEquals(listOf(place), vm.state.value.places)
        assertTrue(vm.state.value.showPlaces)
        // 장소는 코스와 같은 출발지로 받는다.
        assertEquals(courses.calls.last().first, courses.placeCalls.single())

        vm.selectLevel(2)
        assertTrue(vm.state.value.places.isEmpty())
        assertFalse(vm.state.value.showPlaces)

        courses.placesResult = AppResult.Err(AppError.Network("down"))
        vm.selectLevel(1)
        assertFalse("실패면 묶음만 숨긴다", vm.state.value.showPlaces)
        assertTrue("코스 목록은 그대로", vm.state.value.courses is com.taraang.app.ui.home.CoursesState.Loaded)
    }

    @Test
    fun `my complex appears only when registered and only on level one`() {
        val homes = MemoryHomeAreaRepository()
        courses.placesResult = AppResult.Err(AppError.NoCourse("NO_PLACE"))
        val vm = HomeViewModel(TestContainer(courseRepository = courses, homeAreaRepository = homes), requestedLevel = 1)
        assertFalse(vm.state.value.showPlaces)
        homes.state.value = HomeArea(busan, 200, 1)
        assertTrue(vm.state.value.showPlaces)
        vm.showDemoCourses()
        assertFalse("시연 보기 중에는 숨긴다", vm.state.value.showPlaces)
    }

    // --- 장소 상세 ---

    @Test
    fun `place detail starts a place session without navi and sends the entrance on request`() {
        val controller = ScriptedDriveController()
        val sent = mutableListOf<Triple<LatLng, List<LatLng>, String>>()
        val container = TestContainer(
            courseRepository = courses, driveController = controller,
            navigationLauncher = navi { d, w, t -> sent += Triple(d, w, t); naviOk() },
        )
        // 홈이 받은 장소를 상세가 id로 찾는다.
        HomeViewModel(container, requestedLevel = 1)
        val vm = PlaceDetailViewModel(container, "pp-1", "내 단지")
        val state = vm.state.value
        assertEquals(place, state.place)
        assertEquals("P-pp-1", state.course?.id)
        assertTrue(state.canSendToNavi)
        assertFalse(state.night)

        vm.sendEntranceToNavi()
        assertEquals(listOf(Triple(place.entrance!!, emptyList<LatLng>(), place.name)), sent)
        assertTrue("입구 안내는 주행을 시작하지 않는다", controller.starts.isEmpty())

        vm.startPractice()
        assertEquals(listOf(Triple("P-pp-1", SignalMode.LIVE, null as String?)), controller.starts)
        assertEquals(com.taraang.app.domain.model.GuidanceInput.COURSE_LINE, controller.liveStarts.single().guidanceInput)
    }

    @Test
    fun `parking practice starts from the place with the chosen kind and side`() {
        val controller = ScriptedDriveController()
        val container = TestContainer(courseRepository = courses, driveController = controller)
        HomeViewModel(container, requestedLevel = 1)
        val setup = com.taraang.app.domain.model.ParkingSetup(com.taraang.app.domain.model.ParkingManeuver.REVERSE_BAY, com.taraang.app.domain.model.ParkingSide.LEFT)
        // 개발 스위치가 꺼져 있으면(기본) 버튼이 없고 시작도 하지 않는다.
        val off = PlaceDetailViewModel(container, "pp-1", "내 단지")
        assertFalse(off.state.value.parkingEnabled)
        off.startPractice(setup)
        assertTrue(controller.starts.isEmpty())
        val vm = PlaceDetailViewModel(container, "pp-1", "내 단지", parkingEnabled = true)
        assertTrue(vm.state.value.parkingEnabled)
        vm.startPractice(setup)
        assertEquals("P-pp-1~park-REVERSE_BAY-LEFT", controller.starts.single().first)
        assertEquals(SignalMode.LIVE, controller.starts.single().second)
        assertFalse(vm.state.value.parkingNoSignalBefore)
    }

    @Test
    fun `the parking picker tells when the last practice got no parking signals`() = kotlinx.coroutines.runBlocking {
        val db = com.taraang.app.data.FakeDriveDb()
        val repo = db.repo()
        val s = (repo.startSession(com.taraang.app.feedback.testCourse(), SignalMode.LIVE) as AppResult.Ok).value
        val none = com.taraang.app.domain.model.ParkingResult(
            s.id, com.taraang.app.domain.model.ParkingManeuver.REVERSE_BAY, com.taraang.app.domain.model.ParkingSide.LEFT,
            false, 0, null, 0, 0, 0, null, signalLost = true,
        )
        repo.saveParkingResult(none)
        val container = TestContainer(courseRepository = courses, driveController = ScriptedDriveController(), driveRepository = repo)
        HomeViewModel(container, requestedLevel = 1)
        assertTrue(PlaceDetailViewModel(container, "pp-1", "내 단지", parkingEnabled = true).state.value.parkingNoSignalBefore)
        // 스위치가 꺼져 있으면 읽지 않는다.
        assertFalse(PlaceDetailViewModel(container, "pp-1", "내 단지").state.value.parkingNoSignalBefore)
    }

    @Test
    fun `the chosen parking setup survives process death while the permission is asked`() {
        val setup = com.taraang.app.domain.model.ParkingSetup(com.taraang.app.domain.model.ParkingManeuver.EXIT_PARALLEL, com.taraang.app.domain.model.ParkingSide.LEFT)
        assertEquals(setup, decodeParkingSetup(encodeParkingSetup(setup)))
        assertEquals(null, decodeParkingSetup("??"))
    }

    @Test
    fun `place detail shows the error and stays when the drive cannot start or navi fails`() {
        val controller = ScriptedDriveController(startResult = AppResult.Err(AppError.Unexpected("x")))
        val container = TestContainer(
            courseRepository = courses, driveController = controller,
            navigationLauncher = navi { _, _, _ -> AppResult.Err(AppError.Navigation("NO_SDK", "x")) },
        )
        HomeViewModel(container, requestedLevel = 1)
        val vm = PlaceDetailViewModel(container, "pp-1", "내 단지")
        vm.startPractice()
        assertTrue(vm.state.value.errorMessage != null)
        assertFalse(vm.state.value.starting)
        vm.dismissError()
        vm.sendEntranceToNavi()
        assertTrue(vm.state.value.errorMessage != null)
        assertFalse(vm.state.value.sendingToNavi)
    }

    @Test
    fun `my complex detail uses the registered area, no navi button, and an unknown id is not found`() {
        val homes = MemoryHomeAreaRepository(HomeArea(busan, 300, 1))
        val vm = PlaceDetailViewModel(TestContainer(homeAreaRepository = homes), PlaceDetailRoute.HOME_AREA, "내 단지")
        val course = vm.state.value.course!!
        assertEquals(HOME_AREA_COURSE_ID, course.id)
        assertEquals("내 단지", course.title)
        assertEquals(PracticeAreaKind.HOME_COMPLEX, course.area?.kind)
        assertEquals(300.0, course.area!!.radiusM, 0.0)
        assertFalse(vm.state.value.canSendToNavi)

        val missing = PlaceDetailViewModel(TestContainer(), "pp-unknown", "내 단지")
        assertFalse(missing.state.value.loading)
        assertNull(missing.state.value.course)
    }

    @Test
    fun `place detail shows the night line only in the dark`() {
        val container = TestContainer(courseRepository = courses, clock = Clock { BUSAN_NIGHT_MS })
        HomeViewModel(container, requestedLevel = 1)
        assertTrue(PlaceDetailViewModel(container, "pp-1", "내 단지").state.value.night)
    }

    // --- 코스 상세 시간대 안내 ---

    @Test
    fun `course detail shows the night line for levels one and two only`() {
        fun night(level: Int, clock: Long): Boolean {
            val repo = object : CourseRepository by FakeCourseRepository() {
                override suspend fun get(courseId: String): Course = PreviewData.course.copy(level = level)
            }
            return CourseDetailViewModel(TestContainer(courseRepository = repo, clock = Clock { clock }), PreviewData.course.id, main.dispatcher)
                .state.value.night
        }
        assertTrue(night(1, BUSAN_NIGHT_MS))
        assertTrue(night(2, BUSAN_NIGHT_MS))
        assertFalse(night(3, BUSAN_NIGHT_MS))
        assertFalse(night(4, BUSAN_NIGHT_MS))
        assertFalse(night(1, com.taraang.app.ui.BUSAN_NOON_MS))
    }

    // --- 내 단지 등록 ---

    @Test
    fun `registering uses the current position only, then saves the chosen radius`() {
        val homes = MemoryHomeAreaRepository()
        val here = LatLng(35.24, 129.09)
        val vm = HomeAreaEditViewModel(TestContainer(homeAreaRepository = homes, location = CurrentLocationSource { here }))
        assertFalse(vm.state.value.canSave)
        vm.useCurrentLocation()
        assertEquals(here, vm.state.value.center)
        vm.selectRadius(300)
        vm.selectRadius(123) // 선택지 밖은 무시
        assertEquals(300, vm.state.value.radiusM)
        vm.save()
        assertEquals(HomeArea(here, 300, com.taraang.app.ui.BUSAN_NOON_MS), homes.state.value)
    }

    @Test
    fun `unknown position is reported and the goal or demo origin is never used as the complex`() {
        val vm = HomeAreaEditViewModel(TestContainer(homeAreaRepository = MemoryHomeAreaRepository(), location = CurrentLocationSource.Unknown))
        vm.useCurrentLocation()
        assertTrue(vm.state.value.locateFailed)
        assertNull(vm.state.value.center)
        assertFalse(vm.state.value.canSave)
    }

    @Test
    fun `a registered complex loads, can be deleted, and a save failure is shown`() {
        val homes = MemoryHomeAreaRepository(HomeArea(busan, 100, 1))
        val vm = HomeAreaEditViewModel(TestContainer(homeAreaRepository = homes))
        assertTrue(vm.state.value.registered)
        assertEquals(100, vm.state.value.radiusM)
        homes.saveResult = AppResult.Err(AppError.Storage("db"))
        vm.save()
        assertTrue(vm.state.value.errorMessage != null)
        assertFalse(vm.state.value.saving)
        vm.delete()
        assertNull(homes.state.value)
    }

    // --- 주행 화면 ---

    @Test
    fun `leaving the place shows the end suggestion first`() {
        val live = LiveDriveState(outsideArea = true, farFromStartM = 2_000.0)
        assertEquals(StartNotice.LeftPlace, DriveViewModel.toUiState(live, DriveViewModel.Local()).startNotice)
        assertTrue(DriveViewModel.toUiState(live.copy(outsideArea = false), DriveViewModel.Local()).startNotice is StartNotice.FarFromStart)
        val session = DriveSession("s", "P-pp-1", SignalMode.LIVE, 0, null, false)
        assertTrue(DriveViewModel.toUiState(live.copy(session = session), DriveViewModel.Local()).placeSession)
        assertFalse(DriveViewModel.toUiState(live.copy(session = session.copy(courseId = "L1-x")), DriveViewModel.Local()).placeSession)
    }

    // --- 복기 ---

    private fun summary(minutes: Long, maxKmh: Double?, brakes: Int, previous: DriveSummary? = null): DriveSummary {
        val course = place.toPracticeCourse()
        val session = DriveSession("s$minutes", course.id, SignalMode.LIVE, 0, minutes * 60_000, false, courseDistanceM = 0, maxSpeedKmh = maxKmh)
        val events = List(brakes) { DriveEvent(session.id, DriveEventType.HARD_BRAKE, it.toLong(), null, null, "") }
        return DriveSummary(session, course, events, emptyList(), 0, 0, previous)
    }

    @Test
    fun `place review counts time, max speed and hard brakes and compares with last time`() {
        val first = ReviewSummary.place(summary(12, 14.6, 2))
        assertEquals(ReviewSummary.PlaceNumbers(12, 15, 2), first.now)
        assertNull(first.before)
        assertEquals(ReviewSummary.Headline.FirstDrive, first.headline)

        val better = ReviewSummary.place(summary(20, 11.0, 1, previous = summary(12, 14.6, 2)))
        assertEquals(ReviewSummary.Headline.Better(2), better.headline)
        assertEquals(ReviewSummary.PlaceNumbers(12, 15, 2), better.before)
        assertEquals(ReviewSummary.Headline.Mixed(1, 1), ReviewSummary.place(summary(5, 18.0, 0, previous = summary(5, 15.0, 1))).headline)
        assertEquals(ReviewSummary.Headline.Same, ReviewSummary.place(summary(30, 15.0, 1, previous = summary(5, 15.2, 1))).headline)
        // 최고 속도를 모르는 쪽이 있으면 그 항목은 견주지 않는다.
        assertEquals(ReviewSummary.Headline.Worse(1), ReviewSummary.place(summary(5, null, 3, previous = summary(5, 10.0, 1))).headline)
        assertFalse("장소 연습은 일부 주행이 아니다", summary(1, 5.0, 0).partial)
    }

    // --- 표시 ---

    @Test
    fun `tags show only known values in a fixed order`() {
        assertEquals(listOf(PlaceTag.FREE, PlaceTag.UNDERGROUND), place.tags())
        assertEquals(
            listOf(PlaceTag.OPEN_NOW, PlaceTag.PAID),
            place.copy(kind = PlaceKind.SURFACE_LOT, openNow = true, free = false).tags(),
        )
        assertEquals(listOf(PlaceTag.CLOSED_NOW), place.copy(kind = PlaceKind.SURFACE_LOT, openNow = false, free = null).tags())
        assertTrue(place.copy(kind = PlaceKind.SURFACE_LOT, free = null).tags().isEmpty())
    }

    @Test
    fun `the place card shows the server's one approach warning line, or nothing`() {
        assertEquals("입구 앞 비보호 좌회전", place.cardWarning())
        assertNull(place.copy(approach = null).cardWarning())
        assertNull(place.copy(approach = place.approach!!.copy(warnings = emptyList())).cardWarning())
        assertEquals("가는 길에 큰길이 있어요", place.copy(approach = place.approach!!.copy(warnings = listOf("가는 길에 큰길이 있어요", "둘째"))).cardWarning())
    }

    @Test
    fun `area ring is a closed circle of the area radius`() {
        val area = place.toPracticeCourse().area!!
        val ring = area.ring()
        assertEquals(ring.first(), ring.last())
        ring.forEach { assertEquals(area.radiusM, com.taraang.app.core.Geo.distanceM(area.center, it), 1.0) }
    }
}
