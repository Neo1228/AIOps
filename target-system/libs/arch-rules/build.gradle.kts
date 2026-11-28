plugins {
    `java-library`
}

description = "target 서비스 공통 ArchUnit 규칙 (design-conventions §2.2, §3.2)"

dependencies {
    api(libs.archunit.junit5)

    // 규칙 음성·양성 시험 픽스처가 실제 모듈 타입을 참조 (도메인 의존 허용 목록 검증)
    testImplementation(project(":libs:shared-kernel"))
    testImplementation(project(":libs:shared-web"))
    testImplementation(project(":libs:shared-ssm"))
}
