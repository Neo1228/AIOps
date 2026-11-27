plugins {
    `java-library`
}

description = "contracts/ 계약과 구현의 일치 검사용 테스트 지원 라이브러리"

dependencies {
    api("org.junit.jupiter:junit-jupiter-api")
    implementation("org.yaml:snakeyaml")
}
