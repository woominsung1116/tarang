package com.taraang.app.gleo

import android.content.Context
import android.content.Intent
import com.taraang.app.BuildConfig
import com.taraang.app.core.Logger
import com.taraang.app.di.AppContainer
import com.taraang.app.ui.navigation.ExternalNavigation
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import java.util.concurrent.atomic.AtomicLong

/** Intent → [GleoRequest]. 모르는 action이면 null. extras 읽기 실패는 [GleoRequest.unreadableExtras]로 넘겨 fail로 답한다. */
internal fun Intent.toGleoRequest(packageName: String): GleoRequest? {
    val function = GleoFunction.fromAction(action, packageName) ?: return null
    return try {
        val raw = getStringExtra(GleoContract.EXTRA_ACTION_PARAM)
        @Suppress("DEPRECATION")
        val level = when (val v = extras?.get(GleoContract.EXTRA_LEVEL)) {
            is String, is Int, is Long, is Double -> v.toString()
            else -> null
        }
        GleoRequest(function, raw, level)
    } catch (e: RuntimeException) {
        // 다른 앱이 넣은 알 수 없는 Parcelable 등(BadParcelableException)
        GleoRequest(function, rawParam = null, unreadableExtras = true)
    }
}

internal fun AppContainer.gleoHandler() = GleoActionHandler(driveController, driveRepository, goalRepository, logger)

/**
 * 결과 회신. 문서 예시는 받을 앱을 지정하지 않지만, 회신에 지난 주행의 위반 횟수가 들어가므로 Gleo 에이전트 패키지
 * ([GleoContract.RESPONSE_PACKAGES])마다 패키지를 정해 보낸다. 응답에는 좌표·목표 같은 정보는 넣지 않는다([GleoResponse]).
 */
internal object GleoResponder {
    private const val TAG = "Gleo"

    fun send(context: Context, response: GleoResponse, logger: Logger) {
        val json = response.toJson()
        try {
            for (target in GleoContract.RESPONSE_PACKAGES) {
                context.sendBroadcast(
                    Intent(GleoContract.ACTION_RESPONSE)
                        .setPackage(target)
                        .putExtra(GleoContract.EXTRA_RESPONSE_PACKAGE, context.packageName)
                        .putExtra(GleoContract.EXTRA_RESPONSE, json),
                )
            }
            // 응답에는 좌표·목표 정보가 없다. 시험용으로 debug에서만 전문을 남긴다.
            logger.d(TAG, if (BuildConfig.DEBUG) "응답 $json" else "응답 ${response.function.name} ${response.status.wire}")
        } catch (e: RuntimeException) {
            logger.w(TAG, "응답 브로드캐스트 실패", e)
        }
    }
}

/**
 * Gleo 화면 이동 요청을 MainActivity에 넘기는 프로세스 안 통로. Intent extra로 넘기지 않는다:
 * MainActivity는 런처라 exported이고, 다른 앱이 extra를 꾸며 임의 화면 이동을 시킬 수 없게 한다.
 */
object GleoNavigation {
    private val nextId = AtomicLong()
    private val _pending = MutableStateFlow<ExternalNavigation?>(null)
    val pending: StateFlow<ExternalNavigation?> = _pending.asStateFlow()

    internal fun request(routes: List<Any>) {
        _pending.value = ExternalNavigation(nextId.incrementAndGet(), routes)
    }

    fun consume(handled: ExternalNavigation) = _pending.update { if (it?.id == handled.id) null else it }
}
