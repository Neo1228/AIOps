plugins {
    `java-library`
}

description = "SSM 설정 공용: 문자열 파라미터 조회, SSM 클라이언트 생성, 시간 설정 해석·로그 (파라미터 이름은 서비스가 소유)"

// SSM을 쓰는 서비스만 이 모듈을 include한다. AWS SDK는 여기서만 선언해 다른 서비스 의존성을 늘리지 않는다 (ADR-0002)
dependencies {
    api(platform("software.amazon.awssdk:bom:2.59.10"))
    api("software.amazon.awssdk:ssm")
    implementation("software.amazon.awssdk:apache5-client")
    implementation("org.springframework.boot:spring-boot")
    implementation("org.slf4j:slf4j-api")
}
