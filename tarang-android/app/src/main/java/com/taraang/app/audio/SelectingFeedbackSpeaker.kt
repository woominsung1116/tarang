package com.taraang.app.audio

import com.taraang.app.core.Logger
import com.taraang.app.domain.model.FeedbackMessage
import com.taraang.app.domain.model.VoiceOutput
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/** 초기화 결과를 알려 주는 스피커(주 경로). */
interface StartableSpeaker : FeedbackSpeaker {
    /** 엔진을 붙인다. 결과를 [onResult]로 한 번 알린다(어느 스레드든). 시간 상한은 구현이 둔다. */
    fun start(onResult: (ok: Boolean) -> Unit)
}

/**
 * 재생 엔진 고르기. 주 경로([primary], Pleos TTS)를 붙여 보고 성공하면 그것을, 실패하면(서비스 없음·초기화 실패·예외)
 * 대체 경로([fallback], 안드로이드 TTS → 알림음)를 쓴다. 고르는 동안 들어온 문장은 잡아 두었다가 고른 쪽으로 넘긴다.
 * [release] 뒤에는 처음부터 다시 고른다. 순수 Kotlin(JVM 테스트 대상). 스레드 안전.
 *
 * [primary]는 쓸 수 없는 환경이면(패키지 없음) null을 준다. [fallback]은 자기 소리 종류를 콜백으로 알린다.
 */
class SelectingFeedbackSpeaker(
    private val primary: () -> StartableSpeaker?,
    private val fallback: (onOutput: (VoiceOutput) -> Unit) -> FeedbackSpeaker,
    private val logger: Logger,
    nowMs: () -> Long,
    maxSpeakingMs: Long = VoiceFeedbackPlayer.FOCUS_SAFETY_MS,
) : FeedbackSpeaker {

    private enum class State { IDLE, PENDING, PRIMARY, FALLBACK }

    private val lock = Any()
    private var state = State.IDLE
    private var delegate: FeedbackSpeaker? = null
    private var candidate: StartableSpeaker? = null
    private val waiting = mutableListOf<Triple<FeedbackMessage, Boolean, String>>()
    private val waitingActivity = SpeechActivity(nowMs, maxSpeakingMs)
    private var seq = 0

    /** 고를 때마다 1씩 늘어난다. 앞선 선택의 늦은 결과를 버리는 데 쓴다. */
    private var generation = 0

    private val _voiceOutput = MutableStateFlow(VoiceOutput.CHECKING)
    override val voiceOutput: StateFlow<VoiceOutput> = _voiceOutput.asStateFlow()

    override val isSpeaking: Boolean
        get() = waitingActivity.isSpeaking || synchronized(lock) { delegate }?.isSpeaking == true

    override fun prepare() {
        var select: (() -> Unit)? = null
        val ready = synchronized(lock) {
            if (state == State.IDLE) {
                select = beginSelection()
                null
            } else {
                delegate
            }
        }
        select?.invoke()
        ready?.prepare()
    }

    override fun speak(message: FeedbackMessage, voiceEnabled: Boolean) {
        var select: (() -> Unit)? = null
        val target = synchronized(lock) {
            if (state == State.IDLE) select = beginSelection()
            if (state == State.PENDING) {
                // 고르는 중이거나 잡아 둔 문장을 넘기는 중이다. 뒤에 붙여 순서를 지킨다.
                val id = "sel-${++seq}"
                waitingActivity.begin(id)
                waiting += Triple(message, voiceEnabled, id)
                null
            } else {
                delegate
            }
        }
        select?.invoke()
        target?.speak(message, voiceEnabled)
    }

    override fun release() {
        val old = synchronized(lock) {
            generation++
            state = State.IDLE
            waiting.clear()
            waitingActivity.clear()
            val olds = listOfNotNull(delegate, candidate)
            delegate = null
            candidate = null
            olds
        }
        old.forEach { runCatching { it.release() }.onFailure { e -> logger.w(TAG, "스피커 해제 실패", e) } }
    }

    /** lock 안에서 부른다. 상태만 바꾸고, 엔진을 만들고 붙이는 일은 돌려준 함수로 lock 밖에서 한다. */
    private fun beginSelection(): () -> Unit {
        state = State.PENDING
        val gen = ++generation
        return { tryPrimary(gen) }
    }

    /** lock 밖에서 부른다. */
    private fun tryPrimary(gen: Int) {
        val speaker = try {
            primary()
        } catch (e: Exception) {
            logger.w(TAG, "주 음성 경로 생성 실패", e)
            null
        }
        if (speaker == null) {
            useFallback(gen, "주 음성 경로 없음")
            return
        }
        val current = synchronized(lock) { (gen == generation).also { if (it) candidate = speaker } }
        if (!current) {
            runCatching { speaker.release() }
            return
        }
        try {
            speaker.start { ok -> onPrimaryResult(gen, speaker, ok) }
        } catch (e: Exception) {
            logger.w(TAG, "주 음성 경로 시작 실패", e)
            onPrimaryResult(gen, speaker, ok = false)
        }
    }

    /** 어느 스레드에서든 온다. lock 밖에서 넘긴다. */
    private fun onPrimaryResult(gen: Int, speaker: StartableSpeaker, ok: Boolean) {
        val current = synchronized(lock) {
            (gen == generation && state == State.PENDING && candidate === speaker).also { if (it) candidate = null }
        }
        if (!current) return // release 뒤에 온 늦은 결과(이 인스턴스는 이미 버려졌다)이거나 중복 결과.
        if (!ok) {
            runCatching { speaker.release() }
            useFallback(gen, "주 경로 초기화 실패")
            return
        }
        logger.d(TAG, "음성 경로: 주 경로")
        val output = speaker.voiceOutput.value.takeIf { it != VoiceOutput.CHECKING } ?: VoiceOutput.PLEOS_TTS
        handOver(gen, speaker, State.PRIMARY, output)
    }

    /** lock 밖에서 부른다. */
    private fun useFallback(gen: Int, why: String) {
        logger.w(TAG, "음성 경로: 대체($why)")
        val speaker = fallback { output -> synchronized(lock) { if (gen == generation) _voiceOutput.value = output } }
        handOver(gen, speaker, State.FALLBACK, speaker.voiceOutput.value)
    }

    /**
     * 잡아 둔 문장을 [target]에 순서대로 넘긴 뒤 [final] 상태로 바꾼다. 넘기는 동안(lock 밖) 들어온 문장은 상태가 아직
     * PENDING이라 [waiting] 뒤에 붙고, 다음 차례에 넘어간다. 그 사이 release됐으면 [target]을 놓는다.
     */
    private fun handOver(gen: Int, target: FeedbackSpeaker, final: State, output: VoiceOutput) {
        while (true) {
            val batch = synchronized(lock) {
                if (gen != generation) null
                else if (waiting.isEmpty()) {
                    state = final
                    delegate = target
                    if (output != VoiceOutput.CHECKING) _voiceOutput.value = output
                    return
                } else {
                    waiting.toList().also { waiting.clear() }
                }
            }
            if (batch == null) {
                runCatching { target.release() }
                return
            }
            for ((message, voice, id) in batch) {
                target.speak(message, voice)
                waitingActivity.end(id)
            }
        }
    }

    private companion object {
        const val TAG = "VoiceSelect"
    }
}
