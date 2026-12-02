package com.taraang.app.demo

import android.content.Intent
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import com.taraang.app.MainActivity
import com.taraang.app.di.AppContainerOwner
import com.taraang.app.gleo.GleoContract
import com.taraang.app.gleo.GleoNavigation
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * [DemoReplayOpener]의 진입점(adb). gleo/GleoActionActivity와 같은 방식이다: 화면 없는 투명 Activity, 보낸 쪽을 알면 Gleo·자기 자신·셸만,
 * 화면 이동 내용은 Intent가 아니라 프로세스 안([GleoNavigation])으로 MainActivity에 넘긴다. 주행은 시작하지 않는다.
 */
class DemoReplayActivity : ComponentActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val container = (application as AppContainerOwner).container
        val sender = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) launchedFromPackage else null
        val name = try {
            intent?.takeIf { savedInstanceState == null && it.action == "$packageName.${DemoReplayOpener.ACTION_SUFFIX}" }
                ?.getStringExtra(DemoReplayOpener.EXTRA_REPLAY)
        } catch (e: RuntimeException) {
            // 다른 앱이 넣은 알 수 없는 Parcelable 등
            null
        }
        if (name == null || !GleoContract.isAllowedCaller(sender, packageName)) {
            finish()
            return
        }
        val app = applicationContext
        scope.launch {
            val routes = DemoReplayOpener(container.driveController, container.courseRepository, container.logger).routes(name)
            withContext(Dispatchers.Main) {
                if (routes != null) {
                    GleoNavigation.request(routes)
                    runCatching {
                        app.startActivity(
                            Intent(app, MainActivity::class.java)
                                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP),
                        )
                    }.onFailure { container.logger.w("DemoReplay", "앱 화면 열기 실패", it) }
                } else {
                    container.logger.w("DemoReplay", "모르는 시연 로그이거나 주행 중이라 열지 않음")
                }
                if (!isDestroyed) finish()
            }
        }
    }

    private companion object {
        /** Activity가 먼저 닫혀도 화면 이동까지 마친다. */
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    }
}
