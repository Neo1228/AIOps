plugins {
    `java-library`
}

description = "AIP 서비스 공통 ArchUnit 규칙 (design-conventions §2.2, §3.2)"

dependencies {
    api(libs.archunit.junit5)
}
