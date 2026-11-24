package com.taraang.app.ui.components

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.FlowRowScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.ChevronRight
import androidx.compose.material.icons.filled.Info
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.taraang.app.R
import com.taraang.app.domain.model.Course
import com.taraang.app.domain.model.CourseSource
import com.taraang.app.ui.UiConfig
import com.taraang.app.ui.theme.Divider
import com.taraang.app.ui.theme.Graphite
import com.taraang.app.ui.theme.Graphite2
import com.taraang.app.ui.theme.LightGray
import com.taraang.app.ui.theme.OrangeSoft
import com.taraang.app.ui.theme.OrangeText
import com.taraang.app.ui.theme.TaraangDisplay
import com.taraang.app.ui.theme.White
import com.taraang.app.ui.theme.koreanPhrase

/** 넓은 화면 좌우 여백. */
val ScreenGutter = 40.dp

/** 좁은 화면 좌우 여백. */
val NarrowGutter = 24.dp

/** 뒤로가기 아이콘(40dp)이 76dp 터치 영역 안에서 띄워지는 폭. 아이콘 자체를 여백선에 맞추려고 뺀다. */
private val BackIconInset = (TouchTarget - 40.dp) / 2

/** 머리줄의 뒤로가기와 제목 사이 세로 선 양쪽 간격. */
private val TitleRuleGap = 16.dp


/**
 * 주차 중 화면의 공통 틀: 흰 배경, 큰 뒤로가기 → 가는 세로 선 → 굵은 큰 제목(A안 목업의 코스 상세 머리줄).
 * [actions]는 글자 버튼(QuietButton) 기준으로 글자 끝을 내용 끝선에 맞춘다: 넓은 화면은 [ScreenGutter], 좁은 화면은 [NarrowGutter].
 */
@Composable
fun ScreenScaffold(
    title: String,
    onBack: (() -> Unit)?,
    modifier: Modifier = Modifier,
    actions: @Composable RowScope.() -> Unit = {},
    content: @Composable ColumnScope.() -> Unit,
) {
    Column(
        modifier
            .fillMaxSize()
            .background(White)
            .windowInsetsPadding(WindowInsets.safeDrawing),
    ) {
        BoxWithConstraints(Modifier.fillMaxWidth()) {
            val wide = maxWidth >= UiConfig.WideLayoutMinWidth
            val endGutter = if (wide) ScreenGutter else NarrowGutter
            Row(
                Modifier
                    .fillMaxWidth()
                    .padding(
                        start = if (onBack != null) ScreenGutter - BackIconInset else ScreenGutter,
                        end = endGutter - ButtonHorizontalPadding,
                        top = 16.dp,
                        bottom = 16.dp,
                    ),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                if (onBack != null) {
                    LargeIconButton(Icons.AutoMirrored.Filled.ArrowBack, stringResource(R.string.action_back), onBack)
                    Spacer(Modifier.width(TitleRuleGap))
                    Box(Modifier.width(1.dp).height(48.dp).background(Divider))
                    Spacer(Modifier.width(TitleRuleGap))
                }
                Text(
                    title,
                    style = TaraangDisplay.ScreenTitle,
                    color = Graphite,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f),
                )
                actions()
            }
        }
        content()
    }
}

/**
 * 흑연 블록: 화면의 핵심 한 덩어리(홈 단계, 코스 상세 거리·회전 띠, 복기 첫 지표, 지난 주행 요약). 화면당 하나.
 * 흑연 #31383F 면 위 글자는 흰색(11.88:1)과 [OnGraphite2](7.5:1)만, 주황은 도형·아이콘(3.72:1)에만 쓴다.
 */
@Composable
fun GraphiteBlock(
    modifier: Modifier = Modifier,
    contentPadding: PaddingValues = PaddingValues(32.dp),
    content: @Composable ColumnScope.() -> Unit,
) {
    Column(
        modifier
            .clip(RoundedCornerShape(20.dp))
            .background(Graphite)
            .padding(contentPadding),
        content = content,
    )
}

