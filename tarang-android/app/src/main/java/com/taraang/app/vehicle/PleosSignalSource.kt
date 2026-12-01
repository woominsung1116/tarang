package com.taraang.app.vehicle

import ai.pleos.playground.navi.data.CautionPoint
import ai.pleos.playground.navi.data.CurrentLocationInfo
import ai.pleos.playground.navi.data.DestinationArrivedInfo
import ai.pleos.playground.navi.data.RouteStartInfo
import ai.pleos.playground.navi.data.TBTInfo
import ai.pleos.playground.navi.helper.NaviHelper
import ai.pleos.playground.navi.helper.listener.NaviHelperEventListener
import ai.pleos.playground.navi.constants.NaviErrorCode
import ai.pleos.playground.vehicle.Vehicle
import ai.pleos.playground.vehicle.api.model.capability.AreaBounds
import ai.pleos.playground.vehicle.api.model.capability.CapabilityConfig
import ai.pleos.playground.vehicle.constant.area.TurnSignalValue
import ai.pleos.playground.vehicle.constant.control.LightState
import ai.pleos.playground.vehicle.listener.BrakePedalStatusListener
import ai.pleos.playground.vehicle.listener.LightStateListener
import ai.pleos.playground.vehicle.listener.SteeringWheelAngleListener
import ai.pleos.playground.vehicle.listener.TurnSignalStateListener
import android.content.Context
import android.os.Handler
import android.os.Looper
import com.taraang.app.core.AppError
import com.taraang.app.core.AppResult
import com.taraang.app.core.Clock
import com.taraang.app.core.LatLng
import com.taraang.app.core.Logger
import com.taraang.app.domain.model.SignalMode
import com.taraang.app.domain.signal.NaviSnapshot
import com.taraang.app.domain.signal.RouteStatus
import com.taraang.app.domain.signal.SignalAvailability
import com.taraang.app.domain.signal.SignalKey
import com.taraang.app.domain.signal.SignalSource
import com.taraang.app.domain.signal.SignalStatus
import com.taraang.app.domain.signal.VehicleSnapshot
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.concurrent.CopyOnWriteArrayList

/**
 * 실차(LIVE) 신호 소스: Pleos Vehicle + NaviHelper.
 *
 * - 신호별로 capability를 확인해 [SignalStatus]를 정하고, AVAILABLE인 것만 구독한다.
 * - 신호 하나가 실패(권한·미지원·시간 초과·구독 중 오류)해도 그 신호만 상태를 바꾸고 나머지는 계속 흐른다.
 * - 원래 차량·내비 신호([START_KEYS])가 모두 막혔을 때만 [start]가 Err를 돌려준다(주차 신호만 살아서는 시작하지 않는다).
 * - 조향·기어·차속(주차 연습 신호)은 [parkingSignals]일 때만 구독한다. 그 셋업이 던져도 그 키만 ERROR로 두고 나머지는 시작한다.
 * - SDK 콜백은 바인더/SDK 스레드에서 오므로 StateFlow.update로만 쓴다.
 * - 차속 API가 없어서 위치를 받은 시각만 [NaviSnapshot.timestampMs]에 쓴다(엔진이 속도를 추정할 때 기준).
 */
