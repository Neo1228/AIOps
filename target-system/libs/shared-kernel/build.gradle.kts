plugins {
    `java-library`
}

description = "도메인 공용 값 객체와 도메인 예외 (의존성 없는 순수 Java, 도메인 패키지가 의존 가능한 유일한 공용 위치)"

dependencies {
    testImplementation(project(":libs:arch-rules"))
}
