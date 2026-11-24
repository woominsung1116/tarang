package com.taraang.app.audio

import java.util.concurrent.ConcurrentHashMap

/**
 * [FeedbackSpeaker.isSpeaking]의 장부. 재생 엔진과 무관한 순수 로직이라 엔진을 바꿔도 시작·끝 알림만 이어 주면 된다.
 * 요청을 받은 순간 [begin](재생 스레드로 넘어가기 전, 다음 틱이 바로 보게), 문장·알림음이 끝나거나 실패·중단되면 [end].
 * 끝 알림이 오지 않아도 [maxSpeakingMs]가 지나면 말하는 중으로 보지 않는다(피드백이 영영 막히지 않게). 스레드 안전.
 */
class SpeechActivity(private val nowMs: () -> Long, private val maxSpeakingMs: Long) {

    private val active = ConcurrentHashMap<String, Long>()

    fun begin(id: String) {
        active[id] = nowMs()
    }

    fun end(id: String) {
        active.remove(id)
    }

    fun clear() = active.clear()

    val isSpeaking: Boolean
        get() {
            val now = nowMs()
            active.entries.removeIf { now - it.value >= maxSpeakingMs }
            return active.isNotEmpty()
        }
}
