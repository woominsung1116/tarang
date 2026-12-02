plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
    alias(libs.plugins.kotlin.compose)
    alias(libs.plugins.kotlin.serialization)
    alias(libs.plugins.ksp)
}

android {
    namespace = "com.taraang.app"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.taraang.app"
        minSdk = 28
        targetSdk = 35
        versionCode = 1
        versionName = "0.1.1"
        // 지도 엔진(MapLibre) 네이티브 코드가 ABI마다 약 11MB라 차량·에뮬레이터 ABI(arm64)만 담는다.
        ndk { abiFilters += listOf("arm64-v8a") }
    }

    // 공모전 제출용 release APK는 실행 가능해야 하므로 debug 키로 서명한다. 실제 배포 시 교체.
    // 코스 서버 기본 주소(앱 안에서 이 주소가 나오는 곳은 BuildConfig.COURSE_SERVER_URL 하나). 두 빌드 모두 공개 HTTPS 서버.
    // debug만 설정 화면에서 주소를 바꿀 수 있고, 노트북 개발 서버(http://10.0.2.2:8000)는 debug에서 평문으로 허용한다.
    val courseServerUrl = "https://tarang.168.138.36.235.sslip.io"
    buildTypes {
        debug {
            buildConfigField("String", "COURSE_SERVER_URL", "\"$courseServerUrl\"")
        }
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.getByName("debug")
            buildConfigField("String", "COURSE_SERVER_URL", "\"$courseServerUrl\"")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
    buildFeatures {
        compose = true
        buildConfig = true
    }
    useLibrary("android.car")
    androidResources {
        // 지도(pmtiles://asset://)는 APK 안의 파일을 범위로 읽으므로 압축하지 않고 담는다.
        noCompress += "pmtiles"
    }
    packaging {
        // dex·네이티브 라이브러리를 APK 안에서 압축해 담는다. 압축하지 않으면 release APK가 약 110MB라
        // GitHub의 파일당 100MB 한도를 넘어 제출 폴더(apk/)에 올릴 수 없다. 동작은 같고 설치 때 한 번 푼다.
        dex { useLegacyPackaging = true }
        jniLibs { useLegacyPackaging = true }
    }
    testOptions {
        unitTests.isReturnDefaultValues = true
        // 화면 렌더 시험(HomeScreenRenderTest)이 앱 리소스(문구·글꼴)를 읽는다.
        unitTests.isIncludeAndroidResources = true
        // 렌더 시험은 비교가 아니라 그림을 남기는 용도라 늘 기록한다.
        unitTests.all { it.systemProperty("roborazzi.test.record", "true") }
    }
}

ksp {
    arg("room.schemaLocation", "$projectDir/schemas")
}

dependencies {
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.lifecycle.runtime.ktx)
    implementation(libs.androidx.lifecycle.runtime.compose)
    implementation(libs.androidx.lifecycle.viewmodel.compose)
    implementation(libs.androidx.activity.compose)
    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.ui)
    implementation(libs.androidx.ui.graphics)
    implementation(libs.androidx.ui.tooling.preview)
    implementation(libs.androidx.material3)
    implementation(libs.androidx.material.icons.extended)
    implementation(libs.androidx.navigation.compose)
    implementation(libs.androidx.core.splashscreen)
    implementation(libs.androidx.room.runtime)
    implementation(libs.androidx.room.ktx)
    ksp(libs.androidx.room.compiler)
    implementation(libs.androidx.datastore.preferences)
    implementation(libs.kotlinx.serialization.json)
    implementation(libs.kotlinx.coroutines.android)
    implementation(libs.okhttp)
    implementation(libs.maplibre)
    implementation(libs.pleos.vehicle)
    implementation(libs.pleos.navi)
    implementation(libs.pleos.tts)
    implementation(libs.pleos.fusedlocation)

    debugImplementation(libs.androidx.ui.tooling)

    testImplementation(libs.junit)
    testImplementation(libs.kotlinx.coroutines.test)
    testImplementation(libs.okhttp.mockwebserver)
    testImplementation(libs.sqlite.jdbc)
    testImplementation(libs.robolectric)
    testImplementation(libs.roborazzi)
    testImplementation(libs.roborazzi.compose)
    testImplementation(libs.androidx.ui.test.junit4)
}
