package com.taraang.app.data

import com.taraang.app.core.AppError
import com.taraang.app.core.AppResult
import com.taraang.app.core.Geo
import com.taraang.app.core.Logger
import com.taraang.app.core.runCatchingApp
import com.taraang.app.data.db.HomeAreaDao
import com.taraang.app.data.db.toDomain
import com.taraang.app.data.db.toEntity
import com.taraang.app.domain.model.HomeArea
import com.taraang.app.domain.repository.HomeAreaRepository
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.catch
import kotlinx.coroutines.flow.map

/** 내 단지 저장소(Room `home_area`, 행 하나). 저장소 경계에서 좌표·반경을 검증한다(화면 입력을 믿지 않는다). */
class HomeAreaRepositoryImpl(
    private val dao: HomeAreaDao,
    private val logger: Logger,
) : HomeAreaRepository {

    override val area: Flow<HomeArea?> = dao.observe()
        .map { it?.toDomain() }
        .catch { e ->
            logger.e(TAG, "내 단지 읽기 실패", e)
            emit(null)
        }

    override suspend fun save(area: HomeArea): AppResult<Unit> {
        val c = area.center
        if (c.lat.isNaN() || c.lon.isNaN() || !Geo.isInKorea(c)) return AppResult.Err(AppError.InvalidInput("단지 좌표 범위"))
        if (area.radiusM !in HomeArea.RADIUS_CHOICES_M) return AppResult.Err(AppError.InvalidInput("단지 반경"))
        return runCatchingApp({ AppError.Storage(it.javaClass.simpleName) }) { dao.upsert(area.toEntity()) }
    }

    /** 지울 때 지난 내 단지 세션에 남은 단지 좌표(스냅샷·기록 위치)도 비운다. 기록 자체는 남긴다. */
    override suspend fun delete(): AppResult<Unit> =
        runCatchingApp({ AppError.Storage(it.javaClass.simpleName) }) {
            dao.forgetHomeSessionSnapshots()
            dao.forgetHomeSessionEventPositions()
            dao.deleteAll()
            Unit
        }

    private companion object {
        const val TAG = "HomeAreaRepo"
    }
}
