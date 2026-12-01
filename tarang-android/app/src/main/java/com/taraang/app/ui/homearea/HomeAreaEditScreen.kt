package com.taraang.app.ui.homearea

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.DeleteForever
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.MyLocation
import androidx.compose.material.icons.outlined.Warning
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.taraang.app.R
import com.taraang.app.domain.model.HomeArea
import com.taraang.app.domain.model.PracticeArea
import com.taraang.app.domain.model.PracticeAreaKind
import com.taraang.app.ui.UiConfig
import com.taraang.app.ui.components.ButtonSize
import com.taraang.app.ui.components.ConfirmDialog
import com.taraang.app.ui.components.CourseMap
import com.taraang.app.ui.components.NarrowGutter
import com.taraang.app.ui.components.NoteBox
import com.taraang.app.ui.components.PrimaryButton
import com.taraang.app.ui.components.QuietButton
import com.taraang.app.ui.components.RoutePin
import com.taraang.app.ui.components.ScreenGutter
import com.taraang.app.ui.components.ScreenScaffold
import com.taraang.app.ui.components.SecondaryButton
import com.taraang.app.ui.components.SectionHeader
import com.taraang.app.ui.components.SegmentedChoice
import com.taraang.app.ui.components.SkeletonBlock
import com.taraang.app.ui.components.fadingVerticalScroll
import com.taraang.app.ui.containerViewModel
import com.taraang.app.ui.place.ring
import com.taraang.app.ui.theme.Graphite

@Composable
fun HomeAreaEditDestination(onBack: () -> Unit, onDone: () -> Unit) {
    val vm = containerViewModel { c, _ -> HomeAreaEditViewModel(c) }
    val state by vm.state.collectAsStateWithLifecycle()
    val done by rememberUpdatedState(onDone)
    LaunchedEffect(vm) {
        vm.events.collect { event ->
            when (event) {
                HomeAreaEditEvent.Done -> done()
            }
        }
    }
    HomeAreaEditScreen(state, onBack, vm::useCurrentLocation, vm::selectRadius, vm::save, vm::delete, vm::dismissError)
}

/**
 * 내 단지 등록(넓은 화면: 왼쪽 입력, 오른쪽 지도). 안내 문구는 이 화면에 한 번만 둔다(도로가 아닐 수 있는 단지 안에서도 보행자 보호는 적용된다).
 * 지금 위치 → 범위 선택 → 저장. 등록돼 있으면 지우기(확인 창).
 */
@Composable
fun HomeAreaEditScreen(
    state: HomeAreaEditUiState,
    onBack: () -> Unit,
    onLocate: () -> Unit,
    onRadius: (Int) -> Unit,
    onSave: () -> Unit,
    onDelete: () -> Unit,
    onDismissError: () -> Unit,
) {
    var confirmDelete by rememberSaveable { mutableStateOf(false) }
    ScreenScaffold(title = stringResource(R.string.home_area_title), onBack = onBack) {
        if (state.loading) {
            SkeletonBlock(320.dp, Modifier.padding(horizontal = ScreenGutter))
            return@ScreenScaffold
        }
        BoxWithConstraints(Modifier.fillMaxSize()) {
            val wide = maxWidth >= UiConfig.WideLayoutMinWidth
            val form: @Composable (Modifier) -> Unit = { m -> Form(state, onLocate, onRadius, onDismissError, { confirmDelete = true }, m) }
            val map: @Composable (Modifier) -> Unit = { m -> AreaMap(state, m) }
            if (wide) {
                Row(Modifier.fillMaxSize().padding(start = ScreenGutter, end = ScreenGutter, bottom = 24.dp)) {
                    Column(Modifier.weight(0.5f).fillMaxHeight()) {
                        form(Modifier.weight(1f).fadingVerticalScroll())
                        SaveButton(state, onSave)
                    }
                    Spacer(Modifier.width(64.dp))
                    map(Modifier.weight(0.5f).fillMaxHeight())
                }
            } else {
                Column(Modifier.fillMaxSize().padding(start = NarrowGutter, end = NarrowGutter, bottom = 16.dp)) {
                    Column(Modifier.weight(1f).fadingVerticalScroll()) {
                        form(Modifier)
                        Spacer(Modifier.height(24.dp))
                        map(Modifier.fillMaxWidth().height(320.dp))
                    }
                    SaveButton(state, onSave)
                }
            }
        }
    }
    if (confirmDelete) {
        ConfirmDialog(
            title = stringResource(R.string.home_area_delete_confirm_title),
            body = stringResource(R.string.home_area_delete_confirm_body),
            confirmText = stringResource(R.string.home_area_delete),
            dismissText = stringResource(R.string.action_cancel),
            onConfirm = {
                confirmDelete = false
                onDelete()
            },
            onDismiss = { confirmDelete = false },
            destructive = true,
        )
    }
}

@Composable
private fun Form(
    state: HomeAreaEditUiState,
    onLocate: () -> Unit,
    onRadius: (Int) -> Unit,
    onDismissError: () -> Unit,
    onDelete: () -> Unit,
    modifier: Modifier,
) {
    Column(modifier, verticalArrangement = Arrangement.spacedBy(24.dp)) {
        NoteBox(listOf(stringResource(R.string.home_area_notice)), icon = Icons.Outlined.Warning)
        SecondaryButton(
            stringResource(R.string.home_area_locate),
            onLocate,
            Modifier.fillMaxWidth(),
            icon = Icons.Outlined.MyLocation,
            loading = state.locating,
            size = ButtonSize.Large,
        )
        if (state.locateFailed) NoteBox(listOf(stringResource(R.string.home_area_locate_failed)), icon = Icons.Outlined.ErrorOutline)
        Column {
            SectionHeader(stringResource(R.string.home_area_radius))
            Spacer(Modifier.height(8.dp))
            SegmentedChoice(
                HomeArea.RADIUS_CHOICES_M,
                state.radiusM,
                label = { stringResource(R.string.home_area_radius_value, it) },
                onSelect = onRadius,
                modifier = Modifier.fillMaxWidth(),
            )
        }
        state.errorMessage?.let { message ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                NoteBox(listOf(message), icon = Icons.Outlined.ErrorOutline, modifier = Modifier.weight(1f))
                QuietButton(stringResource(R.string.action_ok), onDismissError)
            }
        }
        if (state.registered) {
            QuietButton(stringResource(R.string.home_area_delete), onDelete, icon = Icons.Outlined.DeleteForever)
        }
    }
}

/** 고른 중심·범위를 원으로 보여 준다. 중심을 아직 모르면 지도를 두지 않는다. */
@Composable
private fun AreaMap(state: HomeAreaEditUiState, modifier: Modifier) {
    val center = state.center ?: return
    val area = remember(center, state.radiusM) { PracticeArea(center, state.radiusM.toDouble(), PracticeAreaKind.HOME_COMPLEX) }
    val ring = remember(area) { area.ring() }
    CourseMap(ring, listOf(RoutePin(center, Graphite)), stringResource(R.string.place_map_a11y, stringResource(R.string.home_area_title)), modifier, showStart = false)
}

@Composable
private fun SaveButton(state: HomeAreaEditUiState, onSave: () -> Unit) {
    PrimaryButton(
        stringResource(R.string.home_area_save),
        onSave,
        Modifier.fillMaxWidth().padding(top = 16.dp),
        enabled = state.canSave,
        loading = state.saving,
        size = ButtonSize.Large,
    )
}
