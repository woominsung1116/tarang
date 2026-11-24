package com.taraang.app.audio

import android.speech.tts.TextToSpeech
import com.taraang.app.domain.model.FeedbackType
import com.taraang.app.feedback.FeedbackArbiter
import com.taraang.app.feedback.FeedbackCandidate
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** 새 경고는 이전 문장을 끊되, 말하는 중인 다른 경고는 끊지 않는다(코드 리뷰 M3). */
class VoiceQueueTest {
    @Test
    fun `warning flushes ordinary speech but queues behind another warning`() {
        assertEquals(TextToSpeech.QUEUE_FLUSH, VoiceFeedbackPlayer.queueModeFor(warning = true, warningSpeaking = false))
        assertEquals(TextToSpeech.QUEUE_ADD, VoiceFeedbackPlayer.queueModeFor(warning = true, warningSpeaking = true))
        assertEquals(TextToSpeech.QUEUE_ADD, VoiceFeedbackPlayer.queueModeFor(warning = false, warningSpeaking = false))
        assertEquals(TextToSpeech.QUEUE_ADD, VoiceFeedbackPlayer.queueModeFor(warning = false, warningSpeaking = true))
    }

    @Test
    fun `a nag right after a priority 2 sentence waits for the speaker instead of queueing behind it`() {
        // 리뷰 M(3차): 우선순위 2 문장 다음 틱에 깜빡이 안내가 골라지면 알림음이 앞 문장 위에 겹치고 문장은 약 3초 뒤 회전 직전에 들렸다.
        var now = 0L
        val activity = SpeechActivity({ now }, maxSpeakingMs = 10_000)
        val arbiter = FeedbackArbiter()
        fun pick(type: FeedbackType) = arbiter.select(listOf(FeedbackCandidate(type, type.name)), now, nearTurn = false, speaking = activity.isSpeaking)

        assertEquals(FeedbackType.SCHOOL_ZONE_SPEED, pick(FeedbackType.SCHOOL_ZONE_SPEED)?.type)
        activity.begin("rq-1") // speak()가 받은 순간
        now = 250
        assertTrue(activity.isSpeaking)
        assertNull(pick(FeedbackType.TURN_SIGNAL_MISSING))
        activity.begin("fb-1")
        activity.end("rq-1") // TTS 대기열에 들어감
        now = 2_500
        assertNull(pick(FeedbackType.TURN_SIGNAL_MISSING))
        activity.end("fb-1") // onDone
        now = 2_750
        assertFalse(activity.isSpeaking)
        assertEquals(FeedbackType.TURN_SIGNAL_MISSING, pick(FeedbackType.TURN_SIGNAL_MISSING)?.type)
    }

    @Test
    fun `speaking state expires when the engine never reports the end`() {
        var now = 0L
        val activity = SpeechActivity({ now }, maxSpeakingMs = 10_000)
        activity.begin("fb-1")
        now = 9_999
        assertTrue(activity.isSpeaking)
        now = 10_000
        assertFalse(activity.isSpeaking)
        activity.begin("fb-2")
        activity.clear()
        assertFalse(activity.isSpeaking)
    }
}
