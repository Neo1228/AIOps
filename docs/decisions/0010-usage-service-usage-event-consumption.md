---
id: ADR-0010
title: usage-service 사용량 이벤트 소비 — SQS long polling 소비자, processed_event 멱등 기록, 사용량 최댓값 반영
status: accepted
tech: []
date: 2026-11-27
phase: P0
supersedes:
---

## 문제

- usage-service의 `ModelUsageRecorded` v1 소비 구현 필요 (P0-10): SQS `model-usage-events`, at-least-once 전달, 순서 보장 미제공
- 완료 조건: `event_id` 기준 멱등 처리, 중복 전달 테스트, 처리 실패 메시지의 DLQ 이동 확인
- 같은 토큰의 두 보고 경로: 확정(capture) 요청의 오케스트레이터 집계값, 모델 호출마다의 이벤트. 단순 합산 시 이중 계산
- 확정·해제·만료 이후 도착 이벤트의 처리 규칙 미정 (STATUS 열린 질문, target-system.md §5 기본안 "쿼터 사용량 직접 가산")
- 미등록 예약 참조 이벤트, 계약 위반 본문의 처리 방식 미정

## 기존 방식

- usage-service: 예약·확정·해제 HTTP API만 존재 (ADR-0004). `aiops.target.usage-events.queue-name` 설정 키만 존재, 소비자 미구현
- llm-gateway: 호출마다 이벤트 직접 발행 (ADR-0006). Floci 큐 `model-usage-events`는 VisibilityTimeout 30s, DLQ `model-usage-events-dlq`, maxReceiveCount 5 (ADR-0002)
- 확정 사용량 = 확정 요청 값으로 덮어쓰기, 해제·만료 = 쿼터 사용량 불변

## 측정 근거

해당 없음 — 구성 결정. 소비 지연·적체 한계는 미측정 (부하 생성기 P0-12 이후 측정 가능). 동작 근거는 테스트·실행 확인 결과(`## 도입 결과`).

## 요구사항

