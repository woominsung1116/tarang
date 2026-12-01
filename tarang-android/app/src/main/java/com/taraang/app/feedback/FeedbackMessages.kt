package com.taraang.app.feedback

import com.taraang.app.domain.model.DataConfidence
import com.taraang.app.domain.model.Maneuver
import com.taraang.app.domain.model.ParkingManeuver
import com.taraang.app.domain.model.ParkingSide
import com.taraang.app.domain.model.Skill
import com.taraang.app.domain.signal.WarningType

/**
 * 주행 중 음성 문구. 짧고 차분하게, 한 문장 위주로 쓴다(IDEA 3.4).
 * 문구는 여기서만 만든다.
 */
object FeedbackMessages {

    fun newWarning(warning: WarningType): String = newWarnings(listOf(warning))

    /** 한 번에 켜진 경고는 한 문장으로 묶는다(따로 말하면 두 번째가 첫 번째를 끊는다). */
    fun newWarnings(warnings: List<WarningType>): String =
        "${warnings.joinToString("·") { it.label }} 경고가 켜졌어요. 급하게 조작하지 말고 안전한 곳에 세운 뒤 확인하세요."

    const val SCHOOL_ZONE_AHEAD = "곧 어린이보호구역이에요. 시속 30 이하로 천천히요."

    /** [limitKmh]는 판정에 쓴 그 지점 제한속도(모르면 30). 20이나 야간 50인 구역에서 "30"이라고 말하지 않게. */
    fun schoolZoneSpeed(limitKmh: Int): String = "어린이보호구역이에요. 시속 $limitKmh 이하로 천천히요."
    const val SPEED_LIMIT = "제한속도보다 빨라요. 조금만 속도를 줄여 주세요."

    /** 장소 연습 세션의 권장 상한 초과. 법정 제한속도가 아니라 "권해요"로 말한다. */
    fun placeSpeed(capKmh: Int): String = "시속 $capKmh 이하로 천천히 다니는 걸 권해요."

    // 주차 연습(ARCHITECTURE.md 5장 "주차 연습"): 한 문장 정보 단위 4개 이하, 단계 문장은 멈췄을 때만. 차종마다 다른 눈 기준은 단정하지 않는다.
    /**
     * 단계에 들어갈 때 한 번(멈춰 있을 때만) 하는 문장. [side]는 목표 칸(평행은 연석, 출차는 나갈 쪽: 뒤로 출차는 핸들을 반대로 말한다).
     * 문장이 없는 단계는 null(앞 단계 문장이 대신하거나 끝 단계). 근거는 조사 문서 5.2 표의 각 행. 차마다 다른 눈 기준(어깨·미러·거리)은
     * 단정하지 않고 결과("칸을 조금 지나서", "칸과 나란하면")로 말한다(조사 문서 1.7).
     */
    fun parkingStep(maneuver: ParkingManeuver, step: ParkingStep, side: ParkingSide): String? {
        val t = side.label
        val o = side.opposite.label
        return when (maneuver) {
            ParkingManeuver.REVERSE_BAY -> when (step) {
                ParkingStep.READY -> "칸 옆으로 천천히 가세요."
                ParkingStep.APPROACH -> "칸을 조금 지나서 멈춰요."
                ParkingStep.PULL_FORWARD -> "${o} 끝까지, 조금 앞으로."
                ParkingStep.REVERSE_TURN -> "후진, ${t} 끝까지."
                ParkingStep.ALIGN -> "차가 칸과 나란하면 핸들 풀어요."
                ParkingStep.STRAIGHT_BACK -> "곧게 천천히, 끝에서 P단."
                else -> null
            }
            ParkingManeuver.FORWARD_BAY -> when (step) {
                ParkingStep.READY -> "칸에서 넓게, 천천히 가세요."
                ParkingStep.APPROACH -> "칸 앞 모서리 지나서 꺾어요."
                ParkingStep.ENTER -> "${t} 끝까지, 들어가며 풀어요."
                ParkingStep.FINISH -> "곧게, 끝에서 멈춰요."
                else -> null
            }
            ParkingManeuver.PARALLEL -> when (step) {
                ParkingStep.READY -> "앞차와 나란히, 조금 띄워요."
                ParkingStep.ALIGN_FORWARD -> "앞차와 나란히 멈추고 후진."
                ParkingStep.ENTER -> "${t} 끝까지 후진."
                ParkingStep.STRAIGHT -> "핸들 풀고 조금 뒤로."
                ParkingStep.COUNTER -> "${o} 끝까지 후진."
                ParkingStep.FINISH -> "핸들 풀고 앞뒤 맞춰요."
                else -> null
            }
            ParkingManeuver.EXIT_FORWARD -> when (step) {
                ParkingStep.READY -> "곧게 나가요, 아직 꺾지 마요."
                ParkingStep.TURN_OUT -> "옆 차를 지나면 ${t}."
                else -> null
            }
            ParkingManeuver.EXIT_REVERSE -> when (step) {
                ParkingStep.READY -> "곧게 뒤로, 앞이 쓸릴 수 있어요."
                ParkingStep.TURN_OUT -> "${o} 끝까지, 천천히."
                else -> null
            }
            ParkingManeuver.EXIT_PARALLEL -> when (step) {
                ParkingStep.READY -> "곧게 조금 뒤로 가요."
                ParkingStep.TURN_OUT -> "${t} 끝까지, 어깨 확인."
                else -> null
            }
        }
    }

