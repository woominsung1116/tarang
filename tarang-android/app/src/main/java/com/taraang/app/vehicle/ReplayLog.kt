package com.taraang.app.vehicle

import com.taraang.app.core.AppError
import com.taraang.app.core.AppResult
import com.taraang.app.core.LatLng
import com.taraang.app.core.runCatchingApp
import com.taraang.app.domain.signal.Caution
import com.taraang.app.domain.signal.CautionType
import com.taraang.app.domain.signal.Gear
import com.taraang.app.domain.signal.NaviSnapshot
import com.taraang.app.domain.signal.NextTurn
import com.taraang.app.domain.signal.RouteStatus
import com.taraang.app.domain.signal.TurnKind
import com.taraang.app.domain.signal.TurnSignalState
import com.taraang.app.domain.signal.VehicleSnapshot
import com.taraang.app.domain.signal.WarningType
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

/** ARCHITECTURE.md 4.3 리플레이 로그 DTO. */
@Serializable
internal data class ReplayLogDto(
    val schemaVersion: Int = 1,
    val courseId: String = "",
    val title: String = "",
    val tickMs: Long = 500,
    /** 선택(4.3): 이 차의 앞바퀴 조향 한계(도). 없으면 엔진 기본값. */
    val steeringMaxDeg: Double? = null,
    val frames: List<ReplayFrameDto> = emptyList(),
)

@Serializable
internal data class ReplayFrameDto(
    val t: Long,
    val lat: Double? = null,
    val lon: Double? = null,
    val heading: Double? = null,
    val speedLimitKmh: Int? = null,
    val turnSignal: String? = null,
    val brake: Boolean? = null,
    val warnings: List<String> = emptyList(),
    val nextTurn: NextTurnDto? = null,
    /** 내비 경로 상태(RouteStatus 이름). 없으면 UNKNOWN: 길 안내 입력은 nextTurn이 있는 프레임(= TBT 콜백)으로 정한다. */
    val route: String? = null,
    val caution: List<CautionDto> = emptyList(),
    /** 선택(4.3, 주차 연습): 변속 레버 "P"·"R"·"N"·"D". 없으면 모름. */
    val gear: String? = null,
    /** 선택(4.3, 주차 연습): 앞바퀴 조향각(도, 왼쪽 음수). 없으면 모름. */
    val steeringDeg: Double? = null,
    /** 선택(4.3, 주차 연습): 차속(m/s, 뒤로 음수). 없으면 모름(기어·브레이크로 어림한다). */
    val speedMps: Double? = null,
)

@Serializable
internal data class NextTurnDto(val type: String, val distanceM: Double)

@Serializable
internal data class CautionDto(val type: String, val remainM: Int, val id: String = "")

/** 해석된 프레임. [offsetMs]는 재생 시작 기준. 스냅샷 timestampMs는 재생 시 채운다. */
data class ReplayFrame(val offsetMs: Long, val vehicle: VehicleSnapshot, val navi: NaviSnapshot) {
    /** [at]에 재생한 내비 스냅샷. nextTurn이 있는 프레임은 그 시각에 TBT 콜백을 받은 것으로 본다. */
    fun naviAt(at: Long): NaviSnapshot = navi.copy(timestampMs = at, nextTurnAtMs = if (navi.nextTurn != null) at else 0)
}

/**
 * [hasGear]·[hasSteering]: 어느 프레임에라도 그 값이 있다. 재생은 그때만 그 신호를 "있음"으로 둔다(옛 로그는 기어·조향을 모른다).
 */
data class ReplayLog(
    val courseId: String,
    val title: String,
    val frames: List<ReplayFrame>,
    val hasGear: Boolean = false,
    val hasSteering: Boolean = false,
    val hasSpeed: Boolean = false,
)

object ReplayLogParser {
    private val json = Json { ignoreUnknownKeys = true }

    /** 프레임은 t 순으로 정렬하고, 음수 t나 좌표가 반쪽인 값은 버린다. 모르는 enum 값은 무시한다. */
    fun parse(text: String): AppResult<ReplayLog> =
        runCatchingApp({ AppError.InvalidInput("리플레이 로그 해석 실패: ${it.javaClass.simpleName}") }) {
            val dto = json.decodeFromString(ReplayLogDto.serializer(), text)
            val frames = dto.frames.filter { it.t >= 0 }.sortedBy { it.t }.map { it.toFrame() }
            require(frames.isNotEmpty()) { "프레임 없음" }
            // 조향 한계는 10~60°만 믿는다(앱 ParkingCoach와 같은 범위). 밖이면 모름 → 엔진 기본값.
            val steerMax = dto.steeringMaxDeg?.takeIf { it.isFinite() && it in 10.0..60.0 }
            ReplayLog(
                dto.courseId, dto.title, frames.map { f -> f.copy(vehicle = f.vehicle.copy(steeringMaxDeg = steerMax)) },
                hasGear = frames.any { it.vehicle.gear != null },
                hasSteering = frames.any { it.vehicle.steeringDeg != null },
                hasSpeed = frames.any { it.vehicle.speedMps != null },
            )
        }

    private fun ReplayFrameDto.toFrame(): ReplayFrame {
        val position = if (lat != null && lon != null) LatLng(lat, lon) else null
        return ReplayFrame(
            offsetMs = t,
            vehicle = VehicleSnapshot(
                turnSignal = turnSignal?.let { enumOrNull<TurnSignalState>(it) },
                brakePressed = brake,
                activeWarnings = warnings.mapNotNull { enumOrNull<WarningType>(it) }.toSet(),
                gear = gear?.let(::gearOf),
                // 앞바퀴는 ±90°를 넘지 않는다. 그 밖·NaN은 모름.
                steeringDeg = steeringDeg?.takeIf { it.isFinite() && kotlin.math.abs(it) <= MAX_STEERING_DEG },
                speedMps = speedMps?.takeIf { it.isFinite() && kotlin.math.abs(it) <= MAX_SPEED_MPS },
            ),
            navi = NaviSnapshot(
                position = position,
                headingDeg = heading,
                speedLimitKmh = speedLimitKmh?.takeIf { it > 0 },
                route = route?.let { enumOrNull<RouteStatus>(it) } ?: RouteStatus.UNKNOWN,
                nextTurn = nextTurn?.let { NextTurn(enumOrNull<TurnKind>(it.type) ?: TurnKind.OTHER, it.distanceM) },
                cautions = caution.map { Caution(enumOrNull<CautionType>(it.type) ?: CautionType.OTHER, it.remainM, it.id) },
            ),
        )
    }

    private inline fun <reified E : Enum<E>> enumOrNull(name: String): E? = enumValues<E>().firstOrNull { it.name == name }

    /** "P"·"R"·"N"·"D"(4.3). 모르는 값은 모름. */
    internal fun gearOf(code: String): Gear? = when (code) {
        "P" -> Gear.PARK
        "R" -> Gear.REVERSE
        "N" -> Gear.NEUTRAL
        "D" -> Gear.DRIVE
        else -> null
    }

    private const val MAX_STEERING_DEG = 90.0
    private const val MAX_SPEED_MPS = 60.0
}
