package com.taraang.app.audio

import com.taraang.app.core.Logger
import com.taraang.app.domain.model.FeedbackMessage
import com.taraang.app.domain.model.FeedbackType
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** 앱 대기열 규칙. 엔진은 Pleos TTS 실측대로 흉내 낸다: 대기열 없음, 끊긴 문장에는 끝 알림 없음, stop()에는 onStop. */
class SpeechQueueTest {

    private class FakeScheduler : SpeechScheduler {
        var now = 0L
        private var seq = 0
        private val tasks = mutableListOf<Triple<Long, Int, () -> Unit>>()
        private val cancelled = mutableSetOf<Int>()
        override fun nowMs() = now
        override fun post(delayMs: Long, action: () -> Unit): SpeechScheduler.Cancel {
            val id = seq++
            tasks += Triple(now + delayMs, id, action)
            return SpeechScheduler.Cancel { cancelled += id }
        }

        fun advance(ms: Long) {
            val until = now + ms
            while (true) {
                val next = tasks.filter { it.second !in cancelled && it.first <= until }.minWithOrNull(compareBy({ it.first }, { it.second })) ?: break
                tasks.remove(next)
                now = next.first
                next.third()
            }
            now = until
        }
    }

    private class FakeEngine : SpeechEngine {
        val calls = mutableListOf<String>()
        override fun start(events: SpeechEngine.Events, onResult: (Boolean, String?) -> Unit) = onResult(true, null)
        override fun speak(text: String) { calls += "speak:$text" }
        override fun stop() { calls += "stop" }
        override fun release() { calls += "release" }
        val spoken get() = calls.filter { it.startsWith("speak:") }.map { it.removePrefix("speak:") }
    }

    private val scheduler = FakeScheduler()
    private val engine = FakeEngine()
    private val log = mutableListOf<String>()
    private var focusGranted = true
    private val focus = object : SpeechFocus {
        override fun request(): Boolean { log += "focus+"; return focusGranted }
        override fun abandon() { log += "focus-" }
    }
    private val earcon = EarconPlayer { type, alert -> log += "earcon:${type.name}${if (alert) "!" else ""}" }
    private val activity = SpeechActivity({ scheduler.now }, 10_000)
    private val queue = SpeechQueue(engine, scheduler, focus, earcon, activity, Logger.Noop)
    private var seq = 0

    private fun say(type: FeedbackType, text: String, voice: Boolean = true, alert: Boolean = false): String {
        val id = "rq-${++seq}"
        activity.begin(id)
        queue.submit(FeedbackMessage(type, text, 0, alert), voice, id)
        return id
    }

    /** 기본 알림음 자리(SKILL_PREVIEW·NEW_WARNING 등 250ms) + 사전 무음. */
    private val gap = Earcons.DEFAULT_MS + SpeechQueue.PRE_ROLL_MS

    @Test
    fun `the turn signal nag after an ignored request plays a longer alert and its sentence waits for it, at most 0_4 s later`() {
        val alert = Earcons.leadMs(FeedbackType.TURN_SIGNAL_MISSING, alert = true)
        assertEquals(Earcons.TURN_SIGNAL_ALERT.durationMs, alert)
        assertTrue(alert in 300..600)
        assertTrue(alert - Earcons.DEFAULT_MS <= 400)
        say(FeedbackType.TURN_SIGNAL_MISSING, "깜빡이를 켜 주세요.", alert = true)
        assertEquals(listOf("focus+", "earcon:TURN_SIGNAL_MISSING!"), log)
        scheduler.advance(alert + SpeechQueue.PRE_ROLL_MS - 1)
        assertTrue(engine.spoken.isEmpty()) // 경고음이 끝나기 전(+사전 무음)에는 말하지 않는다
        scheduler.advance(1)
        assertEquals(listOf("깜빡이를 켜 주세요."), engine.spoken)
    }

    @Test
    fun `the first turn signal mention has no alert, an ordinary earcon and the default wait`() {
        assertNotEquals(Earcons.TURN_SIGNAL_ALERT, Earcons.forType(FeedbackType.TURN_SIGNAL_MISSING))
        say(FeedbackType.TURN_SIGNAL_MISSING, "깜빡이를 켜 주세요.")
        assertEquals(listOf("focus+", "earcon:TURN_SIGNAL_MISSING"), log)
        scheduler.advance(gap - 1)
        assertTrue(engine.spoken.isEmpty())
        scheduler.advance(1)
        assertEquals(listOf("깜빡이를 켜 주세요."), engine.spoken)
    }

