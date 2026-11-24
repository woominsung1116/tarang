package com.taraang.app.audio

/**
 * 문장 하나를 합성·재생하는 엔진(Pleos TextToSpeech SDK 같은 것). SDK 타입은 이 뒤(vehicle/)에 숨긴다.
 * 구현은 모든 콜백을 [SpeechQueue]가 도는 한 스레드(메인)로 넘겨 부른다.
 *
 * 계약(Pleos TTS 3.3.1 에뮬레이터 실측):
 * - 엔진에 대기열이 없다. 말하는 중 [speak]하면 앞 문장을 끊고(약 200ms 페이드아웃) 새 문장을 말한다.
 *   끊긴 문장에는 [Events.onStop]도 [Events.onDone]도 오지 않는다.
 * - 콜백에 문장 id가 없다. 어느 문장의 끝인지는 호출하는 쪽이 안다.
 * - 빈 문장을 보내면 onStart 뒤 onDone이 오지 않는다(보내지 않는다).
 */
interface SpeechEngine {
    /** 엔진을 붙인다. 결과를 [onResult]로 한 번 알린다(실패 사유는 로그용). */
    fun start(events: Events, onResult: (ok: Boolean, reason: String?) -> Unit)

    fun speak(text: String)

    /** 말하는 중인 문장을 멈춘다. 멈추면 [Events.onStop]이 온다. */
    fun stop()

    fun release()

    interface Events {
        /** 재생 시작. 실제 음성보다 앞선다(엔진이 무음으로 재생을 먼저 연다). */
        fun onStart()

        /** 음성 크기(RMS) 갱신. 첫 번째가 실제로 음성이 나오기 시작했다는 가장 가까운 신호다. */
        fun onAudio()

        fun onDone()

        fun onStop()

        fun onError(reason: String)
    }
}
