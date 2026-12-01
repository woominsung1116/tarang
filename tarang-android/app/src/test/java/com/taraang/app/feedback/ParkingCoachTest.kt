package com.taraang.app.feedback

import com.taraang.app.domain.model.ParkingManeuver
import com.taraang.app.domain.model.ParkingSetup
import com.taraang.app.domain.model.ParkingSide
import com.taraang.app.domain.signal.Gear
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** 주차 연습 상태기계(ARCHITECTURE.md 5장 "주차 연습"). 0.25초 틱, 말할 문장은 바로 말한 것으로 본다. */
class ParkingCoachTest {

    /** 한 구간: [ms] 동안 기어·조향(도, 왼쪽 음수)·브레이크를 유지한다. */
    private data class Seg(val ms: Long, val gear: Gear?, val steer: Double?, val brake: Boolean?, val speed: Double? = null, val speaking: Boolean = false)

    private class Run(val coach: ParkingCoach, val maxDeg: Double? = 34.0) {
        val said = mutableListOf<Pair<Long, String>>()
        var now = 0L

        fun play(vararg segs: Seg): Run {
            for (s in segs) {
                val end = now + s.ms
                while (now < end) {
                    // 말하는 중이면 중재기가 주차 안내를 내보내지 않는다(onSpoken 없음).
                    coach.update(now, s.gear, s.steer, s.brake, maxDeg, s.speed)?.takeIf { !s.speaking }?.let { said += now to it; coach.onSpoken() }
                    now += 250
                }
            }
            return this
        }

        val texts get() = said.map { it.second }
    }

    /** 교정 규칙을 보는 시험이라 R단 교정을 켠다(기본은 실차 확인 전까지 끔: 아래 `reverse corrections are off by default`). */
    private fun coach(m: ParkingManeuver, side: ParkingSide = ParkingSide.RIGHT, previous: Int = 0, maxDeg: Double? = 34.0, reverseCorrections: Boolean = true) =
        Run(ParkingCoach(ParkingSetup(m, side), FeedbackConfig(parkingReverseCorrections = reverseCorrections), previous), maxDeg)

    private val P = Gear.PARK
    private val R = Gear.REVERSE
    private val D = Gear.DRIVE

    private fun stop(gear: Gear, steer: Double = 0.0, ms: Long = 2_000) = Seg(ms, gear, steer, true)
    private fun go(gear: Gear, steer: Double = 0.0, ms: Long = 3_000) = Seg(ms, gear, steer, false)

    @Test
    fun `reverse bay walks through every step, speaking only while stopped`() {
        val r = coach(ParkingManeuver.REVERSE_BAY).play(
            stop(P), // 준비
            stop(D), go(D), stop(D), // 접근 → 멈춤(어깨가 선)
            stop(D, -32.0), go(D, -32.0), stop(D, -32.0), // 왼쪽 끝까지 앞으로 → 멈춤
            stop(R, -32.0), stop(R, 32.0), go(R, 32.0), stop(R, 32.0), // 후진, 오른쪽 끝까지 → 멈춤
            go(R, 32.0, 500), go(R, 0.0), stop(R, 0.0), // 풀면서 → 가운데
            stop(P, 0.0),
        )
        assertEquals(
            listOf(
                "칸 옆으로 천천히 가세요.",
                "칸을 조금 지나서 멈춰요.",
                "왼쪽 끝까지, 조금 앞으로.",
                "후진, 오른쪽 끝까지.",
                "뒤가 갈 쪽으로 핸들을 돌려요.",
                "차가 칸과 나란하면 핸들 풀어요.",
                "바퀴 정렬.",
                "곧게 천천히, 끝에서 P단.",
                "끝까지 왔어요.",
            ),
            r.texts,
        )
        val result = r.coach.result("s")
        assertTrue(result.completed)
        assertEquals(0, result.shuttles) // D → R은 이 연습에 필요한 전환이라 세지 않는다
        assertFalse(result.signalLost)
        assertEquals(true, result.endStraight)
        assertEquals(ParkingStep.DONE, r.coach.step)
        // 단계 문장은 모두 멈춰 있을 때(브레이크 0.8초 이상 또는 P) 나왔다: "바퀴 정렬"만 움직이며.
    }

