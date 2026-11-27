---
id: ADR-0009
title: chat-api 메시지 전송 — DB 멱등 기록, 트랜잭션 분리, agent-orchestrator 동기 호출
status: accepted
tech: []
date: 2026-11-27
phase: P0
supersedes:
---

## 문제

- 메시지 1건 = Agent Run 1건의 동기 처리 필요 (P0-09, `contracts/http/chat-api.openapi.yaml` `sendMessage`)
- 클라이언트 재전송(timeout 뒤 재시도, 중복 클릭)의 Agent Run 중복 실행과 토큰 중복 소비 방지 필요
- Agent Run은 최대 20s(`/aiops/target/agent-orchestrator/agent-run-timeout`, 초기값) 소요. 이 구간의 DB 커넥션 점유 시 엣지 커넥션 풀 고갈
- 하위 정책 거절과 하위 시스템 장애의 엣지 응답 구분 필요 (design-conventions §5.4)

## 기존 방식

해당 없음 — chat-api 첫 구현. P0-04까지 actuator 엔드포인트와 Compose DB 접속 환경 변수만 존재.

## 측정 근거

해당 없음 — 구성 결정. 메시지 지연과 커넥션 사용량은 장애 재현 작업(P0-12 이후)에서 측정. 동시 전송 정합성 근거는 통합 테스트 결과(`## 도입 결과`).

## 요구사항

- `Idempotency-Key`: 같은 키·같은 본문 → 같은 결과, 다른 본문 → `422 IDEMPOTENCY_KEY_REUSED`, 처리 중 → `409 IDEMPOTENCY_REQUEST_IN_PROGRESS`
- 입력 오류 `400 INVALID_MESSAGE` (빈 내용, 공백만, 8000자 초과), 저장 0건
- 하위 정책 거절(`AGENT_NOT_FOUND`, `WORKSPACE_NOT_FOUND`, `QUOTA_EXCEEDED`) 같은 코드·상태 전달
- 하위 시스템 장애 `504 UPSTREAM_TIMEOUT`, `502·503 UPSTREAM_UNAVAILABLE` 변환. 응답 본문의 하위 서비스 이름 금지, 로그 `server.service.name` 기록
- DB 트랜잭션 안 원격 호출 금지 (design-conventions §6)
- read timeout: SSM `/aiops/target/chat-api/agent-orchestrator-read-timeout` (초기값 25s, 가정)

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 캐시·조정 L0: 미도입, 멱등성은 PostgreSQL unique 제약 + `ON CONFLICT DO NOTHING`, 상태 전이는 조건부 UPDATE (ADR-0004 방식). 하위 호출은 동기 HTTP(비동기 메시징 단계표 밖) |
| 하위·대체 기술과 검토한 대안 | 프로세스 메모리 멱등 기록(ADR-0006·0007 방식): 재시작 시 기록 소실 → 재전송이 Agent Run 재실행(토큰 중복 소비)으로 이어짐, chat-api는 대화·메시지를 이미 DB에 저장 → 같은 DB 행에 키 기록으로 충분, 기각. 단일 트랜잭션(저장 + 호출 + 완료): Agent Run 동안 커넥션 점유 → 동시 메시지 수 = 풀 크기 상한, 규칙 위반으로 기각. 비동기 처리(202 + 폴링, SQS): 계약상 동기 201, 상향 근거 미측정 → 미도입. Redis 멱등 저장(L1): 게이트 기술, DB unique 제약으로 충분 → 미도입 |
| 상향 조건 | 비동기 처리: 동기 경로의 엣지 스레드·커넥션 점유가 원인인 지연 전파를 측정으로 확인 시(장애 재현 작업). Redis(L1): 멱등 키 조회·삽입이 chat DB 부하 상위 쿼리로 측정 시 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| 멱등 기록: 사용자 메시지 행의 `(conversation_id, idempotency_key)` unique (선택) | 메시지와 멱등 기록의 원자 저장, 추가 테이블 부재 | 응답 HTTP 상태 미보존 (재응답 시 코드 기준 대표 상태) | `## 도입 결과` |
| 멱등 기록: 별도 idempotency 테이블(응답 본문·상태 저장) | 재응답의 완전 재현 | 메시지 상태와 응답 기록의 이중 관리 | 미해당 |
| 멱등 기록: 프로세스 메모리 | 구현 단순 | 재시작·다중 인스턴스에서 중복 실행 | 미해당 |
| 트랜잭션: 2단계(시작·종료) + 호출은 트랜잭션 밖 (선택) | 커넥션 점유 구간 최소 | 호출 중 프로세스 종료 시 `IN_PROGRESS` 잔류 | 미해당 |
| 트랜잭션: 단일 | 원자성 단순 | 규칙 위반, 풀 고갈 | 미해당 |
| 하위 호출: JDK `HttpClient` (선택) | 추가 의존 부재, ADR-0006과 같은 timeout·격벽(bulkhead) 방식 | 응답 매핑 수작업 | 미해당 |
| 미도입 (멱등 미지원) | 단순 | 계약·완료 조건 위반 | 미해당 |

