plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "sn.growth.pme"
    compileSdk = 35

    defaultConfig {
        applicationId = "sn.growth.pme"
        minSdk = 21
        targetSdk = 35
        versionCode = (System.getenv("GROWTH_VERSION_CODE") ?: "1").toInt()
        versionName = "1.0.0"

        buildConfigField("String", "GROWTH_BASE_URL", "\"https://grow-2epo.onrender.com\"")
    }

    buildFeatures {
        buildConfig = true
    }

    signingConfigs {
        // Cle stable pour l'APK installe hors Play Store : meme signature a chaque version, les mises a jour s'installent par-dessus
        create("sideload") {
            storeFile = rootProject.file("sideload.jks")
            storePassword = "growthsideload"
            keyAlias = "sideload"
            keyPassword = "growthsideload"
            enableV1Signing = true
            enableV2Signing = true
            enableV3Signing = true
        }
        create("upload") {
            val ks = System.getenv("GROWTH_KEYSTORE_PATH")
            if (!ks.isNullOrBlank()) {
                storeFile = file(ks)
                storePassword = System.getenv("GROWTH_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("GROWTH_KEY_ALIAS")
                keyPassword = System.getenv("GROWTH_KEY_PASSWORD")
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
            // Sign with debug key by default when no custom release keystore is provided
            signingConfig = if (!System.getenv("GROWTH_KEYSTORE_PATH").isNullOrBlank())
                signingConfigs.getByName("upload") else signingConfigs.getByName("sideload")
        }
        debug {
            applicationIdSuffix = ""
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("com.google.android.material:material:1.12.0")
    implementation("androidx.swiperefreshlayout:swiperefreshlayout:1.1.0")
    implementation("androidx.work:work-runtime-ktx:2.9.1")
}