    @Test
    fun `wrong way while reversing is corrected once and never told to stop`() {
        val r = coach(ParkingManeuver.REVERSE_BAY).play(stop(P), stop(R), go(R, -20.0, 5_000), stop(R, -20.0))
        // RSPA·서라운드 뷰를 알 수 없어 교정은 보수적으로 한 마디만("멈추세요"는 하지 않는다).
        assertEquals(listOf("반대예요, 오른쪽."), r.texts.filter { it.startsWith("반대") || it == "멈추세요." })
        assertEquals(1, r.coach.result("s").wrongWay)
    }

    @Test
    fun `after the first few practices only the wrong way line remains`() {
        val r = coach(ParkingManeuver.REVERSE_BAY, previous = 3).play(stop(P), stop(R), go(R, -20.0, 5_000), stop(R, -20.0))
        assertFalse(r.texts.contains("뒤가 갈 쪽으로 핸들을 돌려요."))
        assertFalse(r.texts.contains("멈추세요."))
        assertTrue(r.texts.contains("반대예요, 오른쪽."))
    }

    @Test
    fun `going forward again while reversing counts a shuttle and goes back a step`() {
        val r = coach(ParkingManeuver.REVERSE_BAY).play(
            stop(P), stop(R, 30.0), go(R, 30.0), stop(R, 30.0), // 후진 회전 → 정렬 단계
            stop(D, 0.0), // 다시 앞으로
        )
        assertTrue(r.texts.last() == "괜찮아요, 앞으로 조금.")
        assertEquals(ParkingStep.PULL_FORWARD, r.coach.step)
        assertEquals(1, r.coach.result("s").shuttles) // 바로 R로 시작해 필요한 전환이 없고, R → D 재조정 하나
    }

    @Test
    fun `step lines are not spoken while moving and repeat at most three times`() {
        // 접근 단계에서 바퀴가 돌아간 채 멈추기를 다섯 번: 같은 문장은 처음 + 되풀이 두 번까지.
        val segs = mutableListOf(stop(P), stop(D))
        repeat(5) { segs += go(D, 10.0, 1_000); segs += stop(D, 10.0) }
        val r = coach(ParkingManeuver.REVERSE_BAY).play(*segs.toTypedArray())
        assertEquals(3, r.texts.count { it == "칸을 조금 지나서 멈춰요." })
    }

    @Test
    fun `stopped steering and reverse brake taps are counted, not spoken`() {
        val r = coach(ParkingManeuver.REVERSE_BAY).play(
            stop(P), stop(R, 0.0, 1_000), stop(R, 20.0, 1_000), // 멈춘 채 핸들
            go(R, 30.0, 1_000), stop(R, 30.0, 1_000), go(R, 30.0, 1_000), stop(R, 30.0, 1_000), // 후진 중 브레이크 두 번
        )
        val result = r.coach.result("s")
        assertEquals(1, result.stoppedSteers)
        assertEquals(2, result.reverseStops)
        assertTrue(r.texts.none { it.contains("핸들") && it.contains("멈춘") })
    }

    @Test
    fun `forward bay, parallel and exits reach their end`() {
        val fb = coach(ParkingManeuver.FORWARD_BAY, ParkingSide.LEFT).play(
            stop(P), stop(D), go(D), stop(D), go(D, -32.0, 2_000), go(D, 0.0), stop(D), stop(P),
        )
        assertEquals("왼쪽 끝까지, 들어가며 풀어요.", fb.texts[2])
        assertTrue(fb.texts.contains("바퀴 정렬."))
        assertTrue(fb.coach.result("s").completed)

        val pa = coach(ParkingManeuver.PARALLEL).play(
            stop(P), stop(D), go(D), stop(D),
            stop(R, 32.0), go(R, 32.0), stop(R, 32.0),
            go(R, 0.0), stop(R, 0.0),
            stop(R, -32.0), go(R, -32.0), stop(R, -32.0),
            go(R, 0.0, 1_000), stop(P, 0.0),
        )
        assertEquals(
            listOf("앞차와 나란히, 조금 띄워요.", "앞차와 나란히 멈추고 후진.", "오른쪽 끝까지 후진.", "뒤가 갈 쪽으로 핸들을 돌려요.", "핸들 풀고 조금 뒤로.", "왼쪽 끝까지 후진.", "핸들 풀고 앞뒤 맞춰요."),
            pa.texts.filter { it != "바퀴 정렬." }.take(7).map { it },
        )
        assertTrue(pa.coach.result("s").completed)

        val ef = coach(ParkingManeuver.EXIT_FORWARD).play(stop(P), stop(D), go(D), stop(D), go(D, 30.0, 2_000), go(D, 0.0, 1_000))
        assertEquals(listOf("곧게 나가요, 아직 꺾지 마요.", "옆 차를 지나면 오른쪽."), ef.texts)
        assertTrue(ef.coach.result("s").completed)
        assertNull(ef.coach.result("s").endStraight)

        // 뒤로 출차: "나갈 쪽"이 오른쪽이면 차 뒤를 왼쪽으로 보내야 하므로 핸들은 왼쪽(반대로 말한다).
        val er = coach(ParkingManeuver.EXIT_REVERSE).play(stop(P), stop(R), go(R), stop(R), go(R, -30.0), stop(R, -30.0), stop(D, -30.0))
        assertTrue(er.texts.toString(), er.texts.contains("왼쪽 끝까지, 천천히."))
        assertTrue(er.texts.contains("곧게 뒤로, 앞이 쓸릴 수 있어요."))
        assertTrue(er.coach.result("s").completed)
        assertEquals(0, er.coach.result("s").wrongWay)
        val erWrong = coach(ParkingManeuver.EXIT_REVERSE).play(stop(P), stop(R), go(R), stop(R), go(R, 30.0, 2_000))
        assertTrue(erWrong.texts.contains("반대예요, 왼쪽."))
    }

