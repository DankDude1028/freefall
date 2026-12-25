plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.compose)
    alias(libs.plugins.kotlin.serialization)
    alias(libs.plugins.ksp)
}

android {
    namespace = "com.foldharness.app"
    compileSdk = 37

    defaultConfig {
        applicationId = "com.foldharness.app"
        minSdk = 31
        targetSdk = 37
        versionCode = 8
        versionName = "6.0.0"

        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        val isEmuTest = project.findProperty("emuTest")?.toString()?.toBoolean() == true
        buildConfigField("boolean", "EMU_TEST", isEmuTest.toString())
        if (!isEmuTest) {
            ndk {
                // GenieX ships native arm64-v8a libraries for Snapdragon Hexagon NPU / Adreno GPU
                abiFilters += listOf("arm64-v8a")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    testOptions {
        unitTests.isIncludeAndroidResources = true
    }

    androidResources {
        // Keep bundled GGUF weights uncompressed in the APK for fast streaming extraction and safe APK packaging
        noCompress += listOf("gguf", "bin")
        if (project.findProperty("emuTest")?.toString()?.toBoolean() == true) {
            ignoreAssetsPattern = "*.gguf"
        }
    }

    packaging {
        jniLibs {
            // Required so Qualcomm QAIRT / Hexagon NPU libraries are extracted on disk for dlopen
            useLegacyPackaging = true
            if (project.findProperty("emuTest")?.toString()?.toBoolean() == true) {
                excludes += "**/arm64-v8a/*.so"
            }
        }
        resources {
            excludes += "/META-INF/{AL2.0,LGPL2.1}"
        }
    }
}

kotlin {
    compilerOptions {
        jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17)
    }
}

dependencies {
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.lifecycle.runtime.ktx)
    implementation(libs.androidx.lifecycle.runtime.compose)
    implementation(libs.androidx.lifecycle.viewmodel.compose)
    implementation(libs.androidx.activity.compose)
    implementation(libs.androidx.documentfile)

    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.compose.ui)
    implementation(libs.androidx.compose.ui.graphics)
    implementation(libs.androidx.compose.ui.tooling.preview)
    implementation(libs.androidx.compose.material3)
    implementation(libs.androidx.compose.material3.windowsize)
    implementation(libs.androidx.compose.material.icons.extended)
    debugImplementation(libs.androidx.compose.ui.tooling)
    debugImplementation(libs.androidx.compose.ui.test.manifest)

    implementation(libs.kotlinx.coroutines.android)
    implementation(libs.kotlinx.serialization.json)

    implementation(libs.room.runtime)
    implementation(libs.room.ktx)
    ksp(libs.room.compiler)

    // Qualcomm GenieX Android SDK (QAIRT Hexagon NPU + llama.cpp GGUF)
    implementation(libs.qualcomm.geniex.android)

    testImplementation(libs.junit)
    testImplementation(libs.kotlinx.coroutines.test)
    testImplementation(libs.robolectric)
    testImplementation(platform(libs.androidx.compose.bom))
    testImplementation(libs.androidx.compose.ui.test.junit4)
}
