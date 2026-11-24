package com.taraang.app.gleo

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Build
import com.taraang.app.di.AppContainerOwner
import kotlinx.coroutines.launch

/** Gleo의 service 함수(sendBroadcast) 진입점. 화면을 띄우지 않고 읽기만 한 뒤 회신한다. */
class GleoActionReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        val app = context.applicationContext
        val request = intent.toGleoRequest(app.packageName) ?: return
        if (request.function.component != GleoComponent.SERVICE) return
        val container = (app as? AppContainerOwner)?.container ?: return
        val sender = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) sentFromPackage else null
        if (!GleoContract.isAllowedCaller(sender, app.packageName)) {
            container.logger.w("Gleo", "허용하지 않은 앱의 요청 무시")
            return
        }
        val pending = goAsync()
        // 처리 상한(GleoContract.HANDLE_TIMEOUT_MS)이 goAsync 한도(약 10초)보다 짧다.
        GleoScope.launch {
            try {
                val outcome = container.gleoHandler().handle(request)
                GleoResponder.send(app, outcome.response, container.logger)
            } finally {
                pending.finish()
            }
        }
    }
}
