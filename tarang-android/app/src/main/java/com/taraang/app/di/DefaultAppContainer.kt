package com.taraang.app.di

import android.content.Context
import android.os.SystemClock
import com.taraang.app.BuildConfig
import com.taraang.app.feedback.FeedbackConfig
import androidx.datastore.preferences.preferencesDataStore
import com.taraang.app.audio.FeedbackSpeaker
import com.taraang.app.audio.PleosVoiceFeedbackPlayer
import com.taraang.app.audio.SelectingFeedbackSpeaker
import com.taraang.app.audio.VoiceFeedbackPlayer
import com.taraang.app.core.Clock
import com.taraang.app.core.Logger
import com.taraang.app.drive.DriveControllerImpl
import com.taraang.app.drive.ForegroundServiceKeepAlive
import com.taraang.app.data.DriveRepositoryImpl
import com.taraang.app.data.GoalRepositoryImpl
import com.taraang.app.data.HomeAreaRepositoryImpl
import com.taraang.app.data.SettingsRepositoryImpl
import com.taraang.app.data.course.AssetBundledCourses
import com.taraang.app.data.course.CourseApiClient
import com.taraang.app.data.course.CourseRepositoryImpl
import com.taraang.app.data.course.FileCourseCache
import com.taraang.app.data.db.CourseSnapshot
import com.taraang.app.data.db.TaraangDatabase
import com.taraang.app.data.db.transactionRunner
import com.taraang.app.domain.model.OriginResolver
import com.taraang.app.domain.model.SignalMode
import com.taraang.app.domain.repository.DriveController
import com.taraang.app.domain.repository.DriveRepository
import com.taraang.app.domain.repository.GoalRepository
import com.taraang.app.domain.repository.HomeAreaRepository
import com.taraang.app.domain.repository.SettingsRepository
import com.taraang.app.domain.signal.NavigationLauncher
import com.taraang.app.domain.signal.SignalSource
import com.taraang.app.vehicle.AssetReplayAssets
import com.taraang.app.domain.model.VoiceOutput
import com.taraang.app.vehicle.FirstLocationSource
import com.taraang.app.vehicle.FusedCurrentLocationSource
import com.taraang.app.vehicle.PleosCurrentLocationSource
import com.taraang.app.vehicle.PleosFusedLocationPort
import com.taraang.app.vehicle.PleosSpeechEngine
import com.taraang.app.vehicle.RecentLocationSource
import com.taraang.app.vehicle.PleosNavigationLauncher
import com.taraang.app.vehicle.PleosSignalSource
import com.taraang.app.vehicle.ReplaySignalSource
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.launch
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.first
import java.io.File

private val Context.settingsStore by preferencesDataStore(name = "feedback_settings")

/**
 * 앱 전체 의존성. Application이 한 번 만든다. 무거운 객체(DB, TTS, OkHttp)는 처음 쓸 때 만든다.
 * [appScope]는 Application 수명이라 주행 루프가 화면 회전·이동에도 살아 있다.
 */
