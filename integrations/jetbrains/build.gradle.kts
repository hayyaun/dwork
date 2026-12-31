plugins {
    java
    id("org.jetbrains.intellij.platform") version "2.9.0"
}

group = "io.github.hayyaun.dwork"
version = "0.1.0"

repositories {
    mavenCentral()
    intellijPlatform { defaultRepositories() }
}

dependencies {
    intellijPlatform {
        intellijIdeaCommunity("2024.3.6")
        pluginVerifier()
    }
    // Gson ships with the target platform. Keep the plugin distribution free
    // from a second copy; protocol unit tests also run outside the IDE.
    compileOnly("com.google.code.gson:gson:2.11.0")
    testImplementation("com.google.code.gson:gson:2.11.0")
    testImplementation("org.junit.jupiter:junit-jupiter:5.11.4")
    testRuntimeOnly("org.junit.platform:junit-platform-launcher:1.11.4")
}

java { toolchain.languageVersion = JavaLanguageVersion.of(21) }

intellijPlatform {
    pluginVerification { ides { current() } }
    pluginConfiguration {
        ideaVersion {
            sinceBuild = "243"
            untilBuild = "243.*" // widen only after Plugin Verifier / IDE smoke tests
        }
    }
}

tasks {
    test { useJUnitPlatform() }
    buildSearchableOptions { enabled = false }
}