    @Test
    fun `every earcon length is what the queue waits for, and only the alert is longer than 250 ms`() {
        FeedbackType.entries.forEach { type ->
            for (alert in listOf(false, true)) {
                val earcon = Earcons.forType(type, alert)
                if (earcon == null) assertEquals(type.name, Earcons.DEFAULT_MS, Earcons.leadMs(type, alert))
                else assertEquals(type.name, earcon.durationMs, Earcons.leadMs(type, alert))
                if (!(alert && type == FeedbackType.TURN_SIGNAL_MISSING)) assertEquals(type.name, Earcons.DEFAULT_MS, Earcons.leadMs(type, alert))
                earcon?.let { assertEquals(type.name, it.durationMs * Earcons.SAMPLE_RATE / 1_000, Earcons.pcm(it).size.toLong()) }
            }
        }
    }

    @Test
    fun `earcon then pre-roll then sentence, and focus is held until the queue empties`() {
        say(FeedbackType.SKILL_PREVIEW, "곧 우회전 구간이에요.")
        assertEquals(listOf("focus+", "earcon:SKILL_PREVIEW"), log)
        scheduler.advance(gap - 1)
        assertTrue(engine.spoken.isEmpty())
        scheduler.advance(1)
        assertEquals(listOf("곧 우회전 구간이에요."), engine.spoken)
        assertTrue(activity.isSpeaking)
        queue.onStart()
        queue.onAudio()
        queue.onDone()
        assertFalse(activity.isSpeaking)
        assertEquals("focus-", log.last())
    }

    @Test
    fun `two ordinary sentences play in order, the second only after the first is done`() {
        say(FeedbackType.SKILL_PREVIEW, "하나")
        say(FeedbackType.TURN_SIGNAL_MISSING, "둘")
        scheduler.advance(gap)
        assertEquals(listOf("하나"), engine.spoken)
        scheduler.advance(5_000)
        assertEquals(listOf("하나"), engine.spoken) // 엔진이 끝을 알리기 전에는 보내지 않는다(보내면 앞 문장이 끊긴다)
        queue.onDone()
        assertEquals("earcon:TURN_SIGNAL_MISSING", log.last()) // 알림음은 앞 문장이 끝난 뒤
        scheduler.advance(Earcons.leadMs(FeedbackType.TURN_SIGNAL_MISSING) + SpeechQueue.PRE_ROLL_MS)
        assertEquals(listOf("하나", "둘"), engine.spoken)
        assertEquals(1, log.count { it == "focus+" }) // 이어 말하는 동안 포커스를 한 번만 잡는다
        queue.onDone()
        assertFalse(activity.isSpeaking)
        assertFalse(queue.busy)
    }

    @Test
    fun `a warning cuts an ordinary sentence, drops the waiting ones and waits for the fade before its earcon`() {
        say(FeedbackType.SKILL_PREVIEW, "일반")
        say(FeedbackType.HARD_BRAKE_REPEAT, "기다림")
        scheduler.advance(gap)
        queue.onStart()
        log.clear()
        say(FeedbackType.NEW_WARNING, "경고")
        assertEquals("stop", engine.calls.last())
        assertTrue(log.isEmpty()) // 페이드아웃 동안 알림음을 내지 않는다
        queue.onStop() // 우리가 부른 stop()의 응답: 경고를 끝내면 안 된다
        scheduler.advance(SpeechQueue.FADE_OUT_MS)
        assertEquals(listOf("earcon:NEW_WARNING"), log)
        scheduler.advance(gap)
        assertEquals(listOf("일반", "경고"), engine.spoken)
        assertTrue(activity.isSpeaking)
        queue.onDone()
        assertFalse(activity.isSpeaking) // 끊긴 문장(first)과 버린 문장(waiting)도 끝남으로 처리됐다
        assertFalse(queue.busy)
        scheduler.advance(10_000)
        assertEquals(listOf("일반", "경고"), engine.spoken)
    }

    @Test
    fun `a warning does not cut a speaking warning, it goes next ahead of ordinary sentences`() {
        say(FeedbackType.NEW_WARNING, "경고1")
        scheduler.advance(gap)
        say(FeedbackType.SKILL_PREVIEW, "일반")
        say(FeedbackType.NEW_WARNING, "경고2")
        assertFalse(engine.calls.contains("stop"))
        queue.onDone()
        scheduler.advance(gap)
        queue.onDone()
        scheduler.advance(gap)
        assertEquals(listOf("경고1", "경고2", "일반"), engine.spoken)
    }