    /** 재조정(진입 중 반대 기어)에서 되돌아갈 때 한 번. 근거: 조사 문서 5.2 A·B 아래 주석, C는 같은 뜻. */
    fun parkingRetry(maneuver: ParkingManeuver): String = when (maneuver) {
        ParkingManeuver.FORWARD_BAY -> "괜찮아요, 빼서 다시."
        ParkingManeuver.PARALLEL -> "괜찮아요, 앞으로 빼서 다시."
        else -> "괜찮아요, 앞으로 조금."
    }
    const val PARKING_INTRO_REVERSE = "뒤가 갈 쪽으로 핸들을 돌려요."
    fun parkingWrongWay(side: ParkingSide): String = "반대예요, ${side.label}."
    const val PARKING_CENTER = "핸들 가운데로."
    const val PARKING_WHEELS_STRAIGHT = "바퀴 정렬."
    const val PARKING_DONE = "끝까지 왔어요."
    const val PARKING_DONE_CENTER = "핸들 가운데로 두세요."

    /** 장소 연습 세션에서 장소를 벗어났다(음성은 짧게, 종료 안내는 화면 drive_notice_left_place). 종료는 운전자가 정한다. */
    const val PLACE_LEFT = "장소 밖으로 나온 것 같아요."
    const val TURN_SIGNAL = "깜빡이를 켜 주세요."
    const val HARD_BRAKE_REPEAT = "브레이크를 조금 일찍, 부드럽게 밟아 보세요."

    /**
     * confidence는 신호등 데이터 근거다. UNKNOWN을 어려운 쪽으로 보는 것은 좌회전·유턴뿐이다(ARCHITECTURE.md 4.1).
     */
    fun skillPreview(maneuver: Maneuver): String {
        val unknownSignal = maneuver.skill == Skill.LEFT_TURN_UNKNOWN ||
            (maneuver.confidence == DataConfidence.UNKNOWN && (maneuver.skill == Skill.LEFT_TURN_SIGNALIZED || maneuver.skill == Skill.U_TURN))
        return if (unknownSignal) {
            val what = if (maneuver.skill == Skill.U_TURN) "유턴" else "좌회전"
            "곧 신호가 확인되지 않은 ${what}이에요. 천천히 살피고 도세요."
        } else {
            "곧 오늘 연습할 ${spoken(maneuver.skill)} 구간이에요."
        }
    }

    /** 음성으로 읽는 사용자 지점 이름의 최대 길이. 저장 검증(`UiConfig.SPOT_LABEL_MAX`)과 같다(`FeedbackContractTest`가 확인). */
    const val KNOWN_SPOT_LABEL_MAX = 30

