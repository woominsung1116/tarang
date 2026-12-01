package com.taraang.app.audio

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.media.ToneGenerator
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import com.taraang.app.core.Logger
import com.taraang.app.domain.model.FeedbackMessage
import com.taraang.app.domain.model.FeedbackType
import com.taraang.app.domain.model.VoiceOutput
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.util.concurrent.atomic.AtomicInteger

/**
 * 대체 음성 경로: 안드로이드 TTS(한국어, [AndroidSpeechEngine]) + 타입별 알림음. Pleos TTS([PleosVoiceFeedbackPlayer])를 못 쓸 때 쓴다.
 * 순서·끊기·늦은 길 안내 버림은 Pleos 경로와 같은 [SpeechQueue]가 한다(회전 임박 길 안내가 코칭 뒤에 줄 서 회전 직전에 들리지 않게).
 * 차량 내비 음성과 겹치지 않게 내비 안내 용도(USAGE_ASSISTANCE_NAVIGATION_GUIDANCE)로 잠깐 포커스를 받아 다른 소리를 낮추고,
 * 포커스를 잃으면 바로 멈춘다. TTS를 못 쓰면(엔진 없음·한국어 미지원) 알림음만 내고 한 번만 기록한다.
 * 대기열 작업은 메인 스레드에서 한다. [speak]는 어느 스레드에서 불러도 된다.
 * Pleos Connect 에뮬레이터에는 안드로이드 TTS 엔진이 없어(init status=-1) 여기서는 알림음만 난다.
 */