class DefaultAppContainer(
    context: Context,
    val appScope: CoroutineScope,
    override val logger: Logger,
    /** 벽시계: 저장되는 시각(세션·이벤트·캐시). */
    override val clock: Clock = Clock.System,
    /** 단조 시계: 엔진 틱·신호 시각·리플레이 진행. 벽시계 변경(시간대·NTP)에 흔들리지 않는다. */
    private val tickClock: Clock = Clock { SystemClock.elapsedRealtime() },
) : AppContainer {

    private val appContext = context.applicationContext

    private val database by lazy { TaraangDatabase.create(appContext) }
    private val replayAssets by lazy { AssetReplayAssets(appContext.assets) }

    override val settingsRepository: SettingsRepository by lazy {
        SettingsRepositoryImpl(
            appContext.settingsStore,
            logger,
            defaultServerUrl = BuildConfig.COURSE_SERVER_URL,
            allowCleartext = BuildConfig.DEBUG,
        )
    }

    val courseRepositoryImpl: CourseRepositoryImpl by lazy {
        val api = CourseApiClient(
            client = CourseApiClient.defaultHttpClient(),
            baseUrl = { settingsRepository.settings.first().courseServerUrl },
            logger = logger,
            allowCleartext = BuildConfig.DEBUG,
        )
        CourseRepositoryImpl(
            remote = api,
            cache = courseCache,
            bundled = AssetBundledCourses(appContext.assets),
            logger = logger,
            demoGoalBundle = AssetBundledCourses(appContext.assets, AssetBundledCourses.DEMO_GOAL_PATH),
            goalCourses = { database.goalDao().courseJsons().mapNotNull(CourseSnapshot::decode) },
            placeCache = courseCache.places,
        )
    }

    private val courseCache by lazy { FileCourseCache(File(appContext.filesDir, "course_cache")) }

    override val homeAreaRepository: HomeAreaRepository by lazy { HomeAreaRepositoryImpl(database.homeAreaDao(), logger) }
    override val courseRepository get() = courseRepositoryImpl

    override val goalRepository: GoalRepository by lazy { GoalRepositoryImpl(database.goalDao(), logger) }

    override val driveRepository: DriveRepository by lazy {
        DriveRepositoryImpl(
            database.sessionDao(), database.eventDao(), database.feelingDao(), database.facilityPassDao(), courseRepository, clock, logger,
            tx = database.transactionRunner(),
            parkingResultDao = database.parkingResultDao(),
            clearCaches = { courseCache.clear() },
        )
    }

    override val navigationLauncher: NavigationLauncher by lazy { PleosNavigationLauncher(appContext, logger) }

    /** 현재 위치: 위치 SDK(FusedLocation) → 내비 SDK → 모름. 1분 재사용. */
    override val originResolver: OriginResolver by lazy {
        val location = FirstLocationSource(
            listOf(
                "위치 SDK" to FusedCurrentLocationSource({ PleosFusedLocationPort(appContext) }, logger),
                "내비 SDK" to PleosCurrentLocationSource(appContext, logger),
            ),
            logger,
        )
        OriginResolver(RecentLocationSource(location, clock, logger)) { courseRepository.demoOrigin() }
    }

    /** 앱 시작 때 부른다(TaraangApp). 현재 위치를 미리 받아 첫 홈 화면의 `originResolver.peek`이 기다리지 않고 현재 위치를 쓰게 한다. */
    fun warmUpOrigin() {
        appScope.launch { originResolver.warmUp() }
    }

    /**
     * 피드백 음성: Pleos TTS(온디바이스)가 붙으면 그것, 못 붙으면 안드로이드 TTS → 알림음.
     * 숫자 읽기 손질([SPEAK_NUMBERS_AS_SINO_KOREAN])은 귀로 확인하기 전까지 끈다.
     */
    val speaker: FeedbackSpeaker by lazy {
        SelectingFeedbackSpeaker(
            primary = {
                if (PleosSpeechEngine.isSupported(appContext)) {
                    PleosVoiceFeedbackPlayer(appContext, logger, PleosSpeechEngine(appContext, logger), SPEAK_NUMBERS_AS_SINO_KOREAN)
                } else {
                    null
                }
            },
            fallback = { onOutput -> VoiceFeedbackPlayer(appContext, logger, onOutput) },
            logger = logger,
            nowMs = SystemClock::elapsedRealtime,
        )
    }

    /** 피드백이 지금 어떤 소리로 나가는가(화면 안내용). */
    override val voiceOutput: StateFlow<VoiceOutput> get() = speaker.voiceOutput

    override val driveController: DriveController by lazy {
        DriveControllerImpl(
            driveRepository = driveRepository,
            settingsRepository = settingsRepository,
            signalSourceFactory = ::createSignalSource,
            replayLogs = replayAssets,
            config = FeedbackConfig(parkingReverseCorrections = BuildConfig.PARKING_REVERSE_CORRECTIONS),
            speaker = speaker,
            clock = clock,
            logger = logger,
            scope = appScope,
            tickClock = tickClock,
            keepAlive = ForegroundServiceKeepAlive(appContext, logger),
            goalRepository = goalRepository,
        )
    }

    private companion object {
        /** true면 음성으로 보내기 전에 숫자를 한자어 수사로 바꾼다("시속 30" → "시속 삼십"). 엔진이 숫자를 잘못 읽을 때만 켠다. */
        const val SPEAK_NUMBERS_AS_SINO_KOREAN = false
    }

    private fun createSignalSource(mode: SignalMode, replayAsset: String?, parking: Boolean): SignalSource = when (mode) {
        SignalMode.LIVE -> PleosSignalSource(appContext, tickClock, logger, parkingSignals = parking)
        SignalMode.REPLAY -> ReplaySignalSource(
            assets = replayAssets,
            assetName = requireNotNull(replayAsset) { "REPLAY에는 로그 이름이 필요" },
            clock = tickClock,
            scope = appScope,
            logger = logger,
        )
    }
}
