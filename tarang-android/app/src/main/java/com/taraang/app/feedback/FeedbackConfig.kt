package com.taraang.app.feedback

/**
 * 피드백 판정 임계값. ARCHITECTURE.md 5장의 값을 한곳에 모은다.
 * 각 값 옆에 근거를 적는다. 출처: hyundai/docs/research/FACT_CHECK_20261022.md.
 * "코칭 가설값"은 법·공단 근거가 없는 값이라 시험 주행 로그를 리플레이해 조정한다.
 */
data class FeedbackConfig(
    // 발화 제한
    val minGapMs: Long = 20_000, // 코칭 가설값
    val maxMessagesPerDrive: Int = 12, // 코칭 가설값
    val sameTypeCooldownMs: Long = 60_000, // 코칭 가설값
    val silentNearTurnM: Double = 20.0, // 코칭 가설값: 회전 조작 중에는 말하지 않는다
    /** 코칭 가설값: 깜빡이 안내는 최소 간격을 건너뛰므로 따로 상한을 둬 [maxMessagesPerDrive]의 나머지를 높은 우선순위 몫으로 남긴다. */
    val maxTurnSignalNagsPerDrive: Int = 6,
    /** 코칭 가설값: 깜빡이 안내 바로 뒤에 다른 안내가 붙지 않게 쉬는 시간. */
    val afterNagBreathMs: Long = 3_000,
    /**
     * 코칭 가설값: 안내한 회전을 아직 지나지 않았는데 회전 id가 새로 생기면(TBT 종류 흔들림·거리 튐) 이 시간 안에는 다시 말하지 않는다.
     * 안내한 회전을 지난 뒤의 새 회전에는 적용하지 않는다. 회전을 못 지난 채 경로가 바뀐 경우에 막힘이 끝나는 상한이다.
     */
    val turnSignalRenagMs: Long = 8_000,

    // 방향지시등
    val turnSignalNagDistanceM: Double = 50.0, // 코칭 가설값: 기록 판정(40m)보다 먼저 한 번 알려 줄 여유
    /** 법: 교차로 가장자리 30m 전(도로교통법 시행령 별표 2). 코스 회전 지점은 교차로 중심 노드라 반폭 약 10m를 더한다. */
    val turnSignalJudgeDistanceM: Double = 40.0,
    /** 앞 회전에서 이 거리 안에 붙은 회전은 판정 거리 전에 신호를 넣을 수 없으니 판정하지 않는다(판정 거리와 같은 근거). */
    val turnSignalMinSpacingM: Double = 40.0,
    /** 다음 회전까지 거리가 이만큼 늘면 다른 회전으로 본다(TBT가 다음 회전으로 넘어감). */
    val newTurnDistanceJumpM: Double = 25.0,
    /**
     * 다음 회전이 잠깐(이 시간 안) 비었다가 같은 종류·이어지는 거리로 다시 오면 같은 회전으로 본다(TBT 한두 번 빠짐에 같은 회전을
     * 새 회전으로 다시 안내하지 않게). 회전 판정 거리 안에서 사라진 회전은 지난 것이라 잇지 않는다.
     */
    val turnGapHoldMs: Long = 2_000,

    // 어린이보호구역
    val schoolZoneAheadM: Int = 300, // 코칭 가설값: 예고 거리
    /** 지점 제한속도를 모를 때만 쓴다. 도로교통법 제12조 "시속 30km 이내", 구간·시간대별로 다를 수 있다(시행규칙 제9조). */
    val schoolZoneFallbackLimitKmh: Double = 30.0,
    val schoolZoneSustainMs: Long = 3_000, // 코칭 가설값

    // 제한속도
    /** 코칭 가설값: 공단 eTAS 과속 기준(+20km/h)보다 초보용으로 엄격하게 잡았다. 법이 정한 '지속 초과' 기준은 없다. */
    val speedOverLimitKmh: Double = 10.0,
    val speedSustainMs: Long = 5_000, // 코칭 가설값(eTAS 장기과속은 +20이 3분)
    /** 초과 상태가 끝났다고 보는 여유. 경계에서 흔들릴 때 중복 기록을 막는다. */
    val speedHysteresisKmh: Double = 3.0,

    // 연습 기술 예고
    val skillPreviewMaxM: Double = 150.0, // 코칭 가설값
    val skillPreviewMinM: Double = 50.0, // 코칭 가설값

    // 내 길 지점 예고(4단계, ARCHITECTURE.md 5장). 모두 코칭 가설값
    val knownSpotPreviewMaxM: Double = 150.0, // 연습 기술 예고와 같은 창
    val knownSpotPreviewMinM: Double = 50.0,
    /** 코스 선을 따라 이 거리 안의 지점은 하나로 합친다(같은 교차로에서 두 문장이 나오지 않게). */
    val knownSpotMergeM: Double = 30.0,
    /** 지점 예고는 같은 타입 쿨다운을 건너뛰므로(지점당 1회) 따로 상한을 둬 주행당 상한의 나머지를 다른 타입 몫으로 남긴다. */
    val maxKnownSpotPreviewsPerDrive: Int = 6,
    val maneuverReachedM: Double = 25.0,
    val maneuverMatchM: Double = 80.0,
    /**
     * 보호구역 과속 기록을 보호구역 지점(구역 입구)에 붙이는 진행 거리 한도: 진행 거리가 그 지점 뒤 이 안일 때만.
     * 어린이보호구역은 시설 주 출입문 기준 반경 300m 이내로 지정한다(어린이·노인 및 장애인 보호구역의 지정 및 관리에 관한 규칙 제3조).
     * 넘으면 다른 기록과 같이 가장 가까운 지점([maneuverMatchM] 안)에 붙인다.
     */
    val schoolZoneAttachM: Double = 300.0,

    // 급제동: 한국교통안전공단 eTAS 위험운전행동 급감속 택시 기준 준용(승용차 공식 기준 없음)
    /** 감속을 시작한 속도가 이 값 이하면 [hardBrakeDropLowKmh], 초과면 [hardBrakeDropHighKmh]를 쓴다. eTAS 택시 30km/h 구분. */
    val hardBrakeSplitKmh: Double = 30.0,
    val hardBrakeDropLowKmh: Double = 14.0, // eTAS 택시: 30km/h 이하에서 초당 14km/h 이상 감속
    val hardBrakeDropHighKmh: Double = 15.0, // eTAS 택시: 30km/h 초과에서 초당 15km/h 이상 감속
    /** eTAS: 감속 후 속도 6km/h 이상이어야 급감속. 5km/h 이하로 서면 급정지로 따로 분류하고 여기서는 정상 정지로 보고 세지 않는다. */
    val hardBrakeMinEndKmh: Double = 6.0,
    /** 감속 시작 시점의 평활 속도가 이보다 낮으면 세지 않는다. 신호 대기 중 위치 튐(짧은 창 속도가 튐)을 급제동으로 보지 않게. 코칭 가설값. */
    val hardBrakeMinStartSmoothedKmh: Double = 10.0,
    val hardBrakeWindowMs: Long = 1_000, // eTAS: "초당" 감속
    /** 감속 판정용 속도 창. 평활한 표시 속도로는 1초 감속이 깎여 잡히지 않아 평활 없이 짧게 잰다(리플레이 프레임 500ms와 같다). */
    val hardBrakeSpeedWindowMs: Long = 500,
    val hardBrakeRepeatCount: Int = 3, // 코칭 가설값
    /** 급제동 직후가 아니라 안정 구간에서 말한다. */
    val hardBrakeQuietAfterMs: Long = 5_000,

    // 길 안내(코스 기준, ARCHITECTURE.md 5장 "길 안내"). 설정 guidanceVoice가 켜졌을 때만 돈다. 모두 코칭 가설값.
    /**
     * 회전 임박 안내를 깜빡이 안내 시점(50m)보다 몇 초 먼저: 알림음 자리·사전 무음 0.4초 + "곧 우회전이에요. 깜빡이를 켜 주세요."(31자)
     * 재생(엔진에 보낸 때부터 끝까지) 약 3.8초 + 숨 고르기 약 2.3초. 30km/h면 50 + 54 = 104m, 50km/h면 50 + 90 = 140m.
     * 재생 시간은 Pleos TTS 에뮬레이터 실측(2026-11-26)이고 실차는 미검증이다. 긴 임박 문장은 글자 수 상한
     * ([FeedbackMessages.GUIDANCE_NEAR_MAX_CHARS])으로 재안내가 회전 전에 나오게 묶는다.
     */
    val guidanceNearLeadS: Double = 6.5,
    /** 임박 안내 거리 하한: 20km/h 이하에서도 깜빡이 안내 전 숨 고를 거리. */
    val guidanceNearMinM: Double = 80.0,
    val guidanceNearMaxM: Double = 180.0,
    /** 회전 지점까지 이보다 가까우면 임박 안내를 포기한다(회전 중 침묵 20m 전에 말이 끝나야 한다). */
    val guidanceNearEndM: Double = 30.0,
    /** 먼 예고를 회전 몇 초 전에: 시내 내비의 300m 예고와 비슷하게(50km/h에서 약 300m). */
    val guidanceFarLeadS: Double = 22.0,
    val guidanceFarMinM: Double = 200.0,
    val guidanceFarMaxM: Double = 500.0,
    /** 먼 예고와 임박 안내 사이 최소 거리. 이보다 붙으면 먼 예고를 건너뛰고 임박 안내 한 번만 한다. */
    val guidanceFarNearGapM: Double = 80.0,
    /** 다음 회전이 이 거리 안이면 한 문장으로 묶는다("우회전한 뒤 바로 좌회전이에요"). 임박 안내 거리와 비슷하게. */
    val guidanceChainM: Double = 120.0,
    /** 회전을 지난 뒤 다음 회전까지 이보다 멀면 "한동안 직진" 한 번. */
    val guidanceStraightM: Double = 1_000.0,
    /** 속도를 모를 때 거리 기준에 쓰는 속도. */
    val guidanceFallbackKmh: Double = 30.0,
    /** 코스 이탈 안내를 다시 하는 간격. */
    val offCourseRepeatMs: Long = 60_000,
    /** 아직 코스에 오르지 않았을 때 출발점까지 이보다 멀면 출발점 안내를 한다. */
    val guidanceToStartM: Double = 50.0,
    /** 내비 TBT가 이 시간 안에 다음 회전을 줬으면 길 안내 입력은 내비, 아니면 코스 선 위 회전 지점. 내비는 약 1초마다 TBT를 준다. */
    val naviTurnFreshMs: Long = 5_000,
    /** 내비 회전과 코스 회전 지점을 같은 회전으로 볼 남은 거리 차(코스 지점은 교차로 중심 노드, 내비는 정지선 기준일 수 있다). */
    val guidanceMatchM: Double = 40.0,

    // 시설 앞 감속(복기 코칭, ARCHITECTURE.md 5장). 실시간 안내는 하지 않는다(차량 내비 몫).
    /**
     * 과속방지턱을 이 속도 이하로 지나면 "충분히 줄였다". 원호형 과속방지턱 기하구조는 30km/h로 지날 때 불쾌감이 가장 적고 그보다 빠르면
     * 커지게 만들어졌다(국토해양부 「도로안전시설 설치 및 관리지침」(2011)을 인용한 여인수 외, 한국도로학회 논문집 15권 3호(2013) 2.1절.
     * 지침 원문은 직접 확인하지 못했다).
     */
    val facilityBumpSlowKmh: Double = 30.0,
    /**
     * 코칭 가설값: 신호 없는(고원식 포함) 횡단보도를 이 속도 이하로 지나면 "줄였다". 법(도로교통법 제27조①)은 보행자가 건너거나 건너려 할 때
     * 횡단보도 앞 일시정지를 요구하지만 앱은 보행자 유무를 모르므로 정지 대신 감속 여부만 본다.
     */
    val facilityCrossingSlowKmh: Double = 20.0,
    /** 코칭 가설값: 시설 지점 앞 이 거리부터 [facilityPassAfterM] 뒤까지의 추정 속도 최고값을 "지나는 속도"로 본다(평활 속도의 늦음을 덮는 짧은 창). */
    val facilityPassBeforeM: Double = 10.0,
    val facilityPassAfterM: Double = 5.0,
    /**
     * 코칭 가설값: 내비가 알린 과속방지턱과 코스 시설을 같은 시설로 짝짓는 거리. 내비 남은 거리는 정수 m·어림이라 몇 m 틀리고, 공공데이터 좌표는
     * 길가로 몇 m 벗어난다(서버 조회 반경 15m). 코스 항목끼리는 늘 다른 시설이라 이 값으로 합치지 않는다.
     */
    val facilityPairM: Double = 15.0,
    /** 짝을 못 지은 내비·코스 판정을 같은 시설로 보는 시간 한도(위치는 [facilityPairM]). 같은 시설을 다시 지나는 순환 코스는 시간으로 가른다. */
    val facilityDedupMs: Long = 15_000,
    /** 코칭 가설값: 위치 한 걸음이 이보다 길면 위치가 끊긴 것으로 보고 그 사이 시설은 판정하지 않는다(1초 위치·100km/h면 약 28m). */
    val facilityMaxStepM: Double = 50.0,
    /** id 없는 내비 주의 지점을 이어 보는 남은 거리 차. */
    val facilityNaviMatchM: Double = 25.0,
    /** 내비 목록에서 빠진 시설이 이보다 멀리 남아 있었으면 지나지 않은 것(경로 변경)으로 보고 버린다. */
    val facilityNaviLostM: Double = 50.0,

    // 장소 연습 세션(연습 장소·내 단지, ARCHITECTURE.md 5장). 경로·회전·코스 이탈 없이 속도·급제동만 본다.
    /**
     * 주차장 안 권장 상한(코칭 가설값). 주차장 안 법정 제한속도는 없고(도로가 아닐 수 있다, 도로교통법 제2조), 한국교통안전공단 연구원이
     * 지하주차장 10km/h를 지킬 속도로 든 보도(머니투데이 2020-03-21)와 주차장 사고 속도 대부분이 8km/h 이하라는 분석이 근거다(FACT_CHECK 10).
     */
    val placeLotSpeedCapKmh: Int = 10,
    /** 아파트 단지 안 권장 상한. 「주택건설기준 등에 관한 규정」 제26조: 단지 안 도로는 설계속도 시속 20km 이하가 되게 한다(FACT_CHECK 10). */
    val placeComplexSpeedCapKmh: Int = 20,
    /** 권장 상한에 더하는 여유(위치 1초 주기 속도 추정의 흔들림으로 상한 근처에서 말하지 않게, 코칭 가설값). 지속 시간은 [speedSustainMs]. */
    val placeSpeedSlackKmh: Double = 3.0,
    /** 장소 밖에 이만큼 머물면 종료를 제안한다(위치 튐에 바로 말하지 않게, 코스 이탈 확정과 같은 값). */
    val placeLeaveSustainMs: Long = 5_000,
    /** "장소 밖" 음성은 세션당 이만큼까지, [placeLeaveVoiceCooldownMs] 간격으로(드나들 때마다 되풀이하지 않게). 화면 표시는 늘 한다. */
    val placeLeaveVoiceMax: Int = 2,
    val placeLeaveVoiceCooldownMs: Long = 60_000,

    // 주차 연습(ARCHITECTURE.md 5장 "주차 연습", 조사 문서 PARKING_PRACTICE_20261201 5.1·5.4). 모두 실차 보정 전 시작값(코칭 가설값).
    /** 조향 한계를 모를 때 쓰는 앞바퀴 최대각(아이오닉 5 록투록 2.67회·조향비 14.26:1로 계산한 값). */
    val parkingSteerMaxDefaultDeg: Double = 34.0,
    /** 바퀴 "가운데": 앞바퀴 ±1.5°(조향비 14:1이면 핸들 약 20°). */
    val parkingCenterDeg: Double = 1.5,
    /** "끝까지": 한계의 85%. */
    val parkingFullRatio: Double = 0.85,
    /** 앞으로 빼기 완료: 반대쪽으로 한계의 50% 이상 돌렸다. 회전 시작(출차·진입)도 같은 값. */
    val parkingTurnedRatio: Double = 0.5,
    /** 목표와 "반대": 반대쪽으로 3° 넘게. 목표 "쪽으로 돌림"도 같은 크기. */
    val parkingSideDeg: Double = 3.0,
    /** 움직이는 중: 차속이 [parkingStillMps] 넘게(차속을 모르면 R·D에서 브레이크를 뗀 채) 이만큼 이어짐(조사 문서 3.2). */
    val parkingMovingMs: Long = 500,
    /** 멈춤: 차속이 [parkingStillMps] 아래로(차속을 모르면 브레이크를 밟은 채) 이만큼 이어지거나 P·N. 차속이 있으면 단계 경계도 이것. */
    val parkingStoppedMs: Long = 800,
    /** 차속이 이보다 작으면 서 있는 것으로 본다(m/s, 약 1km/h). */
    val parkingStillMps: Double = 0.3,
    /** 차속을 모를 때 단계 경계: 브레이크를 이만큼 밟고 그 사이 핸들이 [parkingStopSteerDeg]보다 덜 움직였다(나눠 밟기 약 1초를 멈춤으로 보지 않게). */
    val parkingSettledFallbackMs: Long = 1_500,
    /** 멈춘 채 핸들 조작: 이 시간 창 안에 조향이 이만큼 바뀜(복기에서만 센다). */
    val parkingStopSteerDeg: Double = 5.0,
    val parkingStopSteerWindowMs: Long = 500,
    /** 후진 반대 방향 교정: 반대인 채 이만큼 움직이면 "반대예요" 한 번(RSPA를 알 수 없어 "멈추세요"는 하지 않는다). */
    val parkingWrongWayMs: Long = 700,
    /** 곧게 가야 하는 단계에서 바퀴가 이만큼 넘게 이만큼 돌아가 있으면 "핸들 가운데로". */
    val parkingOffCenterDeg: Double = 4.0,
    val parkingOffCenterMs: Long = 1_000,
    /** "바퀴 정렬" 알림: 이만큼 넘게 돌렸던 바퀴가 가운데로 들어온 순간. */
    val parkingAlignFromDeg: Double = 10.0,
    /** 처음 몇 번의 주차 연습만 후진 소개·가운데 교정을 말한다. 그 뒤로는 줄인다. */
    val parkingIntroSessions: Int = 3,
    /** 같은 단계 문장을 되풀이하는 상한(NHTSA 812 360 "repeated no more than three times"). */
    val parkingMaxRepeats: Int = 3,
    /** 교정 문장은 상황이 지나면 버린다(말하는 중에 밀린 교정을 늦게 하지 않는다). 버린 교정은 조건이 이어지는 동안 한 번 다시 건다. */
    val parkingCorrectionStaleMs: Long = 1_500,
    /**
     * R단에서 교정(반대예요·핸들 가운데로·바퀴 정렬)을 말할지. RSPA·근접 경고가 켜졌는지 읽을 수 없어 그 소리와 겹칠 수 있으므로
     * 실차 확인 전까지 끈다(세기는 그대로 한다). 앱은 [com.taraang.app.BuildConfig.PARKING_REVERSE_CORRECTIONS]로 켠다(ARCHITECTURE.md 5장).
     */
    val parkingReverseCorrections: Boolean = false,
    /** 차속은 10Hz로 오는 값이라 이보다 오래된 값은 모름으로 본다(구독이 멈췄는데 마지막 값으로 판정하지 않게). */
    val parkingSpeedStaleMs: Long = 1_000,

    // 코스 이탈
    val offCourseM: Double = 60.0,
    /**
     * 진행 거리 한 번에 늘 수 있는 양 = 마지막으로 늘어난 뒤 실제로 움직인 직선거리 합 + 이 여유.
     * 선 위 투영이 앞뒤로 offCourseM씩 어긋날 수 있어 그 두 배. 유턴해 출발점으로 돌아올 때 순환 코스 끝으로 건너뛰지 않게 한다.
     */
    val progressJumpSlackM: Double = 120.0,
    val offCourseSustainMs: Long = 5_000,

    // 속도 추정
    val speedWindowMs: Long = 1_500,
    val speedSmoothingAlpha: Double = 0.6,
    val stationaryBelowKmh: Double = 3.0,
    val maxPlausibleKmh: Double = 180.0,
    /** 연속으로 이만큼 튀면 튄 게 아니라 실제 이동(리플레이 재시작 등)으로 보고 다시 시작한다. */
    val jumpResetCount: Int = 3,
    val speedStaleMs: Long = 5_000,
)
