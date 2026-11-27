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
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger

/**
 * 주 음성 경로: Pleos TextToSpeech SDK(온디바이스) + 타입별 알림음. 순서·끊기·끝 판정은 [SpeechQueue]가 한다.
 * 엔진(Pleos 서비스)은 오디오 포커스를 잡지 않고 기본 재생 용도가 미디어라서, 용도는 엔진 구현이 내비 안내로 바꾸고
 * 포커스(AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK, 내비 안내 용도)는 여기서 잡는다. 포커스를 잃으면 바로 멈춘다.
 * 모든 대기열 작업은 메인 스레드에서 한다. [speak]는 어느 스레드에서 불러도 된다.
 */
class PleosVoiceFeedbackPlayer(
    context: Context,
    private val logger: Logger,
    private val engine: SpeechEngine,
    /** 숫자를 한자어 수사로 바꿔 보낸다([SpokenNumbers]). 귀로 확인하기 전까지 끈다. */
    normalizeNumbers: Boolean = false,
) : StartableSpeaker {

    private val appContext = context.applicationContext
    private val main = Handler(Looper.getMainLooper())
    private val audioManager = appContext.getSystemService(AudioManager::class.java)
    private val activity = SpeechActivity(SystemClock::elapsedRealtime, VoiceFeedbackPlayer.FOCUS_SAFETY_MS)
    private val seq = AtomicInteger()
    private val started = AtomicBoolean(false)
    private var toneGenerator: ToneGenerator? = null
    private var queue: SpeechQueue? = null

    private val _voiceOutput = MutableStateFlow(VoiceOutput.CHECKING)
    override val voiceOutput: StateFlow<VoiceOutput> = _voiceOutput.asStateFlow()

    override val isSpeaking: Boolean get() = activity.isSpeaking

    private val scheduler = object : SpeechScheduler {
        override fun nowMs(): Long = SystemClock.elapsedRealtime()
        override fun post(delayMs: Long, action: () -> Unit): SpeechScheduler.Cancel {
            val r = Runnable(action)
            main.postDelayed(r, delayMs)
            return SpeechScheduler.Cancel { main.removeCallbacks(r) }
        }
    }

    private val focusRequest = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
        .setAudioAttributes(
            AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_ASSISTANCE_NAVIGATION_GUIDANCE)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                .build(),
        )
        .setOnAudioFocusChangeListener({ change ->
            // LOSS_TRANSIENT: Gleo 음성 호출 등. Pleos 오디오 포커스 가이드대로 바로 멈춘다. CAN_DUCK은 엔진(차량)이 줄인다.
            if (change == AudioManager.AUDIOFOCUS_LOSS || change == AudioManager.AUDIOFOCUS_LOSS_TRANSIENT) queue?.onFocusLost()
        }, main)
        .build()

    private val focus = object : SpeechFocus {
        override fun request(): Boolean =
            audioManager?.requestAudioFocus(focusRequest) == AudioManager.AUDIOFOCUS_REQUEST_GRANTED

        override fun abandon() {
            audioManager?.abandonAudioFocusRequest(focusRequest)
        }
    }

    private val earcon = EarconPlayer { type -> playEarcon(type) }
    private val spoken: (String) -> String = if (normalizeNumbers) SpokenNumbers::normalize else { text -> text }

    override fun start(onResult: (ok: Boolean) -> Unit) {
        if (!started.compareAndSet(false, true)) return
        val answered = AtomicBoolean(false)
        fun answer(ok: Boolean) {
            if (answered.compareAndSet(false, true)) onResult(ok)
        }
        main.post {
            val q = SpeechQueue(engine, scheduler, focus, earcon, activity, logger, spoken = spoken)
            queue = q
            val timeout = Runnable {
                logger.w(TAG, "Pleos TTS 초기화 응답 없음(${INIT_TIMEOUT_MS}ms)")
                answer(false)
            }
            main.postDelayed(timeout, INIT_TIMEOUT_MS)
            val startedAt = SystemClock.elapsedRealtime()
            try {
                engine.start(q) { ok, reason ->
                    main.removeCallbacks(timeout)
                    if (ok) {
                        logger.d(TAG, "Pleos TTS 준비됨 ${SystemClock.elapsedRealtime() - startedAt}ms")
                        _voiceOutput.value = VoiceOutput.PLEOS_TTS
                        // 데우기에 실패하면(시간 초과·오류) 다음 시작 때 다시 데운다.
                        if (WARMED.compareAndSet(false, true)) q.warmUp { warmed -> if (!warmed) WARMED.set(false) }
                    } else {
                        logger.w(TAG, "Pleos TTS 초기화 실패: $reason")
                    }
                    answer(ok)
                }
            } catch (e: Exception) {
                main.removeCallbacks(timeout)
                logger.w(TAG, "Pleos TTS 초기화 예외", e)
                answer(false)
            }
        }
    }

    override fun speak(message: FeedbackMessage, voiceEnabled: Boolean) {
        // 메인 스레드로 넘어가기 전에 표시해 다음 틱이 바로 "말하는 중"을 본다. 끝은 대기열이 표시한다.
        val request = "pl-${seq.incrementAndGet()}"
        activity.begin(request)
        main.post {
            val q = queue
            if (q == null) {
                activity.end(request)
                return@post
            }
            try {
                q.submit(message, voiceEnabled, request)
            } catch (e: Exception) {
                logger.e(TAG, "피드백 재생 실패", e)
                activity.end(request)
            }
        }
    }

    override fun release() {
        main.post {
            runCatching { queue?.release() }
            queue = null
            runCatching { engine.release() }
            activity.clear()
            runCatching { toneGenerator?.release() }
            toneGenerator = null
        }
    }

    private fun playEarcon(type: FeedbackType) {
        val tone = VoiceFeedbackPlayer.toneFor(type) ?: return
        val generator = toneGenerator ?: runCatching { ToneGenerator(AudioManager.STREAM_NOTIFICATION, VoiceFeedbackPlayer.EARCON_VOLUME) }
            .onFailure { logger.w(TAG, "ToneGenerator 생성 실패", it) }
            .getOrNull()
            ?.also { toneGenerator = it }
            ?: return
        generator.startTone(tone, VoiceFeedbackPlayer.EARCON_MS)
    }

    private companion object {
        const val TAG = "PleosVoice"

        /** 실측 초기화는 20ms 안팎. 서비스가 응답하지 않으면 대체 경로로 간다. */
        const val INIT_TIMEOUT_MS = 3_000L

        /** 엔진 모델은 Pleos 서비스 쪽에 남으므로 앱 프로세스당 한 번만 데운다. */
        val WARMED = AtomicBoolean(false)
    }
}