    /** 내 길 지점 예고. 조사 문제를 피하려고 문장 끝을 "구간이에요 / 지점이에요 / 곳이에요"로 고정한다. */
    fun knownSpot(kind: KnownSpotKind, maneuver: Maneuver?, label: String?): String = when (kind) {
        KnownSpotKind.USER_MARKED -> cleanLabel(label)?.let { "곧 표시해 두신 $it 지점이에요. 천천히 살피세요." } ?: "곧 표시해 두신 지점이에요. 천천히 살피세요."
        KnownSpotKind.PAST_SIGNAL_MISS -> "곧 지난번 깜빡이를 놓친 ${spokenOrPlace(maneuver)}이에요. 미리 켜 주세요."
        KnownSpotKind.PAST_MISTAKE -> "곧 지난번 실수했다고 적은 ${spokenOrPlace(maneuver)}이에요. 천천히요."
        KnownSpotKind.PAST_HARD_BRAKE -> "곧 지난번 급하게 멈춘 곳이에요. 미리 천천히 줄여 주세요."
        KnownSpotKind.PAST_TENSE -> "곧 지난번 긴장됐던 ${spokenOrPlace(maneuver)}이에요. 천천히요."
    }

    /** [knownSpot] 문장이 그 회전 지점의 이름(우회전 구간 등)을 말하는가. 표시해 둔 지점·급하게 멈춘 곳은 말하지 않는다. */
    fun knownSpotNamesTurn(kind: KnownSpotKind, maneuver: Maneuver?): Boolean =
        maneuver != null && kind != KnownSpotKind.USER_MARKED && kind != KnownSpotKind.PAST_HARD_BRAKE

    // ---- 길 안내(ARCHITECTURE.md 5장 "길 안내"). 숫자는 100m 단위로 반올림하고 단위는 한글("미터")로 쓴다(음성 엔진이 "m"을 영어로 읽지 않게).

    /** 먼 예고. [distanceM]은 반올림 전 거리. */
    fun guidanceFar(kind: GuidanceTurn, distanceM: Double): String = "${roundedMeters(distanceM)}미터 앞에서 ${kind.nounIs}."

    /**
     * 회전 임박 안내. [lead]는 이 회전에 대해 따로 하려던 예고(연습 기술·내 길 지점, 없으면 null)로, 합쳐 한 문장으로 한다
     * (같은 회전에 예고와 임박 안내가 따로 나오지 않게). 예고가 이 회전 이름을 말하지 않으면([leadNamesTurn] false: 표시해 둔 지점,
     * 급하게 멈춘 곳) "곧 {회전}이에요."를 앞에 두고 예고는 "곧"을 떼어 뒤에 잇는다: 임박 안내는 항상 회전 방향을 말한다.
     * 사용자 지점 이름에 다른 회전 이름이 들어 있을 수 있어 글자로 판단하지 않는다. [then]은 바로 이어지는 다음 회전.
     * [signal]이면(맞는 깜빡이가 아직 안 켜짐) "깜빡이를 켜 주세요."를 덧붙인다. 그래도 안 켠 채 50m 안에 들면
     * 깜빡이 안내([TURN_SIGNAL])가 한 번 더 따로 말한다.
     */
    fun guidanceNear(kind: GuidanceTurn, then: GuidanceTurn?, lead: String?, signal: Boolean, thenLead: String? = null, leadNamesTurn: Boolean = false): String {
        val plain = if (then != null) "곧 ${kind.verb} 뒤 바로 ${then.nounIs}." else "곧 ${kind.nounIs}."
        // 길면 줄인다: 이어지는 회전의 예고 → 예고의 뒷문장 → 예고 순으로 뺀다(GUIDANCE_NEAR_MAX_CHARS).
        val options = sequenceOf(
            compose(plain, then, lead, thenLead, leadNamesTurn),
            compose(plain, then, lead, null, leadNamesTurn),
            compose(plain, then, lead?.firstSentence(), null, leadNamesTurn),
            plain,
        ).distinct().map { first -> if (signal && !first.contains("깜빡이")) "$first $TURN_SIGNAL" else first }
        return options.firstOrNull { it.length <= GUIDANCE_NEAR_MAX_CHARS } ?: options.last()
    }

    /**
     * 임박 문장 최대 글자 수. 임박 안내는 깜빡이 재안내 시점(50m) 약 6.5초 전에 나가고, 재안내는 회전 20m 전까지만 나갈 수 있다.
     * 50자는 Pleos TTS 에뮬레이터 실측(11~43자 문장: 약 0.19초 + 글자당 0.123초)으로 약 6.3초라 50km/h에서도 재안내가 회전 전에 나온다
     * (`GuidanceTest`의 발화 길이 모형 시험). 실차 TTS 속도는 미검증.
     */
    const val GUIDANCE_NEAR_MAX_CHARS = 50

