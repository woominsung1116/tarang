package com.taraang.app.data

import androidx.datastore.core.DataStore
import androidx.datastore.preferences.core.Preferences
import androidx.datastore.preferences.core.booleanPreferencesKey
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.emptyPreferences
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.core.stringSetPreferencesKey
import com.taraang.app.core.Logger
import com.taraang.app.data.course.ServerUrlPolicy
import com.taraang.app.domain.model.FeedbackSettings
import com.taraang.app.domain.model.FeedbackType
import com.taraang.app.domain.repository.SettingsRepository
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.catch
import kotlinx.coroutines.flow.emitAll
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.map
import java.io.IOException

/**
 * 피드백 설정(DataStore). 끈 항목만 저장해 새 피드백 타입이 생기면 기본으로 켜진다.
 * 읽기 실패(파일 손상 등)는 기본값으로 대신한다.
 * 서버 주소는 [ServerUrlPolicy]를 통과한 값만 저장한다. 통과하지 못하면 이전 값을 유지한다.
 * 기본 주소는 [defaultServerUrl](BuildConfig.COURSE_SERVER_URL, 공개 HTTPS 서버)이다. 빈 값이면 서버를 쓰지 않는다.
 * 저장된 주소도 읽을 때 다시 검사한다(debug에서 저장한 평문 주소가 release에서 쓰이지 않게).
 */
