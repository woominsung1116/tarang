package com.taraang.app.ui.settings

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.DeleteForever
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.Home
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.scale
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.taraang.app.BuildConfig
import com.taraang.app.R
import com.taraang.app.domain.model.FeedbackSettings
import com.taraang.app.domain.model.FeedbackType
import com.taraang.app.ui.UiConfig
import com.taraang.app.ui.components.ConfirmDialog
import com.taraang.app.ui.components.LineRow
import com.taraang.app.ui.components.NarrowGutter
import com.taraang.app.ui.components.NavRow
import com.taraang.app.ui.components.NoteBox
import com.taraang.app.ui.components.PrimaryButton
import com.taraang.app.ui.components.QuietButton
import com.taraang.app.ui.components.ScreenGutter
import com.taraang.app.ui.components.ScreenScaffold
import com.taraang.app.ui.components.SecondaryButton
import com.taraang.app.ui.components.SectionHeader
import com.taraang.app.ui.components.SkeletonList
import com.taraang.app.ui.components.TouchTarget
import com.taraang.app.ui.containerViewModel
import com.taraang.app.ui.theme.Divider
import com.taraang.app.ui.theme.Graphite
import com.taraang.app.ui.theme.Graphite2
import com.taraang.app.ui.theme.MutedIcon
import com.taraang.app.ui.theme.Orange
import com.taraang.app.ui.theme.TaraangDisplay
import com.taraang.app.ui.theme.TaraangTheme
import com.taraang.app.ui.theme.White
import com.taraang.app.ui.theme.koreanPhrase

@Composable
fun SettingsDestination(onBack: () -> Unit, onOpenHomeArea: () -> Unit = {}) {
    val vm = containerViewModel { c, h -> SettingsViewModel(c, h) }
    val state by vm.state.collectAsStateWithLifecycle()
    SettingsScreen(
        state = state,
        onBack = onBack,
        onToggle = vm::setEnabled,
        onVoice = vm::setVoice,
        onGuidanceVoice = vm::setGuidanceVoice,
        onSendCourseToNavi = vm::setSendCourseToNavi,
        onUrl = vm::editUrl,
        onSaveUrl = vm::saveUrl,
        onResetUrl = vm::resetUrl,
        onDeleteHistory = vm::deleteAllHistory,
        onDismissError = vm::dismissError,
        onOpenHomeArea = onOpenHomeArea,
    )
}

