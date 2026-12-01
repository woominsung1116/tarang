package com.taraang.app.data.course

import com.taraang.app.core.AppError
import com.taraang.app.core.AppResult
import com.taraang.app.core.Clock
import com.taraang.app.core.Geo
import com.taraang.app.core.LatLng
import com.taraang.app.core.Logger
import com.taraang.app.domain.model.Course
import com.taraang.app.domain.model.CourseSource
import com.taraang.app.domain.model.DemoGoal
import com.taraang.app.domain.model.LevelProgress
import com.taraang.app.domain.model.NEARBY_COURSE_M
import com.taraang.app.domain.model.PracticePlace
import com.taraang.app.domain.model.Skill
import com.taraang.app.domain.repository.CourseRepository
import com.taraang.app.data.db.asGoalCourse
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/** 코스 서버. [CourseApiClient]가 구현한다. */
fun interface CourseRemote {
    suspend fun fetch(origin: LatLng, level: Int, focus: Set<Skill>): AppResult<CourseFetch>

    /** 목표 경로 분해(`/v1/route-skills`). 기본은 미지원. */
    suspend fun routeSkills(origin: LatLng, destination: LatLng): AppResult<Map<Skill, Int>> =
        AppResult.Err(AppError.Server(0, SERVER_DISABLED, "경로 분석 미지원"))

    /**
     * 목표 경로 → 4단계 편도 코스(`/v1/goal-course`, ARCHITECTURE.md 4.2). 기본은 미지원.
     * 람다로 만드는 테스트 가짜(fun interface)를 지키려고 [routeSkills]처럼 기본 구현을 둔다. 실패(Err)라 빈 결과로 숨지 않는다.
     */
    suspend fun goalCourse(origin: LatLng, destination: LatLng): AppResult<CourseFetch> =
        AppResult.Err(AppError.Server(0, SERVER_DISABLED, "목표 코스 미지원"))

    /** 1단계 연습 장소(`/v1/practice-places`, 4.4). 기본은 미지원(Err): 홈은 연습 장소 묶음을 숨긴다. */
    suspend fun practicePlaces(origin: LatLng, limit: Int): AppResult<PlaceFetch> =
        AppResult.Err(AppError.Server(0, SERVER_DISABLED, "연습 장소 미지원"))

    /** false면 서버를 부르지 않고 바로 캐시·번들로 간다(서버 주소 미설정). 오류가 아니다. */
    suspend fun isEnabled(): Boolean = true

    /** 서버 실패 기억의 열쇠(서버 주소). 바뀌면 기억한 실패를 쓰지 않는다. 주소 개념이 없는 가짜는 빈 문자열. */
    suspend fun endpointKey(): String = ""

    companion object {
        /** 서버 주소가 없어(release 기본) 서버 기능을 쓸 수 없음. userMessage가 이 코드를 구분해 안내한다. */
        const val SERVER_DISABLED = "SERVER_DISABLED"
    }
}

/** 마지막 성공 응답 원문과 저장 시각. */
data class CachedCourses(val body: String, val savedAtMs: Long)

/** 마지막 성공 응답을 단계별로 보관한다. */
interface CourseCacheStore {
    suspend fun read(level: Int): CachedCourses?
    suspend fun write(level: Int, entry: CachedCourses)
}

/** 연습 장소 마지막 성공 응답 하나(4.4 원문과 저장 시각). 없으면 null. */
interface PlaceCacheStore {
    suspend fun read(): CachedCourses?
    suspend fun write(entry: CachedCourses)

    companion object {
        /** 캐시를 두지 않는 구성(시험). */
        val NONE = object : PlaceCacheStore {
            override suspend fun read(): CachedCourses? = null
            override suspend fun write(entry: CachedCourses) = Unit
        }
    }
}

/** 앱 번들 코스(assets/courses) 원문. */
fun interface BundledCourseSource {
    suspend fun read(): String?
}

