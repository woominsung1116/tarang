package com.taraang.app.audio

import com.taraang.app.domain.model.FeedbackMessage
import com.taraang.app.domain.model.VoiceOutput
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/** 피드백 출력. 실패해도 예외를 던지지 않는다(주행 루프를 멈추지 않게). */
interface FeedbackSpeaker {
    /** [voiceEnabled]가 false면 알림음만 낸다. */
    fun speak(message: FeedbackMessage, voiceEnabled: Boolean)

    /**
     * 앞서 [speak]로 넘긴 문장(또는 알림음)을 아직 내고 있거나 낼 차례를 기다리는 중인가. 주행 루프 스레드에서 틱마다 읽는다.
     * true인 동안 엔진은 새 경고(우선순위 1)만 고르고 나머지는 "말했다"로 남기지 않은 채 다음 틱에 다시 판단한다.
     * 재생 엔진이 끝 알림을 주지 않는 경우에도 영원히 true로 남지 않게 구현이 시간 상한을 둔다. 모르면 false.
     */
    val isSpeaking: Boolean get() = false

    /** 지금 피드백이 나가는 소리의 종류. 화면 안내용. 모르면 [VoiceOutput.CHECKING]. */
    val voiceOutput: StateFlow<VoiceOutput> get() = UNKNOWN_OUTPUT

    /**
     * 음성 엔진을 미리 붙이고 데운다(첫 문장 지연을 줄이려고). 주행 준비·시작 때 부른다. 여러 번 불러도 된다.
     * [release] 뒤에 다시 부르면 새로 붙인다.
     */
    fun prepare() = Unit

    /** 엔진을 내려놓는다. 뒤에 [prepare]나 [speak]가 오면 다시 붙인다. */
    fun release()

    companion object {
        private val UNKNOWN_OUTPUT: StateFlow<VoiceOutput> = MutableStateFlow(VoiceOutput.CHECKING).asStateFlow()
    }
}
