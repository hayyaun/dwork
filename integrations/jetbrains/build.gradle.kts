import org.jetbrains.intellij.platform.gradle.IntelliJPlatformType

plugins {
    java
    id("org.jetbrains.intellij.platform") version "2.20.1"
}

group = "io.github.hayyaun.dwork"
version = "0.1.0"

repositories {
    mavenCentral()
    intellijPlatform { defaultRepositories() }
}

dependencies {
    intellijPlatform {
        // Build against the previous stable IDE, verify against both current
        // stable releases rather than claiming untested future compatibility.
        intellijIdea("2026.2.7")
        pluginVerifier()
    }
    // Gson ships with the target platform; avoid packaging a duplicate.
    compileOnly("com.google.code.gson:gson:2.11.0")
    testImplementation("com.google.code.gson:gson:2.11.0")
    testImplementation("org.junit.jupiter:junit-jupiter:5.11.4")
    testRuntimeOnly("org.junit.platform:junit-platform-launcher:1.11.4")
}

java { toolchain.languageVersion = JavaLanguageVersion.of(25) }

intellijPlatform {
    buildSearchableOptions = false
    pluginVerification {
        ides {
            current()
            create(IntelliJPlatformType.IntellijIdea, "2026.3.2")
        }
    }
    pluginConfiguration {
        ideaVersion {
            sinceBuild = "262.13339.17" // IntelliJ IDEA 2026.2.7, the pinned SDK
            untilBuild = "263.*" // release candidate; verify the stated range before publication
        }
    }
}

tasks.test { useJUnitPlatform() }
