package com.taraang.app.audio

import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import com.taraang.app.core.Logger
import com.taraang.app.domain.model.FeedbackType

/**
 * 알림음 플레이어(두 음성 경로가 함께 쓴다). [Earcons]가 정한 소리를 코드로 합성해 [AudioTrack]으로 낸다.
 * 음성과 같은 오디오 용도(USAGE_ASSISTANCE_NAVIGATION_GUIDANCE)로 내서 차량의 같은 음량 그룹(내비 안내)으로 나간다.
 * 알림 용도로 내면 알림 음량 그룹으로 따로 나가 음성보다 작게 묻힌다. 포커스는 [SpeechQueue]가 이미 잡은 것 안에서 낸다.
 * 소리마다 트랙 하나를 만들어 두고 다시 쓴다. 메인 스레드에서 부른다. 실패하면 한 번만 기록하고 소리 없이 넘어간다(문장은 그대로 나간다).
 */
class ToneEarconPlayer(private val logger: Logger) : EarconPlayer {
    private val attributes = AudioAttributes.Builder()
        .setUsage(AudioAttributes.USAGE_ASSISTANCE_NAVIGATION_GUIDANCE)
        .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
        .build()
    private val tracks = HashMap<Earcon, AudioTrack>()
    private var failureLogged = false

    override fun play(type: FeedbackType, alert: Boolean) {
        val earcon = Earcons.forType(type, alert) ?: return
        try {
            val track = tracks.getOrPut(earcon) { build(earcon) }
            // 정적 트랙은 멈춘 뒤 데이터를 다시 읽어야 처음부터 난다.
            if (track.playState != AudioTrack.PLAYSTATE_STOPPED) track.stop()
            track.reloadStaticData()
            track.play()
        } catch (e: Exception) {
            if (!failureLogged) {
                failureLogged = true
                logger.w(TAG, "알림음 재생 실패 ${type.name}", e)
            }
        }
    }

    fun release() {
        tracks.values.forEach { runCatching { it.release() } }
        tracks.clear()
    }

    private fun build(earcon: Earcon): AudioTrack {
        val pcm = Earcons.pcm(earcon)
        val track = AudioTrack.Builder()
            .setAudioAttributes(attributes)
            .setAudioFormat(
                AudioFormat.Builder()
                    .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                    .setSampleRate(Earcons.SAMPLE_RATE)
                    .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                    .build(),
            )
            .setTransferMode(AudioTrack.MODE_STATIC)
            .setBufferSizeInBytes(pcm.size * 2)
            .build()
        val written = track.write(pcm, 0, pcm.size)
        if (written != pcm.size) {
            track.release()
            error("알림음 쓰기 $written/${pcm.size}")
        }
        return track
    }

    private companion object {
        const val TAG = "Earcon"
    }
}
