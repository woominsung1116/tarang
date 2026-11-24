package com.taraang.app

import android.app.Application
import com.taraang.app.di.AppContainer
import com.taraang.app.di.AppContainerOwner
import com.taraang.app.di.DefaultAppContainer
import com.taraang.app.di.LogcatLogger
import com.taraang.app.ui.map.MapTiles
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch

class TaraangApp : Application(), AppContainerOwner {

    private val logger = LogcatLogger()

    /** 앱 수명 스코프. 한 작업의 실패가 다른 작업(주행 루프 등)을 끊지 않도록 SupervisorJob. */
    private val appScope = CoroutineScope(
        SupervisorJob() + Dispatchers.Default + CoroutineExceptionHandler { _, e -> logger.e(TAG, "처리되지 않은 오류", e) },
    )

    private lateinit var defaultContainer: DefaultAppContainer
    override val container: AppContainer get() = defaultContainer

    override fun onCreate() {
        super.onCreate()
        defaultContainer = DefaultAppContainer(this, appScope, logger)
        appScope.launch {
            val closed = defaultContainer.driveRepository.closeInterruptedSessions()
            if (closed > 0) logger.w(TAG, "중단된 주행 ${closed}건을 닫았습니다")
        }
        appScope.launch { defaultContainer.courseRepositoryImpl.warmUp() }
        // 홈이 코스를 받기 전에 기다리는 재생 로그 색인(로그 전체 해석)을 스플래시 동안 미리 만든다. 동시 호출은 한 번만 계산한다.
        appScope.launch { defaultContainer.driveController.demoCourseIds() }
        // 음성 엔진을 앱 시작 때 붙이고 데운다: Pleos TTS는 엔진이 처음 뜰 때 첫 문장까지 약 3.5초 걸린다.
        defaultContainer.speaker.prepare()
        defaultContainer.warmUpOrigin()
        // 지도: 코스 서버가 있으면 내장 지도 밖 코스에 서버의 한국 전체 지도를 쓴다(ui/map/MapTiles, ARCHITECTURE.md 8.1).
        appScope.launch {
            defaultContainer.settingsRepository.settings
                .map { it.courseServerUrl }
                .distinctUntilChanged()
                .collect { MapTiles.setServer(it) }
        }
    }

    private companion object {
        const val TAG = "App"
    }
}
