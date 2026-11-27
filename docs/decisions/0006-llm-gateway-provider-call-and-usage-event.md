---
id: ADR-0006
title: llm-gateway 제공자 호출·설정 조회·사용량 이벤트 발행 방식 — JDK HttpClient, 시작 시 SSM 1회 조회, SQS 직접 발행
status: accepted
tech: [aws-sdk]
date: 2026-11-27
phase: P0
supersedes:
---

## 문제

- llm-gateway의 LLM 제공자 호출 구현 필요 (P0-06): 명시적 connect/read timeout, 재시도 없음, 하위 서비스별 커넥션 풀 분리 (design-conventions §6)
- 제공자 read timeout 값의 출처: SSM `/aiops/target/llm-gateway/llm-provider-read-timeout`. 조회 시점(시작 시 1회, 주기 갱신, 요청마다) 결정 필요
- 호출마다 `ModelUsageRecorded` v1의 SQS `model-usage-events` 발행. 발행 실패의 사용자 응답 비전파와 기록 방식 결정 필요
- 계약의 `Idempotency-Key` 의미(같은 키·같은 본문 → 같은 결과) 구현 구현 방식 필요. llm-gateway는 DB 미보유 (target-system.md §1)
- 이벤트 본문의 `contracts/events` JSON Schema 적합성 검증 구현 방식 필요

## 기존 방식

해당 없음 — llm-gateway 첫 구현. P0-04까지 패키지 골격과 설정 키(`aiops.target.downstream.llm-provider.*`, `aiops.target.usage-events.queue-name`)만 존재.

## 측정 근거

해당 없음 — 구성 결정. 제공자 지연·timeout 분포는 P0-16(제공자 응답 지연 실험) 착수 시 측정. 동작 근거는 테스트·실행 확인 결과(`## 도입 결과`).

## 요구사항

