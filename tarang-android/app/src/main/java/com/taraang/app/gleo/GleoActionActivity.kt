package com.taraang.app.gleo

import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import com.taraang.app.MainActivity
import com.taraang.app.di.AppContainerOwner
import android.os.Build
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * Gleo의 activity 함수(startActivity) 진입점. 화면이 없는 투명 Activity로, 처리 → 회신 → 필요하면 MainActivity를 띄우고 바로 닫는다.
 * - 별도 task(taskAffinity="")라 주행 중 거절할 때는 앱 task를 앞으로 끌어오지 않는다(내비 화면이 그대로 남는다).
 * - 화면 이동 내용은 Intent가 아니라 [GleoNavigation](프로세스 안)으로 넘긴다.
 */
class GleoActionActivity : ComponentActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // 재생성(구성 변경)이면 이미 처리한 요청이다.
        val request = intent?.toGleoRequest(packageName)?.takeIf { savedInstanceState == null }
        if (request == null || request.function.component != GleoComponent.ACTIVITY) {
            finish()
            return
        }
        val container = (application as AppContainerOwner).container
        val sender = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) launchedFromPackage else null
        if (!GleoContract.isAllowedCaller(sender, packageName)) {
            container.logger.w("Gleo", "허용하지 않은 앱의 요청 무시")
            finish()
            return
        }
        val app = applicationContext
        // 처리·회신은 Activity 수명과 떼어 놓는다: 이 화면이 먼저 닫혀도(lifecycleScope 취소) Gleo는 회신을 받아야 한다.
        GleoScope.launch {
            val outcome = container.gleoHandler().handle(request)
            withContext(Dispatchers.Main) {
                if (outcome.routes.isNotEmpty()) {
                    GleoNavigation.request(outcome.routes)
                    runCatching {
                        app.startActivity(
                            Intent(app, MainActivity::class.java)
                                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP),
                        )
                    }.onFailure { container.logger.w("Gleo", "앱 화면 열기 실패", it) }
                }
            }
            GleoResponder.send(app, outcome.response, container.logger)
            withContext(Dispatchers.Main) { if (!isDestroyed) finish() }
        }
    }
}

/** Gleo 요청 처리용 프로세스 수명 범위. 화면·리시버 수명이 끝나도 회신까지 마친다(처리 상한 [GleoContract.HANDLE_TIMEOUT_MS]). */
internal val GleoScope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