## 선정 이유

| 결정 | 근거 |
| --- | --- |
| 멱등 키 범위 | 대화 단위 (`message_idempotency_key_uk (conversation_id, idempotency_key)`). 경로 리소스(대화)가 키의 자연 범위. 대화 생성 키는 서비스 전역 (`conversation_idempotency_key_uk`) |
| 동시 전송 직렬화 | 사용자 메시지 `INSERT ... ON CONFLICT DO NOTHING`. 같은 키 동시 INSERT는 unique 인덱스 대기 후 0행 → 재조회로 판정, 최대 3회. 미확정 시 `409` |
| 재요청 판정 | 같은 키 + 같은 `content` → 어시스턴트 상태 기준: `COMPLETED` → 기존 201 본문, `FAILED` → 기록 오류 코드의 Problem, `IN_PROGRESS` → `409`. 다른 `content` → `422` |
| 트랜잭션 경계 | 트랜잭션 1: 멱등 키 조회 → 사용자 `ACCEPTED`·어시스턴트 `IN_PROGRESS` INSERT·이력 → 맥락 조회. Agent Run 호출(트랜잭션 밖). 트랜잭션 2: `UPDATE ... WHERE status = 'IN_PROGRESS' AND version = :v` → `COMPLETED`·`FAILED`, 이력 |
| Agent Run 멱등 키 | 사용자 메시지 ID. chat-api 재요청 판정을 우회한 같은 메시지의 재호출의 오케스트레이터 측 귀결: 같은 Run |
| 하위 응답 매핑 | 201 `COMPLETED`·`INCOMPLETE` → 어시스턴트 `COMPLETED`(출력 내용). 404 `AGENT_NOT_FOUND`·`WORKSPACE_NOT_FOUND`, 429 `QUOTA_EXCEEDED` → 같은 코드 전달. timeout·504 → `504 UPSTREAM_TIMEOUT`. 연결 실패·503 → `503 UPSTREAM_UNAVAILABLE`. 그 밖의 오류 응답·해석 불가 본문·201의 그 밖 상태(`CANCELLED` 등) → `502 UPSTREAM_UNAVAILABLE`. 모든 실패는 어시스턴트 `FAILED` + `error` 저장 후 응답 |
| 실패 기록의 run_id | 실패 Problem의 `instance`(`/v1/agent-runs/{run_id}`) 존재 시 어시스턴트 메시지 `run_id`에 기록. 대사(reconciliation) 근거 |
| read timeout | 시작 시 SSM 1회 조회, 실패·부재·해석 불가 시 `aiops.target.downstream.agent-orchestrator.read-timeout`(25s). 요청 전체 상한(연결·헤더·본문). 재시도 0회 (Agent Run 안 모델 호출 존재, Phase 0 모델 호출 재시도 금지 규칙) |
| 맥락 | 이번 사용자 메시지 이전의 사용자·`COMPLETED` 어시스턴트 메시지 + 이번 메시지, 최근 100건(계약 `maxItems`). 8000자 초과 어시스턴트 내용은 앞부분 8000자 |
| 저장 방식 | ADR-0004와 같은 `JdbcClient`, Flyway, Compose PostgreSQL 통합 테스트. 근거 동일(실행 SQL 노출, 버전 기록) |

### 결정 흐름

```mermaid
sequenceDiagram
    participant C as 클라이언트
    participant H as chat-api
    participant D as chat DB
    participant O as agent-orchestrator
    C->>H: 메시지 전송 (Idempotency-Key)
    H->>D: 트랜잭션 1 시작 키 조회 후 사용자 ACCEPTED와 어시스턴트 IN_PROGRESS INSERT
    H->>O: Agent Run 호출 (트랜잭션 밖)
    O-->>H: 201 COMPLETED 또는 하위 오류
    H->>D: 트랜잭션 2 시작 UPDATE WHERE status IN_PROGRESS AND version
    H-->>C: 201 또는 Problem 응답
    Note over C,H: 처리 중 같은 키 재요청
    C->>H: 메시지 전송 (같은 키, 같은 content)
    H->>D: 키 조회 (어시스턴트 IN_PROGRESS)
    H-->>C: 409 IDEMPOTENCY_REQUEST_IN_PROGRESS
    Note over C,H: 완료 후 재요청
    C->>H: 메시지 전송 (같은 키, 같은 content)
    H->>D: 키 조회 (어시스턴트 COMPLETED)
    H-->>C: 기존 201 본문 재응답
```

## 도입 결과

같은 조건 전후 비교 대상 부재(첫 구현). 검증 결과 (2026-11-27, macOS arm64, Compose PostgreSQL 17.12):

