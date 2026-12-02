// Type-checks the Android client's Kotlin sources against the real Android 15 framework classes
// (Robolectric android-all) and the real library jars, and runs the JVM unit tests.
// Used where the Android SDK / Google Maven are unavailable. It is NOT a replacement for the
// real Android build in ../ (which produces the APK).
plugins { kotlin("jvm") version "2.0.21" }

kotlin { compilerOptions { jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17) } }
java { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }

sourceSets {
    main { kotlin.srcDirs("../app/src/main/java", "stubs") }
    test { kotlin.srcDirs("../app/src/test/java") }
}

dependencies {
    compileOnly(files("libs/android-all.jar"))
    implementation(files("libs/webrtc.jar", "libs/zxing-embedded.jar"))
    implementation("com.google.zxing:core:3.4.1")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-core:1.9.0")
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")
}

tasks.withType<org.jetbrains.kotlin.gradle.tasks.KotlinCompile>().configureEach {
    compilerOptions { allWarningsAsErrors.set(false) }
}
tasks.test { testLogging { events("passed", "failed"); showStandardStreams = false } }
