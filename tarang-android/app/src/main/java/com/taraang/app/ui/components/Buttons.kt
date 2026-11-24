package com.taraang.app.ui.components

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.taraang.app.ui.theme.Divider
import com.taraang.app.ui.theme.Graphite
import com.taraang.app.ui.theme.Graphite2
import com.taraang.app.ui.theme.MutedIcon
import com.taraang.app.ui.theme.Orange
import com.taraang.app.ui.theme.TaraangDisplay
import com.taraang.app.ui.theme.TaraangTheme
import com.taraang.app.ui.theme.White

/** 차량 화면 최소 터치 높이. ARCHITECTURE.md 8장. */
val TouchTarget = 76.dp

/** 버튼 글자 좌우 안쪽 여백. 글자 버튼을 내용 끝선에 맞출 때 빼는 값이다([ScreenScaffold]). */
internal val ButtonHorizontalPadding = 24.dp

/**
 * 버튼 크기. [Regular]는 76dp·24sp(목록 안·대화상자), [Large]는 104dp·34sp(화면의 주 행동 자리: 시작·종료·다음 연습·저장).
 */
enum class ButtonSize(val minHeight: Dp, val iconSize: Dp) { Regular(TouchTarget, 32.dp), Large(104.dp, 40.dp) }

private val ButtonShape = RoundedCornerShape(16.dp)

private fun padding(size: ButtonSize) = PaddingValues(horizontal = ButtonHorizontalPadding, vertical = if (size == ButtonSize.Large) 16.dp else 12.dp)

/**
 * 주 행동. 주황 면 + 흰 굵은 글자(3.19:1이라 굵은 24sp 이상만, ButtonContent가 굵게 그린다). 화면당 하나.
 */
@Composable
fun PrimaryButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    icon: ImageVector? = null,
    enabled: Boolean = true,
    loading: Boolean = false,
    size: ButtonSize = ButtonSize.Regular,
) {
    // 로딩 중에도 주황 면을 유지해 흰 굵은 글자·스피너가 읽히게 한다(Divider 면 위 흰 글자는 1.26:1).
    // 진짜 비활성만 Divider 면 + Graphite2 글자(5.02:1).
    val active = enabled && !loading
    Button(
        onClick = onClick,
        enabled = active,
        modifier = modifier.defaultMinSize(minHeight = size.minHeight),
        shape = ButtonShape,
        contentPadding = padding(size),
        colors = ButtonDefaults.buttonColors(
            containerColor = Orange,
            contentColor = White,
            disabledContainerColor = if (loading) Orange else Divider,
            disabledContentColor = if (loading) White else Graphite2,
        ),
    ) {
        ButtonContent(text, icon, loading, if (active || loading) White else Graphite2, size)
    }
}

/**
 * 보조 행동. 흰 면 + 흑연 2dp 외곽선 + 흑연 굵은 글자(11.88:1). 주행 종료·시연 모드·궤적 재생·기록 삭제.
 * 비활성은 외곽선을 Divider로, 글자·아이콘을 MutedIcon(흰 위 3.38:1, 굵은 24sp 큰 글자 기준 3:1)으로 흐린다.
 */
@Composable
fun SecondaryButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    icon: ImageVector? = null,
    enabled: Boolean = true,
    loading: Boolean = false,
    size: ButtonSize = ButtonSize.Regular,
    /** 외곽선 굵기. 주행 화면의 "주행 종료"처럼 멀리서 봐야 하는 버튼만 굵게. */
    borderWidth: Dp = 2.dp,
) {
    val active = enabled && !loading
    OutlinedButton(
        onClick = onClick,
        enabled = active,
        modifier = modifier.defaultMinSize(minHeight = size.minHeight),
        shape = ButtonShape,
        contentPadding = padding(size),
        border = BorderStroke(borderWidth, if (active || loading) Graphite else Divider),
        colors = ButtonDefaults.outlinedButtonColors(
            containerColor = White,
            contentColor = Graphite,
            disabledContainerColor = White,
            disabledContentColor = if (loading) Graphite else MutedIcon,
        ),
    ) {
        ButtonContent(text, icon, loading, if (active || loading) Graphite else MutedIcon, size)
    }
}

/** 면도 선도 없는 글자 버튼(머리줄 "부산대 시연값 채우기", 대화상자 취소). */
@Composable
fun QuietButton(text: String, onClick: () -> Unit, modifier: Modifier = Modifier, icon: ImageVector? = null) {
    TextButton(
        onClick = onClick,
        modifier = modifier.defaultMinSize(minHeight = TouchTarget),
        contentPadding = padding(ButtonSize.Regular),
        colors = ButtonDefaults.textButtonColors(contentColor = Graphite),
    ) {
        ButtonContent(text, icon, false, Graphite, ButtonSize.Regular)
    }
}

@Composable
private fun ButtonContent(text: String, icon: ImageVector?, loading: Boolean, color: Color, size: ButtonSize) {
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.Center) {
        if (loading) {
            CircularProgressIndicator(modifier = Modifier.size(size.iconSize - 4.dp), color = color, strokeWidth = 3.dp)
            Spacer(Modifier.width(12.dp))
        } else if (icon != null) {
            Icon(icon, contentDescription = null, tint = color, modifier = Modifier.size(size.iconSize))
            Spacer(Modifier.width(12.dp))
        }
        // 주황 버튼의 흰 글자가 큰 글자 대비 기준을 맞추도록 굵게 고정한다.
        Text(
            text,
            style = if (size == ButtonSize.Large) TaraangDisplay.Button else MaterialTheme.typography.labelLarge,
            fontWeight = FontWeight.Bold,
            color = color,
            maxLines = 2,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

/** 76dp 원형 아이콘 버튼(뒤로가기 등). */
@Composable
fun LargeIconButton(icon: ImageVector, contentDescription: String, onClick: () -> Unit, modifier: Modifier = Modifier) {
    IconButton(onClick = onClick, modifier = modifier.size(TouchTarget)) {
        Icon(icon, contentDescription = contentDescription, tint = Graphite, modifier = Modifier.size(40.dp))
    }
}

@Preview(widthDp = 900, heightDp = 300)
@Composable
private fun ButtonsPreview() {
    TaraangTheme {
        Row(Modifier.padding(24.dp), horizontalArrangement = Arrangement.spacedBy(16.dp)) {
            PrimaryButton("내비로 코스 시작", {}, size = ButtonSize.Large)
            SecondaryButton("시연 모드로 주행", {}, size = ButtonSize.Large)
            SecondaryButton("궤적 재생", {}, icon = Icons.Filled.PlayArrow, enabled = false)
        }
    }
}
