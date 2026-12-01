package com.taraang.app.ui.drive

import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.ArrowForward
import androidx.compose.material.icons.filled.Block
import androidx.compose.material.icons.filled.StopCircle
import androidx.compose.material.icons.filled.SwapHoriz
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material.icons.outlined.StopCircle
import androidx.compose.material.icons.outlined.WarningAmber
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.material.icons.outlined.VolumeOff
import com.taraang.app.ui.map.DriveMap
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.taraang.app.R
import com.taraang.app.domain.signal.TurnKind
import com.taraang.app.domain.signal.TurnSignalState
import com.taraang.app.ui.Format
import com.taraang.app.ui.UiConfig
import com.taraang.app.ui.components.ButtonSize
import com.taraang.app.ui.components.ConfirmDialog
import com.taraang.app.ui.components.EmptyState
import com.taraang.app.ui.components.Hairline
import com.taraang.app.ui.components.MetaFlowRow
import com.taraang.app.ui.components.NarrowGutter
import com.taraang.app.ui.components.PrimaryButton
import com.taraang.app.ui.components.ScreenGutter
import com.taraang.app.ui.components.SecondaryButton
import com.taraang.app.ui.components.VerticalRule
import com.taraang.app.ui.components.turnVisual
import com.taraang.app.ui.containerViewModel
import com.taraang.app.ui.theme.Graphite
import com.taraang.app.ui.theme.Graphite2
import com.taraang.app.ui.theme.LightGray
import com.taraang.app.ui.theme.MutedIcon
import com.taraang.app.ui.theme.OnGraphite2
import com.taraang.app.ui.theme.Orange
import com.taraang.app.ui.theme.OrangeText
import com.taraang.app.ui.theme.TaraangDisplay
import com.taraang.app.ui.preview.PreviewData
import com.taraang.app.ui.theme.TaraangTheme
import com.taraang.app.ui.theme.WarningRed
import com.taraang.app.ui.theme.White
import com.taraang.app.ui.theme.koreanPhrase
import com.taraang.app.ui.theme.tabular

@Composable
fun DriveDestination(onFinished: (sessionId: String?) -> Unit) {
    val vm = containerViewModel { c, _ -> DriveViewModel(c) }
    val state by vm.state.collectAsStateWithLifecycle()
    val finished by rememberUpdatedState(onFinished)
    var confirmEnd by rememberSaveable { mutableStateOf(false) }

    LaunchedEffect(vm) {
        vm.events.collect { event ->
            when (event) {
                is DriveEvent.Finished -> finished(event.sessionId)
            }
        }
    }
    KeepScreenOn()
    BackHandler { confirmEnd = true }

    if (!state.hasSession && !state.ending) {
        // 프로세스가 다시 시작돼 진행 중 주행이 없는 경우.
        Box(Modifier.fillMaxSize().background(White), contentAlignment = Alignment.Center) {
            EmptyState(
                title = stringResource(R.string.drive_no_session),
                action = { PrimaryButton(stringResource(R.string.action_back_home), { finished(null) }) },
            )
        }
        return
    }

    val course by vm.mapCourse.collectAsStateWithLifecycle()
    val earconOnly by vm.earconOnly.collectAsStateWithLifecycle()
    // 화면의 종료 버튼도 시스템 뒤로 가기와 같이 한 번 묻는다(주행 중 실수로 누르기 쉽다).
    DriveScreen(
        state = state,
        onEnd = { confirmEnd = true },
        earconOnly = earconOnly,
        map = course?.let { c ->
            { m ->
                // 틱마다 바뀌는 위치는 지도 칸 안에서만 읽는다(문장·화살표 칸은 다시 그려지지 않게).
                val pose by vm.mapPose.collectAsStateWithLifecycle()
                DriveMap(c.path, c.maneuvers, pose.position, pose.headingDeg, pose.progressAlongM, m)
            }
        },
    )

    // 확인 창이 떠 있는 동안 차량 경고가 켜지면 창을 닫아 경고 띠가 가려지지 않게 한다.
    val warningShown = state.messageIsWarning && state.message != null
    LaunchedEffect(warningShown) { if (warningShown) confirmEnd = false }

    if (confirmEnd) {
        ConfirmDialog(
            destructive = true,
            title = stringResource(R.string.drive_end_confirm_title),
            body = stringResource(R.string.drive_end_confirm_body),
            confirmText = stringResource(R.string.drive_end),
            dismissText = stringResource(R.string.action_continue_drive),
            onConfirm = {
                confirmEnd = false
                vm.endDrive()
            },
            onDismiss = { confirmEnd = false },
        )
    }
}