/** 브랜드 머리: 엠블럼 + "타랑" 워드마크 가로 로크업(공식 벡터, BRAND.md). 흰 바탕 전용, 글꼴로 다시 쓰지 않는다. */
@Composable
fun BrandLockup(modifier: Modifier = Modifier, height: Dp = 104.dp) {
    Image(
        painterResource(R.drawable.taraang_splash_lockup),
        contentDescription = stringResource(R.string.app_name),
        modifier = modifier.height(height),
    )
}

/** 표·지표 칸 사이의 가는 세로 선. */
@Composable
fun VerticalRule(modifier: Modifier = Modifier) {
    Box(modifier.width(1.dp).background(Divider))
}

@Composable
fun SectionHeader(title: String, modifier: Modifier = Modifier, trailing: @Composable (() -> Unit)? = null) {
    Row(
        modifier
            .fillMaxWidth()
            .padding(top = 8.dp, bottom = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween,
    ) {
        Text(title, style = TaraangDisplay.RowName, color = Graphite, modifier = Modifier.weight(1f, fill = false))
        trailing?.invoke()
    }
}

/**
 * 코스 경고 등 "출발 전 확인할 것" 메모. 면 없이 주황 아이콘 + 글자 한 블록.
 * 빨강이 아닌 주황 톤으로, 겁주지 않는 문장으로 쓴다. 빨강은 차량 경고 전용이다.
 */
@Composable
fun NoteBox(
    lines: List<String>,
    modifier: Modifier = Modifier,
    title: String? = null,
    icon: ImageVector = Icons.Filled.Info,
) {
    if (lines.isEmpty()) return
    Row(modifier.fillMaxWidth()) {
        // 32dp 아이콘은 첫 줄(줄 높이 32~34sp)과 높이가 같아 위쪽을 맞추면 가운데가 맞는다.
        Icon(icon, contentDescription = null, tint = OrangeText, modifier = Modifier.size(32.dp))
        Spacer(Modifier.width(12.dp))
        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            if (title != null) Text(title, style = MaterialTheme.typography.titleSmall.koreanPhrase, color = Graphite)
            lines.forEach { Text(it, style = MaterialTheme.typography.bodyMedium.koreanPhrase, color = Graphite) }
        }
    }
}

/**
 * 작은 라벨(예: "저장된 코스"). 흰 배경 위에 두는 LightGray 면 알약, 테두리 없음.
 * 대비: Graphite2/LightGray 5.71:1. 강조는 OrangeSoft 면 + OrangeText(4.57:1).
 * 주황 면 위에는 두지 않는다(흰 글자 3.19:1은 굵은 큰 글자만 허용).
 * 한 줄을 강제하지 않는다: 자리가 모자라면 글자가 잘리는 대신 어절 단위로 줄을 바꾼다. 줄 배치는 [MetaFlowRow]가 맡는다.
 */
@Composable
fun Badge(text: String, modifier: Modifier = Modifier, emphasized: Boolean = false) {
    Box(
        modifier
            .clip(RoundedCornerShape(8.dp))
            .background(if (emphasized) OrangeSoft else LightGray)
            .padding(horizontal = 12.dp, vertical = 4.dp),
    ) {
        Text(
            text,
            style = MaterialTheme.typography.labelMedium.koreanPhrase,
            color = if (emphasized) OrangeText else Graphite2,
        )
    }
}

/**
 * 메타 글자·배지·버튼을 한 줄에 늘어놓되, 폭이 모자라면 다음 줄로 넘긴다(배지가 화면 끝에서 잘리지 않게).
 * 줄 안에서 세로 가운데에 맞출 항목은 `Modifier.align(Alignment.CenterVertically)`를 붙인다.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun MetaFlowRow(
    modifier: Modifier = Modifier,
    horizontalSpacing: Dp = 12.dp,
    content: @Composable FlowRowScope.() -> Unit,
) {
    FlowRow(
        modifier,
        horizontalArrangement = Arrangement.spacedBy(horizontalSpacing),
        verticalArrangement = Arrangement.spacedBy(8.dp),
        content = content,
    )
}

/**
 * 목록의 한 행. 면 없이 아래쪽 1dp 가는 선으로 나눈다. 좌우 여백 없이 열 폭을 다 쓰고, 최소 높이는 [TouchTarget].
 * [onClick]이 있으면 행 전체가 탭 대상이고, 접근성 서비스에는 버튼으로 읽힌다.
 */
