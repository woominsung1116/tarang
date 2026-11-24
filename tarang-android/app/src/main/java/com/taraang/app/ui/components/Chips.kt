package com.taraang.app.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Check
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import com.taraang.app.domain.model.Skill
import com.taraang.app.ui.Format
import com.taraang.app.ui.theme.Graphite
import com.taraang.app.ui.theme.Graphite2
import com.taraang.app.ui.theme.LightGray
import com.taraang.app.ui.theme.Orange
import com.taraang.app.ui.theme.TaraangDisplay
import com.taraang.app.ui.theme.TaraangTheme
import com.taraang.app.ui.theme.White
import com.taraang.app.ui.theme.tabular

/** 운전 기술을 칩 대신 한 줄 메타 텍스트로: "우회전 3곳 · 좌회전(신호 미확인) 1곳". 기술이 없으면 아무것도 그리지 않는다. */
@Composable
fun SkillLine(
    skills: Map<Skill, Int>,
    modifier: Modifier = Modifier,
    style: TextStyle = MaterialTheme.typography.bodyMedium,
    color: Color = Graphite2,
) {
    val line = Format.skillLine(skills)
    if (line.isEmpty()) return
    Text(line, modifier = modifier, style = style.tabular, color = color)
}

/**
 * 칸 선택(A안 복기 느낌 3칸). 같은 폭의 칸을 나란히 두고, 고른 칸은 주황 면 + 흰 체크 + 흰 굵은 30sp
 * (주황 위 흰 글자 3.19:1이라 굵은 24sp 이상만), 나머지는 연회색 면 + 흑연 굵은 글자. 색만으로 알리지 않게 체크를 붙인다.
 * 칸마다 높이 76dp 이상, `selectable` + [Role.RadioButton]이라 접근성 서비스가 "선택됨"을 읽는다.
 * 전체 폭은 호출하는 쪽이 정한다(행마다 같은 폭을 주면 위아래 칸이 줄을 맞춘다).
 */
@Composable
fun <T> SegmentedChoice(
    options: List<T>,
    selected: T?,
    label: @Composable (T) -> String,
    onSelect: (T) -> Unit,
    modifier: Modifier = Modifier,
) {
    val shape = RoundedCornerShape(12.dp)
    Row(modifier.selectableGroup(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        options.forEach { option ->
            val isSelected = option == selected
            Row(
                Modifier
                    .weight(1f)
                    .defaultMinSize(minHeight = 80.dp)
                    .clip(shape)
                    .background(if (isSelected) Orange else LightGray)
                    .selectable(selected = isSelected, role = Role.RadioButton, onClick = { onSelect(option) })
                    .padding(horizontal = 8.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.Center,
            ) {
                if (isSelected) {
                    Icon(Icons.Filled.Check, contentDescription = null, tint = White, modifier = Modifier.size(28.dp))
                    Spacer(Modifier.width(4.dp))
                }
                Text(
                    label(option),
                    style = TaraangDisplay.Choice,
                    color = if (isSelected) White else Graphite,
                    maxLines = 1,
                )
            }
        }
    }
}

@Preview(widthDp = 640, heightDp = 120, showBackground = true)
@Composable
private fun SegmentedChoicePreview() {
    TaraangTheme {
        SegmentedChoice(listOf("괜찮았음", "긴장됨", "실수함"), "괜찮았음", label = { it }, onSelect = {}, modifier = Modifier.padding(16.dp))
    }
}
