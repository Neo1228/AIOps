plugins {
    `java-library`
}

description = "서비스 공통 웹 요소: 오류 응답 형식(RFC 9457 Problem Details), 미디어 타입, 오류 분류, 표준 헤더, 상태 전이 예외, 요청 ID 필터, 공통 오류 매핑 기반, HTTP 서버 지표 이름(OTel semconv) (도메인 타입 금지)"

dependencies {
    api("org.springframework.boot:spring-boot-starter-webmvc")
    api("com.fasterxml.jackson.core:jackson-annotations")
    implementation(project(":libs:shared-telemetry"))

    testImplementation("tools.jackson.core:jackson-databind")
    testImplementation(project(":libs:arch-rules"))
    testImplementation(project(":libs:contract-test"))
}