    @Test
    fun `parking with the wheels turned asks to center them, unknown signals change nothing`() {
        val r = coach(ParkingManeuver.FORWARD_BAY).play(stop(P), stop(D), go(D), stop(P, 12.0))
        assertEquals("핸들 가운데로 두세요.", r.texts.last())
        assertEquals(false, r.coach.result("s").endStraight)
        assertFalse(r.coach.result("s").completed)

        val c = ParkingCoach(ParkingSetup(ParkingManeuver.REVERSE_BAY, ParkingSide.RIGHT))
        assertNull(c.update(0, null, 0.0, true, null, null))
        assertNull(c.update(250, Gear.PARK, null, true, null, null))
        assertEquals(ParkingStep.READY, c.step)
        assertNull(c.result("s").durationMs)
    }

    // --- 점검 반영(A-2·A-3·A-4·A-11·A-14·A-15) ---

    @Test
    fun `with speed, a short brake tap while rolling is not a stop`() {
        // 나눠 밟기: 후진 중 브레이크 1초(속도는 0.5m/s로 계속 움직임). 단계를 넘기지 않는다.
        val r = coach(ParkingManeuver.REVERSE_BAY).play(
            Seg(2_000, P, 0.0, true, 0.0), Seg(2_000, R, 30.0, true, 0.0),
            Seg(2_000, R, 30.0, false, -0.6), Seg(1_000, R, 30.0, true, -0.5), Seg(1_000, R, 30.0, false, -0.6),
        )
        assertEquals(ParkingStep.REVERSE_TURN, r.coach.step)
        assertFalse(r.texts.contains("차가 칸과 나란하면 핸들 풀어요."))
    }

    @Test
    fun `with speed, one pedal and auto hold stops count without the brake`() {
        // 원페달·크리프 끔: 브레이크 없이 속도 0으로 멈춘다. 오토홀드: 브레이크를 뗐는데 서 있다(움직임이 아니다).
        val r = coach(ParkingManeuver.REVERSE_BAY).play(
            Seg(2_000, P, 0.0, true, 0.0), Seg(2_000, R, 30.0, true, 0.0),
            Seg(2_000, R, 30.0, false, -0.6), Seg(2_000, R, 30.0, false, 0.0), // 원페달로 멈춤 → 정렬
            Seg(3_000, R, -20.0, false, 0.0), // 오토홀드: 반대로 돌려도 움직이지 않으니 교정 없음
        )
        assertEquals(ParkingStep.ALIGN, r.coach.step)
        assertTrue(r.texts.contains("차가 칸과 나란하면 핸들 풀어요."))
        assertFalse(r.texts.any { it.startsWith("반대예요") })
    }

