package com.taraang.app.audio

import com.taraang.app.core.Logger
import com.taraang.app.domain.model.FeedbackMessage
import com.taraang.app.domain.model.FeedbackType

/** 지연 실행. 안드로이드에서는 메인 Handler, 테스트에서는 가짜 시계. */
interface SpeechScheduler {
    fun nowMs(): Long

    fun post(delayMs: Long, action: () -> Unit): Cancel

    fun interface Cancel {
        fun cancel()
    }
}

/** 오디오 포커스. 엔진(Pleos TTS)이 포커스를 잡지 않으므로 앱이 잡는다. */
interface SpeechFocus {
    /** 잡았으면 true. 거부돼도 말은 한다(차량 정책이 막으면 소리가 안 날 뿐). */
    fun request(): Boolean

    fun abandon()
}

fun interface EarconPlayer {
    /** [alert]는 [FeedbackMessage.alert]: 같은 타입이라도 경고음으로 낸다. */
    fun play(type: FeedbackType, alert: Boolean)
}

/**
 * 앱이 관리하는 음성 대기열. 엔진([SpeechEngine])에 대기열이 없어서 순서·끊기·끝 판정을 여기서 한다. 순수 Kotlin(JVM 테스트 대상).
 * 모든 메서드는 한 스레드(메인)에서 부른다. [SpeechActivity] 장부만 다른 스레드(주행 루프)가 읽는다.
 *
 * 규칙
 * - 한 번에 한 문장. 일반 문장은 앞 문장이 끝난(onDone·onStop·onError·감시 시간 초과) 뒤 다음 문장.
 * - 새 경고(우선순위 1)는 말하는 중인 일반 문장을 [SpeechEngine.stop]으로 끊고(페이드아웃을 기다린 뒤) 바로 말한다. 기다리던 일반 문장은 버린다.
 *   단 말하는 중인 경고는 끊지 않는다: 그 뒤(기다리는 일반 문장보다 앞)에 잇는다.
 * - 각 항목은 포커스 → 알림음 → 그 알림음 길이([Earcons.leadMs], 타입·경고음 여부별) + [PRE_ROLL_MS] 무음 → 문장. 음성을 껐거나 문장이 비면 알림음만.
 *   알림음은 앞 문장이 끝난 뒤에 내므로 말하는 중인 문장 위에 겹치지 않는다.
 * - 끝난 문장은 장부에서 지운다. 끊겨서 엔진이 끝을 알리지 않는 문장도 끊는 순간 지운다.
 * - 대기열이 비면 포커스를 돌려준다. 포커스를 잃으면(LOSS, LOSS_TRANSIENT: Gleo 호출 등) 바로 멈추고 대기열을 비운다.
 * - 감시: 말을 보낸 뒤 [watchdogMs] 안에 끝이 안 오면 멈추고 다음으로 간다(장부의 10초 상한과 같은 값).
 */
