package com.taraang.app.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Flag
import androidx.compose.material.icons.filled.LocalParking
import androidx.compose.material.icons.filled.Merge
import androidx.compose.material.icons.filled.Navigation
import androidx.compose.material.icons.filled.RoundaboutRight
import androidx.compose.material.icons.filled.School
import androidx.compose.material.icons.filled.Straight
import androidx.compose.material.icons.filled.TurnLeft
import androidx.compose.material.icons.filled.TurnRight
import androidx.compose.material.icons.filled.UTurnLeft
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import com.taraang.app.R
import com.taraang.app.domain.model.Skill
import com.taraang.app.domain.signal.TurnKind
import com.taraang.app.ui.ManeuverLabel
import com.taraang.app.ui.theme.Graphite
import com.taraang.app.ui.theme.Graphite2
import com.taraang.app.ui.theme.LightGray
import com.taraang.app.ui.theme.TaraangDisplay
import com.taraang.app.ui.theme.TaraangTheme
import com.taraang.app.ui.theme.tabular

/** 회전 안내 아이콘과 읽을 이름. 주행 화면(내비가 주는 다음 회전)이 쓴다. 대기 중이면 null을 넘긴다. */
@Composable
fun turnVisual(kind: TurnKind?): Pair<ImageVector, String> = when (kind) {
    TurnKind.LEFT -> Icons.Filled.TurnLeft to stringResource(R.string.turn_left)
    TurnKind.RIGHT -> Icons.Filled.TurnRight to stringResource(R.string.turn_right)
    TurnKind.UTURN -> Icons.Filled.UTurnLeft to stringResource(R.string.turn_uturn)
    TurnKind.STRAIGHT -> Icons.Filled.Straight to stringResource(R.string.turn_straight)
    TurnKind.ROUNDABOUT -> Icons.Filled.RoundaboutRight to stringResource(R.string.turn_roundabout)
    TurnKind.ARRIVE -> Icons.Filled.Flag to stringResource(R.string.turn_arrive)
    TurnKind.OTHER, null -> Icons.Filled.Navigation to stringResource(R.string.drive_turn_waiting)
}

/** 코스의 회전 지점(기술) 아이콘. 회전은 주행 화면과 같은 화살표를 쓴다. 이름은 옆 글자가 말하므로 장식. */
fun skillIcon(skill: Skill): ImageVector = when (skill) {
    Skill.RIGHT_TURN -> Icons.Filled.TurnRight
    Skill.LEFT_TURN_SIGNALIZED, Skill.LEFT_TURN_UNKNOWN -> Icons.Filled.TurnLeft
    Skill.U_TURN -> Icons.Filled.UTurnLeft
    Skill.ROUNDABOUT -> Icons.Filled.RoundaboutRight
    Skill.MERGE -> Icons.Filled.Merge
    Skill.SCHOOL_ZONE -> Icons.Filled.School
    Skill.UNDERGROUND_PARKING -> Icons.Filled.LocalParking
}

/** 회전 지점 번호 칸: 연회색 둥근 사각 + 굵은 번호(A안 코스 상세). */
@Composable
fun ManeuverNumber(number: Int, modifier: Modifier = Modifier) {
    Box(
        modifier
            .size(64.dp)
            .clip(RoundedCornerShape(12.dp))
            .background(LightGray),
        contentAlignment = Alignment.Center,
    ) {
        Text("$number", style = MaterialTheme.typography.headlineMedium.tabular, color = Graphite)
    }
}

/**
 * 회전 지점 이름: 동작("좌회전")을 굵게 크게 먼저, 꼬리표("신호 미확인")는 작은 배지, 아래 줄에 도로명 보조 글자.
 * 코스 상세·목표 화면의 회전 지점 행이 쓴다. 복기 구간 표는 같은 [com.taraang.app.ui.ManeuverLabel]을 표 열로 나눠 그린다. 조립은 [com.taraang.app.ui.Format.maneuverLabel] 한 곳.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun ManeuverName(label: ManeuverLabel, modifier: Modifier = Modifier) {
    Column(modifier, verticalArrangement = Arrangement.spacedBy(4.dp)) {
        MetaFlowRow {
            Text(
                label.action,
                style = TaraangDisplay.RowTitle,
                color = Graphite,
                modifier = Modifier.align(Alignment.CenterVertically),
            )
            if (label.tag != null) Badge(label.tag, Modifier.align(Alignment.CenterVertically))
        }
        Text(
            label.street,
            style = TaraangDisplay.RowSub.tabular,
            color = Graphite2,
            maxLines = 2,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

/**
 * 코스 상세의 회전 지점 행(A안): 번호 칸 → 회전 화살표 → 동작·도로명 → 오른쪽 거리 굵게(+ 신호 정보 근거는 그 아래 조용히).
 */
@Composable
fun ManeuverStepRow(
    label: ManeuverLabel,
    skill: Skill,
    distance: String,
    note: String?,
    modifier: Modifier = Modifier,
    onClick: (() -> Unit)? = null,
    onClickLabel: String? = null,
) {
    LineRow(modifier, onClick = onClick, onClickLabel = onClickLabel, verticalPadding = 16.dp) {
        ManeuverNumber(label.number)
        Spacer(Modifier.width(24.dp))
        Icon(skillIcon(skill), contentDescription = null, tint = Graphite, modifier = Modifier.size(64.dp))
        Spacer(Modifier.width(24.dp))
        ManeuverName(label, Modifier.weight(1f))
        Spacer(Modifier.width(16.dp))
        Column(horizontalAlignment = Alignment.End) {
            Text(distance, style = TaraangDisplay.RowName.tabular, color = Graphite, textAlign = TextAlign.End)
            if (note != null) Text(note, style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.Normal, color = Graphite2, modifier = Modifier.padding(top = 4.dp))
        }
    }
}

@Preview(widthDp = 900, heightDp = 200, showBackground = true)
@Composable
private fun ManeuverStepRowPreview() {
    TaraangTheme {
        ManeuverStepRow(ManeuverLabel(2, "좌회전", "신호 미확인", "부산대학로64번길"), Skill.LEFT_TURN_UNKNOWN, "290m", "정보 없음")
    }
}
