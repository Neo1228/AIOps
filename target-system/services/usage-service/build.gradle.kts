description = "워크스페이스 토큰 쿼터: 예약·확정·해제, 사용량 이벤트 소비"

// DB 접근·스키마 관리: ADR-0004 (JdbcClient, Flyway)
dependencies {
    implementation("org.springframework.boot:spring-boot-starter-jdbc")
    implementation("org.springframework.boot:spring-boot-starter-flyway")
    runtimeOnly("org.flywaydb:flyway-database-postgresql")
    runtimeOnly("org.postgresql:postgresql")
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