@Composable
fun SettingsScreen(
    state: SettingsUiState,
    onBack: () -> Unit,
    onToggle: (FeedbackType, Boolean) -> Unit,
    onVoice: (Boolean) -> Unit,
    onGuidanceVoice: (Boolean) -> Unit,
    onSendCourseToNavi: (Boolean) -> Unit = {},
    onUrl: (String) -> Unit,
    onSaveUrl: () -> Unit,
    onResetUrl: () -> Unit,
    onDeleteHistory: () -> Unit,
    onDismissError: () -> Unit,
    onOpenHomeArea: () -> Unit = {},
) {
    var confirmDelete by rememberSaveable { mutableStateOf(false) }
    ScreenScaffold(title = stringResource(R.string.settings_title), onBack = onBack) {
        BoxWithConstraints(Modifier.fillMaxSize()) {
            val wide = maxWidth >= UiConfig.WideLayoutMinWidth
            val gutter = if (wide) ScreenGutter else NarrowGutter
            if (state.loading) {
                SkeletonList(count = 4, modifier = Modifier.padding(horizontal = gutter))
                return@BoxWithConstraints
            }
            val error: @Composable () -> Unit = {
                if (state.errorMessage != null) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        NoteBox(listOf(state.errorMessage), icon = Icons.Outlined.ErrorOutline, modifier = Modifier.weight(1f))
                        QuietButton(stringResource(R.string.action_ok), onDismissError)
                    }
                }
            }
            val feedback: @Composable () -> Unit = {
                Column {
                    SectionHeader(stringResource(R.string.settings_feedback_title))
                    Text(stringResource(R.string.settings_feedback_hint), style = MaterialTheme.typography.bodySmall, color = Graphite2)
                    Spacer(Modifier.height(8.dp))
                    Column {
                        ToggleRow(
                            title = stringResource(R.string.settings_voice),
                            subtitle = stringResource(R.string.settings_voice_hint),
                            checked = state.settings.voiceEnabled,
                            onChange = onVoice,
                        )
                        ToggleRow(
                            title = stringResource(R.string.settings_guidance_voice),
                            // 내비 안내 음량 문구는 코스를 내비에도 보낼 때만(그때만 두 목소리가 겹칠 수 있다)
                            subtitle = stringResource(
                                if (state.settings.sendCourseToNavi) R.string.settings_guidance_voice_hint else R.string.settings_guidance_voice_hint_solo,
                            ),
                            checked = state.settings.guidanceVoice,
                            onChange = onGuidanceVoice,
                        )
                        ToggleRow(
                            title = stringResource(R.string.settings_send_to_navi),
                            subtitle = stringResource(R.string.settings_send_to_navi_hint),
                            checked = state.settings.sendCourseToNavi,
                            onChange = onSendCourseToNavi,
                        )
                        // 길 안내 계열은 위 "길 안내 음성" 한 항목으로 켜고 끈다.
                        FeedbackType.entries.filterNot { it.isGuidance }.sortedBy { it.priority }.forEach { type ->
                            ToggleRow(
                                title = type.label,
                                subtitle = if (type.userToggleable) null else stringResource(R.string.settings_locked_hint),
                                checked = state.settings.isEnabled(type),
                                locked = !type.userToggleable,
                                onChange = { onToggle(type, it) },
                            )
                        }
                    }
                }
            }
            val others: @Composable () -> Unit = {
                Column(verticalArrangement = Arrangement.spacedBy(48.dp)) {
                    // 내 단지(1단계 장소 연습). 등록 전에는 홈에 항목이 없으므로 여기가 들어가는 곳이다.
                    NavRow(
                        Icons.Outlined.Home,
                        stringResource(if (state.homeAreaRegistered) R.string.settings_home_area_change else R.string.settings_home_area_register),
                        onClick = onOpenHomeArea,
                    )
                    Column {
                        SectionHeader(stringResource(R.string.settings_server_title))
                        if (state.urlEditable) {
                            ServerUrlEditor(state, onUrl, onSaveUrl, onResetUrl)
                        } else {
                            // 릴리스 빌드: 주소를 보여주지도 고치지도 않는다(보안 검토 M3).
                            Text(
                                stringResource(
                                    when (state.serverLabel) {
                                        ServerLabel.DEFAULT -> R.string.settings_server_default
                                        ServerLabel.CUSTOM -> R.string.settings_server_custom
                                        ServerLabel.OFFLINE -> R.string.settings_server_offline
                                    },
                                ),
                                style = MaterialTheme.typography.bodyMedium,
                                color = Graphite,
                            )
                        }
                    }

                    Column {
                        SectionHeader(stringResource(R.string.settings_history_title))
                        Text(stringResource(R.string.settings_history_hint), style = MaterialTheme.typography.bodySmall, color = Graphite2)
                        Spacer(Modifier.height(16.dp))
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            SecondaryButton(
                                stringResource(R.string.settings_history_delete),
                                { confirmDelete = true },
                                icon = Icons.Outlined.DeleteForever,
                                enabled = !state.historyLocked,
                                loading = state.deletingHistory,
                            )
                            if (state.historyLocked) {
                                Spacer(Modifier.width(16.dp))
                                Text(
                                    stringResource(R.string.settings_history_locked_driving),
                                    style = MaterialTheme.typography.bodyMedium,
                                    color = Graphite,
                                    modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite },
                                )
                            }
                            if (state.historyDeleted) {
                                Spacer(Modifier.width(16.dp))
                                Text(
                                    stringResource(R.string.settings_history_deleted),
                                    style = MaterialTheme.typography.bodyMedium,
                                    color = Graphite,
                                    modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite },
                                )
                            }
                        }
                    }

                    Column {
                        SectionHeader(stringResource(R.string.settings_data_sources_title))
                        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            listOf(
                                R.string.data_source_osm,
                                R.string.data_source_map_tiles,
                                R.string.data_source_map_fonts,
                                R.string.data_source_signals_national,
                                R.string.data_source_road_links,
                                R.string.data_source_zones,
                            ).forEach { id ->
                                Text(stringResource(id), style = MaterialTheme.typography.bodyMedium, color = Graphite)
                            }
                        }
                    }

                    Column {
                        SectionHeader(stringResource(R.string.settings_about_title))
                        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            Text(
                                stringResource(R.string.settings_version, BuildConfig.VERSION_NAME),
                                style = MaterialTheme.typography.bodyMedium,
                                color = Graphite,
                            )
                            Text(stringResource(R.string.settings_about_body), style = MaterialTheme.typography.bodySmall, color = Graphite2)
                        }
                    }
                }
            }
            // 넓은 화면은 두 열: 왼쪽 주행 중 알림, 오른쪽 서버·기록·출처·앱 정보. 열마다 따로 스크롤한다.
            if (wide) {
                Row(Modifier.fillMaxSize().padding(horizontal = gutter)) {
                    Column(
                        Modifier.weight(1f).fillMaxHeight().verticalScroll(rememberScrollState()).padding(top = 8.dp, bottom = 32.dp),
                        verticalArrangement = Arrangement.spacedBy(24.dp),
                    ) {
                        error()
                        feedback()
                    }
                    Spacer(Modifier.width(64.dp))
                    Column(Modifier.weight(1f).fillMaxHeight().verticalScroll(rememberScrollState()).padding(top = 8.dp, bottom = 32.dp)) {
                        others()
                    }
                }
            } else {
                Column(
                    Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(start = gutter, end = gutter, top = 8.dp, bottom = 32.dp),
                    verticalArrangement = Arrangement.spacedBy(48.dp),
                ) {
                    error()
                    feedback()
                    others()
                }
            }
        }
    }
    if (confirmDelete) {
        ConfirmDialog(
            destructive = true,
            title = stringResource(R.string.settings_history_confirm_title),
            body = stringResource(R.string.settings_history_confirm_body),
            confirmText = stringResource(R.string.settings_history_delete),
            dismissText = stringResource(R.string.action_cancel),
            onConfirm = {
                confirmDelete = false
                onDeleteHistory()
            },
            onDismiss = { confirmDelete = false },
        )
    }
}

