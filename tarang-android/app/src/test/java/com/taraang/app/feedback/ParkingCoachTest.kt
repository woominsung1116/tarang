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
    private data class Seg(val ms: Long, val gear: Gear, val steer: Double, val brake: Boolean)

    private class Run(val coach: ParkingCoach) {
        val said = mutableListOf<Pair<Long, String>>()
        var now = 0L

        fun play(vararg segs: Seg): Run {
            for (s in segs) {
                val end = now + s.ms
                while (now < end) {
                    coach.update(now, s.gear, s.steer, s.brake, 34.0)?.let { said += now to it; coach.onSpoken() }
                    now += 250
                }
            }
            return this
        }

        val texts get() = said.map { it.second }
    }

    private fun coach(m: ParkingManeuver, side: ParkingSide = ParkingSide.RIGHT, previous: Int = 0) =
        Run(ParkingCoach(ParkingSetup(m, side), FeedbackConfig(), previous))

    private val P = Gear.PARK
    private val R = Gear.REVERSE
    private val D = Gear.DRIVE

    private fun stop(gear: Gear, steer: Double = 0.0, ms: Long = 1_500) = Seg(ms, gear, steer, true)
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
                "칸 옆 한 걸음, 천천히 가세요.",
                "어깨가 칸 선에 오면 멈춰요.",
                "왼쪽 끝까지, 조금 앞으로.",
                "후진, 오른쪽 끝까지.",
                "뒤가 갈 쪽으로 핸들을 돌려요.",
                "미러 선 나란하면 핸들 풀어요.",
                "바퀴 정렬.",
                "곧게 천천히, 끝에서 P단.",
                "잘했어요.",
            ),
            r.texts,
        )
        val result = r.coach.result("s")
        assertTrue(result.completed)
        assertEquals(1, result.shuttles) // D → R
        assertEquals(true, result.endStraight)
        assertEquals(ParkingStep.DONE, r.coach.step)
        // 단계 문장은 모두 멈춰 있을 때(브레이크 0.8초 이상 또는 P) 나왔다: "바퀴 정렬"만 움직이며.
    }

    @Test
    fun `wrong way while reversing is corrected once, then stop, then silence`() {
        val r = coach(ParkingManeuver.REVERSE_BAY).play(stop(P), stop(R), go(R, -20.0, 5_000), stop(R, -20.0))
        assertEquals(listOf("반대예요, 오른쪽.", "멈추세요."), r.texts.filter { it.startsWith("반대") || it == "멈추세요." })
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
        assertEquals(1, r.coach.result("s").shuttles)
    }

    @Test
    fun `step lines are not spoken while moving and repeat at most three times`() {
        // 접근 단계에서 바퀴가 돌아간 채 멈추기를 다섯 번: 같은 문장은 처음 + 되풀이 두 번까지.
        val segs = mutableListOf(stop(P), stop(D))
        repeat(5) { segs += go(D, 10.0, 1_000); segs += stop(D, 10.0) }
        val r = coach(ParkingManeuver.REVERSE_BAY).play(*segs.toTypedArray())
        assertEquals(3, r.texts.count { it == "어깨가 칸 선에 오면 멈춰요." })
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
            listOf("앞차 옆에 1미터쯤 띄워요.", "뒷범퍼 맞으면 멈추고 후진.", "오른쪽 끝까지 후진.", "뒤가 갈 쪽으로 핸들을 돌려요.", "핸들 풀고 조금 뒤로.", "왼쪽 끝까지 후진.", "핸들 풀고 앞뒤 맞춰요."),
            pa.texts.filter { it != "바퀴 정렬." }.take(7),
        )
        assertTrue(pa.coach.result("s").completed)

        val ef = coach(ParkingManeuver.EXIT_FORWARD).play(stop(P), stop(D), go(D), stop(D), go(D, 30.0, 2_000), go(D, 0.0, 1_000))
        assertEquals(listOf("곧게 나가요, 아직 꺾지 마요.", "어깨가 옆 차 지나면 오른쪽."), ef.texts)
        assertTrue(ef.coach.result("s").completed)
        assertNull(ef.coach.result("s").endStraight)

        val er = coach(ParkingManeuver.EXIT_REVERSE).play(stop(P), stop(R), go(R), stop(R), go(R, 30.0), stop(R, 30.0), stop(D, 30.0))
        assertTrue(er.texts.contains("오른쪽 끝까지, 천천히."))
        assertTrue(er.coach.result("s").completed)
    }

    @Test
    fun `parking with the wheels turned asks to center them, unknown signals change nothing`() {
        val r = coach(ParkingManeuver.FORWARD_BAY).play(stop(P), stop(D), go(D), stop(P, 12.0))
        assertEquals("핸들 가운데로 두세요.", r.texts.last())
        assertEquals(false, r.coach.result("s").endStraight)
        assertFalse(r.coach.result("s").completed)

        val c = ParkingCoach(ParkingSetup(ParkingManeuver.REVERSE_BAY, ParkingSide.RIGHT))
        assertNull(c.update(0, null, 0.0, true, null))
        assertNull(c.update(250, Gear.PARK, null, true, null))
        assertEquals(ParkingStep.READY, c.step)
        assertNull(c.result("s").durationMs)
    }
}
