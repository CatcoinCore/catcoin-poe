import java.util.Properties
import java.io.FileInputStream
import org.gradle.api.GradleException

plugins {
    id("com.android.application")
    id("kotlin-android")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
    id("com.google.gms.google-services")
}

val keystorePropertiesFile = rootProject.file("key.properties")
val keystoreProperties = Properties()
if (keystorePropertiesFile.exists()) {
    keystoreProperties.load(FileInputStream(keystorePropertiesFile))
}


// AdMob App ID.
// Release builds must carry the real one, read from android/key.properties
// (`admobAppId=ca-app-pub-XXXXXXXXXXXXXXXX~NNNNNNNNNN`; that file is gitignored, so
// forks do not inherit this deployment's AdMob account) or from -PadmobAppId=...
// Debug builds use Google's published sample ID so development never requests
// live ads. Until 1.12.3 every release shipped the sample ID by mistake: the
// real ad unit then mostly returned "no fill" and ads earned almost nothing.
val sampleAdmobAppId = "ca-app-pub-3940256099942544~3347511713"
val releaseAdmobAppId: String? =
    (keystoreProperties["admobAppId"] ?: project.findProperty("admobAppId"))
        ?.toString()?.trim()?.takeIf { it.isNotEmpty() }

android {
    namespace = "org.catcoin.cat_poe"
    // Android 16 (API 36): required to compile against 36 so we can target it.
    // Google Play mandates targetSdk 36 for new app updates from Aug 31 2026.
    compileSdk = 36
    ndkVersion = flutter.ndkVersion

    compileOptions {
        isCoreLibraryDesugaringEnabled = true
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = JavaVersion.VERSION_17.toString()
    }

    defaultConfig {
        // TODO: Specify your own unique Application ID (https://developer.android.com/studio/build/appli`cation-id.html).
        applicationId = "org.catcoin.cat"
        // TODO: Specify your own package"
        // You can update the following values to match your application needs.
        // For more information, see: https://flutter.dev/to/review-gradle-config.
        minSdk = flutter.minSdkVersion
        targetSdk = 36
        versionCode = 113
        versionName = "1.12.3"
        manifestPlaceholders["admobAppId"] = sampleAdmobAppId
    }

    signingConfigs {
        if (keystorePropertiesFile.exists()) {
            create("release") {
                keyAlias = keystoreProperties["keyAlias"]?.toString()
                keyPassword = keystoreProperties["keyPassword"]?.toString()
                storeFile = keystoreProperties["storeFile"]?.toString()?.let { file(it) }
                storePassword = keystoreProperties["storePassword"]?.toString()
            }
        }
    }

    buildTypes {
        release {
            signingConfig = if (keystorePropertiesFile.exists()) {
                signingConfigs.getByName("release")
            } else {
                throw GradleException(
                    "Release builds require android/key.properties (Play upload keystore). " +
                        "Copy android/key.properties.example to android/key.properties and configure it " +
                        "(see https://docs.flutter.dev/deployment/android#signing-the-app). " +
                        "Without it, Gradle would sign with the debug key and Play Console rejects the upload."
                )
            }
            manifestPlaceholders["admobAppId"] = releaseAdmobAppId ?: sampleAdmobAppId
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro",
            )
        }
    }
}

flutter {
    source = "../.."
}

dependencies {
    coreLibraryDesugaring("com.android.tools:desugar_jdk_libs:2.1.4")
    implementation("androidx.activity:activity-ktx:1.9.0")
}

// Refuse to produce a release build that would ship without the real AdMob App
// ID. Checked when a release task runs (not at configuration), so debug builds
// and forks without the property are unaffected.
tasks.matching {
    it.name.startsWith("bundleRelease") || it.name.startsWith("assembleRelease")
}.configureEach {
    doFirst {
        val id = releaseAdmobAppId
        if (id == null || id == sampleAdmobAppId || !Regex("""ca-app-pub-\d{16}~\d{10}""").matches(id)) {
            throw GradleException(
                "Release build needs the real AdMob App ID: add " +
                    "admobAppId=ca-app-pub-XXXXXXXXXXXXXXXX~NNNNNNNNNN to android/key.properties " +
                    "(AdMob console > Apps > App settings > App ID). Shipping Google's sample ID " +
                    "makes real ad units return no fill."
            )
        }
    }
}