class VoiceFeedbackPlayer(
    context: Context,
    private val logger: Logger,
    /** TTS 초기화 결과(ANDROID_TTS 또는 EARCON_ONLY)를 알린다. */
    private val onVoiceOutput: (VoiceOutput) -> Unit = {},
) : FeedbackSpeaker {

    private val appContext = context.applicationContext
    private val main = Handler(Looper.getMainLooper())
    private val audioManager = appContext.getSystemService(AudioManager::class.java)
    private val attributes = AudioAttributes.Builder()
        .setUsage(AudioAttributes.USAGE_ASSISTANCE_NAVIGATION_GUIDANCE)
        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
        .build()
    private val focusRequest = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
        .setAudioAttributes(attributes)
        .setOnAudioFocusChangeListener({ change ->
            if (change == AudioManager.AUDIOFOCUS_LOSS || change == AudioManager.AUDIOFOCUS_LOSS_TRANSIENT) queue.onFocusLost()
        }, main)
        .build()

    private val engine = AndroidSpeechEngine(appContext, attributes)
    private var ttsReady = false
    private var ttsUnavailableLogged = false
    private var toneGenerator: ToneGenerator? = null
    private val seq = AtomicInteger()

    /** 말하는 중인 요청·문장. 주행 루프가 [isSpeaking]으로 읽는다. */
    private val activity = SpeechActivity(SystemClock::elapsedRealtime, FOCUS_SAFETY_MS)

    override val isSpeaking: Boolean get() = activity.isSpeaking

    private val _voiceOutput = MutableStateFlow(VoiceOutput.CHECKING)
    override val voiceOutput: StateFlow<VoiceOutput> = _voiceOutput.asStateFlow()

    private val scheduler = object : SpeechScheduler {
        override fun nowMs(): Long = SystemClock.elapsedRealtime()
        override fun post(delayMs: Long, action: () -> Unit): SpeechScheduler.Cancel {
            val r = Runnable(action)
            main.postDelayed(r, delayMs)
            return SpeechScheduler.Cancel { main.removeCallbacks(r) }
        }
    }

    private val focus = object : SpeechFocus {
        override fun request(): Boolean =
            audioManager?.requestAudioFocus(focusRequest) == AudioManager.AUDIOFOCUS_REQUEST_GRANTED

        override fun abandon() {
            audioManager?.abandonAudioFocusRequest(focusRequest)
        }
    }

    private val queue: SpeechQueue = SpeechQueue(engine, scheduler, focus, EarconPlayer { playEarcon(it) }, activity, logger)

    private fun reportOutput(output: VoiceOutput) {
        _voiceOutput.value = output
        onVoiceOutput(output)
    }

    init {
        main.post {
            try {
                engine.start(queue) { ok, reason ->
                    if (ok) {
                        ttsReady = true
                        reportOutput(VoiceOutput.ANDROID_TTS)
                    } else {
                        logTtsUnavailable(reason ?: "unknown")
                    }
                }
            } catch (e: Exception) {
                logger.w(TAG, "TTS 초기화 예외", e)
                logTtsUnavailable("exception")
            }
        }
    }

    override fun speak(message: FeedbackMessage, voiceEnabled: Boolean) {
        // 메인 스레드로 넘어가기 전에 표시해 다음 틱이 바로 "말하는 중"을 본다. 끝은 대기열이 표시한다.
        val request = "rq-${seq.incrementAndGet()}"
        activity.begin(request)
        main.post {
            try {
                if (voiceEnabled && !ttsReady) logTtsUnavailable("not ready")
                // TTS를 못 쓰면 대기열이 알림음만 낸다.
                queue.submit(message, voiceEnabled && ttsReady, request)
            } catch (e: Exception) {
                logger.e(TAG, "피드백 재생 실패", e)
                activity.end(request)
            }
        }
    }

    override fun release() {
        main.post {
            runCatching { queue.release() }
            runCatching { engine.release() }
            ttsReady = false
            activity.clear()
            runCatching { toneGenerator?.release() }
            toneGenerator = null
        }
    }

    private fun playEarcon(type: FeedbackType) {
        val tone = toneFor(type) ?: return
        val generator = toneGenerator ?: runCatching { ToneGenerator(AudioManager.STREAM_NOTIFICATION, EARCON_VOLUME) }
            .onFailure { logger.w(TAG, "ToneGenerator 생성 실패", it) }
            .getOrNull()
            ?.also { toneGenerator = it }
            ?: return
        generator.startTone(tone, EARCON_MS)
    }

    private fun logTtsUnavailable(reason: String) {
        reportOutput(VoiceOutput.EARCON_ONLY)
        if (ttsUnavailableLogged) return
        ttsUnavailableLogged = true
        logger.w(TAG, "TTS 사용 불가($reason), 알림음만 냅니다")
    }

    internal companion object {
        /** 타입마다 다른 소리로, 익숙해지면 소리만 듣고도 무슨 피드백인지 알게 한다. Pleos 경로도 같은 소리를 쓴다. */
        /** 길 안내는 알림음 없이 말한다(내비 안내처럼 자주 나오므로). null이면 알림음을 내지 않는다. */
        fun toneFor(type: FeedbackType): Int? = when (type) {
            FeedbackType.NEW_WARNING -> ToneGenerator.TONE_PROP_BEEP2
            FeedbackType.SCHOOL_ZONE_AHEAD, FeedbackType.SCHOOL_ZONE_SPEED -> ToneGenerator.TONE_CDMA_ALERT_INCALL_LITE
            FeedbackType.SPEED_LIMIT_SUSTAINED -> ToneGenerator.TONE_PROP_ACK
            FeedbackType.TURN_SIGNAL_MISSING -> ToneGenerator.TONE_PROP_BEEP
            // 둘 다 "곧 연습할 곳"을 알리는 예고라 같은 소리를 쓴다.
            FeedbackType.KNOWN_SPOT_PREVIEW, FeedbackType.SKILL_PREVIEW -> ToneGenerator.TONE_PROP_PROMPT
            FeedbackType.HARD_BRAKE_REPEAT -> ToneGenerator.TONE_CDMA_PIP
            // 주차 안내도 알림음 없이(후진 중 근접 경고음과 겹치지 않게, 조사 문서 4.2 규칙 4).
            FeedbackType.TURN_GUIDANCE, FeedbackType.ROUTE_GUIDANCE, FeedbackType.PARKING_GUIDANCE -> null
        }

        const val TAG = "VoicePlayer"
        const val EARCON_MS = 250
        const val EARCON_VOLUME = 80
        const val FOCUS_SAFETY_MS = 10_000L
    }
}
