package com.taraang.app.ui.home

import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalInspectionMode
import androidx.compose.ui.res.stringResource
import com.taraang.app.R
import com.taraang.app.ui.UiConfig
import com.taraang.app.ui.components.PrimaryButton
import com.taraang.app.ui.components.SecondaryButton
import com.taraang.app.ui.components.TaraangDialog

/** 이번 실행에서 안내를 이미 보였는지(화면 회전·홈 재진입마다 다시 묻지 않게). 프로세스가 새로 뜨면 다시 한 번. */
private object LocationAsk {
    var askedThisProcess = false
}

/**
 * 위치 권한 안내 → 요청. Pleos 위치 권한은 시스템 창에 이름이 없어("알 수 없는 작업") 먼저 왜 필요한지 우리 말로 알린다.
 * 허용하면 [onGranted](홈이 현재 위치 근처로 다시 받는다). 거절하거나 "나중에"면 그대로 목표·시연 출발지로 동작한다.
 * 권한 이름은 [UiConfig.LOCATION_PERMISSION](ui는 vehicle을 참조하지 않는다).
 */
@Composable
fun LocationPermissionGate(onGranted: () -> Unit) {
    if (LocalInspectionMode.current) return
    val context = LocalContext.current
    val granted by rememberUpdatedState(onGranted)
    val alreadyGranted = remember {
        context.checkSelfPermission(UiConfig.LOCATION_PERMISSION) == PackageManager.PERMISSION_GRANTED
    }
    var show by remember { mutableStateOf(!alreadyGranted && !LocationAsk.askedThisProcess) }
    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { ok -> if (ok) granted() }
    if (!show) return
    val close = {
        LocationAsk.askedThisProcess = true
        show = false
    }
    TaraangDialog(
        title = stringResource(R.string.location_rationale_title),
        onDismiss = close,
        body = stringResource(R.string.location_rationale_body),
        buttons = {
            SecondaryButton(stringResource(R.string.location_rationale_later), close, Modifier.weight(1f))
            PrimaryButton(
                stringResource(R.string.location_rationale_ok),
                {
                    close()
                    launcher.launch(UiConfig.LOCATION_PERMISSION)
                },
                Modifier.weight(1f),
            )
        },
    )
}

