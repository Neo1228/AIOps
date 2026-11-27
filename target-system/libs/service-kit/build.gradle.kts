plugins {
    `java-library`
}

description = "서비스 공통 기술 요소: 오류 응답 형식(RFC 9457 Problem Details), 미디어 타입, 오류 분류, 표준 헤더, 상태 전이 예외 (도메인 타입 금지)"

dependencies {
    api("com.fasterxml.jackson.core:jackson-annotations")

    testImplementation("tools.jackson.core:jackson-databind")
    testImplementation(project(":libs:architecture-rules"))
    testImplementation(project(":libs:contract-testing"))
}
