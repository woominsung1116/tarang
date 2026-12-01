package com.taraang.app.data.course

import android.content.res.AssetManager
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import java.io.File
import java.io.FileNotFoundException

@Serializable
private data class CacheEnvelope(val savedAtMs: Long, val body: String)

/**
 * filesDir 아래 단계별 파일 하나(최대 4개). 저장 시각을 함께 담는다.
 * 임시 파일에 쓰고 rename해서 쓰다 죽어도 반쪽 파일이 남지 않게 한다. 형식이 깨진 파일은 없는 것으로 본다.
 */
class FileCourseCache(private val dir: File) : CourseCacheStore {

    override suspend fun read(level: Int): CachedCourses? = readFile(fileFor(level))

    override suspend fun write(level: Int, entry: CachedCourses) = writeFile("courses_L$level.json", entry)

    private suspend fun readFile(file: File): CachedCourses? = withContext(Dispatchers.IO) {
        // 우리가 쓴 파일은 한도 안이다. 그보다 크면 손상·변조로 보고 읽지 않는다.
        if (!file.exists() || file.length() > MAX_FILE_BYTES) return@withContext null
        runCatching { CourseJson.json.decodeFromString(CacheEnvelope.serializer(), file.readText()) }
            .getOrNull()
            ?.let { CachedCourses(it.body, it.savedAtMs) }
    }

    private suspend fun writeFile(name: String, entry: CachedCourses) = withContext(Dispatchers.IO) {
        if (entry.body.length > MAX_BODY_CHARS) error("캐시 본문이 너무 큼")
        dir.mkdirs()
        val tmp = File(dir, "$name.tmp")
        tmp.writeText(CourseJson.json.encodeToString(CacheEnvelope.serializer(), CacheEnvelope(entry.savedAtMs, entry.body)))
        if (!tmp.renameTo(File(dir, name))) {
            tmp.delete()
            error("캐시 파일 교체 실패")
        }
    }

    private fun fileFor(level: Int) = File(dir, "courses_L$level.json")

    /** 캐시 파일을 모두 지운다(기록 전체 삭제). 다음 요청이 다시 받는다. */
    suspend fun clear() = withContext(Dispatchers.IO) {
        dir.listFiles()?.forEach { it.delete() }
        Unit
    }

    /** 연습 장소 마지막 성공 응답(4.4). 코스 캐시와 같은 폴더·형식·한도의 파일 하나. */
    val places: PlaceCacheStore = object : PlaceCacheStore {
        override suspend fun read(): CachedCourses? = readFile(File(dir, PLACES_FILE))
        override suspend fun write(entry: CachedCourses) = writeFile(PLACES_FILE, entry)
    }

    private companion object {
        const val PLACES_FILE = "places.json"
        /** 코스 5개 응답은 수십 KB. 비정상적으로 큰 응답이 저장소를 채우지 않게 막는다. */
        const val MAX_BODY_CHARS = 2_000_000
        /** UTF-8 한글 3바이트 + JSON 이스케이프 여유. */
        const val MAX_FILE_BYTES = 8L * 1024 * 1024
    }
}

class AssetBundledCourses(private val assets: AssetManager, private val path: String = DEFAULT_PATH) : BundledCourseSource {

    override suspend fun read(): String? = withContext(Dispatchers.IO) {
        try {
            assets.open(path).bufferedReader().use { it.readText() }
        } catch (e: FileNotFoundException) {
            null
        }
    }

    companion object {
        const val DEFAULT_PATH = "courses/demo_pnu.json"
        /** 시연 목표(4단계 코스 1개 + `demoGoal`). 1~3단계 번들과 따로 둬 생성 스크립트가 리허설한 번들을 건드리지 않게 한다. */
        const val DEMO_GOAL_PATH = "courses/demo_goal.json"
    }
}
