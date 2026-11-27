description = "LLM 게이트웨이: 모델 배포 선택, 제공자 호출, 토큰 사용량 측정, 사용량 이벤트 발행"

// AWS SDK v2: SQS(사용량 이벤트 발행)·SSM(설정) 한정 (ADR-0002). 전송 계층: apache5-client(timeout 명시 설정용)
// 제공자 호출: JDK HttpClient (추가 의존 없음, ADR-0006)
dependencies {
    implementation(platform("software.amazon.awssdk:bom:2.59.10"))
    implementation("software.amazon.awssdk:sqs")
    implementation("software.amazon.awssdk:ssm")
    implementation("software.amazon.awssdk:apache5-client")

    // 이벤트 본문의 contracts/events JSON Schema(draft 2020-12) 검증. 테스트 전용 (ADR-0006)
    testImplementation("com.networknt:json-schema-validator:3.0.9")
}
