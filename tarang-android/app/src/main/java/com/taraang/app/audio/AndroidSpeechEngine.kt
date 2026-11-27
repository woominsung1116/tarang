package com.taraang.app.audio

import android.content.Context
import android.media.AudioAttributes
import android.os.Handler
import android.os.Looper
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import java.util.Locale
import java.util.concurrent.atomic.AtomicInteger

/**
 * 안드로이드 TTS(한국어)를 [SpeechEngine] 계약에 맞춘 것. 대체 음성 경로([VoiceFeedbackPlayer])도 Pleos 경로와 같은
 * [SpeechQueue] 규칙(길 안내 끊기·늦은 길 안내 버림·경고 우선)을 타게 한다.
 * 안드로이드 TTS의 대기열은 쓰지 않는다: 문장마다 QUEUE_FLUSH로 보내고, 끊긴 앞 문장의 콜백은 버린다(계약: 끊긴 문장에는 콜백 없음).
 * 콜백은 메인 스레드로 넘긴다.
 */
class AndroidSpeechEngine(
    context: Context,
    private val attributes: AudioAttributes,
) : SpeechEngine {

    private val appContext = context.applicationContext
    private val main = Handler(Looper.getMainLooper())
    private val seq = AtomicInteger()
    private var tts: TextToSpeech? = null

    /** 지금 말하는 문장 id. 다른 id의 콜백(끊긴 앞 문장)은 버린다. 메인 스레드에서만 쓴다. */
    private var currentId: String? = null
    private var events: SpeechEngine.Events? = null

    override fun start(events: SpeechEngine.Events, onResult: (ok: Boolean, reason: String?) -> Unit) {
        this.events = events
        tts = TextToSpeech(appContext) { status ->
            main.post {
                val engine = tts
                if (status != TextToSpeech.SUCCESS || engine == null) {
                    onResult(false, "init status=$status")
                    return@post
                }
                val lang = engine.setLanguage(Locale.KOREAN)
                if (lang == TextToSpeech.LANG_MISSING_DATA || lang == TextToSpeech.LANG_NOT_SUPPORTED) {
                    onResult(false, "korean=$lang")
                    return@post
                }
                engine.setAudioAttributes(attributes)
                engine.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                    override fun onStart(utteranceId: String?) = on(utteranceId, events::onStart)

                    override fun onBeginSynthesis(utteranceId: String?, sampleRateInHz: Int, audioFormat: Int, channelCount: Int) =
                        on(utteranceId, events::onAudio)

                    override fun onDone(utteranceId: String?) = on(utteranceId, events::onDone, last = true)

                    @Deprecated("Deprecated in Java")
                    override fun onError(utteranceId: String?) = on(utteranceId, { events.onError("tts error") }, last = true)

                    override fun onStop(utteranceId: String?, interrupted: Boolean) = on(utteranceId, events::onStop, last = true)
                })
                onResult(true, null)
            }
        }
    }

    private fun on(utteranceId: String?, action: () -> Unit, last: Boolean = false) {
        main.post {
            if (utteranceId == null || utteranceId != currentId) return@post
            if (last) currentId = null
            action()
        }
    }

    override fun speak(text: String) {
        val engine = tts ?: return
        val id = "an-${seq.incrementAndGet()}"
        currentId = id
        val result = engine.speak(text, TextToSpeech.QUEUE_FLUSH, null, id)
        // 보내지 못했으면 콜백이 오지 않는다: 바로 오류로 알려 대기열이 감시 시간까지 기다리지 않게 한다.
        if (result != TextToSpeech.SUCCESS) on(id, { events?.onError("speak=$result") }, last = true)
    }

    /** 말하는 중인 문장을 멈춘다. 그 문장의 onStop이 온다. */
    override fun stop() {
        tts?.stop()
    }

    override fun release() {
        currentId = null
        events = null
        runCatching { tts?.stop(); tts?.shutdown() }
        tts = null
    }
}