    @Test
    fun `a warning during the earcon gap of an ordinary sentence replaces it without stopping the engine`() {
        say(FeedbackType.SKILL_PREVIEW, "일반")
        scheduler.advance(100)
        say(FeedbackType.NEW_WARNING, "경고")
        assertFalse(engine.calls.contains("stop"))
        scheduler.advance(gap)
        assertEquals(listOf("경고"), engine.spoken)
    }

    @Test
    fun `blank text and voice off play only the earcon and never reach the engine`() {
        say(FeedbackType.SKILL_PREVIEW, "   ")
        say(FeedbackType.SKILL_PREVIEW, "말", voice = false)
        scheduler.advance(Earcons.DEFAULT_MS)
        assertTrue(activity.isSpeaking)
        scheduler.advance(Earcons.DEFAULT_MS)
        assertTrue(engine.spoken.isEmpty())
        assertEquals(2, log.count { it.startsWith("earcon") })
        assertFalse(activity.isSpeaking)
        assertEquals("focus-", log.last())
    }

    @Test
    fun `the watchdog stops a sentence whose end never comes and moves on`() {
        say(FeedbackType.SKILL_PREVIEW, "하나")
        say(FeedbackType.SKILL_PREVIEW, "둘")
        scheduler.advance(gap)
        scheduler.advance(VoiceFeedbackPlayer.FOCUS_SAFETY_MS)
        assertEquals("stop", engine.calls[1])
        queue.onStop() // 감시가 부른 stop()의 응답은 다음 문장을 끝내지 않는다
        scheduler.advance(gap)
        assertEquals(listOf("하나", "둘"), engine.spoken)
        assertTrue(activity.isSpeaking)
        queue.onDone()
        assertFalse(activity.isSpeaking)
    }

    @Test
    fun `an engine error or engine stop ends the sentence`() {
        say(FeedbackType.SKILL_PREVIEW, "하나")
        say(FeedbackType.SKILL_PREVIEW, "둘")
        scheduler.advance(gap)
        queue.onError("ON_DEVICE_ENGINE_ERROR")
        scheduler.advance(gap)
        assertEquals(listOf("하나", "둘"), engine.spoken)
        queue.onStop()
        assertFalse(activity.isSpeaking)
    }

    @Test
    fun `losing focus stops at once and clears the queue`() {
        say(FeedbackType.SKILL_PREVIEW, "하나")
        say(FeedbackType.SKILL_PREVIEW, "둘")
        scheduler.advance(gap)
        queue.onFocusLost()
        assertEquals("stop", engine.calls.last())
        assertFalse(activity.isSpeaking)
        assertEquals("focus-", log.last())
        scheduler.advance(10_000)
        assertEquals(listOf("하나"), engine.spoken)
    }

    @Test
    fun `stale callbacks with nothing speaking are ignored`() {
        queue.onDone()
        queue.onStop()
        queue.onError("x")
        say(FeedbackType.SKILL_PREVIEW, "하나")
        queue.onDone() // 아직 보내지 않은 문장(알림음 중)을 끝내지 않는다
        assertTrue(activity.isSpeaking)
        scheduler.advance(gap)
        assertEquals(listOf("하나"), engine.spoken)
    }

    @Test
    fun `focus denied still plays`() {
        focusGranted = false
        say(FeedbackType.SKILL_PREVIEW, "하나")
        scheduler.advance(gap)
        assertEquals(listOf("하나"), engine.spoken)
    }

    @Test
    fun `warm up stops at the first start before any sound and does not count as speaking`() {
        queue.warmUp()
        assertEquals(listOf(SpeechQueue.WARM_UP_TEXT), engine.spoken)
        assertFalse(activity.isSpeaking)
        assertTrue(log.isEmpty()) // 데우기는 포커스·알림음 없이
        queue.onStart()
        assertEquals("stop", engine.calls.last())
        queue.onStop()
        say(FeedbackType.SKILL_PREVIEW, "하나")
        scheduler.advance(gap)
        queue.onStart()
        queue.onDone()
        assertFalse(activity.isSpeaking)
    }