@Composable
fun LineRow(
    modifier: Modifier = Modifier,
    onClick: (() -> Unit)? = null,
    onClickLabel: String? = null,
    verticalPadding: Dp = 16.dp,
    verticalAlignment: Alignment.Vertical = Alignment.CenterVertically,
    content: @Composable RowScope.() -> Unit,
) {
    Row(
        modifier
            .fillMaxWidth()
            .defaultMinSize(minHeight = TouchTarget)
            .then(if (onClick != null) Modifier.clickable(onClickLabel = onClickLabel, role = Role.Button, onClick = onClick) else Modifier)
            .drawBehind {
                val stroke = 1.dp.toPx()
                drawRect(Divider, topLeft = Offset(0f, size.height - stroke), size = Size(size.width, stroke))
            }
            .padding(vertical = verticalPadding),
        verticalAlignment = verticalAlignment,
        content = content,
    )
}

/** 메뉴 행(A안): 큰 외곽선 아이콘 + 굵은 큰 제목(+ 보조 줄) + 오른쪽 chevron, 가는 선 구분. 행 전체가 탭 대상. */
@Composable
fun NavRow(
    icon: ImageVector,
    title: String,
    modifier: Modifier = Modifier,
    subtitle: List<String> = emptyList(),
    onClick: () -> Unit,
) {
    // 보조 줄이 여러 줄이어도 아이콘은 제목 줄에 붙이고(위 정렬), chevron만 행 가운데에 둔다.
    LineRow(modifier, onClick = onClick, verticalPadding = 36.dp, verticalAlignment = Alignment.Top) {
        Icon(icon, contentDescription = null, tint = Graphite, modifier = Modifier.size(56.dp))
        Spacer(Modifier.width(24.dp))
        Column(Modifier.weight(1f).padding(top = 3.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(title, style = TaraangDisplay.RowTitle, color = Graphite, maxLines = 1, overflow = TextOverflow.Ellipsis)
            subtitle.forEach { Text(it, style = MaterialTheme.typography.bodyMedium.koreanPhrase, color = Graphite2) }
        }
        Spacer(Modifier.width(16.dp))
        RowChevron(Modifier.align(Alignment.CenterVertically))
    }
}

/** 탭할 수 있는 행의 오른쪽 끝 표시. 장식이라 읽지 않는다. */
@Composable
fun RowChevron(modifier: Modifier = Modifier) {
    Icon(Icons.Filled.ChevronRight, contentDescription = null, tint = Graphite, modifier = modifier.size(48.dp))
}

/** 코스 출처 배지 글자: 서버 코스는 없음, 이 근처 캐시·번들은 "저장된 코스", 먼 곳 시연 번들은 "시연 코스(부산대)". */
@Composable
fun courseSourceLabel(source: CourseSource): String? = when (source) {
    CourseSource.SERVER -> null
    CourseSource.CACHE, CourseSource.BUNDLED -> stringResource(R.string.course_source_saved)
    CourseSource.DEMO_FAR -> stringResource(R.string.course_source_demo_far)
}

/**
 * 지도 바로 아래 데이터 출처 줄(조용한 Graphite2 작은 글씨). 서버가 준 출처 표기([Course.attributions], 서버 문구 그대로,
 * 맨 끝은 OSM)를 " · "로 이어 한두 줄에 담는다. 출처를 따로 주지 않던 옛 형식 코스는 앱 기본 문구.
 * 이 줄이 OSM 표기를 포함하므로 같은 화면의 지도는 `CourseMap(showAttribution = false)`로 둔다.
 */
@Composable
fun CourseCredit(course: Course, modifier: Modifier = Modifier) {
    val line = course.attributions.map { it.trim() }.filter { it.isNotEmpty() }.distinct().joinToString(" · ")
        .ifEmpty { stringResource(R.string.course_data_credit) }
    Text(
        line,
        style = MaterialTheme.typography.labelSmall.koreanPhrase,
        color = Graphite2,
        maxLines = 3,
        overflow = TextOverflow.Ellipsis,
        modifier = modifier.padding(top = 8.dp),
    )
}