- 제공자 timeout: `504 UPSTREAM_TIMEOUT`. 연결 실패·제공자 503: `503 UPSTREAM_UNAVAILABLE`. 그 밖의 제공자 오류 응답·해석 불가 응답: `502 UPSTREAM_UNAVAILABLE`. 제공자 404 `model_not_found`: `404 MODEL_NOT_FOUND`(정책 거절)
- 모델 호출 재시도 0회 (중복 과금 방지)
- timeout 예산: 제공자 read timeout + 이벤트 발행 상한 < 호출 측 timeout(agent-orchestrator → llm-gateway 12s, 초기값)
- 발행 실패 시 사용자 응답 유지, 경고 로그와 지표 기록
- 메시지 속성 `traceparent` 전파
- 게이트 기술 미사용 (AWS SDK는 SQS·SSM 한정, ADR-0002)

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 비동기 메시징 L2(SQS, ADR-0002)의 직접 발행. 캐시·조정 L0: 설정값은 시작 시 1회 조회 후 프로세스 수명 동안 고정, 요청 경로의 SSM 호출 0건. 제공자 HTTP 클라이언트는 단계표 밖 구현 선택 |
| 하위·대체 기술과 검토한 대안 | 요청마다 SSM 조회: 요청 경로에 SSM 왕복 추가, SSM 장애의 모델 호출 전파 → 기각. 주기 갱신(프로세스 내 캐시, 캐시·조정 L1): `config.parameter` 주입(SSM 값 변경)의 재시작 없는 반영 가능, Phase 0 재현 대상(S01, S03, S06) 밖 요구 → 미도입. 이벤트 동기 HTTP 기록(비동기 메시징 L0): usage-service 지연의 모델 호출 전파 → 기각(ADR-0002 범위). Outbox: 발행 유실 0건 보장, 저장소(DB) 신설 필요 → Phase 5 대응. 비동기 발행(별도 스레드): 응답 지연 제거, 큐 적체·종료 시 유실 경로 추가 → 미선택. 멱등 기록의 DB 저장: 서비스 DB 신설(llm-gateway 미보유 원칙과 충돌) → 기각. Redis: 게이트 기술(캐시·조정 L3) → 미도입. 제공자 클라이언트 Apache HttpClient 5: 최대 커넥션 수 제한 가능, 의존성 추가 → 미선택(상향 조건 참조) |
| 상향 조건 | 주기 갱신(L1): SSM 값 변경 실험(`config.parameter`)을 ROADMAP에 등재하는 시점, 또는 재시작 없는 timeout 변경 요구 확인 시. Outbox: 발행 실패 지표(`messaging.client.sent.messages{error.type}`)의 실패 건수 1건 이상이 실험 결과 해석을 바꾸는 경우(Phase 5). Apache HttpClient 5: 제공자 동시 연결 수 제한이 스레드 고갈 재현·완화 실험에 필요하다는 측정 결과 확인 시 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| 제공자 호출: JDK `HttpClient` (선택) | 추가 의존 없음, 클라이언트 인스턴스별 커넥션 풀, 요청 단위 timeout | 최대 커넥션 수 설정 부재 | `## 도입 결과` |
| 제공자 호출: Spring `RestClient` | 메시지 변환 자동화 | 내부 전송 계층 선택이 별도 결정, 오류 변환 계층 추가 | 미해당 |
| 제공자 호출: Apache HttpClient 5 | 경로별 최대 커넥션 수, 풀 지표 | 의존성 추가 | 미해당 |
| SSM 조회: 시작 시 1회 (선택) | 요청 경로 SSM 비의존, 단순 | 값 변경 반영에 재시작 필요 | `## 도입 결과` |
| SSM 조회: 주기 갱신 | 재시작 없는 반영 | 갱신 스레드·동시성·실패 정책 추가 | 미해당 |
| 이벤트 발행: 응답 확정 후 같은 스레드 동기 발행 (선택) | 발행 결과의 즉시 기록, 구현 단순 | 발행 지연만큼 응답 지연(상한 0.5s) | `## 도입 결과` |
| 멱등 기록: 프로세스 메모리 (선택) | 추가 저장소 불필요 | 재시작 시 소실, 인스턴스 간 미공유 | `## 도입 결과` |
| 이벤트 스키마 검증(테스트): networknt `json-schema-validator` 3.0.9 (선택) | draft 2020-12·`format` 검사, Jackson 3 기반(Spring Boot 4와 같은 계열) | 테스트 의존성 1개 추가 | `## 도입 결과` |
| 이벤트 스키마 검증(테스트): 필드 직접 단언 | 의존성 추가 0건 | 스키마 파일과 단언의 이중 관리, `additionalProperties`·`const`·`format` 누락 위험 | 미해당 |

## 선정 이유