    @Test
    fun `a message during warm up stops the warm up first`() {
        queue.warmUp()
        say(FeedbackType.SKILL_PREVIEW, "하나")
        assertEquals("stop", engine.calls.last())
        queue.onStop()
        scheduler.advance(gap)
        assertEquals(listOf(SpeechQueue.WARM_UP_TEXT, "하나"), engine.spoken)
        assertTrue(activity.isSpeaking)
        queue.onDone()
        assertFalse(activity.isSpeaking)
    }

    @Test
    fun `a late onStop for our own stop arriving after the next sentence started does not end it`() {
        // 리뷰 M1: 데우기를 멈춘 stop()의 onStop이 다음 문장의 onStart보다 늦게 온 경우.
        queue.warmUp()
        say(FeedbackType.SKILL_PREVIEW, "하나")
        scheduler.advance(gap)
        queue.onStart()
        queue.onStop()
        assertTrue(activity.isSpeaking)
        queue.onDone()
        assertFalse(activity.isSpeaking)
    }

    @Test
    fun `a late onStop after a warning cut the previous sentence does not end the warning`() {
        say(FeedbackType.SKILL_PREVIEW, "일반")
        scheduler.advance(gap)
        queue.onStart()
        say(FeedbackType.NEW_WARNING, "경고")
        scheduler.advance(SpeechQueue.FADE_OUT_MS + gap)
        queue.onStart() // 경고 문장의 시작이 먼저
        queue.onStop() // 끊긴 문장의 onStop이 늦게
        assertTrue(activity.isSpeaking)
        assertEquals(listOf("일반", "경고"), engine.spoken)
    }

    @Test
    fun `an engine stop long after our own stop still ends the sentence`() {
        // 우리가 부른 stop()에 onStop이 끝내 오지 않았다면, 한참 뒤 엔진이 스스로 멈춘 onStop은 진짜다.
        queue.warmUp()
        say(FeedbackType.SKILL_PREVIEW, "하나")
        scheduler.advance(gap)
        queue.onStart()
        scheduler.advance(SpeechQueue.OWN_STOP_ACK_MS + 1)
        queue.onStop()
        assertFalse(activity.isSpeaking)
    }

    @Test
    fun `warm up gives up after its timeout, stops the engine and reports failure`() {
        // 리뷰 M2: 첫 기동은 약 3.5초라 상한은 그보다 넉넉해야 한다.
        assertTrue(SpeechQueue.WARM_UP_TIMEOUT_MS >= 6_000)
        var result: Boolean? = null
        queue.warmUp { result = it }
        scheduler.advance(SpeechQueue.WARM_UP_TIMEOUT_MS - 1)
        assertEquals(null, result)
        scheduler.advance(1)
        assertEquals(false, result)
        assertEquals("stop", engine.calls.last())
    }

    @Test
    fun `warm up reports success at the first start and failure on an engine error`() {
        var ok: Boolean? = null
        queue.warmUp { ok = it }
        queue.onStart()
        assertEquals(true, ok)
        queue.onStop()
        var failed: Boolean? = null
        queue.warmUp { failed = it }
        queue.onError("ON_DEVICE_ENGINE_ERROR")
        assertEquals(false, failed)
    }

    @Test
    fun `a near turn guidance cuts a coaching sentence but keeps the waiting ones after it`() {
        say(FeedbackType.SKILL_PREVIEW, "코칭")
        say(FeedbackType.HARD_BRAKE_REPEAT, "기다림")
        scheduler.advance(gap)
        queue.onStart()
        say(FeedbackType.TURN_GUIDANCE, "곧 우회전")
        assertEquals("stop", engine.calls.last())
        queue.onStop()
        scheduler.advance(SpeechQueue.FADE_OUT_MS + gap)
        queue.onDone()
        scheduler.advance(gap)
        assertEquals(listOf("코칭", "곧 우회전", "기다림"), engine.spoken)
    }

