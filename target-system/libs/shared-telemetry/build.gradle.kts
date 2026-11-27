plugins {
    `java-library`
}

description = "관측 공용: 현재 trace ID 조회, 메시지 속성 W3C trace context 주입·복원 (OpenTelemetry API만 의존, ADR-0011)"

// SDK·exporter는 OpenTelemetry Java agent가 실행 시 제공. 에이전트 부재(단위 테스트 등) 시 API는 no-op
dependencies {
    api("io.opentelemetry:opentelemetry-api")

    testImplementation("io.opentelemetry:opentelemetry-sdk-testing")
    testImplementation(project(":libs:arch-rules"))
    testImplementation(rootProject.libs.archunit.junit5)
}