    private fun compose(plain: String, then: GuidanceTurn?, lead: String?, thenLead: String?, leadNamesTurn: Boolean): String = when {
        // 이어지는 회전: 두 회전을 한 문장으로, 각 회전의 예고는 "곧"을 떼고 뒤에 잇는다.
        then != null -> listOfNotNull(plain, lead?.withoutSoon(), thenLead?.withoutSoon()).joinToString(" ")
        lead != null && leadNamesTurn -> lead
        lead != null -> "$plain ${lead.withoutSoon()}"
        else -> plain
    }

    /** 첫 문장만("…요." 까지). */
    private fun String.firstSentence(): String = indexOf(". ").let { if (it < 0) this else substring(0, it + 1) }

    private fun String.withoutSoon(): String = removePrefix("곧 ")

    const val GUIDANCE_STRAIGHT = "한동안 직진이에요. 차로를 지키며 편하게 가세요."
    const val GUIDANCE_ARRIVE = "곧 코스 끝이에요. 안전한 곳에 세워 주세요."
    const val GUIDANCE_OFF_COURSE = "코스에서 벗어났어요. 화면의 코스 선으로 돌아와 주세요."
    const val GUIDANCE_BACK_ON_COURSE = "코스로 돌아왔어요."

    /** 아직 코스에 오르기 전 출발점 안내. */
    fun guidanceToStart(distanceM: Double): String =
        if (distanceM >= 1_000) {
            "출발점이 1킬로미터 넘게 떨어져 있어요. 지도에 표시된 출발점으로 가 주세요."
        } else {
            "출발점까지 약 ${roundedMeters(distanceM)}미터예요. 지도에 표시된 출발점으로 가 주세요."
        }

    /** 100m 단위 반올림, 최소 100. */
    internal fun roundedMeters(distanceM: Double): Int = maxOf(100, ((distanceM + 50) / 100).toInt() * 100)

    /** 사용자 입력이라 음성으로 읽기 전에 한 번 더 정리한다: 제어문자 제거, 앞뒤 공백 제거, [KNOWN_SPOT_LABEL_MAX]자로 자름. 비면 null. */
    internal fun cleanLabel(label: String?): String? =
        label?.filterNot { it.isISOControl() || Character.getType(it) == Character.FORMAT.toInt() }?.trim()?.take(KNOWN_SPOT_LABEL_MAX)?.trim()?.ifEmpty { null }

    private fun spokenOrPlace(maneuver: Maneuver?): String = maneuver?.let { "${spoken(it.skill)} 구간" } ?: "곳"

    /** 길 안내의 회전 종류와 그 말(명사 "우회전", 이어 말하기 "우회전한"). */
    enum class GuidanceTurn(val noun: String, val verb: String) {
        RIGHT("우회전", "우회전한"),
        LEFT("좌회전", "좌회전한"),
        UTURN("유턴", "유턴한"),
        ROUNDABOUT("회전교차로", "회전교차로를 지난"),
        ;

        /** "우회전이에요", "회전교차로예요": 끝 글자 받침에 맞춘 서술격 조사. */
        val nounIs: String get() = noun + copula(noun)
    }

    /** 받침이 있으면 "이에요", 없으면 "예요". 한글 음절이 아니면 "이에요". */
    internal fun copula(word: String): String {
        val last = word.lastOrNull() ?: return "이에요"
        return if (last in '가'..'힣' && (last - '가') % 28 == 0) "예요" else "이에요"
    }

    /** 화면 라벨과 달리 귀로 듣기 좋은 말. */
    private fun spoken(skill: Skill): String = when (skill) {
        Skill.RIGHT_TURN -> "우회전"
        Skill.LEFT_TURN_SIGNALIZED -> "신호 좌회전"
        Skill.LEFT_TURN_UNKNOWN -> "좌회전"
        Skill.U_TURN -> "유턴"
        Skill.ROUNDABOUT -> "회전교차로"
        Skill.MERGE -> "합류"
        Skill.SCHOOL_ZONE -> "어린이보호구역"
        Skill.UNDERGROUND_PARKING -> "지하주차장 진입"
    }
}
