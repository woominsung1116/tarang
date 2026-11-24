package com.taraang.app.ui.components

import androidx.compose.ui.semantics.contentDescription
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import com.taraang.app.R
import com.taraang.app.domain.model.LevelProgress
import com.taraang.app.ui.Format
import com.taraang.app.ui.theme.Graphite
import com.taraang.app.ui.theme.OnGraphite2
import com.taraang.app.ui.theme.Orange
import com.taraang.app.ui.theme.TaraangTheme
import com.taraang.app.ui.theme.White

/** 점 지름과 점을 잇는 선 굵기. */
private val DotSize = 40.dp
private val LineWidth = 4.dp

/**
 * 4단계 점 스테퍼(A안 홈 흑연 블록 안). 흑연 면 위에만 둔다. 점수가 아니라 "어디까지 왔는지"만 보여준다.
 * 색만으로 상태를 나누지 않는다:
 * - 지난 단계: 흰 점 + 흑연 체크, 지금 단계: 흰 테두리 주황 점(주황은 도형이라 3.72:1로 충분), 아직 못 가는 단계: 속이 빈 고리.
 * - 글자: 지금·지난 단계는 흰색 굵게, 못 가는 단계는 [OnGraphite2] 보통, 고른 단계는 더 굵게 + 밑줄.
 * 아직 잠긴 단계는 이름 위에 자물쇠, 접근성 설명에 "잠김".
 * [onSelect]가 있으면 단계마다 76dp 탭이 돼 그 단계 코스를 연다(Role.Tab).
 */
@Composable
fun LevelStepper(
    progress: LevelProgress,
    modifier: Modifier = Modifier,
    selectedLevel: Int? = null,
    onSelect: ((Int) -> Unit)? = null,
) {
    val current = progress.currentLevel.coerceIn(1, LevelProgress.MAX_LEVEL)
    val description = stringResource(
        R.string.level_progress_a11y,
        current,
        Format.levelName(current),
        progress.completedCoursesAtLevel,
        progress.requiredToAdvance,
    )
    Box(modifier.semantics { contentDescription = description }) {
        // 점 사이 선: 점 가운데 높이에 칸 폭 1/8 지점부터 7/8 지점까지. 지나온 구간은 흰 선, 앞으로 갈 구간은 흐린 선.
        Canvas(Modifier.fillMaxWidth().padding(top = 8.dp).height(DotSize)) {
            val cell = size.width / LevelProgress.MAX_LEVEL
            val y = DotSize.toPx() / 2
            for (i in 0 until LevelProgress.MAX_LEVEL - 1) {
                val from = Offset(cell * i + cell / 2, y)
                val to = Offset(cell * (i + 1) + cell / 2, y)
                drawLine(if (i + 1 < current) White else OnGraphite2.copy(alpha = 0.5f), from, to, strokeWidth = LineWidth.toPx())
            }
        }
        Row(Modifier.fillMaxWidth().selectableGroup()) {
            for (level in 1..LevelProgress.MAX_LEVEL) {
                val locked = !progress.isUnlocked(level)
                val tabLabel = stringResource(if (locked) R.string.level_tab_locked_a11y else R.string.level_tab_a11y, level, Format.levelName(level))
                val tab = if (onSelect == null) {
                    Modifier
                } else {
                    Modifier
                        .clip(RoundedCornerShape(12.dp))
                        .selectable(selected = level == selectedLevel, role = Role.Tab, onClick = { onSelect(level) })
                        .defaultMinSize(minHeight = TouchTarget)
                        .semantics { contentDescription = tabLabel }
                }
                Column(Modifier.weight(1f).then(tab).padding(top = 8.dp, bottom = 8.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                    StepDot(level, current)
                    Spacer(Modifier.height(12.dp))
                    val selected = level == (selectedLevel ?: current)
                    val reached = level <= current
                    // 잠긴 단계는 이름 앞에 자물쇠를 붙인다(색만으로 알리지 않는다). 둘러보기·시연은 되므로 탭은 막지 않는다.
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        if (locked) {
                            Icon(Icons.Outlined.Lock, contentDescription = null, tint = OnGraphite2, modifier = Modifier.size(24.dp))
                            Spacer(Modifier.width(4.dp))
                        }
                        Text(
                            Format.levelName(level),
                            style = MaterialTheme.typography.labelLarge,
                            fontWeight = when {
                                selected -> FontWeight.ExtraBold
                                reached -> FontWeight.Bold
                                else -> FontWeight.Normal
                            },
                            color = if (reached || selected) White else OnGraphite2,
                            textAlign = TextAlign.Center,
                            // 색만으로 고른 단계를 알리지 않는다: 밑줄을 함께 긋는다.
                            textDecoration = if (selected && onSelect != null) TextDecoration.Underline else null,
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun StepDot(level: Int, current: Int) {
    Box(Modifier.size(DotSize), contentAlignment = Alignment.Center) {
        Canvas(Modifier.size(DotSize)) {
            val r = size.minDimension / 2
            when {
                level == current -> {
                    drawCircle(White, r)
                    drawCircle(Orange, r - 5.dp.toPx())
                }
                level < current -> drawCircle(White, r)
                else -> {
                    drawCircle(Graphite, r)
                    drawCircle(OnGraphite2, r - 2.dp.toPx(), style = Stroke(4.dp.toPx()))
                }
            }
        }
        if (level < current) Icon(Icons.Filled.Check, contentDescription = null, tint = Graphite, modifier = Modifier.size(28.dp))
    }
}

@Preview(widthDp = 700, heightDp = 200, backgroundColor = 0xFF31383F, showBackground = true)
@Composable
private fun LevelStepperPreview() {
    TaraangTheme {
        LevelStepper(LevelProgress(currentLevel = 2, completedCoursesAtLevel = 1, requiredToAdvance = 3), selectedLevel = 3, onSelect = {})
    }
}
