import com.diffplug.gradle.spotless.SpotlessExtension
import io.spring.gradle.dependencymanagement.dsl.DependencyManagementExtension
import org.springframework.boot.gradle.plugin.SpringBootPlugin
import org.springframework.boot.gradle.tasks.bundling.BootJar

plugins {
    base
    id("org.springframework.boot") version "4.2.0" apply false
    id("io.spring.dependency-management") version "1.1.7" apply false
    id("com.diffplug.spotless") version "8.12.0"
}

allprojects {
    group = "aiops"
    version = "0.0.1-SNAPSHOT"

    repositories {
        mavenCentral()
    }
}

// 빌드 스크립트 포맷: 공백 정리만 적용 (ktlint 미사용)
spotless {
    kotlinGradle {
        target("*.gradle.kts", "libs/*/*.gradle.kts", "services/*/*.gradle.kts")
        leadingTabsToSpaces(4)
        trimTrailingWhitespace()
        endWithNewline()
    }
}

// 모든 Java 프로젝트 공통 설정: 툴체인, Spring Boot BOM, 포맷, 컴파일 경고, 테스트
subprojects {
    plugins.withType<JavaPlugin> {
        apply(plugin = "io.spring.dependency-management")
        apply(plugin = "com.diffplug.spotless")

        extensions.configure<JavaPluginExtension> {
            toolchain {
                languageVersion = JavaLanguageVersion.of(21)
            }
        }

        extensions.configure<DependencyManagementExtension> {
            imports {
                mavenBom(SpringBootPlugin.BOM_COORDINATES)
            }
        }

        extensions.configure<SpotlessExtension> {
            java {
                palantirJavaFormat()
                removeUnusedImports()
                trimTrailingWhitespace()
                endWithNewline()
            }
        }

        tasks.withType<JavaCompile>().configureEach {
            options.encoding = "UTF-8"
            options.compilerArgs.addAll(listOf("-Xlint:all", "-Werror", "-parameters"))
        }

        tasks.withType<Test>().configureEach {
            useJUnitPlatform()
        }

        dependencies {
            "testImplementation"("org.junit.jupiter:junit-jupiter")
            "testImplementation"("org.assertj:assertj-core")
            "testRuntimeOnly"("org.junit.platform:junit-platform-launcher")
        }
    }
}

// 모든 Spring Boot 서비스 공통 설정: services/<name>/build.gradle.kts는 description 정도만 보유
project(":services").subprojects {
    apply(plugin = "java")
    apply(plugin = "org.springframework.boot")

    // Dockerfile의 고정 경로: build/libs/app.jar
    tasks.withType<BootJar>().configureEach {
        archiveFileName = "app.jar"
    }

    tasks.named<Jar>("jar") {
        enabled = false
    }

    dependencies {
        "implementation"(project(":libs:shared-web"))
        "implementation"(project(":libs:shared-kernel"))
        "implementation"("org.springframework.boot:spring-boot-starter-webmvc")
        "implementation"("org.springframework.boot:spring-boot-starter-actuator")
        "implementation"("org.springframework.boot:spring-boot-starter-validation")
        "runtimeOnly"("io.micrometer:micrometer-registry-prometheus")

        "testImplementation"("org.springframework.boot:spring-boot-starter-webmvc-test")
        "testImplementation"("org.springframework.boot:spring-boot-starter-actuator-test")
        "testImplementation"(project(":libs:arch-rules"))
        "testImplementation"(project(":libs:contract-test"))
        "testImplementation"(rootProject.libs.archunit.junit5)
    }
}
