plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.hostlink.client"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.hostlink.client"
        // Android 6.0+ (Keystore AES-GCM). Remote tap/swipe gestures need 7.0+ and are disabled below that.
        minSdk = 23
        targetSdk = 35
        // CI passes -PhlVersionCode (grows with every build) so the in-app updater can spot newer builds.
        val hlCode = (project.findProperty("hlVersionCode") as String?)?.toInt() ?: 1
        versionCode = hlCode
        versionName = "1.0.$hlCode"
    }

    signingConfigs {
        // Fixed debug key so every CI build can be installed over the previous one.
        // This is the standard public Android debug key setup; it is NOT a secret.
        getByName("debug") {
            storeFile = file("debug.keystore")
            storePassword = "android"
            keyAlias = "androiddebugkey"
            keyPassword = "android"
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures { buildConfig = true }
    lint {
        // CI runs lintDebug: fail on calls to APIs newer than minSdk.
        checkOnly += "NewApi"
        abortOnError = true
        // Print every lint problem in the build log, not just the first one.
        textReport = true
        textOutput = file("stdout")
    }
    testOptions { unitTests.isReturnDefaultValues = true }
}

dependencies {
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")
    implementation("androidx.work:work-runtime-ktx:2.9.1")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    // Prebuilt libwebrtc for Android (Maven Central), includes ScreenCapturerAndroid.
    implementation("io.getstream:stream-webrtc-android:1.3.10")
    // QR scanning for device pairing.
    // zxing core 3.3.0 is the last one that runs below Android 7.0 (see zxing-android-embedded README).
    implementation("com.journeyapps:zxing-android-embedded:4.3.0") { isTransitive = false }
    implementation("com.google.zxing:core:3.3.0")
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")
}
