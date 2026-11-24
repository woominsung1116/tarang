package com.taraang.app.data

import com.taraang.app.core.AppError
import com.taraang.app.core.AppResult
import com.taraang.app.core.Geo
import com.taraang.app.core.Logger
import com.taraang.app.core.runCatchingApp
import com.taraang.app.data.db.GoalDao
import com.taraang.app.data.db.toDomain
import com.taraang.app.data.db.toEntity
import com.taraang.app.domain.model.GoalRoute
import com.taraang.app.domain.model.LevelProgress
import com.taraang.app.domain.repository.GoalRepository
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.catch
import kotlinx.coroutines.flow.map

class GoalRepositoryImpl(
    private val dao: GoalDao,
    private val logger: Logger,
) : GoalRepository {

    override val goals: Flow<List<GoalRoute>> = dao.observeAll()
        .map { list -> list.map { it.toDomain() } }
        .catch { e ->
            logger.e(TAG, "목표 경로 읽기 실패", e)
            emit(emptyList())
        }

    override suspend fun save(goal: GoalRoute): AppResult<Unit> {
        if (goal.name.isBlank() || goal.name.length > MAX_NAME_LENGTH) return AppResult.Err(AppError.InvalidInput("이름 길이"))
        if (!Geo.isInKorea(goal.origin) || !Geo.isInKorea(goal.destination)) return AppResult.Err(AppError.InvalidInput("좌표 범위"))
        goal.course?.let { course ->
            // 출발·도착을 고친 뒤 옛 코스가 남지 않게 저장소 경계에서 막는다(ARCHITECTURE.md 6장).
            if (course.level != LevelProgress.MAX_LEVEL) return AppResult.Err(AppError.InvalidInput("목표 코스 단계"))
            if (Geo.distanceM(course.origin, goal.origin) > COURSE_MATCH_M || Geo.distanceM(course.destination, goal.destination) > COURSE_MATCH_M) {
                return AppResult.Err(AppError.InvalidInput("목표 코스가 출발·도착과 다름"))
            }
        }
        return runCatchingApp({ AppError.Storage(it.javaClass.simpleName) }) { dao.upsert(goal.toEntity()) }
    }

    override suspend fun delete(goalId: String): AppResult<Unit> =
        runCatchingApp({ AppError.Storage(it.javaClass.simpleName) }) { dao.delete(goalId); Unit }

    private companion object {
        const val TAG = "GoalRepo"
        const val MAX_NAME_LENGTH = 40
        /** 목표 코스의 출발·도착이 목표와 이 거리 안이어야 한다. 서버는 소수점 3자리(약 100m)로 반올림한 좌표로 경로를 만든다. */
        const val COURSE_MATCH_M = 300.0
    }
}