    @Test
    fun `without speed, a stop needs a longer steady brake`() {
        // 속도를 모르면 브레이크 1초는 나눠 밟기일 수 있어 멈춤으로 보지 않는다. 1.5초 밟고 핸들을 가만두어야 멈춤.
        val tap = coach(ParkingManeuver.REVERSE_BAY).play(stop(P), stop(R, 30.0), go(R, 30.0, 2_000), Seg(1_000, R, 30.0, true), go(R, 30.0, 1_000))
        assertEquals(ParkingStep.REVERSE_TURN, tap.coach.step)
        // 밟은 채 핸들을 계속 돌리면(정지 조향) 멈춤 경계가 오지 않는다.
        val turning = coach(ParkingManeuver.REVERSE_BAY).play(stop(P), stop(R, 30.0), go(R, 30.0, 2_000),
            Seg(500, R, 30.0, true), Seg(500, R, 24.0, true), Seg(500, R, 18.0, true), Seg(500, R, 12.0, true))
        assertEquals(ParkingStep.REVERSE_TURN, turning.coach.step)
        val held = coach(ParkingManeuver.REVERSE_BAY).play(stop(P), stop(R, 30.0), go(R, 30.0, 2_000), Seg(2_000, R, 30.0, true))
        assertEquals(ParkingStep.ALIGN, held.coach.step)
    }

    @Test
    fun `steering limits outside 10 to 60 degrees fall back to 34`() {
        // 앞바퀴 30°는 34°의 85%(28.9°)를 넘어 "끝까지"다. 한계를 70°로 믿으면 끝까지가 아니다.
        fun entered(maxDeg: Double?) = coach(ParkingManeuver.FORWARD_BAY, maxDeg = maxDeg)
            .play(stop(P), stop(D), go(D, 30.0, 1_000)).coach.step == ParkingStep.ENTER
        assertTrue(entered(34.0))
        assertTrue(entered(70.0))
        assertTrue(entered(5.0))
        assertTrue(entered(null))
        assertFalse(entered(60.0)) // 60°는 받는다: 30°는 85%(51°)에 못 미친다
    }

    @Test
    fun `losing a signal after the start is recorded, impossible steering counts as unknown`() {
        val r = coach(ParkingManeuver.REVERSE_BAY).play(stop(P), stop(D), go(D), Seg(1_000, null, 0.0, false), stop(D))
        assertTrue(r.coach.result("s").signalLost)
        val wild = coach(ParkingManeuver.REVERSE_BAY).play(stop(P), stop(D), Seg(1_000, D, 120.0, true))
        assertTrue(wild.coach.result("s").signalLost)
        assertFalse(coach(ParkingManeuver.REVERSE_BAY).play(Seg(1_000, null, null, null), stop(P)).coach.result("s").signalLost)
    }

    @Test
    fun `extra gear changes count, the ones the practice needs do not`() {
        val r = coach(ParkingManeuver.REVERSE_BAY).play(stop(P), stop(D), stop(R), stop(D), stop(R), stop(P))
        assertEquals(2, r.coach.result("s").shuttles) // D→R은 필요, R→D→R 둘이 재조정
        val pa = coach(ParkingManeuver.PARALLEL).play(stop(P), stop(D), stop(R), stop(P))
        assertEquals(0, pa.coach.result("s").shuttles)
        val fb = coach(ParkingManeuver.FORWARD_BAY).play(stop(P), stop(D), stop(R), stop(D), stop(P))
        assertEquals(2, fb.coach.result("s").shuttles)
    }

    @Test
    fun `a waiting step line does not block a correction behind it`() {
        val c = ParkingCoach(ParkingSetup(ParkingManeuver.REVERSE_BAY, ParkingSide.RIGHT), FeedbackConfig(parkingReverseCorrections = true))
        var now = 0L
        fun tick(g: Gear, a: Double, b: Boolean, ms: Long): List<String> {
            val out = mutableListOf<String>()
            val end = now + ms
            while (now < end) {
                c.update(now, g, a, b, 34.0, null)?.let { out += it }
                now += 250
            }
            return out
        }
        tick(P, 0.0, true, 1_000)
        c.onSpoken() // 준비 문장
        // R을 넣는 순간 단계 문장·소개가 쌓이는데 말하지 못한 채(스피커가 바쁨) 바로 반대로 돌려 움직인다.
        val said = tick(R, -20.0, false, 1_500)
        assertTrue(said.toString(), said.contains("반대예요, 오른쪽."))
    }

    // --- 독립 리뷰 H1·M1·M8·L4: 손으로 쓴 불변식 ---

    private val N = Gear.NEUTRAL
    private fun roll(gear: Gear, steer: Double, ms: Long, speed: Double, speaking: Boolean = false) = Seg(ms, gear, steer, false, speed, speaking)
    private fun hold(gear: Gear, steer: Double = 0.0, ms: Long = 2_000) = Seg(ms, gear, steer, true, 0.0)
    private fun Run.wrongs() = texts.filter { it.startsWith("반대") }

