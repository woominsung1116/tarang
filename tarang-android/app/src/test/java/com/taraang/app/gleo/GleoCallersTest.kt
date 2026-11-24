package com.taraang.app.gleo

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** 보안 M4: 회신은 Gleo 앱 패키지로만 보내고, 보낸 앱을 알 수 있으면 Gleo·자기 자신·셸만 받는다. */
class GleoCallersTest {
    @Test
    fun `responses go only to the gleo agent packages, including the one seen on the emulator`() {
        // 에뮬레이터 실측: APP_ACTION_RESPONSE는 ai.umos.ambientai([GAA])가 받는다.
        assertTrue("ai.umos.ambientai" in GleoContract.RESPONSE_PACKAGES)
        assertTrue(GleoContract.RESPONSE_PACKAGES.none { it.isBlank() || it == "com.taraang.app" })
    }

    @Test
    fun `an unknown sender is allowed only when the platform does not tell who sent it`() {
        val own = "com.taraang.app"
        assertTrue(GleoContract.isAllowedCaller(null, own)) // 보낸 앱이 신원을 공유하지 않으면(Gleo 포함) 알 수 없다
        assertTrue(GleoContract.isAllowedCaller("ai.umos.ambientai", own))
        assertTrue(GleoContract.isAllowedCaller(own, own))
        assertTrue(GleoContract.isAllowedCaller("com.android.shell", own)) // adb 시험
        assertFalse(GleoContract.isAllowedCaller("com.evil.app", own))
    }
}