    @Test
    fun `a coaching sentence cut by a near turn guidance is said again first, a turn-bound one is not`() {
        // 과속·보호구역·급제동 코칭은 회전과 무관해 끊겨도 아직 맞는 말이다: 길 안내 뒤 맨 앞에서 다시 말한다(한 번만).
        for (type in listOf(FeedbackType.SCHOOL_ZONE_SPEED, FeedbackType.SPEED_LIMIT_SUSTAINED, FeedbackType.HARD_BRAKE_REPEAT, FeedbackType.SCHOOL_ZONE_AHEAD)) {
            engine.calls.clear()
            say(type, "코칭")
            say(FeedbackType.ROUTE_GUIDANCE, "기다림")
            scheduler.advance(gap)
            say(FeedbackType.TURN_GUIDANCE, "곧 우회전")
            queue.onStop()
            scheduler.advance(SpeechQueue.FADE_OUT_MS + gap)
            queue.onDone()
            scheduler.advance(gap)
            // 다시 말하는 중에 또 임박 안내가 끊으면 더는 되살리지 않는다
            say(FeedbackType.TURN_GUIDANCE, "곧 좌회전")
            queue.onStop()
            scheduler.advance(SpeechQueue.FADE_OUT_MS + gap)
            queue.onDone()
            scheduler.advance(gap)
            queue.onDone()
            scheduler.advance(gap)
            assertEquals(type.name, listOf("코칭", "곧 우회전", "코칭", "곧 좌회전", "기다림"), engine.spoken)
            queue.onDone()
            scheduler.advance(gap)
            assertFalse(activity.isSpeaking)
        }
        // 깜빡이 안내·예고는 그 회전(지점)에 묶인 말이라 지나간 뒤 다시 하지 않는다
        for (type in listOf(FeedbackType.TURN_SIGNAL_MISSING, FeedbackType.SKILL_PREVIEW, FeedbackType.KNOWN_SPOT_PREVIEW, FeedbackType.ROUTE_GUIDANCE)) {
            engine.calls.clear()
            say(type, "묶인 말")
            scheduler.advance(Earcons.leadMs(type) + SpeechQueue.PRE_ROLL_MS)
            say(FeedbackType.TURN_GUIDANCE, "곧 우회전")
            queue.onStop()
            scheduler.advance(SpeechQueue.FADE_OUT_MS + gap)
            queue.onDone()
            scheduler.advance(gap)
            assertEquals(type.name, listOf("묶인 말", "곧 우회전"), engine.spoken)
            assertFalse(activity.isSpeaking)
        }
    }

    @Test
    fun `turn guidance waits behind a warning, and is dropped if it waited too long`() {
        say(FeedbackType.NEW_WARNING, "경고")
        scheduler.advance(gap)
        say(FeedbackType.TURN_GUIDANCE, "곧 우회전")
        assertFalse(engine.calls.contains("stop"))
        scheduler.advance(SpeechQueue.GUIDANCE_STALE_MS + 1)
        queue.onDone()
        scheduler.advance(gap)
        assertEquals(listOf("경고"), engine.spoken) // 회전에 너무 가까워진 안내는 하지 않는다
        assertFalse(activity.isSpeaking)
    }

    @Test
    fun `turn guidance that waited exactly the stale limit is still said, one millisecond more is dropped`() {
        say(FeedbackType.NEW_WARNING, "경고")
        scheduler.advance(gap)
        say(FeedbackType.TURN_GUIDANCE, "곧 우회전")
        scheduler.advance(SpeechQueue.GUIDANCE_STALE_MS)
        queue.onDone()
        scheduler.advance(gap)
        assertEquals(listOf("경고", "곧 우회전"), engine.spoken)
    }

    @Test
    fun `a warning still cuts turn guidance, and guidance does not cut guidance`() {
        say(FeedbackType.TURN_GUIDANCE, "곧 우회전")
        scheduler.advance(gap)
        say(FeedbackType.TURN_GUIDANCE, "곧 좌회전")
        assertFalse(engine.calls.contains("stop"))
        say(FeedbackType.NEW_WARNING, "경고")
        assertEquals("stop", engine.calls.last())
    }

    @Test
    fun `text goes through the spoken transform`() {
        val q = SpeechQueue(engine, scheduler, focus, earcon, activity, Logger.Noop, spoken = SpokenNumbers::normalize)
        activity.begin("x")
        q.submit(FeedbackMessage(FeedbackType.SCHOOL_ZONE_SPEED, "시속 30 이하로 천천히요.", 0), true, "x")
        scheduler.advance(gap)
        assertEquals(listOf("시속 삼십 이하로 천천히요."), engine.spoken)
    }

    @Test
    fun `release stops, clears and abandons focus`() {
        say(FeedbackType.SKILL_PREVIEW, "하나")
        say(FeedbackType.SKILL_PREVIEW, "둘")
        scheduler.advance(gap)
        queue.release()
        assertEquals("stop", engine.calls.last())
        assertFalse(activity.isSpeaking)
        assertEquals("focus-", log.last())
    }
}
