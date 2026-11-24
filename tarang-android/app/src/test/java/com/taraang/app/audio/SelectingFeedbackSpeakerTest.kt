package com.taraang.app.audio

import com.taraang.app.core.Logger
import com.taraang.app.domain.model.FeedbackMessage
import com.taraang.app.domain.model.FeedbackType
import com.taraang.app.domain.model.VoiceOutput
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SelectingFeedbackSpeakerTest {

    private var fallbackHook: () -> Unit = {}

    private open inner class Recording : FeedbackSpeaker {
        val spoken = mutableListOf<String>()
        var released = 0
        var prepared = 0
        var speaking = false
        override val isSpeaking get() = speaking
        override fun speak(message: FeedbackMessage, voiceEnabled: Boolean) {
            spoken += message.text
            if (this !is Primary) fallbackHook()
        }
        override fun prepare() { prepared++ }
        override fun release() { released++ }
    }

    private inner class Primary(private val answerNow: Boolean? = null, private val throwOnStart: Boolean = false) : Recording(), StartableSpeaker {
        var onFirstSpeak: (() -> Unit)? = null
        override fun speak(message: FeedbackMessage, voiceEnabled: Boolean) {
            super.speak(message, voiceEnabled)
            onFirstSpeak?.also { onFirstSpeak = null }?.invoke()
        }
        var onResult: ((Boolean) -> Unit)? = null
        override val voiceOutput: StateFlow<VoiceOutput> = MutableStateFlow(VoiceOutput.PLEOS_TTS)
        override fun start(onResult: (ok: Boolean) -> Unit) {
            if (throwOnStart) throw IllegalStateException("lateinit")
            this.onResult = onResult
            answerNow?.let(onResult)
        }
    }

    private var now = 0L
    private val primaries = mutableListOf<Primary>()
    private val fallbacks = mutableListOf<Recording>()
    private var nextPrimary: () -> Primary? = { Primary().also { primaries += it } }

    private val speaker = SelectingFeedbackSpeaker(
        primary = { nextPrimary() },
        fallback = { onOutput -> Recording().also { fallbacks += it; onOutput(VoiceOutput.EARCON_ONLY) } },
        logger = Logger.Noop,
        nowMs = { now },
    )

    private fun msg(text: String) = FeedbackMessage(FeedbackType.SKILL_PREVIEW, text, 0)

    @Test
    fun `primary success routes speech to Pleos and flushes what came while choosing`() {
        speaker.prepare()
        assertEquals(VoiceOutput.CHECKING, speaker.voiceOutput.value)
        speaker.speak(msg("하나"), true)
        assertTrue(speaker.isSpeaking) // 고르는 중에도 말하는 중으로 본다
        primaries.single().onResult!!(true)
        assertEquals(listOf("하나"), primaries.single().spoken)
        assertFalse(speaker.isSpeaking)
        speaker.speak(msg("둘"), true)
        assertEquals(listOf("하나", "둘"), primaries.single().spoken)
        assertEquals(VoiceOutput.PLEOS_TTS, speaker.voiceOutput.value)
        assertTrue(fallbacks.isEmpty())
    }

    @Test
    fun `a sentence arriving while the waiting ones are handed over goes after them`() {
        // 리뷰 M7: 주 경로로 바꾼 뒤 잡아 둔 문장을 넘기는 사이에 온 문장이 앞질렀다.
        speaker.speak(msg("하나"), true)
        speaker.speak(msg("둘"), true)
        val p = primaries.single()
        p.onFirstSpeak = { speaker.speak(msg("셋"), true) }
        p.onResult!!(true)
        assertEquals(listOf("하나", "둘", "셋"), p.spoken)
        assertFalse(speaker.isSpeaking)
    }

    @Test
    fun `the same order holds when falling back`() {
        speaker.speak(msg("하나"), true)
        speaker.speak(msg("둘"), true)
        val p = primaries.single()
        var reentered = false
        fallbackHook = { if (!reentered) { reentered = true; speaker.speak(msg("셋"), true) } }
        p.onResult!!(false)
        assertEquals(listOf("하나", "둘", "셋"), fallbacks.single().spoken)
    }

    @Test
    fun `primary failure releases it and falls back, keeping the waiting sentence`() {
        speaker.speak(msg("하나"), true)
        primaries.single().onResult!!(false)
        assertEquals(1, primaries.single().released)
        assertEquals(listOf("하나"), fallbacks.single().spoken)
        assertEquals(VoiceOutput.EARCON_ONLY, speaker.voiceOutput.value)
    }

    @Test
    fun `no service package goes straight to the fallback`() {
        nextPrimary = { null }
        speaker.speak(msg("하나"), true)
        assertEquals(listOf("하나"), fallbacks.single().spoken)
    }

    @Test
    fun `an exception while starting falls back`() {
        nextPrimary = { Primary(throwOnStart = true).also { primaries += it } }
        speaker.speak(msg("하나"), true)
        assertEquals(1, primaries.single().released)
        assertEquals(listOf("하나"), fallbacks.single().spoken)
    }

    @Test
    fun `isSpeaking follows the chosen speaker`() {
        nextPrimary = { Primary(answerNow = true).also { primaries += it } }
        speaker.prepare()
        assertFalse(speaker.isSpeaking)
        primaries.single().speaking = true
        assertTrue(speaker.isSpeaking)
    }

    @Test
    fun `release forgets the choice, a late answer is ignored, and the next use chooses again`() {
        speaker.prepare()
        val first = primaries.single()
        speaker.release()
        assertEquals(1, first.released)
        first.onResult!!(true) // 해제 뒤 늦게 온 결과
        speaker.speak(msg("하나"), true)
        assertTrue(first.spoken.isEmpty())
        assertEquals(2, primaries.size)
        primaries[1].onResult!!(true)
        assertEquals(listOf("하나"), primaries[1].spoken)
    }

    @Test
    fun `prepare twice starts once and then prepares the chosen speaker`() {
        nextPrimary = { Primary(answerNow = true).also { primaries += it } }
        speaker.prepare()
        speaker.prepare()
        assertEquals(1, primaries.size)
        assertEquals(1, primaries.single().prepared)
    }

    @Test
    fun `waiting sentences expire with the speaking cap if the primary never answers`() {
        speaker.speak(msg("하나"), true)
        now = VoiceFeedbackPlayer.FOCUS_SAFETY_MS
        assertFalse(speaker.isSpeaking)
    }
}