class PleosSignalSource(
    context: Context,
    private val clock: Clock,
    private val logger: Logger,
    private val probeTimeoutMs: Long = PROBE_TIMEOUT_MS,
    private val naviConnectTimeoutMs: Long = NAVI_CONNECT_TIMEOUT_MS,
    /** 위치 SDK(FusedLocation). 차량 내비에 경로를 넘기지 않으면 내비는 위치를 스스로 보내지 않아(에뮬레이터 실측) 이것으로 위치를 잇는다. */
    private val fusedPort: (() -> FusedLocationPort)? = { PleosFusedLocationPort(context) },
    /** 주차 연습 세션이다: 조향·기어·차속(10Hz)을 구독한다. 아니면 구독하지 않고 미지원으로 둔다. */
    private val parkingSignals: Boolean = false,
) : SignalSource {

    private val appContext = context.applicationContext

    override val mode = SignalMode.LIVE

    private val _vehicle = MutableStateFlow(VehicleSnapshot())
    private val _navi = MutableStateFlow(NaviSnapshot())
    private val _availability = MutableStateFlow(SignalAvailability())

    override val vehicle: StateFlow<VehicleSnapshot> = _vehicle.asStateFlow()
    override val navi: StateFlow<NaviSnapshot> = _navi.asStateFlow()
    override val availability: StateFlow<SignalAvailability> = _availability.asStateFlow()
    override val finished: StateFlow<Boolean> = MutableStateFlow(false).asStateFlow()

    private var vehicleSdk: Vehicle? = null
    private var naviHelper: NaviHelper? = null
    private var naviListener: NaviHelperEventListener? = null
    private val unregisters = CopyOnWriteArrayList<() -> Unit>()
    private val positions = PositionMerger()

    override suspend fun start(): AppResult<Unit> {
        _availability.value = SignalAvailability(SignalKey.entries.associateWith { SignalStatus.UNKNOWN })
        // SDK 내부가 Handler/바인딩을 쓰므로 생성과 등록은 메인 스레드에서 한다.
        withContext(Dispatchers.Main.immediate) {
            val vehicle = try {
                Vehicle(appContext).also { it.initialize() }
            } catch (e: Exception) {
                logger.e(TAG, "Vehicle SDK 초기화 실패", e)
                setStatus(VEHICLE_KEYS, e.toSignalStatus())
                null
            }
            vehicleSdk = vehicle
            coroutineScope {
                if (vehicle != null) {
                    launch { setUpTurnSignal(vehicle) }
                    launch { setUpBrake(vehicle) }
                    launch { setUpWarnings(vehicle) }
                    launch { setUpLowBeam(vehicle) }
                    if (parkingSignals) launch { contained(listOf(SignalKey.STEERING)) { setUpSteering(vehicle) } }
                }
                // Car.createCar는 서비스 바인딩을 기다릴 수 있어 메인 스레드 밖에서 한다.
                if (parkingSignals) launch(Dispatchers.IO) { contained(listOf(SignalKey.GEAR, SignalKey.SPEED)) { setUpCarProperties() } }
                launch { setUpNavi() }
                launch { setUpFusedLocation() }
            }
        }
        if (!parkingSignals) setStatus(PARKING_KEYS, SignalStatus.UNSUPPORTED)
        val statuses = _availability.value.status
        logger.d(TAG, "신호 상태: $statuses")
        if (!canStart(statuses)) {
            stop()
            val position = statuses[SignalKey.POSITION] ?: SignalStatus.ERROR
            return AppResult.Err(AppError.SignalUnavailable(SignalKey.POSITION, position, "모든 차량·내비 신호 사용 불가"))
        }
        return AppResult.Ok(Unit)
    }

    /** SDK 해제(리스너 해제·서비스 unbind)는 등록과 같은 메인 스레드에서 한다. 다른 스레드에서 부르면 메인으로 넘긴다. */
    override fun stop() {
        if (Looper.myLooper() == Looper.getMainLooper()) releaseAll() else Handler(Looper.getMainLooper()).post { releaseAll() }
    }

    private fun releaseAll() {
        unregisters.forEach { runCatching(it).onFailure { e -> logger.w(TAG, "구독 해제 실패", e) } }
        unregisters.clear()
        naviHelper?.let { helper ->
            naviListener?.let { runCatching { helper.removeListener(it) } }
            releaseQuietly(helper)
        }
        naviHelper = null
        naviListener = null
        vehicleSdk?.let { runCatching { it.release() } }
        vehicleSdk = null
    }

    private suspend fun setUpTurnSignal(vehicle: Vehicle) {
        val api = vehicle.getTurnSignal()
        val status = awaitSdk<CapabilityConfig>(probeTimeoutMs) { ok, fail -> api.checkTurnSignalStateCapabilities(ok, fail) }
            .toStatus { it.toStatus() }
        setStatus(SignalKey.TURN_SIGNAL, status)
        if (status != SignalStatus.AVAILABLE) return

        awaitSdk<TurnSignalValue?>(probeTimeoutMs) { ok, fail -> api.getCurrentTurnSignalState(ok, fail) }
            .let { if (it is SdkOutcome.Ok) updateVehicle { v -> v.copy(turnSignal = PleosMappers.turnSignal(it.value)) } }

        val listener = object : TurnSignalStateListener {
            override fun onTurnSignalStateUpdated(state: TurnSignalValue?) =
                updateVehicle { it.copy(turnSignal = PleosMappers.turnSignal(state)) }

            override fun onFailed(e: Exception) = onSignalFailed(SignalKey.TURN_SIGNAL, e)
        }
        subscribe(SignalKey.TURN_SIGNAL, { api.registerTurnSignalState(listener) }, { api.unregisterTurnSignalState(listener) })
    }

    private suspend fun setUpBrake(vehicle: Vehicle) {
        val api = vehicle.getBrake()
        val status = awaitSdk<CapabilityConfig>(probeTimeoutMs) { ok, fail -> api.checkBrakePedalStatusCapabilities(ok, fail) }
            .toStatus { it.toStatus() }
        setStatus(SignalKey.BRAKE, status)
        if (status != SignalStatus.AVAILABLE) return

        awaitSdk<Boolean?>(probeTimeoutMs) { ok, fail -> api.getCurrentBrakePedalStatus(ok, fail) }
            .let { if (it is SdkOutcome.Ok) updateVehicle { v -> v.copy(brakePressed = it.value) } }

        val listener = object : BrakePedalStatusListener {
            override fun onBrakePedalStatusUpdated(status: Boolean?) = updateVehicle { it.copy(brakePressed = status) }
            override fun onFailed(e: Exception) = onSignalFailed(SignalKey.BRAKE, e)
        }
        subscribe(SignalKey.BRAKE, { api.registerBrakePedalStatus(listener) }, { api.unregisterBrakePedalStatus(listener) })
    }

    /** 경고 입력은 [SafetyWarnings](CAR_SAFETY 리스너 묶음)가 맡는다. 통합 경고등(telltales)은 PRIVATE 권한이라 쓰지 않는다. */
    private suspend fun setUpWarnings(vehicle: Vehicle) {
        val warnings = SafetyWarnings(
            api = vehicle.getSafety(),
            probeTimeoutMs = probeTimeoutMs,
            logger = logger,
            onWarning = { type, on -> updateVehicle { it.copy(activeWarnings = if (on) it.activeWarnings + type else it.activeWarnings - type) } },
            onStatus = { status -> setStatus(SignalKey.WARNINGS, status) },
        )
        val status = warnings.start()
        setStatus(SignalKey.WARNINGS, status)
        unregisters += warnings::stop
    }

    private suspend fun setUpLowBeam(vehicle: Vehicle) {
        val api = vehicle.getLight()
        val status = awaitSdk<CapabilityConfig>(probeTimeoutMs) { ok, fail ->
            api.checkLowBeamLightStateCapabilities({ config, _ -> ok(config) }, fail)
        }.toStatus { it.toStatus() }
        setStatus(SignalKey.LOW_BEAM, status)
        if (status != SignalStatus.AVAILABLE) return

        awaitSdk<LightState?>(probeTimeoutMs) { ok, fail -> api.getCurrentLowBeamLightState(ok, fail) }
            .let { if (it is SdkOutcome.Ok) updateVehicle { v -> v.copy(lowBeamOn = it.value?.let { s -> s == LightState.ON }) } }

        val listener = object : LightStateListener {
            override fun onLightStateUpdated(state: LightState?) = updateVehicle { it.copy(lowBeamOn = state?.let { s -> s == LightState.ON }) }
            override fun onFailed(e: Exception) = onSignalFailed(SignalKey.LOW_BEAM, e)
        }
        subscribe(SignalKey.LOW_BEAM, { api.registerLowBeamLightState(listener) }, { api.unregisterLowBeamLightState(listener) })
    }

    /**
     * 앞바퀴 조향각(주차 연습). 핸들 회전각이 아니라 앞바퀴 각도(도)이고 왼쪽이 음수다(Pleos SteeringWheelAngleListener).
     * 한계는 capability의 min·max에서 받는다(차마다 다르다). 갱신 주기는 문서에 없어 실차 확인 목록에 있다.
     */
    private suspend fun setUpSteering(vehicle: Vehicle) {
        val api = vehicle.getSteeringWheel()
        var maxDeg: Double? = null
        val status = awaitSdk<Pair<CapabilityConfig, AreaBounds<Float>>>(probeTimeoutMs) { ok, fail ->
            api.checkSteeringWheelAngleCapabilities({ config, bounds -> ok(config to bounds) }, fail)
        }.toStatus { (config, bounds) ->
            maxDeg = steeringMax(bounds.minValue, bounds.maxValue)
            config.toStatus()
        }
        setStatus(SignalKey.STEERING, status)
        if (status != SignalStatus.AVAILABLE) return
        updateVehicle { it.copy(steeringMaxDeg = maxDeg) }

        awaitSdk<Float?>(probeTimeoutMs) { ok, fail -> api.getCurrentSteeringWheelAngle(ok, fail) }
            .let { if (it is SdkOutcome.Ok) updateVehicle { v -> v.copy(steeringDeg = it.value?.toDouble()?.takeIf { d -> d.isFinite() }) } }

        val listener = object : SteeringWheelAngleListener {
            override fun onSteeringWheelAngleUpdated(angle: Float?) =
                updateVehicle { it.copy(steeringDeg = angle?.toDouble()?.takeIf { d -> d.isFinite() }) }

            override fun onFailed(e: Exception) = onSignalFailed(SignalKey.STEERING, e)
        }
        subscribe(SignalKey.STEERING, { api.registerSteeringWheelAngle(listener) }, { api.unregisterSteeringWheelAngle(listener) })
    }

    /**
     * 변속 레버·차속: 안드로이드 표준 차량 속성([CarPropertySignals]). Pleos 기어 API는 숨김·폐기 예정이라 쓰지 않고, Pleos Vehicle SDK에는 차속이 없다.
     * 차속은 실행 중 권한(CAR_SPEED)이 있어야 오고, 없으면 미지원·권한 없음으로 두어 주차 연습이 기어·브레이크로 어림한다.
     */
    private fun setUpCarProperties() {
        val source = CarPropertySignals(appContext, logger)
        val gear = source.startGear(
            onGear = { g -> updateVehicle { it.copy(gear = g) } },
            onStatus = { failed -> setStatus(SignalKey.GEAR, failed) },
        )
        setStatus(SignalKey.GEAR, gear)
        val speed = source.startSpeed(
            onSpeed = { v -> updateVehicle { it.copy(speedMps = v, speedAtMs = clock.nowMs()) } },
            onStatus = { failed -> setStatus(SignalKey.SPEED, failed) },
        )
        setStatus(SignalKey.SPEED, speed)
        unregisters += source::stop
    }

    private suspend fun setUpNavi() {
        val helper = when (val connected = connectNaviHelper(appContext, naviConnectTimeoutMs)) {
            is SdkOutcome.Ok -> connected.value
            is SdkOutcome.Failed -> {
                logger.w(TAG, "NaviHelper 연결 실패", connected.error)
                setStatus(NAVI_KEYS, connected.error.toSignalStatus())
                return
            }
            SdkOutcome.TimedOut -> {
                logger.w(TAG, "NaviHelper 연결 시간 초과")
                setStatus(NAVI_KEYS, SignalStatus.ERROR)
                return
            }
        }
        val listener = object : NaviHelperEventListener {
            override fun onCurrentLocationInfo(currentLocationInfo: CurrentLocationInfo) {
                val p = LatLng(currentLocationInfo.latitude, currentLocationInfo.longitude)
                // (0,0) 등 의미 없는 좌표는 위치 없음으로 본다.
                if (p.lat == 0.0 && p.lon == 0.0) return
                val now = clock.nowMs()
                positions.onNavi(now)
                _navi.update { it.copy(timestampMs = now, position = p, headingDeg = currentLocationInfo.heading) }
            }

            override fun onCurrentRoadSpeedLimit(speedLimit: Int) {
                _navi.update { it.copy(speedLimitKmh = speedLimit.takeIf { v -> v > 0 }) }
            }

            override fun onTBTInfo(tbtInfoList: List<TBTInfo>) {
                val now = clock.nowMs()
                _navi.update { it.copy(nextTurn = PleosMappers.nextTurn(tbtInfoList), nextTurnAtMs = now) }
            }

            override fun onCautionPointInfo(cautionPointList: List<CautionPoint>) {
                _navi.update { it.copy(cautions = PleosMappers.cautions(cautionPointList)) }
            }

            override fun onRouteStarted(routeStartInfo: RouteStartInfo) {
                _navi.update { it.copy(route = RouteStatus.ACTIVE) }
            }

            override fun onRoutingCompleted() {
                _navi.update { it.copy(route = RouteStatus.ACTIVE) }
            }

            // 사용자가 내비에서 경로를 닫았다. 남은 안내(회전·주의 지점)는 더 이상 맞지 않아 지운다. 주행은 컨트롤러가 닫는다.
            override fun onRouteCancelled() {
                _navi.update { it.copy(route = RouteStatus.CANCELLED, nextTurn = null, cautions = emptyList()) }
            }

            override fun onDestinationArrived(destinationArrivedInfo: DestinationArrivedInfo) {
                _navi.update { it.copy(route = RouteStatus.ARRIVED, nextTurn = null, cautions = emptyList()) }
            }

            override fun onError(errorCode: NaviErrorCode) {
                logger.w(TAG, "내비 오류: ${errorCode.name}")
            }
        }
        try {
            helper.addListener(listener)
            // 첫 값을 바로 받기 위한 요청. 이후 값은 리스너로 온다.
            helper.getCurrentLocationInfo()
            helper.getTBTInfo()
        } catch (e: Exception) {
            logger.w(TAG, "내비 구독 실패", e)
            runCatching { helper.removeListener(listener) }
            releaseQuietly(helper)
            setStatus(NAVI_KEYS, e.toSignalStatus())
            return
        }
        naviHelper = helper
        naviListener = listener
        setStatus(NAVI_KEYS, SignalStatus.AVAILABLE)
    }

    /**
     * 위치 SDK 구독(1초 고정 주기, 속도 필드 없음). 내비 위치가 [PositionMerger.NAVI_FRESH_MS] 안에 왔으면 내비를 쓰고,
     * 아니면(경로 없는 내비는 위치를 보내지 않는다) 이것을 쓴다. 방위는 앞 위치와의 방향으로 계산한다.
     * 미지원·권한 없음이면 조용히 건너뛴다(내비 위치만 쓴다).
     */
    private fun setUpFusedLocation() {
        val port = try {
            fusedPort?.invoke() ?: return
        } catch (e: Exception) {
            logger.w(TAG, "위치 SDK 생성 실패: ${e.javaClass.simpleName}")
            return
        }
        if (!port.isSupported() || !port.hasPermission()) {
            logger.d(TAG, "위치 SDK 쓰지 않음(미지원 또는 권한 없음)")
            return
        }
        try {
            port.initialize()
            val stop = port.subscribe(
                onLocation = { here ->
                    val p = here?.takeIf { !(it.lat == 0.0 && it.lon == 0.0) } ?: return@subscribe
                    val now = clock.nowMs()
                    val heading = positions.onFused(p, now) ?: return@subscribe
                    _navi.update { it.copy(timestampMs = now, position = p, headingDeg = heading.takeIf { h -> !h.isNaN() } ?: it.headingDeg) }
                    if (_availability.value.status[SignalKey.POSITION] != SignalStatus.AVAILABLE) setStatus(SignalKey.POSITION, SignalStatus.AVAILABLE)
                },
                onError = { logger.w(TAG, "위치 SDK 오류: ${it.javaClass.simpleName}") },
            )
            unregisters += { runCatching(stop); runCatching { port.release() } }
            // 위치를 아직 못 받았어도 구독이 됐으면 위치 신호는 쓸 수 있는 것으로 본다(내비가 없어도 주행을 시작할 수 있게).
            if (_availability.value.status[SignalKey.POSITION] != SignalStatus.AVAILABLE) setStatus(SignalKey.POSITION, SignalStatus.AVAILABLE)
        } catch (e: Exception) {
            logger.w(TAG, "위치 SDK 구독 실패: ${e.javaClass.simpleName}")
            runCatching { port.release() }
        }
    }

    /** 주차 신호 셋업이 던져도(SDK 미지원 기기 등) 그 키만 ERROR로 두고 시작은 계속한다. */
    private suspend fun contained(keys: List<SignalKey>, setUp: suspend () -> Unit) {
        try {
            setUp()
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (e: Exception) {
            logger.w(TAG, "주차 신호 준비 실패: $keys", e)
            setStatus(keys, SignalStatus.ERROR)
        }
    }

    private fun subscribe(key: SignalKey, register: () -> Unit, unregister: () -> Unit) {
        try {
            register()
            unregisters += unregister
        } catch (e: Exception) {
            onSignalFailed(key, e)
        }
    }

    private fun onSignalFailed(key: SignalKey, e: Exception) {
        val status = e.toSignalStatus()
        logger.w(TAG, "신호 실패: $key → $status", e)
        setStatus(key, status)
    }

    private fun updateVehicle(transform: (VehicleSnapshot) -> VehicleSnapshot) {
        _vehicle.update { transform(it).copy(timestampMs = clock.nowMs()) }
    }

    private fun setStatus(key: SignalKey, status: SignalStatus) = setStatus(listOf(key), status)

    private fun setStatus(keys: List<SignalKey>, status: SignalStatus) {
        _availability.update { current -> SignalAvailability(current.status + keys.associateWith { status }) }
    }

    internal companion object {
        const val TAG = "PleosSignals"
        const val PROBE_TIMEOUT_MS = 3_000L
        const val NAVI_CONNECT_TIMEOUT_MS = 10_000L
        val VEHICLE_KEYS = listOf(SignalKey.TURN_SIGNAL, SignalKey.BRAKE, SignalKey.WARNINGS, SignalKey.LOW_BEAM, SignalKey.STEERING)
        /** 주차 연습만 쓰는 신호. */
        val PARKING_KEYS = listOf(SignalKey.STEERING, SignalKey.GEAR, SignalKey.SPEED)

        /** capability 범위 → 한계(양수). 범위가 이상하면(NaN·0) null: 엔진이 기본값을 쓴다. */
        internal fun steeringMax(min: Float, max: Float): Double? =
            maxOf(kotlin.math.abs(min.toDouble()), kotlin.math.abs(max.toDouble())).takeIf { it.isFinite() && it > 0 }
        val NAVI_KEYS = listOf(SignalKey.POSITION, SignalKey.SPEED_LIMIT, SignalKey.NEXT_TURN, SignalKey.CAUTIONS)

        /** 시작을 정하는 원래 신호(차량 4 + 내비 4). 주차 신호만으로는 주행을 시작하지 않는다. */
        val START_KEYS = listOf(SignalKey.TURN_SIGNAL, SignalKey.BRAKE, SignalKey.WARNINGS, SignalKey.LOW_BEAM) + NAVI_KEYS

        internal fun canStart(statuses: Map<SignalKey, SignalStatus>): Boolean = START_KEYS.any { statuses[it] == SignalStatus.AVAILABLE }
    }
}
