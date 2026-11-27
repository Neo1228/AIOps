description = "Agent Run 오케스트레이션 사가: 쿼터 예약, 모델·툴 호출, 확정·보상"

// DB 접근·스키마 관리: ADR-0004와 같은 방식(JdbcClient, Flyway), 근거: ADR-0008
dependencies {
    implementation("org.springframework.boot:spring-boot-starter-jdbc")
    implementation("org.springframework.boot:spring-boot-starter-flyway")
    runtimeOnly("org.flywaydb:flyway-database-postgresql")
    runtimeOnly("org.postgresql:postgresql")

    // AWS SDK v2: SSM(설정 조회) 한정 (ADR-0002). 전송 계층: apache5-client(timeout 명시 설정용)
    // 하위 서비스 호출: JDK HttpClient (추가 의존 없음, ADR-0008)
    implementation(platform("software.amazon.awssdk:bom:2.59.10"))
    implementation("software.amazon.awssdk:ssm")
    implementation("software.amazon.awssdk:apache5-client")
}

// DB 통합 테스트: Compose PostgreSQL(orchestrator DB) 연결, `make test-integration` 전용 (`test`·`make check` 제외)
// 테스트 대역(Recording*, InMemory*)은 test 소스 세트 출력 공유
val integrationTest: SourceSet by sourceSets.creating {
    compileClasspath += sourceSets.main.get().output + sourceSets.test.get().output
    runtimeClasspath += sourceSets.main.get().output + sourceSets.test.get().output
}

configurations[integrationTest.implementationConfigurationName].extendsFrom(configurations.testImplementation.get())
configurations[integrationTest.runtimeOnlyConfigurationName].extendsFrom(configurations.testRuntimeOnly.get())

tasks.register<Test>("integrationTest") {
    description = "Compose PostgreSQL 대상 DB 통합 테스트. 선행: make up"
    group = "verification"
    testClassesDirs = integrationTest.output.classesDirs
    classpath = integrationTest.runtimeClasspath
    shouldRunAfter(tasks.test)
    // DB 상태 의존 테스트: 입력 불변이어도 매번 실행
    outputs.upToDateWhen { false }
}
