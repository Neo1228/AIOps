description = "엣지/BFF: 워크스페이스·대화·메시지 API, 입력 검증, 멱등성"

// DB 접근·스키마 관리: ADR-0004 방식 재사용 (JdbcClient, Flyway), chat-api 적용 근거 ADR-0009
// SSM(설정 조회): libs/shared-ssm이 AWS SDK v2 선언 (ADR-0002)
// agent-orchestrator 호출: JDK HttpClient (추가 의존 없음, ADR-0009)
dependencies {
    implementation("org.springframework.boot:spring-boot-starter-jdbc")
    implementation("org.springframework.boot:spring-boot-starter-flyway")
    runtimeOnly("org.flywaydb:flyway-database-postgresql")
    runtimeOnly("org.postgresql:postgresql")

    implementation(project(":libs:shared-ssm"))
}

// DB 통합 테스트: Compose PostgreSQL(chat DB) 연결, `make test-integration` 전용 (`test`·`make check` 제외, ADR-0004)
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
