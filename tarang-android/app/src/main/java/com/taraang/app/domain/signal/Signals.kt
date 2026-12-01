package com.taraang.app.domain.signal

import com.taraang.app.core.AppResult
import com.taraang.app.core.LatLng
import com.taraang.app.domain.model.SignalMode
import kotlinx.coroutines.flow.StateFlow

enum class TurnSignalState { OFF, LEFT, RIGHT }

/**
 * 차량 경고. 실차(LIVE)는 CAR_SAFETY 리스너가 주는 것(안전벨트·엔진 오일·브레이크액·엔진·워셔액)만 채운다
 * (vehicle/SafetyWarnings). 나머지는 리플레이 로그 호환용(이름으로 저장되므로 지우거나 바꾸지 않는다).
 */
enum class WarningType(val label: String) {
    TIRE_PRESSURE("타이어 공기압"),
    ENGINE("엔진"),
    ENGINE_OIL_PRESSURE("엔진 오일 압력"),
    ENGINE_TEMPERATURE("엔진 온도"),
    BRAKE_SYSTEM("브레이크 계통"),
    ABS("ABS"),
    ESC("차체 자세 제어"),
    AIRBAG("에어백"),
    LOW_VOLT_BATTERY("배터리 전압"),
    EV_SYSTEM("전기차 시스템"),
    LOW_FUEL("연료 부족"),
    LOW_EV_BATTERY("배터리 부족"),
    SEAT_BELT("안전벨트"),
    DOOR_OPEN("문 열림"),
    PARKING_BRAKE("주차 브레이크"),
    MASTER_WARNING("종합 경고"),
    ENGINE_OIL_LEVEL("엔진 오일 부족"),
    LOW_WASHER_FLUID("워셔액 부족"),
}

/** 변속 레버 위치(안드로이드 표준 GEAR_SELECTION을 줄인 것). 수동 1~9단은 [DRIVE]로 본다. 모르면 null. */
enum class Gear { PARK, REVERSE, NEUTRAL, DRIVE }

data class VehicleSnapshot(
    val timestampMs: Long = 0,
    val turnSignal: TurnSignalState? = null,
    val brakePressed: Boolean? = null,
    val activeWarnings: Set<WarningType> = emptySet(),
    val lowBeamOn: Boolean? = null,
    /** 변속 레버(주차 연습). 모르면 null. */
    val gear: Gear? = null,
    /** 앞바퀴 조향각(도). 핸들 회전각이 아니다. 왼쪽이 음수(Pleos SteeringWheelAngleListener). 모르면 null. */
    val steeringDeg: Double? = null,
    /** 이 차의 앞바퀴 조향각 한계(도, 양수: capability의 min·max 절댓값 중 큰 것). 모르면 null(엔진이 기본값을 쓴다). */
    val steeringMaxDeg: Double? = null,
    /** 차속(m/s, 안드로이드 PERF_VEHICLE_SPEED: 앞 양수·뒤 음수). 권한(CAR_SPEED)이 없거나 모르면 null. 주차 연습의 멈춤 판정만 쓴다. */
    val speedMps: Double? = null,
    /**
     * [speedMps]를 받은 때(주행 틱과 같은 단조 시계). 차속은 주기적으로 오는 값이라 엔진이 오래된 값을 모름으로 본다
     * ([com.taraang.app.feedback.FeedbackConfig.parkingSpeedStaleMs]). 0이면 시각을 모른다(신선한 것으로 본다).
     * 기어·브레이크·조향은 바뀔 때만 오는 값이라 받은 지 오래돼도 그대로 지금 값이다.
     */
    val speedAtMs: Long = 0,
)

enum class TurnKind { LEFT, RIGHT, UTURN, STRAIGHT, ROUNDABOUT, ARRIVE, OTHER }

data class NextTurn(val kind: TurnKind, val distanceM: Double)

enum class CautionType { SCHOOL_ZONE, ACCIDENT_PRONE_AREA, SPEED_BUMP, OTHER }

/** 내비 주의 지점. [id]는 내비가 주는 지점 id(같은 지점의 콜백을 잇는 데 쓴다). 모르면 빈 문자열. */
data class Caution(val type: CautionType, val remainM: Int, val id: String = "")