| 결정 | 근거 |
| --- | --- |
| JDK `HttpClient`, 제공자 전용 인스턴스 | 격벽(하위 서비스별 풀 분리) 충족에 인스턴스 분리로 충분. HTTP/1.1 고정, 리다이렉트 미추종. connect timeout(1s)은 클라이언트, read timeout은 요청 전체 상한(연결·응답 헤더·본문 수신, `sendAsync` + 상한 경과 시 교환 취소). 헤더 이후 본문 정체의 무기한 스레드 점유 방지. 재시도 0회 |
| 모델 별칭 그대로 전달 | 별칭 → 업스트림 모델 매핑의 단일 관리 위치는 llm-provider(`model_aliases`, naming-reference §4). 게이트웨이 사본 미보유 → 설정 불일치 제거. 미등록 별칭은 제공자 404 `model_not_found`로 판정 |
| 실패 분류 | `HttpTimeoutException` → TIMED_OUT(504). 연결 거부·`HttpConnectTimeoutException` → UNAVAILABLE(503). 제공자 503 → 503, 제공자 504 → 504, 그 밖의 상태·해석 불가 본문·응답 전 연결 종료 → ERROR_RESPONSE(502). `finish_reason`은 `stop`·`length`·`tool_calls`만 해석, 그 밖의 값(`content_filter` 등)·128자 초과 응답 모델 이름 → 502. `stop`·`length`의 본문 null → 빈 문자열(계약상 null은 `TOOL_CALLS` 한정) |
| 시작 시 SSM 1회 조회 + 대체값 | 조회 실패·파라미터 부재·해석 불가(`10s`, `50ms`, ISO-8601 외 형식, 단위 없는 숫자, 0 이하) 시 `aiops.target.downstream.llm-provider.read-timeout`(10s) 적용. 적용 값과 출처(`ssm`, `application-property`)를 시작 로그에 기록 |
| 이벤트 발행 상한 0.5s | SQS 클라이언트 `apiCallTimeout` 0.5s(SDK 재시도 포함), 연결 timeout 250ms. 큐 URL은 시작 시 해석(실패 시 첫 발행 때 재해석, 추가 0.5s). 최악값: 제공자 10s(연결 포함) + 큐 URL 0.5s + 발행 0.5s = 11s < 호출 측 12s. SSM 값을 11s 이상으로 바꾸면 예산 위반 → SSM 값 변경 시 호출 측 timeout 동시 검토 필요 |
| 발행 실패 처리 | 어댑터에서 예외 흡수, 경고 로그 `model_usage_event_publish_failed`(`event_id`, `error_code`)와 counter `messaging.client.sent.messages`(`messaging.system.name=aws.sqs`, `messaging.destination.name`, `messaging.operation.name=send`, `error.type`) 증가. `error.type`: 성공 빈 값(Prometheus에서 레이블 부재와 동일, 같은 지표 이름의 레이블 키 집합 일치 조건 충족), 실패 `UPSTREAM_TIMEOUT`·`UPSTREAM_UNAVAILABLE` |
| AWS SDK 전송 계층 | `apache5-client`: connect·socket timeout 명시 설정용. SQS·SSM 클라이언트별 별도 풀. 엔드포인트 `aiops.target.aws.endpoint-url`(`AWS_ENDPOINT_URL`) |
| 멱등 기록 | 키별 요청 본문(값 비교)과 결과 보관, 보존 10분. 같은 키·같은 본문 → 저장 결과(제공자 재호출·이벤트 재발행 없음), 다른 본문 → `422 IDEMPOTENCY_KEY_REUSED`, 첫 요청 처리 중 → `409 IDEMPOTENCY_REQUEST_IN_PROGRESS`. 실패 요청의 키는 즉시 해제 |
| 스키마 검증 라이브러리 | 계약 파일 자체로 이벤트 본문 검증 → 스키마 변경 시 테스트 자동 추종. 테스트 범위 한정(`testImplementation`) |

## 도입 결과

같은 조건 전후 비교 대상 부재(첫 구현). 확인 결과 (2026-11-27, macOS arm64, 호스트 Ollama 기동 상태, Compose llm-provider·Floci 사용):

| 검사 | 명령 | 결과 |
| --- | --- | --- |
| 단위·slice·계약 테스트 | `make check` | 통과 (llm-gateway: domain·application·infrastructure·MVC slice·ArchUnit·계약 enum, 이벤트 본문 JSON Schema 검증 포함) |
| SSM 적용 | 게이트웨이 시작 로그 (`./gradlew :services:llm-gateway:bootRun`, `SERVER_PORT=18182`, `AWS_ENDPOINT_URL=http://localhost:4566`) | `llm-provider read timeout applied: PT10S (source: ssm)` |
| 정상 호출 | `POST localhost:18182/v1/model-invocations` (`aiops-chat-small`) | `201`, `usage` 41/2 토큰, SQS 메시지 1건 수신(`aws sqs receive-message`), 메시지 속성 `traceparent` 일치 |
| 툴 호출 전달 | 같은 API, `tools`에 `calculator` | `201`, `finish_reason=TOOL_CALLS`, `output.content=null`, `arguments={"expression":"17*23"}` |
| 멱등·정책 거절 | 같은 키 재요청 / 같은 키·다른 본문 / 미등록 별칭 | 같은 `invocation_id` 201 / `422 IDEMPOTENCY_KEY_REUSED` / `404 MODEL_NOT_FOUND` |
| timeout | `AIOPS_TARGET_PARAMETERSTORE_ENABLED=false AIOPS_TARGET_DOWNSTREAM_LLMPROVIDER_READTIMEOUT=50ms`로 시작 후 호출 | `504 UPSTREAM_TIMEOUT`(응답 0.46s, 첫 요청 준비 시간 포함), 로그 `status=TIMED_OUT`. 헤더 이후 본문 정체·timeout 뒤 다음 요청 성공은 `HttpModelProviderTests`로 확인 |
| 발행 실패 | `AIOPS_TARGET_USAGEEVENTS_QUEUENAME=model-usage-events-absent`로 시작 후 호출 | 사용자 응답 `201`, 경고 로그 `QueueDoesNotExistException`, `messaging_client_sent_messages_total{error_type="UPSTREAM_UNAVAILABLE"} 1.0` (요청 전체 상한·발행 상한 0.5s 반영 전 빌드에서 실행) |