/**
 * 서버 → 마지막 성공 캐시 → 번들 순으로 대체한다(ARCHITECTURE.md 3장). 4단계 목표 코스는 [goalCourse](4.2). 예외를 밖으로 던지지 않는다.
 * 모두 실패하면 서버 오류를 그대로 돌려준다(화면은 userMessage로 안내).
 *
 * 캐시 유효기간은 [CACHE_FRESH_MS](24시간). 지난 캐시도 번들보다는 내 위치에 가까우므로 대체로 쓰되
 * [CACHE_MAX_AGE_MS](7일)를 넘으면 버린다. 어느 쪽이든 Course.source=CACHE로 "저장된 코스"임을 표시한다.
 */
class CourseRepositoryImpl(
    private val remote: CourseRemote,
    private val cache: CourseCacheStore,
    private val bundled: BundledCourseSource,
    private val logger: Logger,
    private val clock: Clock = Clock.System,
    /** 캐시·번들 읽기와 JSON 해석을 메인 밖에서 하도록 한다. */
    private val workDispatcher: CoroutineDispatcher = Dispatchers.IO,
    /** 시연 목표 번들(`courses/demo_goal.json`: 4단계 코스 1개 + `demoGoal`). 없으면 시연 목표 없이 동작한다. */
    private val demoGoalBundle: BundledCourseSource = BundledCourseSource { null },
    /** 목표에 저장된 4단계 코스(Room goals.courseJson). [get]이 캐시보다 먼저 찾는다. */
    private val goalCourses: suspend () -> List<Course> = { emptyList() },
    /** 연습 장소 마지막 성공 응답(4.4). 서버 실패 때 근처([NEARBY_COURSE_M])·[CACHE_MAX_AGE_MS] 안이면 쓴다. */
    private val placeCache: PlaceCacheStore = PlaceCacheStore.NONE,
) : CourseRepository {

    private val mutex = Mutex()

    /** 마지막 서버 실패(주소, 시각, 기억 시간, 오류). [forMs] 동안 [recommend]는 서버를 건너뛰고 바로 대체한다. */
    private class ServerFailure(val key: String, val atMs: Long, val forMs: Long, val error: AppError)

    @Volatile
    private var serverFailure: ServerFailure? = null

    /** 연습 장소 엔드포인트만의 실패(5xx·429). 장소 서비스가 바쁜 것으로 코스 추천이 서버를 건너뛰지 않게 따로 둔다. */
    @Volatile
    private var placeFailure: ServerFailure? = null

    /** 최근 추천 결과. 화면이 id로 다시 찾을 수 있게 하되 무한히 쌓이지 않게 오래된 것부터 버린다. */
    private val known = object : LinkedHashMap<String, Course>() {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<String, Course>?) = size > MAX_REMEMBERED
    }
    @Volatile
    private var bundledParsed: ParsedCourses? = null
    @Volatile
    private var demoGoalParsed: DemoGoalBundle? = null

    /** 시연 목표 번들 해석 결과. 코스나 목표 중 하나가 계약에 맞지 않으면 그쪽만 null. */
    private class DemoGoalBundle(val course: Course?, val goal: DemoGoal?)

    /** 앱 시작 시 번들을 미리 읽어 [demoOrigin]이 번들 출발지를 돌려주게 한다. */
    suspend fun warmUp() {
        withContext(workDispatcher) { bundled() }
    }

    /** [focus]는 서버에만 넘긴다. 캐시·번들 대체는 focus와 무관하게 그 단계 코스를 준다. */
    override suspend fun recommend(origin: LatLng, level: Int, focus: Set<Skill>): AppResult<List<Course>> = withContext(workDispatcher) {
        recommendInternal(origin, level, focus)
    }

    /** 목표 경로 분해는 서버 계산값이라 캐시·번들 대체가 없다. 서버를 안 쓰는 빌드면 [CourseRemote.SERVER_DISABLED]. */
    override suspend fun analyzeRoute(origin: LatLng, destination: LatLng): AppResult<Map<Skill, Int>> = withContext(workDispatcher) {
        if (!remote.isEnabled()) return@withContext AppResult.Err(AppError.Server(0, CourseRemote.SERVER_DISABLED, "코스 서버 미사용"))
        safely { remote.routeSkills(origin, destination) }
            .also { if (it is AppResult.Err) logger.w(TAG, "경로 분석 실패: ${it.error.debugMessage}") }
    }

    /**
     * 번들 시연 목표 코스와 출발·도착이 각각 [DEMO_MATCH_M] 안이면 번들을 먼저 쓴다(시연 중 서버가 켜져 있어도 id가 바뀌지 않아
     * 재생 로그와 짝이 맞는다) → 서버 → Err. 목표 경로 계산값이라 캐시 대체는 없다(저장은 목표가 한다).
     */
    override suspend fun goalCourse(origin: LatLng, destination: LatLng): AppResult<Course> = withContext(workDispatcher) {
        demoGoalBundle()?.course
            ?.takeIf { Geo.distanceM(it.origin, origin) <= DEMO_MATCH_M && Geo.distanceM(it.destination, destination) <= DEMO_MATCH_M }
            ?.let { return@withContext AppResult.Ok(remember(it)) }
        if (!remote.isEnabled()) return@withContext AppResult.Err(AppError.Server(0, CourseRemote.SERVER_DISABLED, "코스 서버 미사용"))
        // 목표 분석은 사용자가 누른 동작이라 실패 기억과 무관하게 바로 시도한다. 결과는 기억에 반영한다.
        val key = endpointKey()
        when (val server = safely { remote.goalCourse(origin, destination) }) {
            is AppResult.Ok -> {
                serverFailure = null
                server.value.parsed.courses.singleOrNull()?.let { AppResult.Ok(remember(it)) }
                    ?: AppResult.Err(AppError.Server(200, "BAD_RESPONSE", "목표 코스 응답에 코스 1개가 아님"))
            }
            is AppResult.Err -> {
                noteServerFailure(key, server.error)
                logger.w(TAG, "목표 코스 실패: ${server.error.debugMessage}")
                server
            }
        }
    }

    override fun forgetServerFailure() {
        serverFailure = null
        placeFailure = null
    }

    private suspend fun endpointKey(): String = safely { AppResult.Ok(remote.endpointKey()) }.let { (it as? AppResult.Ok)?.value }.orEmpty()

    /**
     * 기억하는 실패와 시간: 서버에 닿지 못함(연결 거부·이름 확인 실패·시간 초과·네트워크)은 [SERVER_FAILURE_MEMORY_MS],
     * 서버가 살아 있지만 지금 받지 못함(5xx: 붐빌 때 주는 503 포함, 429 접속 한도)은 [SERVER_BUSY_MEMORY_MS]만.
     * 404 NO_COURSE·400은 서버가 정상으로 답한 것이라 기억하지 않는다. 앱은 서버 오류 code가 아니라 HTTP 상태로만 구분한다.
     */
    private fun noteServerFailure(key: String, error: AppError) {
        failureMemory(key, error)?.let { serverFailure = it }
    }

    private fun failureMemory(key: String, error: AppError): ServerFailure? {
        val forMs = when {
            error is AppError.Network || error is AppError.Timeout -> SERVER_FAILURE_MEMORY_MS
            error is AppError.Server && (error.httpStatus >= 500 || error.httpStatus == HTTP_TOO_MANY_REQUESTS) -> SERVER_BUSY_MEMORY_MS
            else -> return null
        }
        return ServerFailure(key, clock.nowMs(), forMs, error)
    }

    /**
     * 연습 장소 실패: 서버에 닿지 못함(연결·시간 초과)은 서버 전체의 일이라 공용 기억에, 서버가 답했지만 바쁨(5xx·429)은
     * 장소 엔드포인트의 일이라 장소 기억([placeFailure])에만 남긴다.
     */
    private fun notePlaceFailure(key: String, error: AppError) {
        val memory = failureMemory(key, error) ?: return
        if (error is AppError.Network || error is AppError.Timeout) serverFailure = memory else placeFailure = memory
    }

    override suspend fun demoGoal(): DemoGoal? = withContext(workDispatcher) { demoGoalBundle()?.goal }

    private suspend fun recommendInternal(origin: LatLng, level: Int, focus: Set<Skill>): AppResult<List<Course>> {
        if (!remote.isEnabled()) {
            loadCached(level, near = origin)?.let { return remember(it) }
            loadBundled(level, origin)?.let { return remember(it) }
            return AppResult.Err(AppError.NoCourse("코스 서버 미사용, 저장·번들 코스 없음"))
        }
        val key = endpointKey()
        val remembered = serverFailure?.takeIf { it.key == key && clock.nowMs() - it.atMs in 0 until it.forMs }
        if (remembered != null) {
            logger.d(TAG, "최근 서버 실패를 기억해 바로 대체(L$level)")
            loadCached(level, near = origin)?.let { return remember(it) }
            loadBundled(level, origin)?.let { return remember(it) }
            return AppResult.Err(remembered.error)
        }
        val serverError = when (val server = safely { remote.fetch(origin, level, focus) }) {
            is AppResult.Ok -> {
                serverFailure = null
                val parsed = server.value.parsed
                if (parsed.dropped > 0) logger.w(TAG, "서버 응답에서 검증 실패 코스 ${parsed.dropped}개 버림")
                // 요청한 단계가 아닌 코스는 쓰지 않는다(서버를 믿지 않는다).
                val courses = parsed.courses.filter { it.level == level }
                if (courses.isNotEmpty()) {
                    safely { cache.write(level, CachedCourses(server.value.body, clock.nowMs())); AppResult.Ok(Unit) }
                        .let { if (it is AppResult.Err) logger.w(TAG, "코스 캐시 저장 실패: ${it.error.debugMessage}") }
                    return remember(courses)
                }
                AppError.NoCourse("서버 응답에 L$level 코스 없음")
            }
            is AppResult.Err -> server.error.also { noteServerFailure(key, it) }
        }
        logger.w(TAG, "서버 코스 실패, 대체 사용: ${serverError.debugMessage}")

        loadCached(level, near = origin)?.let { return remember(it) }
        loadBundled(level, origin)?.let { return remember(it) }
        return AppResult.Err(serverError)
    }

    override suspend fun get(courseId: String): Course? = withContext(workDispatcher) { find(courseId) }

    /**
     * 목표에 저장된 코스가 먼저다: 저장할 때 제목(목표 이름)·도착 좌표를 덮어쓰므로, [goalCourse]가 [known]에 넣은 저장 전 판(번들 제목)이나
     * 시연 번들보다 그 판이 맞다. 시연 목표 코스는 번들과 저장본의 id가 같다. 목표 코스는 Room에 있어 캐시(7일)가 지나도 남는다.
     */
    private suspend fun find(courseId: String): Course? {
        safely { AppResult.Ok(goalCourses()) }.let { (it as? AppResult.Ok)?.value }?.firstOrNull { it.id == courseId }
            ?.let { return it.asGoalCourse() }
        mutex.withLock { known[courseId] }?.let { return it }
        (1..4).forEach { level -> loadCached(level)?.firstOrNull { it.id == courseId }?.let { return it } }
        bundled()?.courses?.firstOrNull { it.id == courseId }?.let { return it }
        return demoGoalBundle()?.course?.takeIf { it.id == courseId }
    }

    override fun demoOrigin(): LatLng = bundledParsed?.origin ?: DEFAULT_DEMO_ORIGIN

    /** 마지막으로 보여 준 연습 장소(장소 상세가 id로 찾는다). 화면 하나 분량이라 마지막 응답만 둔다. */
    @Volatile
    private var knownPlaces: List<PracticePlace> = emptyList()

    /**
     * 연습 장소(ARCHITECTURE.md 4.4): 서버 → 근처의 마지막 성공 캐시. 번들은 없다(장소는 지역마다 다르다).
     * 서버 실패 기억은 코스와 같은 기억을 쓴다(같은 서버, 3장): 기억 중이면 서버를 부르지 않고 캐시로, 404(장소 없음·기능 꺼짐)·400은 기억하지 않는다.
     * 캐시에서 꺼낸 장소는 "지금 운영 중"(`openNow`)을 모른다(받은 시각의 값이라).
     * 장소가 없으면 [AppError.NoCourse], 그 밖의 실패는 서버 오류를 그대로 준다. 화면은 둘 다 그 묶음만 숨긴다.
     */
    override suspend fun practicePlaces(origin: LatLng): AppResult<List<PracticePlace>> = withContext(workDispatcher) {
        val result = practicePlacesInternal(origin)
        if (result is AppResult.Ok) knownPlaces = result.value
        result
    }

    override suspend fun practicePlace(id: String): PracticePlace? = knownPlaces.firstOrNull { it.id == id }

    private suspend fun practicePlacesInternal(origin: LatLng): AppResult<List<PracticePlace>> {
        if (!remote.isEnabled()) {
            return loadCachedPlaces(origin)?.let { AppResult.Ok(it) } ?: AppResult.Err(AppError.NoCourse("코스 서버 미사용, 저장된 장소 없음"))
        }
        val key = endpointKey()
        val remembered = listOfNotNull(placeFailure, serverFailure).firstOrNull { it.key == key && clock.nowMs() - it.atMs in 0 until it.forMs }
        if (remembered != null) {
            logger.d(TAG, "최근 서버 실패를 기억해 장소는 저장본으로")
            return loadCachedPlaces(origin)?.let { AppResult.Ok(it) } ?: AppResult.Err(remembered.error)
        }
        val error = when (val server = safely { remote.practicePlaces(origin, PLACE_LIMIT) }) {
            is AppResult.Ok -> {
                // 서버에 닿았다: 장소 기억과 "닿지 못함" 기억만 지운다(코스 엔드포인트의 바쁨은 코스가 다시 확인한다).
                placeFailure = null
                serverFailure = serverFailure?.takeIf { it.error is AppError.Server }
                val parsed = server.value.parsed
                if (parsed.dropped > 0) logger.w(TAG, "연습 장소 응답에서 검증 실패 ${parsed.dropped}곳 버림")
                if (parsed.places.isNotEmpty()) {
                    safely { placeCache.write(CachedCourses(server.value.body, clock.nowMs())); AppResult.Ok(Unit) }
                        .let { if (it is AppResult.Err) logger.w(TAG, "장소 캐시 저장 실패: ${it.error.debugMessage}") }
                    return AppResult.Ok(parsed.places)
                }
                AppError.NoCourse("연습 장소 응답이 비었음")
            }
            is AppResult.Err -> server.error.also { notePlaceFailure(key, it) }
        }
        // 장소 없음(404)은 서버가 정상으로 답한 것: 옛 저장본으로 덮지 않는다(장소가 없어졌거나 기능을 껐다).
        if (error is AppError.NoCourse) return AppResult.Err(error)
        logger.w(TAG, "연습 장소 실패, 저장본 확인: ${error.debugMessage}")
        return loadCachedPlaces(origin)?.let { AppResult.Ok(it) } ?: AppResult.Err(error)
    }

    /** 코스 캐시와 같은 규칙: [CACHE_MAX_AGE_MS] 안, 받은 출발지가 [near]에서 [NEARBY_COURSE_M] 안. 깨졌으면 없는 것. */
    private suspend fun loadCachedPlaces(near: LatLng): List<PracticePlace>? {
        val entry = safely { AppResult.Ok(placeCache.read()) }.let { (it as? AppResult.Ok)?.value } ?: return null
        if (clock.nowMs() - entry.savedAtMs !in 0..CACHE_MAX_AGE_MS) return null
        val parsed = (PracticePlaceJson.parse(entry.body) as? AppResult.Ok)?.value ?: return null
        if (Geo.distanceM(parsed.origin, near) > NEARBY_COURSE_M) return null
        return parsed.places.map { it.copy(openNow = null, distanceM = Geo.distanceM(near, it.position).toInt()) }.takeIf { it.isNotEmpty() }
    }

    private suspend fun remember(course: Course): Course {
        mutex.withLock { known[course.id] = course }
        return course
    }

    private suspend fun remember(courses: List<Course>): AppResult<List<Course>> {
        mutex.withLock { courses.forEach { known[it.id] = it } }
        return AppResult.Ok(courses)
    }

    /**
     * [near]가 있으면 그 출발지에서 [NEARBY_COURSE_M] 안에서 받은 캐시만 쓴다(다른 지역에서 받은 코스를 "가까운 코스"로 내놓지 않는다).
     * 캐시 파일 형식은 그대로다: 본문(4.1)의 `origin`이 받을 때의 출발지라 그것으로 잰다. [get]의 id 찾기는 거리를 보지 않는다.
     */
    private suspend fun loadCached(level: Int, near: LatLng? = null): List<Course>? {
        val entry = safely { AppResult.Ok(cache.read(level)) }.let { (it as? AppResult.Ok)?.value } ?: return null
        val ageMs = clock.nowMs() - entry.savedAtMs
        if (ageMs > CACHE_MAX_AGE_MS) {
            logger.d(TAG, "코스 캐시가 너무 오래돼 무시(L$level)")
            return null
        }
        if (ageMs !in 0..CACHE_FRESH_MS) logger.d(TAG, "유효기간 지난 캐시를 대체로 사용(L$level)")
        return when (val parsed = CourseJson.parse(entry.body, CourseSource.CACHE)) {
            is AppResult.Ok -> {
                if (near != null && Geo.distanceM(parsed.value.origin, near) > NEARBY_COURSE_M) {
                    logger.d(TAG, "다른 지역 캐시라 무시(L$level, 캐시 ${parsed.value.origin.redact()}, 요청 ${near.redact()})")
                    return null
                }
                parsed.value.courses.filter { it.level == level }.takeIf { it.isNotEmpty() }
            }
            is AppResult.Err -> {
                logger.w(TAG, "코스 캐시 손상, 무시: ${parsed.error.debugMessage}")
                null
            }
        }
    }

    /**
     * 요청 단계가 번들에 없으면 시연이 막히지 않도록 번들 전체를 준다(각 Course.level로 구분 가능).
     * 4단계(내 길)는 예외: 1~3단계 코스를 섞지 않는다. 4단계 탭은 목표 코스로 그린다(ARCHITECTURE.md 6장).
     * 번들 출발지가 [origin]에서 [NEARBY_COURSE_M]보다 멀면 시연이 막히지 않게 그래도 주되 출처를 [CourseSource.DEMO_FAR]로 바꿔
     * "근처 코스"와 구분한다. 시연 출발지([demoOrigin])로 고르면 번들 그대로(BUNDLED)다.
     */
    private suspend fun loadBundled(level: Int, origin: LatLng): List<Course>? {
        val parsed = bundled() ?: return null
        val chosen = bundledAt(parsed, level) ?: return null
        if (Geo.distanceM(parsed.origin, origin) <= NEARBY_COURSE_M) return chosen
        logger.d(TAG, "요청 위치 근처 코스가 없어 먼 시연 번들 사용(L$level, 요청 ${origin.redact()})")
        return chosen.map { it.copy(source = CourseSource.DEMO_FAR) }
    }

    /** 그 단계 번들 코스. 없으면 1~3단계는 번들 전체, 4단계는 null([loadBundled] 규칙). */
    private fun bundledAt(parsed: ParsedCourses, level: Int): List<Course>? {
        val all = parsed.courses.takeIf { it.isNotEmpty() } ?: return null
        val atLevel = all.filter { it.level == level }
        return when {
            atLevel.isNotEmpty() -> atLevel
            level == LevelProgress.MAX_LEVEL -> null
            else -> all
        }
    }

    override suspend fun demoCourses(level: Int): AppResult<List<Course>> = withContext(workDispatcher) {
        val chosen = bundled()?.let { bundledAt(it, level) }
            ?: return@withContext AppResult.Err(AppError.NoCourse("L$level 시연 코스 없음"))
        remember(chosen.map { it.copy(source = CourseSource.DEMO_FAR) })
    }

    private suspend fun demoGoalBundle(): DemoGoalBundle? {
        demoGoalParsed?.let { return it }
        val text = safely { AppResult.Ok(demoGoalBundle.read()) }.let { (it as? AppResult.Ok)?.value } ?: return null
        val course = when (val parsed = CourseJson.parse(text, CourseSource.BUNDLED)) {
            is AppResult.Ok -> parsed.value.courses.singleOrNull()
                ?.takeIf { it.level == LevelProgress.MAX_LEVEL && it.id.startsWith(CourseApiClient.GOAL_COURSE_ID_PREFIX) }
            is AppResult.Err -> null
        }
        val goal = CourseJson.parseDemoGoal(text)
        if (course == null || goal == null) logger.e(TAG, "시연 목표 번들 일부 무시(코스 ${course != null}, 목표 ${goal != null})")
        return DemoGoalBundle(course, goal).also { demoGoalParsed = it }
    }

    private suspend fun bundled(): ParsedCourses? {
        bundledParsed?.let { return it }
        val text = safely { AppResult.Ok(bundled.read()) }.let { (it as? AppResult.Ok)?.value } ?: return null
        return when (val parsed = CourseJson.parse(text, CourseSource.BUNDLED)) {
            is AppResult.Ok -> parsed.value.also { bundledParsed = it }
            is AppResult.Err -> {
                logger.e(TAG, "번들 코스 해석 실패: ${parsed.error.debugMessage}")
                null
            }
        }
    }

    /** 저장소 경계: 구현체 예외를 결과로 바꾼다. 취소는 다시 던진다. */
    private suspend fun <T> safely(block: suspend () -> AppResult<T>): AppResult<T> =
        try {
            block()
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            AppResult.Err(AppError.Unexpected(e.javaClass.simpleName))
        }

    companion object {
        private const val TAG = "CourseRepo"
        const val CACHE_FRESH_MS = 24 * 60 * 60 * 1000L
        const val CACHE_MAX_AGE_MS = 7 * CACHE_FRESH_MS
        private const val MAX_REMEMBERED = 50
        /** 연습 장소 요청 개수(4.4 limit 기본값). */
        const val PLACE_LIMIT = 3
        /** 시연 목표와 같은 경로로 보는 출발·도착 거리. 서버로 보내는 좌표 반올림(약 100m)보다 넉넉하게. */
        const val DEMO_MATCH_M = 200.0
        /**
         * 서버 도달 실패를 기억하는 시간. 단계 탭을 바꿀 때마다 꺼진 서버를 다시 두드리거나, 응답 없이 멈춘 서버(8초 × 3회)를
         * 탭마다 기다리지 않게 한다. 다시 시도·주소 변경·성공 때는 바로 지운다.
         */
        const val SERVER_FAILURE_MEMORY_MS = 60_000L
        /** 붐빔(5xx·429)은 "잠시 후 다시"라 짧게: 단계 탭을 연달아 눌러도 서버에 몰리지 않을 만큼만. */
        const val SERVER_BUSY_MEMORY_MS = 10_000L
        private const val HTTP_TOO_MANY_REQUESTS = 429
        /** 번들을 아직 못 읽었을 때 쓰는 부산대 정문 근처. */
        val DEFAULT_DEMO_ORIGIN = LatLng(35.2310, 129.0840)
    }
}
