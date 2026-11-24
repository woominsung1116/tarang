package com.taraang.app.data

import com.taraang.app.core.AppError
import com.taraang.app.core.AppResult
import com.taraang.app.core.Logger
import com.taraang.app.data.db.CourseSnapshot
import com.taraang.app.data.db.GoalDao
import com.taraang.app.data.db.GoalEntity
import com.taraang.app.domain.model.CourseSource
import com.taraang.app.domain.model.GoalRoute
import com.taraang.app.domain.model.HardSpot
import com.taraang.app.domain.model.Skill
import com.taraang.app.feedback.START
import com.taraang.app.feedback.north
import com.taraang.app.feedback.testCourse
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** 목표와 4단계 코스를 함께 저장·삭제한다(ARCHITECTURE.md 6장). */
class GoalRepositoryImplTest {

    private class MemoryGoalDao : GoalDao {
        val rows = MutableStateFlow<List<GoalEntity>>(emptyList())
        override fun observeAll(): Flow<List<GoalEntity>> = rows
        override suspend fun upsert(goal: GoalEntity) {
            rows.value = rows.value.filterNot { it.id == goal.id } + goal
        }
        override suspend fun delete(id: String): Int = rows.value.count { it.id == id }.also { rows.value = rows.value.filterNot { it.id == id } }
        override suspend fun courseJsons(): List<String> = rows.value.mapNotNull { it.courseJson }
    }

    private val dao = MemoryGoalDao()
    private val repo = GoalRepositoryImpl(dao, Logger.Noop)

    private val arrival = START.north(2_000.0)
    private val goal = GoalRoute("g", "회사", START, arrival, mapOf(Skill.RIGHT_TURN to 1), listOf(HardSpot("h", START.north(500.0), "좌회전")), 1)
    private val course = testCourse(lengthM = 2_000.0).copy(id = "L4-G-x", level = 4, destination = arrival)

    @Test
    fun `goal with its level 4 course round trips, including the destination, as a saved goal course`() = runBlocking {
        assertEquals(AppResult.Ok(Unit), repo.save(goal.copy(course = course)))
        // 저장한 "내 길"은 대체 코스(BUNDLED 등)가 아니라 SERVER 출처로 읽힌다(배지·서버 미연결 안내를 붙이지 않게).
        val asSaved = course.copy(source = CourseSource.SERVER)
        assertEquals(goal.copy(course = asSaved), repo.goals.first().single())
        assertEquals(listOf(asSaved), dao.courseJsons().map { CourseSnapshot.decode(it) })
    }

    @Test
    fun `goal without a course is stored as needing one`() = runBlocking {
        repo.save(goal)
        assertNull(dao.rows.value.single().courseJson)
        assertNull(repo.goals.first().single().course)
    }

    @Test
    fun `a course that is not level 4 or does not match the goal ends is rejected`() = runBlocking {
        val bad = listOf(
            course.copy(level = 3),
            course.copy(origin = START.north(-400.0)),
            course.copy(destination = arrival.north(400.0)),
        )
        bad.forEach { c -> assertTrue(c.toString(), (repo.save(goal.copy(course = c)) as AppResult.Err).error is AppError.InvalidInput) }
        assertTrue(dao.rows.value.isEmpty())
        // 반올림(약 100m) 정도의 차이는 같은 경로다.
        assertEquals(AppResult.Ok(Unit), repo.save(goal.copy(course = course.copy(origin = START.north(250.0), destination = arrival.north(-250.0)))))
    }

    @Test
    fun `deleting the goal removes its course too`() = runBlocking {
        repo.save(goal.copy(course = course))
        repo.delete(goal.id)
        assertTrue(dao.courseJsons().isEmpty())
        assertTrue(repo.goals.first().isEmpty())
    }

    @Test
    fun `broken course snapshot reads as needing a course`() = runBlocking {
        repo.save(goal.copy(course = course))
        dao.rows.value = dao.rows.value.map { it.copy(courseJson = "{nope") }
        assertNull(repo.goals.first().single().course)
    }

    @Test
    fun `snapshot keeps old round trip rows readable and stores a destination only when it differs`() {
        val loop = testCourse()
        val loopJson = CourseSnapshot.encode(loop)
        assertTrue(!loopJson.contains("destination"))
        assertEquals(loop, CourseSnapshot.decode(loopJson))
        assertEquals(arrival, CourseSnapshot.decode(CourseSnapshot.encode(course))?.destination)
    }
}