- 제공자 지연 분포·timeout 비율은 미측정 (P0-16에서 측정)

## 트레이드오프

- SSM 값 변경의 반영에 재시작 필요. 실험 중 `put-parameter --overwrite` 후 llm-gateway 재시작 절차 필요
- 발행 지연만큼 응답 지연 증가(상한 0.5s). 실패 시 이벤트 유실(재발행 0회)
- 멱등 기록의 프로세스 메모리 보관: 재시작 후 같은 키 재요청은 새 호출로 처리, 인스턴스 2개 이상에서 중복 판정 불가
- JDK `HttpClient`의 동시 연결 수 무제한: 느린 제공자 상황의 연결 수는 요청 스레드 수(`server.tomcat.threads.max`, Spring Boot 기본 설정값)로만 제한

## 남은 한계

- 발행 유실 대응(Outbox) 미구현: Phase 5
- llm-provider가 응답 `model`을 별칭으로 복원 → 이벤트 `response_model`과 응답 `model`이 요청 별칭과 동일. 계약 설명(업스트림 모델 이름)과의 차이는 STATUS 열린 질문 후보
- GenAI 지표(`gen_ai.client.inference.duration`, 토큰 histogram)와 span(`chat {model}`, `send model-usage-events`) 미구현: P0-11 관측 환경 범위
- `traceparent`는 수신 값 그대로 전파(새 span ID 미발급): OTel 도입(P0-11) 전 임시 동작
- Problem `trace_id` 빈 값: P0-11

## 재현 조건

```sh
make check                      # 단위·slice·계약 테스트
make up && make llm-up          # Compose(llm-provider, Floci) + 호스트 Ollama
cd target-system && SERVER_PORT=18182 AWS_ENDPOINT_URL=http://localhost:4566 AWS_REGION=us-east-1 \
  AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test LLM_PROVIDER_BASE_URL=http://localhost:8090 \
  ./gradlew :services:llm-gateway:bootRun
docker compose -f infra/compose.yaml exec -T floci aws sqs receive-message \
  --queue-url http://localhost:4566/000000000000/model-usage-events --message-attribute-names All
make llm-down
```

- 환경: macOS arm64, Docker Compose, Floci 2.5.0, Ollama 모델 `qwen2.5:1.5b`(`aiops-chat-small`)

## 개정 (2026-11-27)

- 결정: HTTP 응답·스텝 `model` = 요청 모델 별칭, 이벤트 `response_model` = llm-provider 응답 헤더 `X-Upstream-Model` 값(실제 업스트림 모델), 헤더 부재 시 요청 별칭 [G-04, #38]
- 근거: 별칭과 실제 모델의 혼용으로 사용량 집계 키 불일치

```mermaid
sequenceDiagram
    participant G as llm-gateway
    participant P as llm-provider
    participant K as 이벤트 브로커
    G->>P: "POST /v1/chat/completions (model=별칭)"
    P-->>G: "200, 본문 model=별칭, 헤더 X-Upstream-Model=실제 모델"
    G->>K: "ModelUsageRecorded (response_model=헤더 값 또는 별칭)"
