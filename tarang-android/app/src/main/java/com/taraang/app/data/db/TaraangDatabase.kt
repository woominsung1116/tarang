package com.taraang.app.data.db

import android.content.Context
import androidx.room.Database
import androidx.room.Room
import androidx.room.RoomDatabase
import androidx.room.migration.Migration
import androidx.room.withTransaction
import androidx.sqlite.db.SupportSQLiteDatabase

/**
 * 마이그레이션 정책: 주행 기록은 사용자가 쌓은 연습 이력이라 지우지 않는다.
 * - fallbackToDestructiveMigration은 쓰지 않는다. 스키마를 바꾸면 version을 올리고 `Migration(n, n+1)`을 추가한다.
 * - 내보낸 스키마(app/schemas/.../N.json)는 그 버전이 나간 뒤 고치지 않는다. 1.json·2.json은 동결했다.
 * - 마이그레이션 SQL은 상수 목록([MIGRATION_1_2_SQL])으로 두고, MigrationSqlTest가 N.json으로 만든 SQLite에 그대로 돌려
 *   (1) 기존 행이 남는지 (2) 결과 표 구조가 N+1.json과 같은지 확인한다. 새 버전마다 같은 테스트를 추가한다.
 * - 열 추가는 nullable 또는 기본값이 있는 ALTER TABLE, 그 밖의 변경은 새 테이블 생성 → 복사 → 교체 순서로 한다.
 */
@Database(
    entities = [SessionEntity::class, EventEntity::class, FeelingEntity::class, GoalEntity::class, FacilityPassEntity::class, HomeAreaEntity::class, ParkingResultEntity::class],
    version = 5,
    exportSchema = true,
)
abstract class TaraangDatabase : RoomDatabase() {
    abstract fun sessionDao(): SessionDao
    abstract fun eventDao(): EventDao
    abstract fun feelingDao(): FeelingDao
    abstract fun goalDao(): GoalDao
    abstract fun facilityPassDao(): FacilityPassDao
    abstract fun homeAreaDao(): HomeAreaDao
    abstract fun parkingResultDao(): ParkingResultDao

    companion object {
        private const val NAME = "taraang.db"

        fun create(context: Context): TaraangDatabase =
            Room.databaseBuilder(context.applicationContext, TaraangDatabase::class.java, NAME)
                .addMigrations(MIGRATION_1_2, MIGRATION_2_3, MIGRATION_3_4, MIGRATION_4_5)
                .build()
    }
}

/** v1 → v2: 세션에 코스 스냅샷·코스 거리·진행 거리 열 추가(모두 nullable, 기존 행은 null). */
val MIGRATION_1_2_SQL = listOf(
    "ALTER TABLE `sessions` ADD COLUMN `courseJson` TEXT",
    "ALTER TABLE `sessions` ADD COLUMN `courseDistanceM` INTEGER",
    "ALTER TABLE `sessions` ADD COLUMN `drivenM` REAL",
)

val MIGRATION_1_2 = object : Migration(1, 2) {
    override fun migrate(db: SupportSQLiteDatabase) {
        MIGRATION_1_2_SQL.forEach(db::execSQL)
    }
}

/** v2 → v3: 목표에 4단계 코스 스냅샷 열 추가(nullable, 기존 행은 null = "코스 필요"). */
val MIGRATION_2_3_SQL = listOf(
    "ALTER TABLE `goals` ADD COLUMN `courseJson` TEXT",
)

val MIGRATION_2_3 = object : Migration(2, 3) {
    override fun migrate(db: SupportSQLiteDatabase) {
        MIGRATION_2_3_SQL.forEach(db::execSQL)
    }
}

/** v3 → v4: 감속 시설 판정 표(facility_passes) 추가. 기존 표는 그대로다. SQL은 Room이 내보낸 4.json과 같다(MigrationSqlTest). */
val MIGRATION_3_4_SQL = listOf(
    "CREATE TABLE IF NOT EXISTS `facility_passes` (`rowId` INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL, `sessionId` TEXT NOT NULL, " +
        "`seq` INTEGER NOT NULL, `kind` TEXT NOT NULL, `timestampMs` INTEGER NOT NULL, `speedKmh` REAL NOT NULL, `limitKmh` INTEGER NOT NULL, " +
        "`slowed` INTEGER NOT NULL, `source` TEXT NOT NULL, FOREIGN KEY(`sessionId`) REFERENCES `sessions`(`id`) ON UPDATE NO ACTION ON DELETE CASCADE )",
    "CREATE INDEX IF NOT EXISTS `index_facility_passes_sessionId` ON `facility_passes` (`sessionId`)",
    "CREATE UNIQUE INDEX IF NOT EXISTS `index_facility_passes_sessionId_seq` ON `facility_passes` (`sessionId`, `seq`)",
)

val MIGRATION_3_4 = object : Migration(3, 4) {
    override fun migrate(db: SupportSQLiteDatabase) {
        MIGRATION_3_4_SQL.forEach(db::execSQL)
    }
}

/**
 * v4 → v5: 내 단지 표(home_area, 행 하나)·주차 연습 결과 표(parking_results) 추가 + 세션 최고 추정 속도 열(nullable, 기존 행은 null). 기존 행은 그대로다.
 * v5는 배포 전 이 기능 브랜치 안에서 parking_results가 더해졌다(이전 v5 빌드를 깐 시험 기기는 앱 데이터를 지운 뒤 설치).
 * SQL은 Room이 내보낸 5.json과 같다(MigrationSqlTest).
 */
val MIGRATION_4_5_SQL = listOf(
    "ALTER TABLE `sessions` ADD COLUMN `maxSpeedKmh` REAL",
    "CREATE TABLE IF NOT EXISTS `home_area` (`id` INTEGER NOT NULL, `centerLat` REAL NOT NULL, `centerLon` REAL NOT NULL, " +
        "`radiusM` INTEGER NOT NULL, `createdAtMs` INTEGER NOT NULL, PRIMARY KEY(`id`))",
    "CREATE TABLE IF NOT EXISTS `parking_results` (`sessionId` TEXT NOT NULL, `maneuver` TEXT NOT NULL, `side` TEXT NOT NULL, " +
        "`completed` INTEGER NOT NULL, `shuttles` INTEGER NOT NULL, `durationMs` INTEGER, `reverseStops` INTEGER NOT NULL, " +
        "`stoppedSteers` INTEGER NOT NULL, `wrongWay` INTEGER NOT NULL, `endStraight` INTEGER, `signalLost` INTEGER NOT NULL, PRIMARY KEY(`sessionId`), " +
        "FOREIGN KEY(`sessionId`) REFERENCES `sessions`(`id`) ON UPDATE NO ACTION ON DELETE CASCADE )",
)

val MIGRATION_4_5 = object : Migration(4, 5) {
    override fun migrate(db: SupportSQLiteDatabase) {
        MIGRATION_4_5_SQL.forEach(db::execSQL)
    }
}

/** 여러 쓰기를 한 트랜잭션으로 묶는다. 저장소는 이것만 알고, 테스트에서는 [Direct]로 그냥 실행한다. */
interface TransactionRunner {
    suspend fun <T> run(block: suspend () -> T): T

    companion object {
        val Direct = object : TransactionRunner {
            override suspend fun <T> run(block: suspend () -> T): T = block()
        }
    }
}

fun TaraangDatabase.transactionRunner(): TransactionRunner = object : TransactionRunner {
    override suspend fun <T> run(block: suspend () -> T): T = withTransaction { block() }
}
