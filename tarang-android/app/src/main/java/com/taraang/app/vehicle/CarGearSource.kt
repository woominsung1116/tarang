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
 * 변속 레버(주차 연습). Pleos Vehicle SDK의 기어 API는 `@hide`·`@Deprecated`("use the Google GEAR_SELECTION property")라,
 * 안드로이드 표준 차량 속성 `VehiclePropertyIds.GEAR_SELECTION`을 `CarPropertyManager`로 받는다(권한 `android.car.permission.CAR_POWERTRAIN`,
 * normal). Pleos 차에서 이 권한·속성을 서드파티에 여는지는 실차 확인 목록에 있다(ARCHITECTURE.md 5장 "주차 연습").
 * 실패(Car 서비스 없음·권한 없음·속성 없음)는 상태로만 알리고 예외를 밖으로 던지지 않는다.
 */
internal class CarGearSource(private val context: Context, private val logger: Logger) {
    private var car: Car? = null
    private var manager: CarPropertyManager? = null
    private var callback: CarPropertyManager.CarPropertyEventCallback? = null

    /** 구독을 시작하고 첫 상태를 돌려준다. AVAILABLE이 아니면 [onGear]는 불리지 않는다. */
    fun start(onGear: (Gear?) -> Unit, onFailed: (SignalStatus) -> Unit): SignalStatus {
        return try {
            val c = Car.createCar(context) ?: return SignalStatus.UNSUPPORTED
            car = c
            val m = c.getCarManager(Car.PROPERTY_SERVICE) as? CarPropertyManager ?: return SignalStatus.UNSUPPORTED.also { stop() }
            manager = m
            if (m.getCarPropertyConfig(VehiclePropertyIds.GEAR_SELECTION) == null) return SignalStatus.UNSUPPORTED.also { stop() }
            val cb = object : CarPropertyManager.CarPropertyEventCallback {
                override fun onChangeEvent(value: CarPropertyValue<*>) {
                    onGear((value.value as? Int)?.let(::gearOf))
                }

                override fun onErrorEvent(propertyId: Int, zone: Int) {
                    logger.w(TAG, "기어 속성 오류")
                    onFailed(SignalStatus.ERROR)
                }
            }
            if (!m.registerCallback(cb, VehiclePropertyIds.GEAR_SELECTION, CarPropertyManager.SENSOR_RATE_ONCHANGE)) {
                stop()
                return SignalStatus.ERROR
            }
            callback = cb
            SignalStatus.AVAILABLE
        } catch (e: SecurityException) {
            logger.w(TAG, "기어 권한 없음: ${e.javaClass.simpleName}")
            stop()
            SignalStatus.PERMISSION_DENIED
        } catch (e: Exception) {
            logger.w(TAG, "기어 구독 실패: ${e.javaClass.simpleName}")
            stop()
            SignalStatus.ERROR
        } catch (e: NoClassDefFoundError) {
            // 차량 라이브러리가 없는 기기(자동차가 아닌 에뮬레이터 등).
            logger.w(TAG, "차량 라이브러리 없음")
            SignalStatus.UNSUPPORTED
        }
    }

    fun stop() {
        callback?.let { cb -> runCatching { manager?.unregisterCallback(cb) } }
        callback = null
        manager = null
        car?.let { runCatching { it.disconnect() } }
        car = null
    }

    companion object {
        private const val TAG = "CarGear"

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