| 검사 | 명령 | 결과 |
| --- | --- | --- |
| 단위·slice 테스트 | `./gradlew :services:chat-api:test` | 10개 클래스 85건 통과 (domain, application + 프로세스 내 HTTP 서버, HTTP 클라이언트, MVC slice, ArchUnit, 계약 enum) |
| DB 통합 테스트 | `./gradlew :services:chat-api:integrationTest` | 3개 클래스 15건 통과: `JdbcMessageRepositoryTests` 10, `JdbcConversationRepositoryTests` 2, `ConversationServiceDatabaseTests` 3 |
| 같은 키 동시 전송 | `ConversationServiceDatabaseTests.concurrentSendsWithSameKeyStartOneRun` | 스레드 8개 동시 전송 → Agent Run 호출 1건, 메시지 행 2건, 나머지 응답 `COMPLETED` 재응답 또는 `409` |
| 실제 기동 | `SERVER_PORT=18089 AGENT_ORCHESTRATOR_BASE_URL=http://127.0.0.1:18081 AWS_ENDPOINT_URL=http://localhost:4566 ./gradlew :services:chat-api:bootRun` + 프로세스 밖 HTTP 서버(agent-orchestrator 계약 응답) | 시작 로그 `read timeout applied: PT25S (source: ssm)`. 201 → 재요청 같은 본문 201 → 다른 본문 422, 429 전달·재요청 429, 500 → 502, 공백 내용 400 `INVALID_MESSAGE`, 27s 지연 → 25.2s 뒤 504 `UPSTREAM_TIMEOUT`(처리 중 같은 키 409), 하위 미기동 → 503. 로그 `assistant_message_failed ... error_code=UPSTREAM_UNAVAILABLE server.service.name=agent-orchestrator` |

- 실제 agent-orchestrator(P0-08) 연동 확인은 미실행 (병행 구현 중)

## 트레이드오프

- 실패 재응답의 상태 코드: 기록은 오류 코드만 보존 → `UPSTREAM_UNAVAILABLE` 재응답은 첫 응답이 503이어도 502
- 메시지 1건당 트랜잭션 2회와 이력 행 4건
- 실패 결과도 멱등 기록 → 같은 키 재시도는 Agent Run 재실행 없이 같은 오류. 재시도에는 새 키 필요
- 통합 테스트의 Compose 의존: 실험 환경과 같은 `chat` DB 공유 → 무작위 대화 ID 사용 후 정리

## 남은 한계

- 호출 중 chat-api 종료 시 어시스턴트 메시지 `IN_PROGRESS` 잔류, 같은 키 재요청은 계속 `409`. 정리 작업(sweeper)·대사(reconciliation) 미구현
- `UPSTREAM_TIMEOUT`으로 `FAILED` 기록한 메시지의 Agent Run이 실제로는 완료(`OUTCOME_UNKNOWN` 이후 확정)일 가능성. 메시지 상태에 결과 미확인 상태 부재, Run 대사 결과의 메시지 반영 미구현
- SSM 값 변경의 재시작 없는 반영 미지원
- `traceparent` 전파와 span은 OTel 도입(P0-11) 전까지 미구현, 이력·Problem `trace_id` 빈 값
- 대화 생성의 워크스페이스·에이전트 존재 미검증 (chat-api에 레지스트리 부재). 부재는 첫 메시지 전송 시 하위 `404` 전달로 확인

## 재현 조건

```sh
make check              # DB 비의존 테스트
make up                 # Compose PostgreSQL(chat DB), Floci(SSM /aiops/target/chat-api/agent-orchestrator-read-timeout)
make test-integration   # Gradle integrationTest: localhost:5432/chat (사용자 chat)
```

- 환경: macOS arm64, Docker Compose, PostgreSQL 17 (`infra/compose.yaml`)
- DB 자격 증명: `infra/postgres/init/01-databases.sql`

## 결정 승인

소유자 승인 (2026-11-27): 구현과 병합이 완료된 결정으로 승인, 이후 변경은 새 ADR

## 개정 (2026-11-27)

- 결정 1: 메시지 상태 `OUTCOME_UNKNOWN` 추가. 오케스트레이터 timeout·`504` 시 어시스턴트 메시지를 `FAILED` 대신 `OUTCOME_UNKNOWN`으로 기록, 응답은 `504` 유지, `run_id`를 대사 근거로 저장 [G-03]
- 결정 2: 멱등 재응답의 HTTP 상태 보존. 실패 시 `error_http_status`(502·503·504) 저장, 같은 키 재요청에 원래 상태 반환 [G-10]
- 남은 한계: `OUTCOME_UNKNOWN` 메시지를 Run 결과로 확정하는 chat-api 대사 작업 미구현

```mermaid
stateDiagram-v2
    [*] --> IN_PROGRESS
    IN_PROGRESS --> COMPLETED: "Run 완료"
    IN_PROGRESS --> FAILED: "하위 오류 (error_http_status 저장)"
    IN_PROGRESS --> OUTCOME_UNKNOWN: "오케스트레이터 timeout 또는 504"
    OUTCOME_UNKNOWN --> COMPLETED: "대사 성공"
    OUTCOME_UNKNOWN --> FAILED: "대사 실패"
```