    @Test
    fun `continuous reverse bay without stopping is not corrected and completes`() {
        // 재현 1: 오른쪽 끝까지 돌려 멈추지 않고 들어가다 칸 안에서 왼쪽 5°로 세운다.
        val r = coach(ParkingManeuver.REVERSE_BAY).play(
            hold(P), hold(R), roll(R, 30.0, 3_000, -0.8), roll(R, 15.0, 500, -0.8), roll(R, 0.0, 500, -0.8),
            roll(R, -5.0, 1_500, -0.6), hold(R, -5.0), hold(P, -5.0, 1_000),
        )
        assertEquals(emptyList<String>(), r.wrongs())
        val result = r.coach.result("s")
        assertEquals(0, result.wrongWay)
        assertTrue(result.completed)
        assertEquals(1, r.texts.count { it == "후진, 오른쪽 끝까지." }) // 칸 안에서 멈춰도 회전 문장을 되풀이하지 않는다
    }

    @Test
    fun `continuous parallel with the normal counter turn is not corrected and completes`() {
        // 재현 2: 오른쪽 → 풀기 → 왼쪽 끝까지를 멈추지 않고.
        val r = coach(ParkingManeuver.PARALLEL).play(
            hold(P), hold(R), roll(R, 30.0, 3_000, -0.8), roll(R, 0.0, 500, -0.8), roll(R, -30.0, 3_000, -0.8),
            roll(R, 0.0, 1_500, -0.6), hold(R), hold(P, 0.0, 1_000),
        )
        assertEquals(emptyList<String>(), r.wrongs())
        assertEquals(0, r.coach.result("s").wrongWay)
        assertTrue(r.coach.result("s").completed)
    }

    @Test
    fun `a wrong turn after turning toward the bay while standing still is still wrong`() {
        // 서서 칸 쪽으로 돌렸다가 반대로 돌려 움직이면 목표 쪽으로 간 적이 없다: 교정한다.
        val r = coach(ParkingManeuver.REVERSE_BAY).play(hold(P), hold(R, 30.0), roll(R, -20.0, 3_000, -0.5))
        assertEquals(listOf("반대예요, 오른쪽."), r.wrongs())
    }

    @Test
    fun `a correction dropped while speaking is retried once while it still holds`() {
        val r = coach(ParkingManeuver.REVERSE_BAY).play(
            hold(P), hold(R), roll(R, -20.0, 1_000, -0.6), roll(R, -20.0, 3_000, -0.6, speaking = true), roll(R, -20.0, 2_000, -0.6),
        )
        val wrong = r.said.filter { it.second.startsWith("반대") }
        assertEquals(1, wrong.size)
        assertTrue(wrong.single().first >= 8_000) // 말이 끝난 뒤
        // 조건이 끝난 뒤에는 다시 걸지 않는다.
        val gone = coach(ParkingManeuver.REVERSE_BAY).play(
            hold(P), hold(R), roll(R, -20.0, 1_000, -0.6), roll(R, -20.0, 1_000, -0.6, speaking = true), roll(R, 30.0, 1_000, -0.6, speaking = true),
            roll(R, 30.0, 2_000, -0.6),
        )
        assertEquals(emptyList<String>(), gone.wrongs())
    }

    @Test
    fun `reverse corrections are off by default and still counted`() {
        val r = coach(ParkingManeuver.REVERSE_BAY, reverseCorrections = false).play(hold(P), hold(R), roll(R, -20.0, 3_000, -0.6), hold(R, -20.0))
        assertEquals(emptyList<String>(), r.texts.filter { it.startsWith("반대") || it == FeedbackMessages.PARKING_CENTER || it == FeedbackMessages.PARKING_WHEELS_STRAIGHT })
        assertEquals(1, r.coach.result("s").wrongWay)
        assertFalse(FeedbackConfig().parkingReverseCorrections)
    }

    @Test
    fun `rolling in neutral with a known speed is not a stop`() {
        val r = coach(ParkingManeuver.REVERSE_BAY).play(hold(P), hold(D), roll(D, 0.0, 2_000, 0.8), roll(N, 0.0, 2_000, 0.6))
        // 접근 단계 문장(D로 바꿀 때)만 나오고, N으로 굴러가는 동안 단계 문장을 되풀이하지 않는다.
        assertEquals(listOf("칸 옆으로 천천히 가세요.", "칸을 조금 지나서 멈춰요."), r.texts)
    }
}
