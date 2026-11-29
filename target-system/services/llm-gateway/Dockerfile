# syntax=docker/dockerfile:1
# 빌드 컨텍스트: target-system/
FROM eclipse-temurin:21-jdk AS build
WORKDIR /workspace
COPY gradlew settings.gradle.kts build.gradle.kts ./
COPY gradle ./gradle
COPY libs ./libs
COPY services/llm-gateway ./services/llm-gateway
RUN --mount=type=cache,target=/root/.gradle,sharing=locked \
    ./gradlew --no-daemon --console=plain :services:llm-gateway:bootJar :services:llm-gateway:otelAgentJar

FROM eclipse-temurin:21-jre
RUN useradd --system --uid 10001 --no-create-home aiops
WORKDIR /app
COPY --from=build /workspace/services/llm-gateway/build/libs/app.jar app.jar
# OpenTelemetry Java agent (ADR-0011). 설정: OTEL_* 환경 변수 (infra/compose.yaml)
COPY --from=build /workspace/services/llm-gateway/build/otel/opentelemetry-javaagent.jar opentelemetry-javaagent.jar
USER aiops
EXPOSE 8082
ENTRYPOINT ["java", "-javaagent:/app/opentelemetry-javaagent.jar", "-jar", "/app/app.jar"]
