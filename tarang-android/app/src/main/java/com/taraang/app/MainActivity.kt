package com.taraang.app

import android.graphics.Color
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.core.splashscreen.SplashScreen.Companion.installSplashScreen
import com.taraang.app.gleo.GleoNavigation
import com.taraang.app.ui.navigation.TaraangNavHost
import com.taraang.app.ui.theme.TaraangTheme

/** 단일 Activity. 화면 켜짐 유지는 주행 화면(DriveScreen)만 켠다. */
class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        installSplashScreen()
        super.onCreate(savedInstanceState)
        // 현재 위치 권한은 홈 화면이 안내 → 요청한다(ui/home/LocationPermissionGate: 시스템 창에 권한 이름이 없어 먼저 우리 말로 알린다).
        // 라이트 전용 테마: 시스템 바 아이콘을 항상 어둡게.
        enableEdgeToEdge(
            statusBarStyle = SystemBarStyle.light(Color.TRANSPARENT, Color.TRANSPARENT),
            navigationBarStyle = SystemBarStyle.light(Color.TRANSPARENT, Color.TRANSPARENT),
        )
        setContent {
            TaraangTheme {
                // Gleo 음성 명령의 화면 이동(gleo/GleoActionActivity가 프로세스 안으로 넘긴다).
                val external by GleoNavigation.pending.collectAsState()
                TaraangNavHost(external = external, onExternalHandled = GleoNavigation::consume)
            }
        }
    }
}
