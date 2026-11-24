package com.taraang.app.di

import com.taraang.app.core.Logger
import com.taraang.app.domain.model.OriginResolver
import com.taraang.app.domain.model.VoiceOutput
import com.taraang.app.domain.repository.CourseRepository
import com.taraang.app.domain.repository.DriveController
import com.taraang.app.domain.repository.DriveRepository
import com.taraang.app.domain.repository.GoalRepository
import com.taraang.app.domain.repository.SettingsRepository
import com.taraang.app.domain.signal.NavigationLauncher
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow

/** UI가 아는 유일한 의존성 묶음. 구현은 DefaultAppContainer(core 담당). */
interface AppContainer {
    val logger: Logger
    val courseRepository: CourseRepository
    val goalRepository: GoalRepository
    val driveRepository: DriveRepository
    val settingsRepository: SettingsRepository
    val driveController: DriveController
    val navigationLauncher: NavigationLauncher

    /** 코스 추천 출발지 규칙(현재 위치 → 목표 출발지 → 시연 출발지). 실제 앱은 차량 현재 위치를, 미리보기·테스트는 가짜 위치를 넣는다. */
    val originResolver: OriginResolver

    /** 피드백이 지금 어떤 소리로 나가는가(Pleos TTS / 안드로이드 TTS / 알림음만). "음성을 쓸 수 없어요" 안내용. 기본은 모름. */
    val voiceOutput: StateFlow<VoiceOutput> get() = MutableStateFlow(VoiceOutput.CHECKING)
}

/** Application이 구현한다. UI는 `(context.applicationContext as AppContainerOwner).container`로 얻는다. */
interface AppContainerOwner {
    val container: AppContainer
}
