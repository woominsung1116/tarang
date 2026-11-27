package com.taraang.app.ui.components

import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.gestures.ScrollableState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.BlendMode
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.CompositingStrategy
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp

/**
 * 아래로 더 내릴 내용이 있을 때 스크롤 칸 아래 끝을 [height]만큼 흐리게 지운다. 기본 화면에서 글자·버튼이 칸 경계에 반쯤 잘린 채
 * 보이지 않게 하고("더 있다"는 것만 보인다), 끝까지 내리면 흐림이 사라져 마지막 줄이 온전히 보인다.
 */
fun Modifier.fadeBottomEdge(state: ScrollableState, height: Dp = BottomFadeHeight): Modifier =
    graphicsLayer(compositingStrategy = CompositingStrategy.Offscreen)
        .drawWithContent {
            drawContent()
            if (state.canScrollForward) {
                val h = height.toPx().coerceAtMost(size.height)
                drawRect(
                    Brush.verticalGradient(listOf(Color.Transparent, Color.Black), startY = size.height - h, endY = size.height),
                    blendMode = BlendMode.DstOut,
                )
            }
        }

/** 세로 스크롤 + 아래 끝 흐림. */
@Composable
fun Modifier.fadingVerticalScroll(state: ScrollState = rememberScrollState()): Modifier =
    fadeBottomEdge(state).verticalScroll(state)

val BottomFadeHeight = 72.dp
