package com.taraang.app.vehicle

import android.car.Car
import android.car.VehiclePropertyIds
import android.car.hardware.CarPropertyValue
import android.car.hardware.property.CarPropertyManager
import android.content.Context
import com.taraang.app.core.Logger
import com.taraang.app.domain.signal.Gear
import com.taraang.app.domain.signal.SignalStatus

/**
 * 안드로이드 표준 차량 속성(`CarPropertyManager`)으로 받는 주차 연습 신호.
 * - 변속 레버 `GEAR_SELECTION`(권한 `android.car.permission.CAR_POWERTRAIN`, normal): Pleos Vehicle SDK의 기어 API는 `@hide`·`@Deprecated`
 *   ("use the Google GEAR_SELECTION property")라 이것을 쓴다.
 * - 차속 `PERF_VEHICLE_SPEED`(m/s, 앞 양수·뒤 음수, 권한 `android.car.permission.CAR_SPEED`, dangerous: 실행 중 요청). 없으면 주차 연습은
 *   기어·브레이크로 멈춤을 어림한다.
 * 값의 상태(`CarPropertyValue.status`)가 AVAILABLE이 아니면 모름(null)으로 넘긴다. 오류 알림이 오면 [MAX_RESUBSCRIBE]번까지 다시 구독하고,
 * 그래도 안 되면 ERROR로 알린다. Pleos 차가 이 권한·속성을 서드파티에 여는지는 실차 확인 목록에 있다. 예외를 밖으로 던지지 않는다.
 */
internal class CarPropertySignals(private val context: Context, private val logger: Logger) {
    private var car: Car? = null
    private var manager: CarPropertyManager? = null
    private val callbacks = mutableListOf<CarPropertyManager.CarPropertyEventCallback>()

    fun startGear(onGear: (Gear?) -> Unit, onStatus: (SignalStatus) -> Unit): SignalStatus =
        subscribe(VehiclePropertyIds.GEAR_SELECTION, CarPropertyManager.SENSOR_RATE_ONCHANGE, { v -> (v as? Int)?.let(::gearOf) }, onGear, onStatus)

    fun startSpeed(onSpeed: (Double?) -> Unit, onStatus: (SignalStatus) -> Unit): SignalStatus =
        subscribe(VehiclePropertyIds.PERF_VEHICLE_SPEED, SPEED_RATE_HZ, { v -> (v as? Float)?.toDouble()?.takeIf { it.isFinite() } }, onSpeed, onStatus)

    private fun <T> subscribe(
        propertyId: Int,
        rate: Float,
        convert: (Any?) -> T?,
        onValue: (T?) -> Unit,
        onStatus: (SignalStatus) -> Unit,
    ): SignalStatus {
        return try {
            val m = manager() ?: return SignalStatus.UNSUPPORTED
            if (m.getCarPropertyConfig(propertyId) == null) return SignalStatus.UNSUPPORTED
            var retries = 0
            lateinit var cb: CarPropertyManager.CarPropertyEventCallback
            cb = object : CarPropertyManager.CarPropertyEventCallback {
                override fun onChangeEvent(value: CarPropertyValue<*>) {
                    onValue(if (value.status == CarPropertyValue.STATUS_AVAILABLE) convert(value.value) else null)
                }

                override fun onErrorEvent(propertyId: Int, zone: Int) {
                    onValue(null)
                    // 한 번의 오류로 신호를 버리지 않고 다시 구독한다. 상한을 넘으면 오류로 알린다.
                    val ok = retries++ < MAX_RESUBSCRIBE && runCatching {
                        m.unregisterCallback(cb)
                        m.registerCallback(cb, propertyId, rate)
                    }.getOrDefault(false)
                    logger.w(TAG, "차량 속성 오류(다시 구독 ${if (ok) "함" else "포기"})")
                    if (!ok) onStatus(SignalStatus.ERROR)
                }
            }
            if (!m.registerCallback(cb, propertyId, rate)) return SignalStatus.ERROR
            callbacks += cb
            SignalStatus.AVAILABLE
        } catch (e: SecurityException) {
            logger.w(TAG, "차량 속성 권한 없음: ${e.javaClass.simpleName}")
            SignalStatus.PERMISSION_DENIED
        } catch (e: Exception) {
            logger.w(TAG, "차량 속성 구독 실패: ${e.javaClass.simpleName}")
            SignalStatus.ERROR
        } catch (e: NoClassDefFoundError) {
            // 차량 라이브러리가 없는 기기(자동차가 아닌 에뮬레이터 등). 매니페스트는 android.car를 선택(required=false)으로 둔다.
            logger.w(TAG, "차량 라이브러리 없음")
            SignalStatus.UNSUPPORTED
        }
    }

    private fun manager(): CarPropertyManager? {
        manager?.let { return it }
        val c = car ?: Car.createCar(context)?.also { car = it } ?: return null
        return (c.getCarManager(Car.PROPERTY_SERVICE) as? CarPropertyManager)?.also { manager = it }
    }

    fun stop() {
        callbacks.forEach { cb -> runCatching { manager?.unregisterCallback(cb) } }
        callbacks.clear()
        manager = null
        car?.let { runCatching { it.disconnect() } }
        car = null
    }

    companion object {
        private const val TAG = "CarProps"
        private const val MAX_RESUBSCRIBE = 3
        /** 차속 구독 주기(Hz). 주차 멈춤 판정(0.8초)에 충분하다. */
        private const val SPEED_RATE_HZ = 10f

        /**
         * 안드로이드 `VehicleGear` 값 → 앱 기어. GEAR_NEUTRAL 1, GEAR_REVERSE 2, GEAR_PARK 4, GEAR_DRIVE 8, 수동 GEAR_1~9(16~4096)는 앞으로 가는 기어라 DRIVE.
         * GEAR_UNKNOWN 0과 그 밖은 모름. 숫자는 AOSP `VehicleGear`와 같다(차량 라이브러리 없이 JVM 시험이 돌게 상수로 둔다).
         */
        fun gearOf(value: Int): Gear? = when (value) {
            1 -> Gear.NEUTRAL
            2 -> Gear.REVERSE
            4 -> Gear.PARK
            8 -> Gear.DRIVE
            in MANUAL_FORWARD -> Gear.DRIVE
            else -> null
        }

        private val MANUAL_FORWARD = setOf(16, 32, 64, 128, 256, 512, 1024, 2048, 4096)
    }
}
