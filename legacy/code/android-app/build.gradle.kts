plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "cn.robotnav.prototype"
    compileSdk = 34

    defaultConfig {
        applicationId = "cn.robotnav.prototype"
        minSdk = 31
        targetSdk = 34
        versionCode = 1
        versionName = "0.1-simulation"
    }

    sourceSets {
        getByName("main").assets.srcDirs("../config", "../web/public")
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
    implementation(project(":nav-core"))
    implementation("com.google.code.gson:gson:2.11.0")
}
