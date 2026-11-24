package com.taraang.app.ui.theme

import androidx.compose.material3.Typography
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.LineBreak
import androidx.compose.ui.unit.sp

/**
 * 차량 화면 기준(ARCHITECTURE.md 8장): 모든 글자 24sp 이상. 가장 작은 스타일(bodySmall·label*)도 24sp이고,
 * 위계는 크기 대신 굵기·색(Graphite2)으로 준다. TypographyTest가 지킨다.
 */
val TaraangTypography = Typography(
    displayLarge = TextStyle(fontSize = 64.sp, lineHeight = 76.sp, fontWeight = FontWeight.Bold),
    displayMedium = TextStyle(fontSize = 52.sp, lineHeight = 64.sp, fontWeight = FontWeight.Bold),
    displaySmall = TextStyle(fontSize = 44.sp, lineHeight = 54.sp, fontWeight = FontWeight.Bold),
    headlineLarge = TextStyle(fontSize = 38.sp, lineHeight = 48.sp, fontWeight = FontWeight.Bold),
    headlineMedium = TextStyle(fontSize = 34.sp, lineHeight = 44.sp, fontWeight = FontWeight.Bold),
    headlineSmall = TextStyle(fontSize = 30.sp, lineHeight = 40.sp, fontWeight = FontWeight.SemiBold),
    titleLarge = TextStyle(fontSize = 28.sp, lineHeight = 36.sp, fontWeight = FontWeight.SemiBold),
    titleMedium = TextStyle(fontSize = 26.sp, lineHeight = 34.sp, fontWeight = FontWeight.SemiBold),
    titleSmall = TextStyle(fontSize = 24.sp, lineHeight = 32.sp, fontWeight = FontWeight.SemiBold),
    bodyLarge = TextStyle(fontSize = 26.sp, lineHeight = 36.sp),
    bodyMedium = TextStyle(fontSize = 24.sp, lineHeight = 34.sp),
    bodySmall = TextStyle(fontSize = 24.sp, lineHeight = 32.sp),
    labelLarge = TextStyle(fontSize = 24.sp, lineHeight = 30.sp, fontWeight = FontWeight.SemiBold),
    labelMedium = TextStyle(fontSize = 24.sp, lineHeight = 30.sp, fontWeight = FontWeight.Medium),
    labelSmall = TextStyle(fontSize = 24.sp, lineHeight = 30.sp, fontWeight = FontWeight.Medium),
)

/**
 * 머티리얼 스타일보다 큰 표시용 글자(A안 목업 비율). 위계는 이 큰 글자로 만들고, 작은 글자는 24sp 아래로 내리지 않는다.
 * [all]은 TypographyTest가 24sp 이상인지 본다.
 */
object TaraangDisplay {
    /** 화면의 결론·핵심 제목: "오늘의 연습 코스", 단계 블록 제목, 복기 결론. */
    val Hero = TextStyle(fontSize = 56.sp, lineHeight = 68.sp, fontWeight = FontWeight.Bold)
    /** 머리줄 화면 제목(뒤로가기 옆). */
    val ScreenTitle = TextStyle(fontSize = 44.sp, lineHeight = 54.sp, fontWeight = FontWeight.Bold)
    /** 목록 행의 주 글자: 메뉴 이름, 코스 거리·회전 수, 회전 동작 이름. */
    val RowTitle = TextStyle(fontSize = 40.sp, lineHeight = 50.sp, fontWeight = FontWeight.Bold)
    /** 목록 행의 둘째 글자: 코스 이름, 지난 주행 시각. */
    val RowName = TextStyle(fontSize = 34.sp, lineHeight = 44.sp, fontWeight = FontWeight.Bold)
    /** 행 안의 보조 줄(기술 한 줄, 도로명). */
    val RowSub = TextStyle(fontSize = 28.sp, lineHeight = 38.sp, fontWeight = FontWeight.Normal)
    /** 큰 버튼 글자. */
    val Button = TextStyle(fontSize = 34.sp, lineHeight = 42.sp, fontWeight = FontWeight.Bold)
    /** 지표 값("5/5", "3회"). */
    val Metric = TextStyle(fontSize = 72.sp, lineHeight = 80.sp, fontWeight = FontWeight.Bold)
    /** 주행 문장 띠. */
    val DriveMessage = TextStyle(fontSize = 56.sp, lineHeight = 70.sp, fontWeight = FontWeight.Bold)
    /** 주행 화면 다음 회전 거리. 화면에서 가장 큰 글자. */
    val DriveDistance = TextStyle(fontSize = 200.sp, lineHeight = 210.sp, fontWeight = FontWeight.Bold)
    /** 주행 지도 옆에 둘 때의 다음 회전 거리. 지도를 빼면 [DriveDistance]. */
    val DriveDistanceCompact = TextStyle(fontSize = 150.sp, lineHeight = 160.sp, fontWeight = FontWeight.Bold)
    /** 제한속도 표지 숫자. */
    val SpeedSign = TextStyle(fontSize = 112.sp, lineHeight = 120.sp, fontWeight = FontWeight.Bold)
    /** 느낌 선택 칸 글자. */
    val Choice = TextStyle(fontSize = 30.sp, lineHeight = 38.sp, fontWeight = FontWeight.Bold)
    /** 주행 화면 신호 표시 라벨. */
    val Signal = TextStyle(fontSize = 36.sp, lineHeight = 44.sp, fontWeight = FontWeight.Bold)

    val all: Map<String, TextStyle> = mapOf(
        "Hero" to Hero, "ScreenTitle" to ScreenTitle, "RowTitle" to RowTitle, "RowName" to RowName, "RowSub" to RowSub,
        "Button" to Button, "Metric" to Metric, "DriveMessage" to DriveMessage, "DriveDistance" to DriveDistance, "DriveDistanceCompact" to DriveDistanceCompact,
        "SpeedSign" to SpeedSign, "Signal" to Signal, "Choice" to Choice,
    )
}

/** 거리·횟수·시간처럼 숫자가 바뀌는 글자는 고정폭 숫자로 써서 자리가 흔들리지 않게 한다. */
val TextStyle.tabular: TextStyle get() = copy(fontFeatureSettings = "tnum")

/** 한국어를 글자 중간이 아니라 어절 단위로 줄바꿈한다("좌회전(신 / 호"처럼 끊기지 않게, API 33+ 적용, 그 아래는 기본 동작). */
val TextStyle.koreanPhrase: TextStyle
    get() = copy(lineBreak = LineBreak(LineBreak.Strategy.Balanced, LineBreak.Strictness.Strict, LineBreak.WordBreak.Phrase))
