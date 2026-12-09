# syntax=docker/dockerfile:1
# 빌드 컨텍스트: target-system/
FROM node:22-alpine AS ui
WORKDIR /ui
COPY services/chat-api/ui/package.json services/chat-api/ui/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY services/chat-api/ui ./
RUN npm run build

FROM eclipse-temurin:21-jdk AS build
WORKDIR /workspace
COPY gradlew settings.gradle.kts build.gradle.kts ./
COPY gradle ./gradle
COPY libs ./libs
COPY services/chat-api ./services/chat-api
COPY --from=ui /ui/dist ./services/chat-api/src/main/resources/static
RUN --mount=type=cache,target=/root/.gradle,sharing=locked \
    ./gradlew --no-daemon --console=plain :services:chat-api:bootJar :services:chat-api:otelAgentJar

FROM eclipse-temurin:21-jre
RUN useradd --system --uid 10001 --no-create-home aiops
WORKDIR /app
COPY --from=build /workspace/services/chat-api/build/libs/app.jar app.jar
# OpenTelemetry Java agent (ADR-0011). 설정: OTEL_* 환경 변수 (infra/compose.yaml)
COPY --from=build /workspace/services/chat-api/build/otel/opentelemetry-javaagent.jar opentelemetry-javaagent.jar
USER aiops
EXPOSE 8080
ENTRYPOINT ["java", "-javaagent:/app/opentelemetry-javaagent.jar", "-jar", "/app/app.jar"]
