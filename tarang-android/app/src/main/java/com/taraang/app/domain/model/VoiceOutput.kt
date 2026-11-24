package com.taraang.app.domain.model

/**
 * 피드백이 지금 어떤 소리로 나가는가. 화면이 "음성을 쓸 수 없어 알림음만 나가요" 같은 안내를 띄울 때 읽는다.
 * 사용자가 설정에서 음성을 끈 것과는 따로다(그건 설정 값으로 안다).
 */
enum class VoiceOutput {
    /** 아직 음성 엔진을 붙이는 중이거나 한 번도 쓰지 않았다. */
    CHECKING,

    /** Pleos TextToSpeech SDK(차량 온디바이스 엔진). 주 경로. */
    PLEOS_TTS,

    /** Pleos TTS를 못 써서 안드로이드 기본 TTS로 말한다. */
    ANDROID_TTS,

    /** 음성 엔진을 하나도 쓸 수 없다. 알림음만 낸다. */
    EARCON_ONLY,
    ;

    val canSpeak: Boolean get() = this == PLEOS_TTS || this == ANDROID_TTS
}
