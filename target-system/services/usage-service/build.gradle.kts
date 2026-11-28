description = "워크스페이스 토큰 쿼터: 예약·확정·해제, 사용량 이벤트 소비"

// DB 접근·스키마 관리: ADR-0004 (JdbcClient, Flyway)
dependencies {
    implementation("org.springframework.boot:spring-boot-starter-jdbc")
    implementation("org.springframework.boot:spring-boot-starter-flyway")
    runtimeOnly("org.flywaydb:flyway-database-postgresql")
    runtimeOnly("org.postgresql:postgresql")

    // AWS SDK v2: SQS(사용량 이벤트 소비) 한정 (ADR-0002, ADR-0010). 전송 계층: apache5-client(timeout 명시 설정용)
    implementation(platform("software.amazon.awssdk:bom:2.59.10"))
    implementation("software.amazon.awssdk:sqs")
    implementation("software.amazon.awssdk:apache5-client")

    // SSM(DB 풀 크기 주기 조회): libs/shared-ssm (ADR-0002)
    implementation(project(":libs:shared-ssm"))

    // 소비 측 본문 검사와 contracts/events JSON Schema(draft 2020-12)의 판정 일치 검증. 테스트 전용
    testImplementation("com.networknt:json-schema-validator:3.0.9")
}

// DB 통합 테스트: Compose PostgreSQL(usage DB) 연결, `make test-integration` 전용 (`test`·`make check` 제외, ADR-0004)
val integrationTest: SourceSet by sourceSets.creating {
    compileClasspath += sourceSets.main.get().output
    runtimeClasspath += sourceSets.main.get().output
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
