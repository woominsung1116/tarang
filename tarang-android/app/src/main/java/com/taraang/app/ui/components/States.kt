package com.taraang.app.ui.components

import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.outlined.CloudOff
import androidx.compose.material.icons.outlined.Route
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.State
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import com.taraang.app.R
import com.taraang.app.ui.theme.Divider
import com.taraang.app.ui.theme.Graphite
import com.taraang.app.ui.theme.Graphite2
import com.taraang.app.ui.theme.LightGray
import com.taraang.app.ui.theme.MutedIcon
import com.taraang.app.ui.theme.TaraangDisplay
import com.taraang.app.ui.theme.White
import com.taraang.app.ui.theme.koreanPhrase

/** 로딩 자리표시: 회색 블록이 천천히 깜빡인다. */
@Composable
fun SkeletonBlock(height: Dp, modifier: Modifier = Modifier) {
    val alpha by skeletonAlpha()
    Box(
        modifier
            .fillMaxWidth()
            .height(height)
            .alpha(alpha)
            .clip(RoundedCornerShape(16.dp))
            .background(LightGray),
    )
}

/** 목록 로딩 자리표시: 실제 행처럼 제목·보조 줄 막대 두 개와 가는 선. */
@Composable
fun SkeletonList(count: Int = 3, modifier: Modifier = Modifier) {
    val alpha by skeletonAlpha()
    Column(modifier.alpha(alpha)) {
        repeat(count) {
            LineRow(verticalPadding = 24.dp) {
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    SkeletonBar(0.6f, 28.dp)
                    SkeletonBar(0.35f, 24.dp)
                }
            }
        }
    }
}

@Composable
private fun SkeletonBar(widthFraction: Float, height: Dp) {
    Box(
        Modifier
            .fillMaxWidth(widthFraction)
            .height(height)
            .clip(RoundedCornerShape(8.dp))
            .background(LightGray),
    )
}

@Composable
private fun skeletonAlpha(): State<Float> =
    rememberInfiniteTransition(label = "skeleton").animateFloat(
        initialValue = 0.5f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(tween(900), RepeatMode.Reverse),
        label = "skeletonAlpha",
    )

/** 빈 상태·오류: 면 없이 왼쪽 정렬. 아이콘 → 제목 → 설명 → 행동. */
@Composable
private fun MessageState(
    icon: ImageVector,
    title: String,
    body: String?,
    modifier: Modifier,
    action: @Composable (() -> Unit)?,
) {
    Column(
        modifier
            .fillMaxWidth()
            .padding(vertical = 32.dp),
    ) {
        Icon(icon, contentDescription = null, tint = MutedIcon, modifier = Modifier.size(72.dp))
        Spacer(Modifier.height(24.dp))
        Text(title, style = TaraangDisplay.RowTitle.koreanPhrase, color = Graphite, modifier = Modifier.widthIn(max = 720.dp))
        if (body != null) {
            Spacer(Modifier.height(12.dp))
            Text(
                body,
                style = MaterialTheme.typography.bodyLarge.koreanPhrase,
                color = Graphite2,
                modifier = Modifier.widthIn(max = 640.dp),
            )
        }
        if (action != null) {
            Spacer(Modifier.height(32.dp))
            action()
        }
    }
}

/** 오류 문구는 반드시 AppError.userMessage()에서 온 것을 넘긴다. */
@Composable
fun ErrorState(message: String, onRetry: (() -> Unit)?, modifier: Modifier = Modifier) {
    MessageState(
        icon = Icons.Outlined.CloudOff,
        title = message,
        body = null,
        modifier = modifier,
        action = onRetry?.let { retry ->
            { SecondaryButton(stringResource(R.string.action_retry), retry, icon = Icons.Filled.Refresh) }
        },
    )
}

@Composable
fun EmptyState(
    title: String,
    modifier: Modifier = Modifier,
    body: String? = null,
    icon: ImageVector = Icons.Outlined.Route,
    action: @Composable (() -> Unit)? = null,
) {
    MessageState(icon, title, body, modifier, action)
}

/**
 * 대화상자 틀(A안 문법): 흰 면, 굵은 큰 제목, 본문 한두 줄, 아래 버튼 줄(보조 외곽선 + 주 행동 주황, 76dp 이상).
 * 차량 화면에서 손이 닿기 쉽게 기본 대화상자보다 넓게(최대 760dp) 연다.
 */
@Composable
fun TaraangDialog(
    title: String,
    onDismiss: () -> Unit,
    body: String? = null,
    buttons: (@Composable RowScope.() -> Unit)? = null,
    content: (@Composable ColumnScope.() -> Unit)? = null,
) {
    Dialog(onDismissRequest = onDismiss, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Column(
            Modifier
                .padding(horizontal = 48.dp)
                .widthIn(max = 760.dp)
                .fillMaxWidth()
                .clip(RoundedCornerShape(24.dp))
                .background(White)
                .padding(40.dp),
        ) {
            Text(title, style = TaraangDisplay.RowTitle.koreanPhrase, color = Graphite, modifier = Modifier.semantics { heading() })
            if (body != null) {
                Spacer(Modifier.height(12.dp))
                Text(body, style = MaterialTheme.typography.bodyLarge.koreanPhrase, color = Graphite2)
            }
            if (content != null) {
                Spacer(Modifier.height(16.dp))
                content()
            }
            if (buttons != null) {
                Spacer(Modifier.height(32.dp))
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(16.dp), content = buttons)
            }
        }
    }
}

/**
 * 확인 창. [destructive]면 되돌릴 수 없는 동작(기록 삭제·주행 종료·입력 버리기)이라 머무는 쪽([dismissText])을
 * 주황 주 버튼으로, 확인 쪽을 외곽선 버튼으로 둔다(가장 눈에 띄는 버튼이 파괴적 동작이 되지 않게).
 */
@Composable
fun ConfirmDialog(
    title: String,
    body: String,
    confirmText: String,
    dismissText: String,
    onConfirm: () -> Unit,
    onDismiss: () -> Unit,
    destructive: Boolean = false,
) {
    TaraangDialog(
        title,
        onDismiss,
        body = body,
        buttons = {
            if (destructive) {
                SecondaryButton(confirmText, onConfirm, Modifier.weight(1f))
                PrimaryButton(dismissText, onDismiss, Modifier.weight(1f))
            } else {
                SecondaryButton(dismissText, onDismiss, Modifier.weight(1f))
                PrimaryButton(confirmText, onConfirm, Modifier.weight(1f))
            }
        },
    )
}

/** 가는 구분선. */
@Composable
fun Hairline(modifier: Modifier = Modifier) {
    Box(
        modifier
            .fillMaxWidth()
            .height(1.dp)
            .background(Divider),
    )
}