class SettingsRepositoryImpl(
    private val store: DataStore<Preferences>,
    private val logger: Logger,
    private val defaultServerUrl: String = FeedbackSettings.DEFAULT_SERVER_URL,
    private val allowCleartext: Boolean = false,
) : SettingsRepository {

    override val settings: Flow<FeedbackSettings> = flow {
        migrateOnce()
        emitAll(store.data)
    }
        .catch { e ->
            if (e is IOException) {
                logger.e(TAG, "설정 읽기 실패, 기본값 사용", e)
                emit(emptyPreferences())
            } else {
                throw e
            }
        }
        .map { it.toSettings() }

    @Volatile
    private var migrated = false

    /**
     * 한 번만: 옛 버전은 토글 하나만 바꿔도 그때의 기본 주소까지 저장해, 예전 debug 기본값 [LEGACY_DEFAULT_SERVER_URL]이 박힌 설치는
     * 새 기본 주소로 갈 수 없었다. 그 값이면 지운다(노트북 서버를 쓰려면 설정에서 다시 입력한다. 그 뒤에는 지우지 않는다).
     */
    private suspend fun migrateOnce() {
        if (migrated) return
        try {
            store.edit { prefs ->
                if (prefs[KEY_MIGRATED_SERVER] != true) {
                    if (prefs[KEY_SERVER] == LEGACY_DEFAULT_SERVER_URL) prefs.remove(KEY_SERVER)
                    prefs[KEY_MIGRATED_SERVER] = true
                }
            }
            migrated = true
        } catch (e: IOException) {
            logger.e(TAG, "설정 이전 실패, 다음에 다시 시도", e)
        }
    }

    /**
     * 서버 주소는 실제로 바뀔 때만 쓴다. 기본 주소와 같으면 키를 지워 다음 버전의 기본 주소를 따르게 한다(토글만 바꾼 저장이
     * 그때의 기본 주소를 박아 두지 않게). 정책([ServerUrlPolicy])을 통과하지 못한 주소는 저장하지 않고 이전 값을 둔다.
     * 길 안내 음성·차량 내비에도 코스 보내기도 같은 방식이다(의도): 기본값([FeedbackSettings.GUIDANCE_VOICE_DEFAULT])과 같은 값은 저장하지 않는다.
     * 그래서 기본값과 같은 쪽을 고른 사용자는 다음 버전에서 기본값이 바뀌면 새 기본값을 따르고, 기본값과 다르게 고른 값만 남는다.
     */
    override suspend fun update(transform: (FeedbackSettings) -> FeedbackSettings) {
        migrateOnce()
        try {
            store.edit { prefs ->
                val current = prefs.toSettings()
                val next = transform(current)
                val toggleable = FeedbackType.entries.filter { it.userToggleable }
                prefs[KEY_DISABLED] = toggleable.filter { !next.isEnabled(it) }.map { it.name }.toSet()
                // 기본으로 꺼진 타입을 사용자가 켠 것만 따로 남긴다(끈 목록만으로는 "켬"을 표현할 수 없다).
                prefs[KEY_ENABLED] = toggleable.filter { !it.defaultEnabled && next.isEnabled(it) }.map { it.name }.toSet()
                prefs[KEY_VOICE] = next.voiceEnabled
                // 기본값과 같으면 지운다: 기본값이 바뀌면(번들 재생성 때 길 안내 켬) 고른 적 없는 사용자는 새 기본값을 따른다.
                if (next.guidanceVoice == FeedbackSettings.GUIDANCE_VOICE_DEFAULT) prefs.remove(KEY_GUIDANCE) else prefs[KEY_GUIDANCE] = next.guidanceVoice
                if (next.sendCourseToNavi == FeedbackSettings.SEND_COURSE_TO_NAVI_DEFAULT) prefs.remove(KEY_SEND_TO_NAVI) else prefs[KEY_SEND_TO_NAVI] = next.sendCourseToNavi
                val url = ServerUrlPolicy.validate(next.courseServerUrl, allowCleartext)
                when {
                    url == null -> logger.w(TAG, "허용되지 않는 서버 주소, 이전 값 유지")
                    url == (ServerUrlPolicy.validate(defaultServerUrl, allowCleartext = true) ?: defaultServerUrl) -> prefs.remove(KEY_SERVER)
                    url != current.courseServerUrl -> prefs[KEY_SERVER] = url
                }
            }
        } catch (e: IOException) {
            logger.e(TAG, "설정 저장 실패", e)
        }
    }

    /**
     * 사용자가 고른 값이 있으면 그 값, 없으면 [FeedbackType.defaultEnabled]. 옛 버전은 끈 목록([KEY_DISABLED])만 저장했으므로
     * 그 선택은 그대로 지키고, 기본값이 바뀐 타입은 켠 기록([KEY_ENABLED])이 없으면 새 기본값을 따른다.
     */
    private fun Preferences.toSettings(): FeedbackSettings {
        val disabled = this[KEY_DISABLED].orEmpty()
        val explicitlyEnabled = this[KEY_ENABLED].orEmpty()
        return FeedbackSettings(
            enabled = FeedbackType.entries.associateWith {
                when {
                    !it.userToggleable -> true
                    it.name in disabled -> false
                    it.name in explicitlyEnabled -> true
                    else -> it.defaultEnabled
                }
            },
            voiceEnabled = this[KEY_VOICE] ?: true,
            guidanceVoice = this[KEY_GUIDANCE] ?: FeedbackSettings.GUIDANCE_VOICE_DEFAULT,
            sendCourseToNavi = this[KEY_SEND_TO_NAVI] ?: FeedbackSettings.SEND_COURSE_TO_NAVI_DEFAULT,
            courseServerUrl = this[KEY_SERVER]?.let { ServerUrlPolicy.validate(it, allowCleartext) } ?: defaultServerUrl,
        )
    }

    private companion object {
        const val TAG = "Settings"
        val KEY_DISABLED = stringSetPreferencesKey("disabled_feedback")
        val KEY_ENABLED = stringSetPreferencesKey("enabled_feedback")
        val KEY_VOICE = booleanPreferencesKey("voice_enabled")
        val KEY_GUIDANCE = booleanPreferencesKey("guidance_voice")
        val KEY_SEND_TO_NAVI = booleanPreferencesKey("send_course_to_navi")
        val KEY_SERVER = stringPreferencesKey("course_server_url")
        val KEY_MIGRATED_SERVER = booleanPreferencesKey("server_url_migrated_v2")
        /** 예전 debug 빌드의 기본 주소(에뮬레이터 → 호스트 PC). */
        const val LEGACY_DEFAULT_SERVER_URL = "http://10.0.2.2:8000"
    }
}
