package com.taraang.app.gleo

/**
 * Gleo Interface(Pleos의 AI 에이전트 Gleo가 앱 기능을 부르는 규격) 문자열을 이 패키지 안에 가둔다.
 * 함수 이름·컴포넌트는 `assets/schema.json`과 매니페스트 intent-filter와 같아야 한다(`GleoSchemaTest`가 고정).
 * 출처: Pleos App Integration Guide(core-concepts, app-capability, deliver-schema, examples, action_callback).
 */
object GleoContract {
    /** Gleo가 함수 인자(JSON 문자열)를 담는 extra. */
    const val EXTRA_ACTION_PARAM = "ACTION_PARAM"

    /** 가이드의 "인자를 extra로 하나씩 넣는다" 설명에 맞춘 대체 입력. ACTION_PARAM이 없을 때만 본다. */
    const val EXTRA_LEVEL = "level"

    /** 결과 회신 브로드캐스트. */
    const val ACTION_RESPONSE = "ai.pleos.playground.intent.action.APP_ACTION_RESPONSE"
    const val EXTRA_RESPONSE_PACKAGE = "packageName"
    const val EXTRA_RESPONSE = "response"

    /**
     * 회신을 받을 Gleo 에이전트 패키지. 회신에는 지난 주행의 위반 횟수가 들어가므로 아무 앱이나 듣지 못하게 이 패키지로만 보낸다.
     * 에뮬레이터에서 `APP_ACTION_RESPONSE`를 받는 것은 `ai.umos.ambientai`(logcat `[GAA] processReceiver(): APP_ACTION_RESPONSE`)다.
     * 나머지 둘은 Pleos TTS SDK가 Gleo(AmbientAi) 패키지로 인정하는 이름이다(`ApiChecker`). 깔리지 않은 패키지로 보낸 것은 버려진다.
     */
    val RESPONSE_PACKAGES = listOf("ai.umos.ambientai", "ai.pleos.ambientai", "ai.pleos.playground.ambientai")

    /** adb 시험(README). */
    private const val SHELL_PACKAGE = "com.android.shell"

    /**
     * 요청을 보낸 앱을 플랫폼이 알려 주면(API 34+, 보낸 쪽이 신원 공유를 켰을 때만) Gleo·자기 자신·셸만 받는다.
     * 모르면(null) 받는다: Gleo가 신원을 공유하는지 확인하지 못했고, 막으면 실제 Gleo 호출이 끊길 수 있다.
     */
    fun isAllowedCaller(sender: String?, ownPackage: String): Boolean =
        sender == null || sender == ownPackage || sender == SHELL_PACKAGE || sender in RESPONSE_PACKAGES

    /** Gleo는 7초 뒤 취소한다. 저장소 조회 하나에 이만큼만 기다리고, 전체 처리도 아래 상한 안에서 끝낸다. */
    const val READ_TIMEOUT_MS = 1_500L
    const val HANDLE_TIMEOUT_MS = 4_000L
}

/** schema.json `function.component`. activity = startActivity, service = sendBroadcast. */
enum class GleoComponent(val wire: String) { ACTIVITY("activity"), SERVICE("service") }

/** 노출하는 함수(최대 3개). enum 이름이 곧 schema의 `function.name`이다. */
enum class GleoFunction(val component: GleoComponent) {
    START_DRIVING_PRACTICE(GleoComponent.ACTIVITY),
    OPEN_MY_ROUTE_PRACTICE(GleoComponent.ACTIVITY),
    GET_LAST_DRIVE_SUMMARY(GleoComponent.SERVICE),
    ;

    companion object {
        /**
         * 문서는 Intent action을 함수 이름 그대로("START_DRIVING_PRACTICE")로 보낸다고 하지만, 에뮬레이터의 Gleo 앱은
         * `패키지명 + "." + 함수 이름`으로 보낸다(시스템 미디어 앱 매니페스트도 그 형식). 두 형식만 받는다.
         */
        fun fromAction(action: String?, packageName: String): GleoFunction? {
            if (action == null || action.length > 128) return null
            val name = action.removePrefix("$packageName.")
            return entries.firstOrNull { it.name == name }
        }

        /** 매니페스트에 등록해야 하는 action 두 형식. */
        fun manifestActions(function: GleoFunction, packageName: String): List<String> =
            listOf(function.name, "$packageName.${function.name}")
    }
}