- 같은 `event_id` 재전달: 사용량 변화 0, 메시지 삭제(ack)
- 처리 기록과 사용량 갱신의 원자성: 둘 중 하나만 커밋되는 경로 0개
- 처리 실패 메시지: 삭제 없음 → 재전달, maxReceiveCount 초과 시 DLQ 이동
- 지연 도착 이벤트의 이중 계산 0건, 실제 소비 토큰의 쿼터 반영 누락 0건
- 애플리케이션 시작·종료와 소비 시작·정지 연동, 정지 시 수신 완료 메시지 처리 후 종료
- 지표: 수신·처리 실패·중복 건수
- 게이트 기술 미사용 (AWS SDK는 SQS 한정, ADR-0002)

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 비동기 메시징 L2(SQS, ADR-0002)의 단일 소비자. 소비 구현 방식은 AWS SDK v2 `SqsClient` 직접 long polling(전용 스레드 1개) |
| 하위·대체 기술과 검토한 대안 | 동기 HTTP 기록(비동기 메시징 L0): 사용량 기록 지연의 모델 호출 전파 → ADR-0002에서 기각. Spring Cloud AWS `@SqsListener`: 컨테이너·확인 모드·동시성 설정 제공, 의존성(Spring Cloud 버전 계열) 추가와 Spring Boot 4 호환 확인 비용 → 단일 큐·단일 스레드 요구에 과잉, 미선택. 프로세스 메모리 중복 판정(ADR-0006 방식): 재시작·인스턴스 간 중복 판정 불가 → 쿼터 이중 계산 위험, 기각. 수신 즉시 삭제 후 처리: 처리 실패 시 이벤트 유실, DLQ 확인 불가 → 기각 |
| 상향 조건 | 동시 소비 스레드 증설: `model-usage-events` 적체(`ApproximateNumberOfMessages`) 증가가 단일 스레드 처리량 한계로 확인되는 측정값. Spring Cloud AWS: 큐 2개 이상 소비 또는 확인·재시도 정책 다양화 요구 확인 시. SNS + SQS fan-out(L3): 같은 이벤트의 독립 소비자 2개 이상 필요 시 (tech-adoption.md) |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| 소비: `SqsClient` 직접 long polling + `SmartLifecycle` (선택) | 추가 의존 0건(SDK는 llm-gateway와 같은 BOM), 수신·삭제 시점 명시, 정지 순서 제어 | 스레드·재시도·정지 코드 직접 관리 | `## 도입 결과` |
| 소비: Spring Cloud AWS SQS | 리스너 컨테이너, 확인 모드 설정 | 의존성 계열 추가, 내부 동작(확인 시점·재시도)의 별도 확인 필요 | 미해당 |
| 멱등: `processed_event` unique 기록, 사용량 갱신과 같은 트랜잭션 (선택) | 재시작·다중 인스턴스에서도 중복 판정, 롤백 시 기록도 소멸 | 테이블 증가(보존 정책 필요) | `## 도입 결과` |
| 멱등: 예약 행에 마지막 이벤트 ID 기록 | 테이블 추가 0개 | 순서 보장 없는 전달에서 과거 이벤트 판정 불가 | 미해당 |
| 반영: 사용량 최댓값 `max(확정 보고값, 이벤트 합계)` (선택) | 같은 토큰의 이중 계산 0, 이벤트만 도착한 소비(오케스트레이터 미집계)도 반영 | 두 보고값 차이 발생 시 큰 값 채택 | `## 도입 결과` |
| 반영: 종료 후 이벤트 전량 직접 가산 (STATUS 기본안) | 규칙 단순 | 확정 보고값에 이미 포함된 토큰의 이중 계산 | 미해당 |
| 반영: 종료 후 이벤트 무시 | 이중 계산 0건 | 해제·만료 예약의 실제 소비 누락 | 미해당 |
| 본문 검사: 직접 검사 (선택) | 런타임 의존 추가 0건, 오류 메시지 명시 | 스키마와 코드 이중 관리 → 테스트로 판정 일치 고정 | `## 도입 결과` |
| 본문 검사: JSON Schema 라이브러리 런타임 사용 | 계약 파일 단일 기준 | 런타임 의존 추가, 계약 파일의 이미지 포함 경로 필요 | 미해당 |

## 선정 이유