@Composable
private fun ServerUrlEditor(state: SettingsUiState, onUrl: (String) -> Unit, onSaveUrl: () -> Unit, onResetUrl: () -> Unit) {
    Column {
        Text(stringResource(R.string.settings_server_hint), style = MaterialTheme.typography.bodySmall, color = Graphite2)
        Spacer(Modifier.height(16.dp))
        OutlinedTextField(
            value = state.urlDraft,
            onValueChange = onUrl,
            textStyle = MaterialTheme.typography.bodyLarge,
            singleLine = true,
            isError = state.urlStatus == UrlStatus.INVALID,
            supportingText = when (state.urlStatus) {
                UrlStatus.INVALID -> { { Text(stringResource(R.string.settings_server_invalid), style = MaterialTheme.typography.bodySmall) } }
                UrlStatus.SAVED -> { { Text(stringResource(R.string.settings_server_saved), style = MaterialTheme.typography.bodySmall) } }
                UrlStatus.IDLE -> null
            },
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, imeAction = ImeAction.Done),
            keyboardActions = KeyboardActions(onDone = { onSaveUrl() }),
            shape = RoundedCornerShape(16.dp),
            colors = OutlinedTextFieldDefaults.colors(focusedBorderColor = Orange, cursorColor = Orange),
            modifier = Modifier.fillMaxWidth().heightIn(min = TouchTarget),
        )
        Spacer(Modifier.height(12.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
            PrimaryButton(stringResource(R.string.action_save), onSaveUrl, loading = state.savingUrl)
            SecondaryButton(stringResource(R.string.settings_server_reset), onResetUrl)
        }
    }
}

@Composable
private fun ToggleRow(
    title: String,
    subtitle: String?,
    checked: Boolean,
    onChange: (Boolean) -> Unit,
    locked: Boolean = false,
) {
    // toggleable: 행 전체가 스위치이고, 접근성 서비스가 켜짐/꺼짐 상태를 읽는다.
    LineRow(Modifier.toggleable(value = checked, enabled = !locked, role = Role.Switch, onValueChange = onChange)) {
        Column(Modifier.weight(1f)) {
            Text(title, style = TaraangDisplay.RowSub, fontWeight = FontWeight.Bold, color = Graphite)
            if (subtitle != null) Text(subtitle, style = MaterialTheme.typography.bodyMedium.koreanPhrase, color = Graphite2)
        }
        Spacer(Modifier.width(16.dp))
        if (locked) {
            Icon(Icons.Outlined.Lock, contentDescription = null, tint = Graphite2, modifier = Modifier.size(32.dp))
            Spacer(Modifier.width(12.dp))
        }
        Switch(
            modifier = Modifier.scale(1.3f),
            checked = checked,
            onCheckedChange = null,
            enabled = !locked,
            colors = SwitchDefaults.colors(
                checkedThumbColor = White,
                checkedTrackColor = Orange,
                uncheckedTrackColor = Divider,
                // 꺼진 스위치 테두리는 MutedIcon(흰 위 3.38:1): Divider(1.26:1)로는 스위치 모양이 안 보인다.
                uncheckedBorderColor = MutedIcon,
                uncheckedThumbColor = MutedIcon,
                disabledCheckedTrackColor = Orange.copy(alpha = 0.45f),
                disabledCheckedThumbColor = White,
            ),
        )
    }
}

@Preview(widthDp = 1408, heightDp = 792)
@Composable
private fun SettingsPreview() {
    TaraangTheme {
        SettingsScreen(
            state = SettingsUiState(
                loading = false,
                settings = FeedbackSettings(enabled = FeedbackType.entries.associateWith { it != FeedbackType.SKILL_PREVIEW }),
                urlDraft = BuildConfig.COURSE_SERVER_URL,
                urlStatus = UrlStatus.SAVED,
            ),
            onBack = {}, onToggle = { _, _ -> }, onVoice = {}, onGuidanceVoice = {}, onUrl = {}, onSaveUrl = {}, onResetUrl = {}, onDeleteHistory = {}, onDismissError = {},
        )
    }
}
