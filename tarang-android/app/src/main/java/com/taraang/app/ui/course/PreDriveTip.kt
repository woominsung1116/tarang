package com.taraang.app.ui.course

import com.taraang.app.domain.model.Course
import com.taraang.app.domain.model.PastMistake
import com.taraang.app.domain.model.PastMistakeKind
import com.taraang.app.domain.model.Skill

/**
 * 출발 전 점검 한 문장(템플릿, 자유 생성 없음). 지난 주행의 실수 지점([PastMistake], 주행 중 "내 길 지점 예고"와 같은 출처)이
 * 있으면 그것을, 없으면 이 코스의 연습 기술 하나를 말한다. 문구는 화면이 strings.xml에서 고른다.
 */
sealed interface PreDriveTip {
    data class MissedSignals(val count: Int) : PreDriveTip
    data class HardBrakes(val count: Int) : PreDriveTip
    data class FeltHard(val count: Int) : PreDriveTip
    data class Practice(val skill: Skill) : PreDriveTip

    companion object {
        /** 실수는 방향지시등 → 급제동 → 느낌(실수함·긴장됨) 순으로 하나만. 기록이 없으면 가장 많이 나오는 기술(같으면 앞 순서). */
        fun of(lastMistakes: List<PastMistake>, course: Course): PreDriveTip? {
            val byKind = lastMistakes.groupingBy { it.kind }.eachCount()
            byKind[PastMistakeKind.SIGNAL_MISSED]?.let { return MissedSignals(it) }
            byKind[PastMistakeKind.HARD_BRAKE]?.let { return HardBrakes(it) }
            val felt = (byKind[PastMistakeKind.FELT_MISTAKE] ?: 0) + (byKind[PastMistakeKind.FELT_TENSE] ?: 0)
            if (felt > 0) return FeltHard(felt)
            val skill = Skill.entries
                .filter { (course.skillCounts[it] ?: 0) > 0 }
                .maxByOrNull { course.skillCounts[it] ?: 0 }
            return skill?.let(::Practice)
        }
    }
}
