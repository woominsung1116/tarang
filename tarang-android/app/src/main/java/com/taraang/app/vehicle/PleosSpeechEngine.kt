package com.taraang.app.vehicle

import ai.pleos.playground.tts.TextToSpeech
import ai.pleos.playground.tts.constant.ErrorType
import ai.pleos.playground.tts.constant.Mode
import ai.pleos.playground.tts.listener.EventListener
import ai.pleos.playground.tts.listener.OnInitializeListener
import android.content.Context
import android.content.pm.PackageManager
import android.media.AudioAttributes
import android.os.Handler
import android.os.Looper
import com.taraang.app.audio.SpeechEngine
import com.taraang.app.core.Logger
import java.util.Locale
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Pleos TextToSpeech SDK 3.3.1 어댑터. SDK 타입은 이 파일 밖으로 나가지 않는다.
 *
 * 에뮬레이터 실측으로 정한 것
 * - [Mode.ON_DEVICE] 고정: 네트워크·앱 등록이 필요 없다. HYBRID는 자격 증명이 없으면 서버를 시도했다가 온디바이스로 넘어간다.
 * - 순서: `initialize(listener)` → 바로 `addEventListener`(initialize 전에 부르면 SDK 내부 lateinit 예외)
 *   → 성공 후 `setAudioAttributes(내비 안내, 음성)`(기본은 USAGE_MEDIA로 미디어 버스에 나간다) → `setLocale(KOREA)`.
 * - 콜백은 binder 스레드에서 온다 → 메인 스레드로 넘긴다.
 * - `release()` 뒤에는 같은 인스턴스를 쓰지 않는다(다시 쓰려면 새로 만든다).
 */
class PleosSpeechEngine(context: Context, private val logger: Logger) : SpeechEngine {

    private val appContext = context.applicationContext
    private val main = Handler(Looper.getMainLooper())
    private var tts: TextToSpeech? = null
    private var listener: EventListener? = null

    override fun start(events: SpeechEngine.Events, onResult: (ok: Boolean, reason: String?) -> Unit) {
        val engine = TextToSpeech(appContext, Mode.ON_DEVICE)
        tts = engine
        // RMS는 약 0.5초마다 온다. 대기열은 발화마다 첫 번째만 쓰므로 onStart 뒤 첫 번째만 메인으로 넘긴다.
        val rmsForwarded = AtomicBoolean(false)
        val l = object : EventListener {
            override fun onReady() = Unit
            override fun onStart() {
                rmsForwarded.set(false)
                main.post(events::onStart)
            }
            override fun onUpdatedRms(rms: Double) {
                if (rmsForwarded.compareAndSet(false, true)) main.post(events::onAudio)
            }
            override fun onDone() { main.post(events::onDone) }
            override fun onStop() { main.post(events::onStop) }
            override fun onError(errorType: ErrorType) { main.post { events.onError(errorType.name) } }
        }
        listener = l
        engine.initialize(object : OnInitializeListener {
            override fun onSuccess() {
                main.post {
                    if (tts !== engine) {
                        // 결과를 기다리는 사이 release됐다. 기다리는 쪽이 멈춰 있지 않게 실패로 알린다.
                        onResult(false, "released")
                        return@post
                    }
                    val configured = runCatching {
                        engine.setAudioAttributes(
                            AudioAttributes.Builder()
                                .setUsage(AudioAttributes.USAGE_ASSISTANCE_NAVIGATION_GUIDANCE)
                                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                                .build(),
                        )
                        engine.setLocale(Locale.KOREA)
                    }
                    configured.exceptionOrNull()?.let { logger.w(TAG, "TTS 설정 실패", it) }
                    onResult(configured.isSuccess, configured.exceptionOrNull()?.javaClass?.simpleName)
                }
            }

            override fun onFailure(errorType: ErrorType) {
                main.post { onResult(false, errorType.name) }
            }
        })
        engine.addEventListener(l)
    }

    override fun speak(text: String) {
        tts?.speak(text, true)
    }

    override fun stop() {
        tts?.stop()
    }

    override fun release() {
        val engine = tts ?: return
        tts = null
        runCatching { engine.stop() }
        listener?.let { l -> runCatching { engine.removeEventListener(l) } }
        listener = null
        runCatching { engine.release() }.onFailure { logger.w(TAG, "TTS 해제 실패", it) }
    }

    companion object {
        private const val TAG = "PleosTts"

        /** Pleos Speech Service 패키지. 매니페스트 `<queries>`에 같은 이름을 둔다. */
        const val SERVICE_PACKAGE = "ai.pleos.playground.caas"

        /** Speech Service가 깔려 있는가. TTS SDK에는 isSupported가 없어 패키지로 본다. */
        fun isSupported(context: Context): Boolean = try {
            context.packageManager.getPackageInfo(SERVICE_PACKAGE, 0)
            true
        } catch (_: PackageManager.NameNotFoundException) {
            false
        }
    }
}
