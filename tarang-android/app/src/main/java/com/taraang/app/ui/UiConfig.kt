package com.taraang.app.ui

import androidx.compose.ui.unit.dp

/** 화면 쪽 시간·크기·입력 한도. 판정 임계값은 FeedbackConfig(feedback/)에 있고 여기에 두지 않는다. */
object UiConfig {
    /** 이 너비 이상이면 2단 배치. Pleos Connect 앱 영역은 약 1700×1160dp. */
    val WideLayoutMinWidth = 900.dp

    const val SPLASH_FADE_MS = 500
    const val SPLASH_TOTAL_MS = 1_200L
    /** 스플래시 로고·워드마크 조합 너비. Pleos 창(약 1700dp 폭)의 1/4 정도. */
    val SplashLockupWidth = 420.dp

    /** 주행 화면에서 피드백 문장을 크게 보여주는 시간. 이후 기본 문장으로 돌아간다. */
    const val FEEDBACK_VISIBLE_MS = 10_000L

    /** 다음 회전 거리 표시 단위. 틱마다 다시 그리지 않도록 반올림한다. */
    const val TURN_DISTANCE_STEP_M = 10

    /**
     * 주행 화면 큰 화살표가 다음 회전을 가리키기 시작하는 거리. 이보다 멀면 큰 화살표는 직진, 작은 줄로 "그다음 우회전".
     * 보호구역 예고(300m)와 같고, 음성 예고(기술·내 길 지점 50~150m)·방향지시등 안내(50m)보다 길어서
     * 음성이 회전을 말할 때는 화살표가 이미 그 회전을 가리킨다.
     */
    const val TURN_ARROW_NEAR_M = 300.0

    /** 복기 화면 궤적 재생 길이. */
    const val REPLAY_MS = 10_000

    const val GOAL_NAME_MAX = 40
    const val SPOT_LABEL_MAX = 30
    const val HARD_SPOTS_MAX = 10
    const val SKILL_COUNT_MAX = 9
    const val SERVER_URL_MAX = 200

    /** 차량 현재 위치 권한(Pleos 위치 SDK). vehicle/FusedCurrentLocation.FUSED_LOCATION_PERMISSION과 같아야 한다(ui는 vehicle을 참조하지 않는다). */
    const val LOCATION_PERMISSION = "pleos.car.permission.FUSED_LOCATION"

    /** 발표 5분 시연의 하이라이트 주행 로그(assets/replay). 홈 "발표용 5분 시연"이 이 로그의 코스를 연다. */
    const val PT_HIGHLIGHT_REPLAY = "demo_pt_highlight.json"

    /** 로그 이름(경로가 붙어 있어도)이 발표용 하이라이트인가. */
    fun isPtHighlight(asset: String): Boolean = asset.substringAfterLast('/') == PT_HIGHLIGHT_REPLAY

    /**
     * 코스의 시연 로그([assets]) 중 "시연 모드로 주행"이 내놓는 것. 발표용 하이라이트가 있는 코스는 그것 하나만(고를 것을 줄인다).
     * [prep]은 밖에서 지정해 연 로그(demo/DemoReplayOpener, 발표 준비용): 이 코스의 로그면 그것 하나만 내놓는다.
     */
    fun offeredReplays(assets: List<String>, prep: String? = null): List<String> = when {
        prep != null && prep in assets -> listOf(prep)
        else -> assets.filter(::isPtHighlight).ifEmpty { assets }
    }

    /** 평문 HTTP를 허용하는 호스트(debug 빌드만, 주소 편집도 debug만). src/debug network_security_config, ServerUrlPolicy와 같아야 한다. */
    val PLAINTEXT_HOSTS = setOf("10.0.2.2", "localhost")
}
