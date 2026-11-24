package com.taraang.app.vehicle

import ai.pleos.playground.location.fused.FusedLocation
import ai.pleos.playground.location.fused.listener.FusedLocationListener
import ai.pleos.playground.location.fused.model.LocationData
import android.content.Context
import android.content.pm.PackageManager
import com.taraang.app.core.LatLng
import com.taraang.app.core.Logger
import com.taraang.app.domain.model.isUsableFix
import com.taraang.app.domain.signal.CurrentLocationSource
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.withTimeoutOrNull
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicReference

/** FusedLocation SDK를 감싼 작은 창구. 테스트가 가짜로 바꿔 끼운다. 콜백은 어느 스레드에서 와도 된다. */
interface FusedLocationPort {
    fun isSupported(): Boolean
    fun hasPermission(): Boolean
    fun initialize()
    fun lastKnown(onLocation: (LatLng?) -> Unit, onError: (Exception) -> Unit)
    /** 갱신을 받기 시작한다. 돌려준 함수로 멈춘다. */
    fun subscribe(onLocation: (LatLng?) -> Unit, onError: (Exception) -> Unit): () -> Unit
    fun release()
}

/**
 * Pleos FusedLocation SDK(1.1.3)의 현재 위치를 한 번 받는다. 마지막 위치([FusedLocationPort.lastKnown])를 먼저 보고,
 * 없으면 갱신을 구독해 첫 위치를 기다린다. 받은 위치가 쓸 수 없으면(한국 밖 등) 기다리지 않고 바로 null. 모두 [timeoutMs] 안. 끝나면 구독을 멈추고 SDK를 놓는다.
 * 미지원(서비스 없음)·권한 없음(dangerous 권한이라 실행 중 허용이 필요)·SecurityException·null·시간 초과·한국 밖은 모두 null.
 * 에뮬레이터 실측: 서비스는 1초 고정 주기로 위치를 내고, 속도 필드는 없고 방위는 0이다(출발지 고르기에는 위치만 쓴다).
 */
class FusedCurrentLocationSource(
    private val port: () -> FusedLocationPort,
    private val logger: Logger,
    private val timeoutMs: Long = 1_500,
) : CurrentLocationSource {

    override suspend fun current(): LatLng? {
        val fused = try {
            port()
        } catch (e: Exception) {
            logger.w(TAG, "위치 SDK 생성 실패: ${e.javaClass.simpleName}")
            return null
        }
        if (!fused.isSupported()) {
            logger.d(TAG, "위치 SDK 미지원")
            return null
        }
        if (!fused.hasPermission()) {
            logger.d(TAG, "위치 권한 없음")
            return null
        }
        val unsubscribe = AtomicReference<(() -> Unit)?>(null)
        val closed = AtomicBoolean(false)
        return try {
            fused.initialize()
            val fix = CompletableDeferred<LatLng?>()
            val failed: (Exception) -> Unit = { logger.w(TAG, "위치 SDK 오류: ${it.javaClass.simpleName}") }
            // 마지막 위치가 없으면 갱신을 기다린다. 콜백은 binder 스레드에서 오므로 끝난 뒤에는 구독하지 않는다.
            fun waitForUpdate() {
                if (fix.isCompleted || closed.get()) return
                runCatching { fused.subscribe({ it?.let { p -> fix.complete(p.takeIf { p.isUsableFix() }) } }, failed) }
                    .onSuccess { stop -> if (!unsubscribe.compareAndSet(null, stop) || closed.get()) runCatching(stop) }
                    .onFailure { failed(it as? Exception ?: Exception(it)) }
            }
            withTimeoutOrNull(timeoutMs) {
                fused.lastKnown(
                    // 위치가 있는데 쓸 수 없으면(한국 밖·(0,0)) 갱신을 기다려도 같으니 바로 "모름"으로 끝낸다(다음 공급원으로).
                    onLocation = { here -> if (here == null) waitForUpdate() else fix.complete(here.takeIf { it.isUsableFix() }) },
                    onError = { e -> failed(e); waitForUpdate() },
                )
                fix.await()
            }.also { if (it == null) logger.d(TAG, "위치 SDK 모름(${timeoutMs}ms 안에 못 받았거나 한국 밖 위치)") }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            // 권한이 없으면 SDK가 그 자리에서 SecurityException을 던진다.
            logger.w(TAG, "위치 SDK 요청 실패: ${e.javaClass.simpleName}")
            null
        } finally {
            closed.set(true)
            unsubscribe.getAndSet(null)?.let { runCatching(it) }
            runCatching { fused.release() }
        }
    }

    private companion object {
        const val TAG = "CurrentLocation"
    }
}

/** 실제 SDK 창구. [FUSED_LOCATION_PERMISSION]이 없으면 SDK가 SecurityException을 던지므로 [hasPermission]을 먼저 본다. */
class PleosFusedLocationPort(context: Context) : FusedLocationPort {
    private val appContext = context.applicationContext
    private val sdk by lazy { FusedLocation(appContext) }

    override fun isSupported(): Boolean = sdk.isSupported()

    override fun hasPermission(): Boolean =
        appContext.checkSelfPermission(FUSED_LOCATION_PERMISSION) == PackageManager.PERMISSION_GRANTED

    override fun initialize() = sdk.initialize()

    @Suppress("MissingPermission") // hasPermission()으로 먼저 확인한다.
    override fun lastKnown(onLocation: (LatLng?) -> Unit, onError: (Exception) -> Unit) {
        sdk.getLastKnownLocation(listener(onLocation, onError))
    }

    @Suppress("MissingPermission")
    override fun subscribe(onLocation: (LatLng?) -> Unit, onError: (Exception) -> Unit): () -> Unit {
        val l = listener(onLocation, onError)
        sdk.registerFusedLocationCallback(l)
        return { sdk.unregisterFusedLocationCallback(l) }
    }

    override fun release() = sdk.release()

    private fun listener(onLocation: (LatLng?) -> Unit, onError: (Exception) -> Unit) = object : FusedLocationListener {
        override fun onChanged(location: LocationData?) = onLocation(location?.let { LatLng(it.latitude, it.longitude) })
        override fun onError(exception: Exception) = onError(exception)
    }

    companion object {
        /** dangerous 등급. 앱이 실행 중에 요청한다(MainActivity). */
        const val FUSED_LOCATION_PERMISSION = "pleos.car.permission.FUSED_LOCATION"
    }
}