class SpeechQueue(
    private val engine: SpeechEngine,
    private val scheduler: SpeechScheduler,
    private val focus: SpeechFocus,
    private val earcon: EarconPlayer,
    private val activity: SpeechActivity,
    private val logger: Logger,
    private val watchdogMs: Long = VoiceFeedbackPlayer.FOCUS_SAFETY_MS,
    /** 엔진에 보내기 전 문장 손질(숫자 읽기 등). 기본은 그대로. */
    private val spoken: (String) -> String = { it },
) : SpeechEngine.Events {

    private class Item(val id: String, val type: FeedbackType, val alert: Boolean, val text: String?, val submittedAt: Long) {
        val warning get() = type.priority == 1

        /** 끊을 수 있는 순위: 새 경고 2, 회전 임박 길 안내 1, 나머지 0. 높은 순위만 낮은 순위를 끊는다. */
        val rank get() = when {
            warning -> 2
            type == FeedbackType.TURN_GUIDANCE -> 1
            else -> 0
        }
        var speaking = false
        var sentAt = 0L
        var heard = false

        /** 회전 임박 길 안내에 끊겨 대기열 맨 앞에 다시 넣었다(한 번만). */
        var resaid = false
    }

    private var current: Item? = null
    private val pending = ArrayDeque<Item>()
    private var timer: SpeechScheduler.Cancel? = null
    private var watchdog: SpeechScheduler.Cancel? = null
    private var focusHeld = false

    /**
     * 우리가 부른 stop()마다 그 onStop을 기다리는 기한. 그 안에 온 onStop은 우리 stop()의 응답으로 보고 버린다
     * (다음 문장의 onStart보다 늦게 와도 지금 문장을 끝내지 않게). 기한이 지나도 안 온 응답은 잊는다
     * (그 뒤 엔진이 스스로 멈춘 onStop은 진짜로 받는다). 콜백에 문장 id가 없어서 시간으로 짝을 짓는다.
     */
    private val ownStops = ArrayDeque<Long>()

    /** 데우기 문장을 보낸 상태. onStart에서 바로 멈춘다(소리가 나기 전). */
    private var warming = false
    private var warmingTimer: SpeechScheduler.Cancel? = null
    private var warmingResult: ((Boolean) -> Unit)? = null

    /** 말하는 중이거나 기다리는 항목이 있는가(테스트·로그용). */
    val busy: Boolean get() = current != null || pending.isNotEmpty()

    /** [requestId]는 호출자가 이미 [SpeechActivity.begin]한 id다. 끝나면 여기서 end한다. */
    fun submit(message: FeedbackMessage, voiceEnabled: Boolean, requestId: String) {
        val text = if (voiceEnabled) spoken(message.text).trim().takeIf { it.isNotEmpty() } else null
        val item = Item(requestId, message.type, message.alert, text, scheduler.nowMs())
        if (warming) endWarming(ok = true, stopEngine = true)
        val now = current
        when {
            now == null -> start(item, leadMs = 0)
            item.rank <= now.rank -> {
                // 같거나 높은 순위가 말하는 중이면 끊지 않고, 기다리는 것 중 낮은 순위보다 앞에 선다.
                val at = pending.indexOfFirst { it.rank < item.rank }.let { if (it < 0) pending.size else it }
                pending.add(at, item)
            }
            item.rank == 1 -> {
                // 회전 임박 길 안내는 말하는 중인 코칭 문장을 끊는다(기다리던 문장은 그대로 뒤에 둔다).
                val wasSpeaking = now.speaking
                interrupt(now, "길 안내가 끊음")
                // 회전과 무관한 코칭(과속·보호구역·급제동)은 끊겨도 아직 맞는 말이라 길 안내 뒤 맨 앞에서 한 번 더 말한다.
                // 깜빡이 안내·예고·다른 길 안내는 그 회전(지점)에 묶여 있어 지난 뒤에 다시 하지 않는다.
                if (now.type in RESAY_AFTER_GUIDANCE && !now.resaid) {
                    now.resaid = true
                    now.speaking = false
                    now.heard = false
                    pending.addFirst(now)
                }
                start(item, leadMs = if (wasSpeaking) FADE_OUT_MS else 0)
            }
            else -> {
                val dropped = pending.filter { !it.warning }
                dropped.forEach { activity.end(it.id) }
                pending.removeAll { !it.warning }
                if (dropped.isNotEmpty()) logger.d(TAG, "경고가 기다리던 문장 ${dropped.size}개를 버림")
                val wasSpeaking = now.speaking
                interrupt(now, "경고가 끊음")
                start(item, leadMs = if (wasSpeaking) FADE_OUT_MS else 0)
            }
        }
    }

    /**
     * 엔진을 데운다: 짧은 문장을 보내고 onStart(실제 음성보다 앞)에서 바로 멈춘다. 엔진이 처음 뜰 때 모델을 읽느라
     * 첫 문장이 약 3.5초 늦는 것을 주행 전에 치른다. 빈 문장은 끝 알림이 안 와서 쓰지 않는다. 말하는 중이면 하지 않는다.
     */
    fun warmUp(onResult: (ok: Boolean) -> Unit = {}) {
        if (busy || warming) return
        warming = true
        warmingResult = onResult
        try {
            engine.speak(WARM_UP_TEXT)
        } catch (e: Exception) {
            logger.w(TAG, "데우기 실패", e)
            endWarming(ok = false, stopEngine = false)
            return
        }
        warmingTimer = scheduler.post(WARM_UP_TIMEOUT_MS) {
            if (warming) {
                logger.w(TAG, "데우기 ${WARM_UP_TIMEOUT_MS}ms 안에 시작 알림 없음")
                endWarming(ok = false, stopEngine = true)
            }
        }
    }

    /**
     * 데우기를 끝낸다. [ok]는 엔진이 문장을 받아 재생을 시작했는가(모델을 읽었다). 실제 문장이 데우기를 끊은 경우도
     * 그 문장이 엔진을 데우므로 성공으로 본다. 실패면 호출자가 다음 기회에 다시 데운다.
     */
    private fun endWarming(ok: Boolean, stopEngine: Boolean) {
        warming = false
        warmingTimer?.cancel()
        warmingTimer = null
        if (stopEngine) stopEngine()
        warmingResult?.also { warmingResult = null }?.invoke(ok)
    }

    /** 우리가 부르는 stop(). 응답 onStop을 버리도록 기한을 적어 둔다. */
    private fun stopEngine() {
        ownStops.addLast(scheduler.nowMs() + OWN_STOP_ACK_MS)
        runCatching { engine.stop() }
    }

    /** 포커스를 잃었다(Gleo 음성 호출 등). 지금 문장을 멈추고 기다리던 것도 버린다. */
    fun onFocusLost() {
        if (!busy) {
            focusHeld = false
            return
        }
        logger.d(TAG, "오디오 포커스 잃음, 음성 멈춤")
        pending.forEach { activity.end(it.id) }
        pending.clear()
        current?.let { interrupt(it, "포커스 잃음") }
        abandonFocus()
    }

    fun release() {
        pending.forEach { activity.end(it.id) }
        pending.clear()
        current?.let { interrupt(it, "해제") }
        if (warming) endWarming(ok = false, stopEngine = true)
        abandonFocus()
        activity.clear()
    }

    private fun start(item: Item, leadMs: Long) {
        if (item.type == FeedbackType.TURN_GUIDANCE && scheduler.nowMs() - item.submittedAt > GUIDANCE_STALE_MS) {
            // 앞 문장(경고 등)을 기다리는 사이 회전에 너무 가까워졌다. 늦은 길 안내는 하지 않는다.
            logger.d(TAG, "늦은 길 안내 버림")
            activity.end(item.id)
            val next = pending.removeFirstOrNull()
            if (next != null) start(next, leadMs = 0) else abandonFocus()
            return
        }
        current = item
        logger.d(TAG, "차례 ${item.type}${if (item.text == null) " 알림음만" else ""}")
        // 장부의 10초 상한을 이 항목이 차례를 받은 때부터 다시 잰다(기다린 시간 때문에 말하는 중에 풀리지 않게).
        activity.begin(item.id)
        if (!focusHeld) {
            if (!focus.request()) logger.w(TAG, "오디오 포커스 거부됨, 그대로 재생")
            focusHeld = true
        }
        if (leadMs > 0) timer = scheduler.post(leadMs) { if (current === item) playItem(item) } else playItem(item)
    }

    private fun playItem(item: Item) {
        earcon.play(item.type, item.alert)
        val text = item.text
        val leadMs = Earcons.leadMs(item.type, item.alert)
        timer = if (text == null) {
            scheduler.post(leadMs) { if (current === item) finish(item, "알림음만") }
        } else {
            scheduler.post(leadMs + PRE_ROLL_MS) { if (current === item) send(item, text) }
        }
    }

    private fun send(item: Item, text: String) {
        item.speaking = true
        item.sentAt = scheduler.nowMs()
        logger.d(TAG, "말함 ${item.type} ${text.length}자")
        try {
            engine.speak(text)
        } catch (e: Exception) {
            logger.w(TAG, "speak 실패", e)
            finish(item, "speak 예외")
            return
        }
        watchdog = scheduler.post(watchdogMs) {
            if (current !== item) return@post
            logger.w(TAG, "${watchdogMs}ms 안에 끝 알림이 없어 멈춤")
            stopEngine()
            finish(item, "시간 초과")
        }
    }

    /** 말하는 중이면 멈추고, 끝 알림을 기다리지 않고 장부에서 지운다(끊긴 문장에는 끝 알림이 안 오거나 늦게 온다). */
    private fun interrupt(item: Item, why: String) {
        if (item.speaking) stopEngine()
        clearTimers()
        activity.end(item.id)
        current = null
        logger.d(TAG, "끊음($why)")
    }

    private fun finish(item: Item, why: String) {
        clearTimers()
        activity.end(item.id)
        current = null
        if (item.speaking) logger.d(TAG, "끝($why) ${scheduler.nowMs() - item.sentAt}ms")
        val next = pending.removeFirstOrNull()
        if (next != null) start(next, leadMs = 0) else abandonFocus()
    }

    private fun clearTimers() {
        timer?.cancel()
        timer = null
        watchdog?.cancel()
        watchdog = null
    }

    private fun abandonFocus() {
        if (!focusHeld) return
        focusHeld = false
        focus.abandon()
    }

    private val speakingItem: Item? get() = current?.takeIf { it.speaking }

    override fun onStart() {
        if (warming) {
            logger.d(TAG, "엔진 데움")
            endWarming(ok = true, stopEngine = true)
            return
        }
        speakingItem?.let { logger.d(TAG, "재생 시작 +${scheduler.nowMs() - it.sentAt}ms") }
    }

    override fun onAudio() {
        val item = speakingItem ?: return
        if (item.heard) return
        item.heard = true
        // onStart가 아니라 첫 RMS가 실제로 음성이 나오기 시작했다는 신호다(엔진이 무음으로 재생을 먼저 연다).
        logger.d(TAG, "첫 음성 +${scheduler.nowMs() - item.sentAt}ms")
    }

    override fun onDone() {
        val item = speakingItem ?: return
        finish(item, "완료")
    }

    override fun onStop() {
        val now = scheduler.nowMs()
        while (ownStops.isNotEmpty() && ownStops.first() < now) ownStops.removeFirst()
        if (ownStops.isNotEmpty()) {
            ownStops.removeFirst()
            return
        }
        val item = speakingItem ?: return
        finish(item, "엔진이 멈춤")
    }

    override fun onError(reason: String) {
        logger.w(TAG, "음성 오류 $reason")
        if (warming) {
            endWarming(ok = false, stopEngine = false)
            return
        }
        val item = speakingItem ?: return
        finish(item, "오류")
    }

    companion object {
        private const val TAG = "VoiceQueue"

        /** Pleos 음성 안내 가이드: 음성 앞 무음 150~200ms(첫 음절 잘림 방지). 엔진도 재생을 무음으로 먼저 연다. */
        const val PRE_ROLL_MS = 150L

        /** 엔진이 stop() 뒤 소리를 줄이는 시간(실측 약 200ms). 경고가 끊을 때 이만큼 기다린 뒤 알림음을 낸다. */
        const val FADE_OUT_MS = 200L

        /** 회전 임박 길 안내가 기다릴 수 있는 시간. 50km/h로 약 55m: 임박 안내 거리([80, 180]m) 안에서 회전 전에 말이 끝나게. */
        const val GUIDANCE_STALE_MS = 4_000L

        /** 회전 임박 길 안내에 끊기면 그 뒤 다시 말하는 코칭. 회전·지점에 묶이지 않아 몇 초 뒤에도 맞는 말이다. */
        val RESAY_AFTER_GUIDANCE = setOf(
            FeedbackType.SCHOOL_ZONE_AHEAD,
            FeedbackType.SCHOOL_ZONE_SPEED,
            FeedbackType.SPEED_LIMIT_SUSTAINED,
            FeedbackType.HARD_BRAKE_REPEAT,
        )

        const val WARM_UP_TEXT = "네."
        /** 실측 첫 기동(모델 읽기)이 약 3.5초라 넉넉히. 넘으면 데우기 실패로 보고 다음에 다시 데운다. */
        const val WARM_UP_TIMEOUT_MS = 6_000L

        /** 우리 stop()의 onStop을 기다리는 기한. 실측 응답은 약 10ms, 다음 문장은 최소 400ms 뒤에 보낸다. */
        const val OWN_STOP_ACK_MS = 2_000L
    }
}