| 결정 | 근거 |
| --- | --- |
| 전용 스레드 long polling | 수신 1회 최대 10건, `WaitTimeSeconds` 5s(설정 `aiops.target.usage-events.consumer.wait-time`). 정지: 새 수신 중단, 진행 중 수신(최대 5s)과 수신 메시지 처리 완료 후 종료 → Compose 정지 유예 10s 안쪽. `SmartLifecycle` 기본 phase로 웹 서버 정지·DataSource 종료보다 먼저 정지 |
| 수신 실패 처리 | 경고 로그 `usage_event_receive_failed`, 1s 대기 후 재시도. 시작 시 큐 부재·Floci 미기동이어도 HTTP API 기동 유지. SQS 클라이언트 socket·호출 상한 = wait time + 5s (long polling 대기 중 timeout 오판 방지) |
| 트랜잭션 순서 | `processed_event` INSERT(`ON CONFLICT DO NOTHING`, 0행 = 중복) → 예약 조건부 갱신(`status`·`version`) → 쿼터 행 갱신. 확정·해제와 같은 예약 → 쿼터 순서로 교착 회피. 같은 `event_id` 동시 처리는 unique 인덱스 대기 후 0행. 예약 갱신 충돌 시 롤백 후 최대 3회 재판정 |
| 사용량 최댓값 | 예약에 `recorded_tokens`(이벤트 합계) 추가. `used_tokens` = 쿼터 반영 사용량 = max(확정 보고값, `recorded_tokens`). RESERVED: 이벤트 합계만 기록(예약량이 쿼터 점유 중). 확정: max(요청 값, 이벤트 합계). 해제·만료: 확정 보고값 0 → 이벤트 합계를 쿼터 사용량에 반영. 종료 후 도착 이벤트: `used_tokens` 증가분만 쿼터 사용량에 직접 가산 (STATUS 기본안의 이중 계산 보정) |
| 미등록 예약 거절 | 예약 생성(동기 HTTP 커밋)이 모델 호출보다 먼저 → 정상 흐름에서 미등록 예약 이벤트 0건. 미등록 예약은 발행 결함 또는 DB 불일치 신호 → 예약 밖 사용량 기록 대신 미확인(RETAIN)으로 DLQ 보존, 원인 조사 근거 유지. 워크스페이스·Run 불일치도 같은 처리 |
| 확인(ack) 규칙 | 처리 완료·중복: `DeleteMessage`. 계약 위반(`INVALID_REQUEST`)·불일치(`INVALID_REQUEST`)·미등록 예약(`RESERVATION_NOT_FOUND`)·저장 실패(`INTERNAL_ERROR`): 삭제 없음 → VisibilityTimeout 뒤 재전달, 5회 수신 후 DLQ. 삭제 실패: 재전달 시 중복 판정으로 무변경 삭제 |
| 지표 | `messaging.client.consumed.messages`(수신 메시지 수, 재전달 포함), `messaging.process.duration{error.type}`(처리 시간, 실패 건수 = `error.type` 값 있는 count), `aiops.usage.event.duplicates`(중복 전달 건수, 표준 부재 도메인 지표). 공통 태그 `messaging.system.name=aws.sqs`, `messaging.destination.name` |
| 본문 직접 검사 | 최상위 필드 집합(`additionalProperties: false`), 필수 필드, `const`, UUID·date-time 형식, 토큰 수 0 이상 정수, 모델 이름 1~128자. payload 추가 필드 허용(하위 호환). 판정 일치는 테스트에서 계약 스키마(networknt `json-schema-validator`, 테스트 전용)와 대조 |

### 결정 흐름

```mermaid
flowchart TD
    A["SQS 수신"] --> B{"계약 검증 통과"}
    B -->|아니오| N["삭제 없음 재전달"]
    B -->|예| C{"processed_event 존재"}
    C -->|예 중복| D["사용량 변화 0 후 메시지 삭제"]
    C -->|아니오| E["트랜잭션 processed_event INSERT와 사용량 반영"]
    E -->|예약 미등록 롤백| N
    E -->|커밋| F["메시지 삭제 ack"]
    N --> G{"수신 횟수 5회 초과"}
    G -->|예| H["DLQ 이동"]
    G -->|아니오| A
```

## 도입 결과

같은 조건 전후 비교 대상 부재(첫 구현). 확인 결과 (2026-11-27, macOS arm64, Compose PostgreSQL·Floci 사용):

| 검사 | 명령 | 결과 |
| --- | --- | --- |
| 단위·slice·계약 테스트 | `make check` | 통과 (본문 검사의 스키마 판정 일치 20건, 확인 판정·지표, 프로세스 내 SQS 대역의 수신·삭제·재시도·정지·재시작 시 작업 스레드 1개) |
| DB·SQS 통합 테스트 | `make test-integration` | 통과. 동시 중복 전달 4건 중 반영 1건, 확정 후 초과분만 가산, 미등록 예약 롤백(처리 기록 0행). Floci 전용 큐 쌍(VisibilityTimeout 1s, maxReceiveCount 5): 같은 `event_id` 2회 전송 → 반영 1회·두 메시지 삭제, 계약 위반·미등록 예약 → 각 5회 처리 실패 후 DLQ 이동 |
| 실행 확인 | `SERVER_PORT=18083`, `AIOPS_TARGET_USAGEEVENTS_QUEUENAME=usage-events-live-p010`(전용 큐) bootRun | 예약 400 → 이벤트(120+45) 2회 전송 → 확정(100+50) → 지연 이벤트(30+5): 예약 `recorded_tokens` 200·`used_tokens` 200, 쿼터 `used_tokens` 200(확정 시 165 + 지연 35), `processed_event` 2행, `aiops_usage_event_duplicates_total` 1.0. 계약 위반 메시지: `error_type="INVALID_REQUEST"` count 1, 경고 로그 `model usage event not acknowledged`. SIGTERM: 소비자 정지 로그(작업 스레드 종료 확인) 후 웹 서버 graceful shutdown |

