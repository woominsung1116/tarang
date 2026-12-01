package com.taraang.app.domain.model

/**
 * 주차 연습 종류(조사 문서 PARKING_PRACTICE_20261201 5.2). 출차는 어떤 자리에서 나오는지에 따라 셋이다.
 * [label]은 화면과 세션 코스 이름에 쓴다.
 */
enum class ParkingManeuver(val label: String, val exit: Boolean = false) {
    REVERSE_BAY("후진 직각주차"),
    FORWARD_BAY("전면주차"),
    PARALLEL("평행주차"),
    EXIT_FORWARD("앞으로 출차", exit = true),
    EXIT_REVERSE("뒤로 출차", exit = true),
    EXIT_PARALLEL("평행 자리 출차", exit = true),
}

/** 목표 칸(평행주차는 연석, 출차는 꺾어 나갈 쪽)의 방향. [sign]은 조향각 부호(왼쪽 음수)와 같은 쪽. */
enum class ParkingSide(val label: String, val sign: Int) {
    LEFT("왼쪽", -1),
    RIGHT("오른쪽", 1),
    ;

    val opposite: ParkingSide get() = if (this == LEFT) RIGHT else LEFT
}

/** 주차 연습 설정. 장소 연습 세션 코스([Course.parking])에 붙는다. */
data class ParkingSetup(val maneuver: ParkingManeuver, val side: ParkingSide)

/**
 * 장소 연습 코스를 주차 연습 코스로 바꾼다. id에 종류·방향을 붙여 "지난번과 비교"가 같은 장소·같은 연습끼리 이어지게 하고,
 * 이름에 연습 종류를 붙여 지난 주행 목록에서 구분한다. 장소(`area`)가 없는 코스는 그대로 돌려준다(주차 연습은 장소에서만).
 */
fun Course.withParking(setup: ParkingSetup): Course =
    if (area == null) this else copy(id = "$id$PARKING_ID_INFIX${setup.maneuver.name}-${setup.side.name}", title = "$title · ${setup.maneuver.label}", parking = setup)

/** 주차 연습 세션 코스 id 안의 표시. */
const val PARKING_ID_INFIX = "~park-"

/**
 * 주차 연습 한 번의 복기 숫자(Room `parking_results`, 조사 문서 5.3). P단 복기와 "지난번과 비교"가 쓴다.
 * - [shuttles]: 이 연습에 필요한 전환을 뺀 전후진 전환(R↔D) 횟수("다시 넣은" 횟수, DVSA "unnecessary shunting").
 * - [durationMs]: 첫 R·D부터 마칠 때(P, 출차는 마지막 단계 끝)까지. 한 번도 움직이지 않았으면 null.
 * - [reverseStops]: 후진(R) 중 브레이크를 다시 밟은 횟수. 나눠 밟기는 권하는 동작이라 좋고 나쁨이 없는 지표다(복기가 견주지 않는다).
 * - [stoppedSteers]: 멈춘 채 R·D에서 핸들을 돌린 횟수.
 * - [wrongWay]: 후진 중 목표와 반대로 돌린 채 움직인 횟수(실시간 교정이 걸린 수).
 * - [completed]: 마지막 단계까지 왔다. [endStraight]: P에서 바퀴가 가운데였나(출차·미완료는 null).
 */
data class ParkingResult(
    val sessionId: String,
    val maneuver: ParkingManeuver,
    val side: ParkingSide,
    val completed: Boolean,
    val shuttles: Int,
    val durationMs: Long?,
    val reverseStops: Int,
    val stoppedSteers: Int,
    val wrongWay: Int,
    val endStraight: Boolean?,
    /**
     * 기어·조향·브레이크 신호가 끊긴 적이 있거나 처음부터 셋이 다 오지 않았다. 숫자가 일부만(또는 하나도) 잰 것이라 복기에 표시하고
     * 지난번 비교·처음 몇 번 세기에서 뺀다.
     */
    val signalLost: Boolean = false,
) {
    /** 신호가 없어 잰 것이 하나도 없다(움직이기 전에 끊겼거나 처음부터 오지 않았다). 복기는 "이 차에서는 주차 신호를 받지 못했어요". */
    val noSignal: Boolean get() = signalLost && durationMs == null
}