/**
 * 내비 경로 상태. 앱이 붙기 전 일은 모르므로 UNKNOWN에서 시작한다. CANCELLED/ARRIVED는 주행 중 받은 콜백으로만 바뀐다
 * (NaviHelper onRouteCancelled / onDestinationArrived).
 */
enum class RouteStatus { UNKNOWN, ACTIVE, CANCELLED, ARRIVED }

data class NaviSnapshot(
    val timestampMs: Long = 0,
    val route: RouteStatus = RouteStatus.UNKNOWN,
    val position: LatLng? = null,
    val headingDeg: Double? = null,
    val speedLimitKmh: Int? = null,
    val nextTurn: NextTurn? = null,
    /**
     * [nextTurn]을 마지막으로 받은 때(내비 TBT 콜백 시각, 주행 틱과 같은 단조 시계). 0이면 모른다.
     * 스냅샷의 [nextTurn]은 취소·도착 때만 지워지므로, 내비가 멈춰도 남은 값을 "지금 내비가 말하는 회전"으로 보지 않게 이 시각으로 신선도를 잰다.
     */
    val nextTurnAtMs: Long = 0,
    val cautions: List<Caution> = emptyList(),
)

enum class SignalKey { TURN_SIGNAL, BRAKE, WARNINGS, LOW_BEAM, POSITION, SPEED_LIMIT, NEXT_TURN, CAUTIONS, GEAR, STEERING, SPEED }

enum class SignalStatus { UNKNOWN, AVAILABLE, UNSUPPORTED, PERMISSION_DENIED, ERROR }

data class SignalAvailability(val status: Map<SignalKey, SignalStatus> = emptyMap()) {
    fun isAvailable(key: SignalKey): Boolean = status[key] == SignalStatus.AVAILABLE
}

/**
 * 주행 중 신호의 단일 진입점. LIVE는 Pleos SDK, REPLAY는 assets/replay 로그를 쓴다.
 * 신호 하나가 실패해도 나머지는 계속 흘러야 한다.
 */
interface SignalSource {
    val mode: SignalMode
    val vehicle: StateFlow<VehicleSnapshot>
    val navi: StateFlow<NaviSnapshot>
    val availability: StateFlow<SignalAvailability>

    /** 리플레이가 끝나면 true. LIVE는 항상 false. */
    val finished: StateFlow<Boolean>

    suspend fun start(): AppResult<Unit>
    fun stop()
}

/** 경로 요청 결과. [currentPosition]: 요청 직전 내비가 준 현재 위치(못 받으면 null). 출발점과 너무 멀면 알린다. */
data class NaviStart(val currentPosition: LatLng?)

/** 코스를 차량 내비로 넘긴다(NaviHelper requestRouteWithWaypoints). [destination]은 `Course.destination`(순환 코스는 출발지). */
interface NavigationLauncher {
    suspend fun startCourse(destination: LatLng, waypoints: List<LatLng>, title: String): AppResult<NaviStart>
}

/**
 * 지금 차 위치를 한 번 묻는다(홈의 코스 추천 출발지 등). 모르면 null: 연결 실패·시간 초과·권한 없음·의미 없는 좌표(한국 밖, (0,0)).
 * 예외를 던지지 않고, 구현이 정한 시간 안에 돌아온다. 앱 구현은 위치 SDK(vehicle/FusedCurrentLocationSource) → 내비 SDK
 * 현재 위치(vehicle/PleosCurrentLocationSource) 순서로 묻는다(vehicle/FirstLocationSource).
 */
fun interface CurrentLocationSource {
    suspend fun current(): LatLng?

    /** 기억한 "모름"을 지운다(위치 권한을 막 허용했을 때). 실패를 기억하지 않는 공급원은 할 일이 없다. */
    fun forgetMiss() = Unit

    companion object {
        /** 위치를 쓰지 않는 빌드·테스트·미리보기. 출발지는 목표 → 시연 출발지로 정해진다. */
        val Unknown = CurrentLocationSource { null }
    }
}