- 소비 처리량·적체 한계는 미측정 (P0-12 이후)

## 트레이드오프

- 확정 보고값과 이벤트 합계가 다르면 큰 값 기준 반영. 오케스트레이터 미집계 소비(호출 측 timeout 뒤 게이트웨이 완료) 반영의 대가로 과다 보고 쪽 값 채택
- 해제·만료 예약도 이벤트 합계만큼 쿼터 사용량 증가 (P0-05 대비 동작 변경, 이벤트 없는 예약은 변화 없음)
- `processed_event` 무기한 증가: 정리 작업 미구현
- DB 장애가 VisibilityTimeout 30s × 5회(약 2.5분) 이상 지속되면 정상 이벤트도 DLQ 이동 → DLQ 재처리(redrive) 수동 절차 필요
- 스레드 1개 순차 처리: 메시지 1건 처리 지연이 후속 메시지 지연으로 전파

## 남은 한계

- `traceparent` 메시지 속성 미해석, `process model-usage-events` span 미생성: P0-11 관측 환경 범위
- `processed_event` 보존 정책(SQS 보존 기간 4일 초과분 정리) 미구현
- DLQ 메시지 재처리 도구 미구현
- 정지 대기 상한(wait time + 5s) 초과 시 처리 중 메시지는 미삭제 → 재전달로 처리 (at-least-once)
- 만료 sweeper 미구현(ADR-0004 후속): RESERVED 상태로 남은 만료 예약의 이벤트는 쿼터 반영이 sweeper·확정 시점까지 지연

## 재현 조건

```sh
make check                      # 단위·slice·계약 테스트
make up                         # Compose PostgreSQL(usage DB) + Floci
make test-integration           # DB·Floci SQS 통합 테스트 (전용 큐 생성·삭제)
docker compose -f infra/compose.yaml exec -T floci aws sqs create-queue --queue-name usage-events-live-p010
cd target-system && SERVER_PORT=18083 AWS_ENDPOINT_URL=http://localhost:4566 AWS_ACCESS_KEY_ID=test \
  AWS_SECRET_ACCESS_KEY=test AIOPS_TARGET_USAGEEVENTS_QUEUENAME=usage-events-live-p010 \
  ./gradlew :services:usage-service:bootRun
```

- 환경: macOS arm64, Docker Compose, Floci 2.5.0, PostgreSQL 17

## 결정 승인

소유자 승인 (2026-11-27): 구현과 병합이 완료된 결정으로 승인, 이후 변경은 새 ADR

## 개정 (2026-11-27)

- 결정: 만료 정리 작업 `QuotaReservationExpirySweeper`가 `expires_at` 경과 `RESERVED` 예약을 `EXPIRED`로 전이 (`FOR UPDATE SKIP LOCKED`, 배치 트랜잭션, 주기 30s·배치 100) [G-01]
- 만료 과금 규칙: 해제와 같은 처리. 예약 토큰 반환 + 이벤트 합계(`recorded_tokens`)를 쿼터 반영 사용량으로 기록. 만료 이후 도착 이벤트는 증가분만 쿼터 사용량에 가산

```mermaid
sequenceDiagram
    participant S as 만료 정리 작업
    participant DB as usage DB
    S->>DB: "RESERVED 중 expires_at 경과 행 조회 (FOR UPDATE SKIP LOCKED)"
    S->>DB: "상태 EXPIRED, 예약 토큰 반환, used_tokens = recorded_tokens"
    Note over S,DB: "만료 후 이벤트: recorded_tokens 가산, 증가분만 쿼터 반영"
```