/** 주행 화면에서만 화면 꺼짐을 막는다. 화면을 떠나면 해제된다. */
@Composable
private fun KeepScreenOn() {
    val view = LocalView.current
    DisposableEffect(view) {
        view.keepScreenOn = true
        onDispose { view.keepScreenOn = false }
    }
}

/**
 * 주행 중 화면(A안): 위 전체 폭 문장 띠(흑연, 차량 경고면 빨강) → 가운데 큰 회전 화살표·거리 | 제한속도 표지 →
 * 가는 선 → 신호 표시 3개 + "주행 종료". 한눈에 보는 것만 둔다. 입력 없음, 목록 없음. 말은 음성이 하고 화면은 같은 문장을 크게 보여준다.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun DriveScreen(
    state: DriveUiState,
    onEnd: () -> Unit,
    /** 음성을 쓸 수 없어 알림음만 나가는 중이면 신호 줄 아래 한 줄로 알린다. */
    earconOnly: Boolean = false,
    /** 주행 지도 칸(코스를 알 때만). 넓은 화면에서 가운데 영역 왼쪽에 고정 크기로 둔다. */
    map: (@Composable (Modifier) -> Unit)? = null,
) {
    BoxWithConstraints(
        Modifier
            .fillMaxSize()
            .background(White)
            .windowInsetsPadding(WindowInsets.safeDrawing),
    ) {
        val wide = maxWidth >= UiConfig.WideLayoutMinWidth
        val gutter = if (wide) ScreenGutter else NarrowGutter
        Column(Modifier.fillMaxSize()) {
            MessageBanner(state, wide)
            if (wide && map != null) {
                // 지도는 고정 폭: 문장·거리 같은 큰 요소를 밀지 않는다.
                Row(Modifier.weight(1f).fillMaxWidth().padding(horizontal = gutter, vertical = 24.dp)) {
                    map(Modifier.width(DriveMapWidth).fillMaxHeight().clip(RoundedCornerShape(20.dp)))
                    Spacer(Modifier.width(32.dp))
                    GuidanceArea(state, wide, Modifier.weight(1f).fillMaxHeight(), compact = true)
                }
            } else {
                GuidanceArea(state, wide, Modifier.weight(1f).fillMaxWidth().padding(horizontal = gutter, vertical = 24.dp))
            }
            Hairline(Modifier.padding(horizontal = gutter))
            if (wide) {
                Row(
                    Modifier.fillMaxWidth().padding(start = gutter, end = gutter, top = 24.dp, bottom = 32.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    SignalBar(state, Modifier.weight(1f), earconOnly)
                    Spacer(Modifier.width(24.dp))
                    EndButton(state, onEnd, Modifier.width(360.dp))
                }
            } else {
                Column(
                    Modifier.fillMaxWidth().padding(start = gutter, end = gutter, top = 16.dp, bottom = 24.dp),
                    verticalArrangement = Arrangement.spacedBy(16.dp),
                ) {
                    SignalBar(state, Modifier.fillMaxWidth(), earconOnly)
                    EndButton(state, onEnd, Modifier.fillMaxWidth())
                }
            }
        }
    }
}

/** 경고 문장을 보여 주는 중인지. 띠를 빨강으로 바꿀지 정한다. */
private fun showsWarning(state: DriveUiState): Boolean = state.messageIsWarning && state.message != null

/**
 * 문장 띠: 새 경고가 켜져 있으면 경고, 아니면 최근 피드백(또는 출발 안내), 둘 다 없으면 기본 문장.
 * 경고는 빨강 #D93025 띠 + 흰 경고 아이콘 + 흰 굵은 글자(4.77:1). 색만으로 알리지 않게 아이콘을 붙인다. 빨강은 이 경우에만.
 * 보통은 흑연 띠 + 흰 굵은 글자(11.88:1), 기본 문장은 [OnGraphite2](7.5:1)로 조용히. 가운데 정렬, 3줄까지 띠가 늘어난다.
 */
@Composable
private fun MessageBanner(state: DriveUiState, wide: Boolean) {
    val notice = when (val startNotice = state.startNotice) {
        is StartNotice.FarFromStart -> stringResource(R.string.drive_notice_far_from_start, Format.distance(startNotice.distanceM))
        StartNotice.NaviUnconfirmed -> stringResource(R.string.drive_notice_navi_unconfirmed)
        StartNotice.LeftPlace -> stringResource(R.string.drive_notice_left_place)
        null -> null
    }
    val background by animateColorAsState(if (showsWarning(state)) WarningRed else Graphite, label = "bannerColor")
    val style = if (wide) TaraangDisplay.DriveMessage else MaterialTheme.typography.displaySmall
    Box(
        Modifier
            .fillMaxWidth()
            .background(background)
            // 두 줄 높이를 늘 잡아 둔다: 한 줄 문장이 와도 띠가 줄었다 늘었다 하며 아래 요소가 튀지 않게(세 줄일 때만 늘어남).
            .heightIn(min = if (wide) 204.dp else 160.dp)
            .padding(horizontal = if (wide) ScreenGutter else NarrowGutter, vertical = 32.dp),
        contentAlignment = Alignment.Center,
    ) {
        AnimatedContent(
            targetState = (state.message ?: notice) to state.messageIsWarning,
            transitionSpec = { fadeIn() togetherWith fadeOut() },
            label = "feedback",
        ) { (text, isWarning) ->
            if (text != null) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    modifier = Modifier.semantics(mergeDescendants = true) {
                        liveRegion = if (isWarning) LiveRegionMode.Assertive else LiveRegionMode.Polite
                    },
                ) {
                    if (isWarning) {
                        Icon(
                            Icons.Outlined.WarningAmber,
                            contentDescription = stringResource(R.string.signal_warning),
                            tint = White,
                            modifier = Modifier.size(if (wide) 80.dp else 56.dp),
                        )
                        Spacer(Modifier.width(24.dp))
                    }
                    Text(
                        text,
                        style = style.koreanPhrase,
                        color = White,
                        textAlign = TextAlign.Center,
                        maxLines = 3,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            } else {
                Text(
                    stringResource(R.string.drive_idle),
                    style = style,
                    fontWeight = FontWeight.SemiBold,
                    color = OnGraphite2,
                    textAlign = TextAlign.Center,
                )
            }
        }
    }
}

/**
 * 가운데: 큰 주황 회전 화살표 + 아주 큰 거리 | 세로 가는 선 | 제한속도 표지. 제한속도를 모르면 선과 표지를 숨긴다.
 * 달리는 중에 큰 요소가 움직이지 않게 거리 칸 폭은 가장 넓은 값("8.8km")의 고정폭 숫자 폭으로 고정하고 왼쪽 정렬한다.
 */
@Composable
private fun GuidanceArea(state: DriveUiState, wide: Boolean, modifier: Modifier, compact: Boolean = false) {
    // compact: 지도 옆에 둘 때. 폭 계산(앱 영역 1680dp): 지도 560 + 32 + 화살표 200 + 24 + 거리("8.8km" 150sp 약 400)
    // + 32 + 선 1 + 32 + 표지 240 = 약 1520 ≤ 1600.
    val gap = if (compact) 32.dp else if (wide) 48.dp else 24.dp
    Row(modifier, verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.Center) {
        // 장소 연습은 회전 안내가 없어 "다음 안내를 기다려요"를 두지 않는다(권장 상한 표지만).
        if (!state.placeSession) NextTurnView(state.bigTurnKind, state.thenTurnKind, state.turnDistanceM, wide, compact)
        if (state.speedLimitKmh != null && !state.placeSession) {
            Spacer(Modifier.width(gap))
            VerticalRule(Modifier.height(if (compact) 240.dp else if (wide) 320.dp else 200.dp))
            Spacer(Modifier.width(gap))
            SpeedLimitSign(state.speedLimitKmh, if (compact) 240.dp else if (wide) 320.dp else 180.dp, faint = state.speedLimitEstimated)
        }
        if (state.speedLimitKmh != null && state.placeSession) {
            SpeedLimitSign(state.speedLimitKmh, if (compact) 240.dp else if (wide) 320.dp else 180.dp, faint = state.speedLimitEstimated)
        }
    }
}

/** 주행 지도 칸 폭(넓은 화면). */
private val DriveMapWidth = 560.dp

/** 거리 칸 폭을 잴 가장 넓은 표기. [Format.distance]가 내는 값 중 글자 수가 가장 많은 꼴. */
private const val WidestDistance = "8.8km"

/**
 * 큰 화살표 + 큰 거리 + 작은 "그다음" 줄. 회전이 멀면 큰 화살표는 직진이고 작은 줄이 그다음 회전을 알린다("970m 직진, 그다음 우회전").
 * 가까우면 큰 화살표가 그 회전을 가리키고 작은 줄은 비운다. 작은 줄 자리는 늘 잡아 두고(위에도 같은 높이의 빈칸) 거리 숫자가
 * 화살표와 같은 높이에 머물게 한다(큰 요소가 움직이지 않게).
 */
@Composable
private fun NextTurnView(bigKind: TurnKind?, thenKind: TurnKind?, distanceM: Int?, wide: Boolean, compact: Boolean = false) {
    val waiting = bigKind == null || distanceM == null
    val (icon, label) = turnVisual(if (waiting) null else bigKind)
    val style = when {
        compact -> TaraangDisplay.DriveDistanceCompact
        wide -> TaraangDisplay.DriveDistance
        else -> TaraangDisplay.Metric.copy(fontSize = 96.sp, lineHeight = 104.sp)
    }.tabular
    val measurer = rememberTextMeasurer()
    val density = LocalDensity.current
    val distanceWidth = remember(style, density) { with(density) { measurer.measure(WidestDistance, style).size.width.toDp() } }
    Row(verticalAlignment = Alignment.CenterVertically) {
        Icon(
            icon,
            contentDescription = label,
            tint = if (waiting) MutedIcon else Orange,
            modifier = Modifier.size(if (compact) 200.dp else if (wide) 320.dp else 120.dp),
        )
        Spacer(Modifier.width(24.dp))
        Column(Modifier.width(distanceWidth)) {
            Spacer(Modifier.height(ThenLineHeight))
            Box(contentAlignment = Alignment.CenterStart) {
                if (waiting) {
                    Text(stringResource(R.string.drive_turn_waiting), style = TaraangDisplay.RowTitle.koreanPhrase, color = Graphite2)
                } else {
                    Text(Format.distance(distanceM!!), style = style, color = Graphite, maxLines = 1, softWrap = false)
                }
            }
            Box(Modifier.height(ThenLineHeight), contentAlignment = Alignment.CenterStart) {
                if (!waiting && thenKind != null) ThenTurnLine(thenKind)
            }
        }
    }
}

/** 작은 줄 높이(34sp 한 줄 + 여유). */
private val ThenLineHeight = 56.dp

@Composable
private fun ThenTurnLine(kind: TurnKind) {
    val (icon, label) = turnVisual(kind)
    Row(verticalAlignment = Alignment.CenterVertically) {
        Icon(icon, contentDescription = null, tint = Graphite, modifier = Modifier.size(48.dp))
        Spacer(Modifier.width(8.dp))
        Text(
            stringResource(R.string.drive_then_turn, label),
            style = TaraangDisplay.RowName,
            fontWeight = FontWeight.Bold,
            color = Graphite,
            maxLines = 1,
            softWrap = false,
        )
    }
}

@Composable
private fun EndButton(state: DriveUiState, onEnd: () -> Unit, modifier: Modifier) {
    SecondaryButton(
        stringResource(R.string.drive_end),
        onEnd,
        loading = state.ending,
        size = ButtonSize.Large,
        borderWidth = 3.dp,
        modifier = modifier,
    )
}

/** 제한속도 표지. 빨강은 차량 경고 전용이라 흑연 두꺼운 테두리로 그린다. */
@Composable
private fun SpeedLimitSign(limitKmh: Int, diameter: Dp, faint: Boolean = false) {
    // faint: 도로 표지 관측값이 아닌 코스의 어림 제한속도. 문구 없이 표지를 옅게만 그려 구분한다(엔진 사정은 글로 쓰지 않는다, 8장).
    val ink = if (faint) Graphite2 else Graphite
    val description = stringResource(R.string.drive_speed_limit_a11y, limitKmh)
    Box(
        Modifier
            .size(diameter)
            .clip(CircleShape)
            .background(White)
            .border(diameter / 8, ink, CircleShape)
            .semantics(mergeDescendants = true) { contentDescription = description },
        contentAlignment = Alignment.Center,
    ) {
        // 숫자를 표지 크기에 맞춘다. 테두리 안 지름은 표지의 3/4. 두 자리는 지름의 0.4, 세 자리는 0.3이면
        // 고정폭 숫자(글자 높이의 약 0.6배 폭)가 안 지름의 2/3 안에 든다. 240dp 표지에서 두 자리 96sp.
        val digitsScale = if (limitKmh >= 100) 0.3f else 0.4f
        val fontSize = with(LocalDensity.current) { (diameter * digitsScale).toSp() }
        Text(
            "$limitKmh",
            style = TaraangDisplay.SpeedSign.copy(fontSize = fontSize, lineHeight = fontSize).tabular,
            color = ink,
            maxLines = 1,
            softWrap = false,
        )
    }
}

/** 방향지시등·브레이크·경고 신호를 한 줄로(폭이 모자라면 다음 줄로). 확인 불가가 있거나 오류가 있으면 그 아래 각주 한 줄. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun SignalBar(state: DriveUiState, modifier: Modifier, earconOnly: Boolean = false) {
    Column(modifier, verticalArrangement = Arrangement.spacedBy(8.dp)) {
        MetaFlowRow(horizontalSpacing = 48.dp) {
            SignalIndicator(
                icon = when (state.turnSignal) {
                    TurnSignalState.LEFT -> Icons.AutoMirrored.Filled.ArrowBack
                    TurnSignalState.RIGHT -> Icons.AutoMirrored.Filled.ArrowForward
                    else -> Icons.Filled.SwapHoriz
                },
                label = stringResource(R.string.signal_turn),
                display = state.turnSignalDisplay,
                activeColor = OrangeText,
            )
            SignalIndicator(
                icon = if (state.brakeDisplay == SignalDisplay.ACTIVE) Icons.Filled.StopCircle else Icons.Outlined.StopCircle,
                label = stringResource(R.string.signal_brake),
                display = state.brakeDisplay,
                activeColor = OrangeText,
            )
            SignalIndicator(
                icon = if (state.warningDisplay == SignalDisplay.ACTIVE) Icons.Filled.Warning else Icons.Outlined.WarningAmber,
                label = stringResource(R.string.signal_warning),
                display = state.warningDisplay,
                activeColor = WarningRed,
            )
        }
        when {
            state.errorMessage != null ->
                Text(state.errorMessage, style = MaterialTheme.typography.bodySmall, color = Graphite2)
            state.anyUnavailable ->
                Text(stringResource(R.string.signal_unsupported_footnote), style = MaterialTheme.typography.bodySmall, color = Graphite2)
        }
        // 정상일 때는 아무것도 더하지 않는다. 알림음만 나갈 때만 한 줄(색이 아니라 아이콘 + 글자로).
        if (earconOnly) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Outlined.VolumeOff, contentDescription = null, tint = Graphite2, modifier = Modifier.size(32.dp))
                Spacer(Modifier.width(8.dp))
                Text(stringResource(R.string.voice_earcon_only), style = MaterialTheme.typography.bodySmall, color = Graphite2)
            }
        }
    }
}

/**
 * 신호 하나. 상태를 색만이 아니라 모양으로도 구분한다:
 * 확인 불가는 금지 아이콘, 켜짐은 채운 아이콘 + 굵은 색 글자, 꺼짐은 외곽선 아이콘.
 */
@Composable
private fun SignalIndicator(icon: ImageVector, label: String, display: SignalDisplay, activeColor: Color) {
    val unavailable = display == SignalDisplay.UNAVAILABLE
    val description = if (unavailable) stringResource(R.string.signal_unavailable_a11y, label) else label
    Row(
        verticalAlignment = Alignment.CenterVertically,
        modifier = Modifier.semantics(mergeDescendants = true) { contentDescription = description },
    ) {
        Icon(
            if (unavailable) Icons.Filled.Block else icon,
            contentDescription = null,
            tint = when (display) {
                SignalDisplay.UNAVAILABLE -> MutedIcon
                SignalDisplay.ACTIVE -> activeColor
                SignalDisplay.IDLE -> Graphite
            },
            modifier = Modifier.size(64.dp),
        )
        Spacer(Modifier.width(12.dp))
        Text(
            label,
            style = TaraangDisplay.Signal,
            fontWeight = if (display == SignalDisplay.ACTIVE) FontWeight.ExtraBold else FontWeight.Bold,
            color = when (display) {
                SignalDisplay.UNAVAILABLE -> Graphite2
                SignalDisplay.ACTIVE -> activeColor
                SignalDisplay.IDLE -> Graphite
            },
        )
    }
}

private val previewState = DriveUiState(
    hasSession = true,
    message = "다음 교차로가 오늘 연습할 좌회전이에요.",
    turnKind = TurnKind.LEFT,
    turnDistanceM = 180,
    turnNear = true,
    speedLimitKmh = 50,
    turnSignal = TurnSignalState.OFF,
    turnSignalDisplay = SignalDisplay.IDLE,
    brakeDisplay = SignalDisplay.UNAVAILABLE,
    warningDisplay = SignalDisplay.IDLE,
)

@Preview(widthDp = 1680, heightDp = 1210)
@Composable
private fun DrivePreview() {
    TaraangTheme { DriveScreen(previewState, onEnd = {}) }
}

/** 회전이 먼 직진 구간: 큰 화살표는 직진, 작은 줄 "그다음 우회전". */
@Preview(widthDp = 1680, heightDp = 1210)
@Composable
private fun DriveFarTurnPreview() {
    TaraangTheme {
        DriveScreen(
            previewState.copy(message = null, turnKind = TurnKind.RIGHT, turnDistanceM = 970, turnNear = false),
            onEnd = {},
            map = { Box(it.background(LightGray)) },
        )
    }
}

@Preview(widthDp = 1408, heightDp = 792)
@Composable
private fun DriveWarningPreview() {
    TaraangTheme {
        DriveScreen(
            previewState.copy(
                message = "엔진 경고가 켜졌어요. 급하게 조작하지 말고 안전한 곳에 세운 뒤 확인하세요.",
                messageIsWarning = true,
                warningDisplay = SignalDisplay.ACTIVE,
            ),
            onEnd = {},
        )
    }
}

@Preview(widthDp = 1680, heightDp = 1210)
@Composable
private fun DriveWithMapPreview() {
    TaraangTheme {
        DriveScreen(
            previewState,
            onEnd = {},
            earconOnly = true,
            map = { m -> DriveMap(PreviewData.course.path, PreviewData.course.maneuvers, PreviewData.course.path[2], 30.0, 400.0, m) },
        )
    }
}
