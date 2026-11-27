---
id: ADR-0008
title: agent-orchestrator Agent Run 사가(saga) — 코드 상태 머신, 상태 저장 후 보상, 결과 미확인 예약 유지
status: accepted
tech: []
date: 2026-11-27
phase: P0
supersedes:
---

## 문제

- 메시지 1건 = Agent Run 1건의 동기 실행 필요: 쿼터 예약 → 모델 호출 → 툴 실행 반복 → 확정(capture) 또는 보상(release) (target-system.md §3, P0-08)
- 하위 서비스 3개(usage-service, llm-gateway, tool-runtime)의 서로 다른 실패 의미 구분 필요: 정책 거절, 확정 실패, 결과 미확인(timeout·응답 유실)
- 동시 취소(`POST /v1/agent-runs/{run_id}/cancel`)와 실행 중 사가의 경합에서 쿼터 이중 처리(확정 + 해제) 방지 필요
- 장애 분석 근거로 Run·Step 상태와 전이 이력의 영속화 필요. DB 트랜잭션 안 원격 호출 금지(target-system.md §2)

## 기존 방식

해당 없음 — agent-orchestrator 첫 구현. P0-04까지 health·prometheus 엔드포인트와 상태 enum만 존재.

## 측정 근거

해당 없음 — 구성 결정. Run 지연 분포·실패율은 미측정, P0-12 부하 생성기 이후 측정. 검증 근거는 `## 도입 결과`.

## 요구사항

- 계약 `contracts/http/agent-orchestrator.openapi.yaml` 이행: 생성(멱등), 조회(스텝 포함), 취소
- 상태 전이: 전이 표(`AgentRunStatus`·`AgentStepStatus`) 밖 전이 거절, 조건부 갱신, 전이 이력 (design-conventions §4)
- 실패 분류: 하위 정책 거절 그대로 전달, 하위 시스템 장애는 `UPSTREAM_TIMEOUT`·`UPSTREAM_UNAVAILABLE` 변환, 응답에 하위 서비스 이름 미노출 (design-conventions §5.4)
- timeout 예산: Run 전체 20s, 하위 호출 상한 = 각 read timeout과 Run 남은 시간 중 작은 값. 값 출처 SSM
- 모델 호출 재시도 금지 (Phase 0, 중복 과금 방지)
- 게이트 기술·추가 인프라 부재

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 워크플로 L0: 코드 상태 머신 + DB (`AgentRunSaga`, tech-adoption.md 워크플로 표). DB 접근은 ADR-0004와 같은 `JdbcClient`·Flyway, 하위 호출은 ADR-0006과 같은 JDK `HttpClient` |
| 하위·대체 기술과 검토한 대안 | 상태 미저장(메모리 사가): 장애 분석 근거(전이 이력) 부재, 취소 경합 판정 불가 → 기각. L1 DB 폴링 스케줄러: OUTCOME_UNKNOWN 대사(reconciliation)·재시작 재개 요구 미발생 시점이라 미도입. L2 Step Functions·Temporal: 게이트 기술, Run 1건 20s 이내·스텝 6개 이하 규모에 과잉 → 미도입. 하위 호출 Spring `RestClient`: JDK `HttpClient`로 요청 전체 상한·격벽(bulkhead) 충족, 추가 추상화 이득 부족 → 미도입 |
| 상향 조건 | 재시작 시 IN_PROGRESS·OUTCOME_UNKNOWN 잔류 Run 건수가 실험 조건에서 0 초과 측정 시 L1 sweeper(대사·재개) 도입. 분 단위 이상 실행·사람 대기 단계 요구 발생 시 L2 검토 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| 코드 상태 머신 + PostgreSQL, 상태 저장 후 확정·해제 (선택) | 종료 상태 저장이 취소와의 경합 판정 지점, 의존성 부재 | 저장 후 확정·해제 실패 시 예약 잔류(usage-service 만료 의존) | `## 도입 결과` |
| 코드 상태 머신, 확정·해제 후 상태 저장 | FAILED = 해제 완료 의미 보장 | 확정 직후 취소 도착 시 확정 + 해제 이중 처리 경로 존재 | 미해당 |
| 메모리 사가 (상태 미저장) | 구현 최소 | 완료 조건(상태·이력 저장) 미충족 | 미해당 |
| Step Functions·Temporal | 재개·타이머·재시도 내장 | 게이트 기술, 인프라 추가 | 미해당 |

## 선정 이유

| 결정 | 근거 |
| --- | --- |
| 상태 저장 → 확정·해제 순서 | 조건부 갱신(`status`, `version`)으로 종료 전이 하나만 성공 → 확정·해제 중 하나만 실행. 확정·해제 호출 실패는 로그(`quota_capture_failed`, `quota_release_failed`)만 기록, 예약은 usage-service 만료(reservation-ttl 5m)에 위임. 별도 상태 `COMPENSATION_FAILED`는 후속 (target-system.md §5 보상 실패 행) |
| 동시 취소 감지 | 스텝 추가도 Run 자기 전이(`version` 증가) → 취소 저장 이후 사가의 다음 저장 실패 → 재조회 결과(CANCELLED) 반환, 다음 하위 호출 미실행. 예약 저장 전 취소: 사가가 획득한 미저장 예약 해제 |
| OUTCOME_UNKNOWN | 모델 호출 timeout(호출 측 timeout, llm-gateway 504)·응답 유실(응답 없이 연결 종료): 예약 유지(해제 시 실제 사용량 미반영 위험), 재시도 미실행. 대사는 후속(L1) |
| 실패 분류 | 쿼터 예약 `QUOTA_EXCEEDED`(429)·`WORKSPACE_NOT_FOUND`(404) → REJECTED, 코드 그대로 전달. 그 밖의 하위 4xx → 하위 계약 위반으로 FAILED `UPSTREAM_UNAVAILABLE`. timeout → `504 UPSTREAM_TIMEOUT`, 그 밖 → `502 UPSTREAM_UNAVAILABLE`(503 미사용, 멱등 재요청 응답 일치 목적) |
| 툴 오류 처리 | 허용 목록 밖 툴·tool-runtime 정책 거절(404·422): 스텝 FAILED + 모델에 `tool error <code>: <detail>` TOOL 메시지 전달 후 계속(`max_steps`로 상한). 툴 실행 장애(502)·timeout(504): Run FAILED + 해제 |
| `max_steps` | MODEL_CALL + TOOL_CALL 합계. 새 스텝 시작 전 한도 도달 시 INCOMPLETE `MAX_STEPS_EXCEEDED` + 실제 사용량 확정 |
| 멱등 처리 | `Idempotency-Key` unique 제약 + 요청 본문 지문(SHA-256, 본문 원문 미저장). 같은 키·같은 본문: 종료·결과 미확인 Run 재응답(같은 상태 코드), 실행 중 `409`, 다른 본문 `422`. 하위 호출 멱등 키: 예약 `agent-run-<run_id>`, 모델·툴 호출 스텝 ID |
| 툴 정의 | tool-runtime `GET /v1/tools` 조회 결과 프로세스 메모리 보관(이미지 고정 정의). 에이전트 허용 툴만 모델 제공. 조회 실패: QUOTA_RESERVED → FAILED + 해제 |
| timeout 설정 | 시작 시 SSM `/aiops/target/agent-orchestrator/{agent-run-timeout, usage-service-read-timeout, llm-gateway-read-timeout, tool-runtime-read-timeout}` 1회 조회, 실패·부재·해석 불가 시 `application.yml` 대체값 (ADR-0006과 같은 방식). 확정·해제는 Run 마감과 무관하게 usage-service read timeout 적용 |
| 에이전트 시드 | Flyway V2: `assistant-basic`(툴 3종, `max_steps` 6, 예약 4,000 토큰), `assistant-plain`(툴 없음, `max_steps` 1, 예약 2,000 토큰). 값은 가정 |

### 결정 흐름

```mermaid
sequenceDiagram
    participant O as agent-orchestrator
    participant U as usage-service
    participant M as llm-gateway와 tool-runtime
    O->>O: Run QUEUED 저장
    O->>U: 쿼터 예약
    alt 쿼터 거절
        U-->>O: 429 QUOTA_EXCEEDED
        O->>O: Run REJECTED 저장 (예약 없음)
    else 예약 성공
        O->>O: Run QUOTA_RESERVED 저장
        O->>M: 모델 호출과 툴 호출 반복 (스텝 저장)
        alt timeout 또는 응답 유실
            O->>O: Run OUTCOME_UNKNOWN 저장 (예약 유지)
        else 최종 응답 또는 max_steps 초과
            O->>O: Run COMPLETED 또는 INCOMPLETE 조건부 갱신
            O->>U: 확정 capture
        else 하위 시스템 오류
            O->>O: Run FAILED 조건부 갱신
            O->>U: 해제 release (보상)
        end
    end
```

## 도입 결과

같은 조건 전후 비교 대상 부재(첫 구현). 검증 결과 (2026-11-27, macOS arm64, JDK 21):

| 검사 | 명령 | 결과 |
| --- | --- | --- |
| 단위·slice·구조·계약 테스트 | `cd target-system && ./gradlew :services:agent-orchestrator:test` | 15개 클래스 212건 통과 (`AgentRunSagaTests` 23건, `AgentRunControllerTests` 11건, `HttpDownstreamClientsTests` 12건 포함) |
| DB 통합 테스트 | `cd target-system && ./gradlew :services:agent-orchestrator:integrationTest` (Compose PostgreSQL orchestrator DB) | 3개 클래스 9건 통과 (조건부 전이 충돌, CHECK 제약, 같은 멱등 키 동시 요청 1회 실행) |
| 실제 기동 | usage-service 8083·llm-gateway 8082(Compose), tool-runtime 18084·agent-orchestrator 18081(bootRun), `make llm-up` | 일반 질문 `201 COMPLETED`(스텝 1, 토큰 444+2, 예약 CAPTURED used 446). 계산 질문 `201 COMPLETED`(MODEL_CALL → TOOL_CALL calculator → MODEL_CALL, 토큰 968+55, 출력 `7,006,652` 정답, 예약 CAPTURED used 1,023). 워크스페이스 한도 1,000 `429 QUOTA_EXCEEDED`(REJECTED). Ollama 정지 상태 `502 UPSTREAM_UNAVAILABLE`(FAILED, 예약 RELEASED). 완료 Run 취소 `409`. SSM 4개 값 `source: ssm` 적용 로그 |

- Run 지연 분포·실패율은 미측정 (실제 기동 응답 시간 2건 각 3.8s·3.0s는 단일 관측값, 측정값 아님)

## 트레이드오프

- 확정·해제 호출 실패 시 예약 잔류: usage-service 만료 처리 의존, 잔류 동안 워크스페이스 잔여 토큰 감소
- FAILED 응답 시점의 해제 완료 미보장 (상태 저장 후 해제)
- 툴 정의 메모리 보관: tool-runtime 툴 정의 변경 시 orchestrator 재시작 또는 허용 툴 누락 시 재조회 의존

## 남은 한계

- OUTCOME_UNKNOWN 대사(reconcile) 미구현: 결과 미확인 Run과 예약은 수동 확인 대상 (tech-adoption.md 워크플로 L1 후보)
- 프로세스 재시작 시 IN_PROGRESS Run 재개·정리 미구현
- 멱등 하위 호출(예약·확정·해제·툴 실행)의 제한 재시도 미구현
- `invoke_agent`·`chat`·`execute_tool` span과 GenAI 지표 미구현 (P0-11 관측 환경 범위)
- `finish_reason=LENGTH` 응답은 잘린 본문 그대로 COMPLETED 처리
- 실제 기동 시 Compose tool-runtime 컨테이너가 `/v1/tools`에 404 응답. 원인(이미지 갱신 여부) 미확인, 재현에서는 tool-runtime을 bootRun(18084)으로 대체

## 재현 조건

- 커밋: 병합 `901303c` (ADR 최초 커밋 `e33ca10`)
- 명령: `cd target-system && ./gradlew :services:agent-orchestrator:test`, DB 통합 테스트는 `make up` 후 `./gradlew :services:agent-orchestrator:integrationTest`
- 실제 기동: `make llm-up` → `./gradlew :services:tool-runtime:bootRun --args='--server.port=18084'` → `AWS_ENDPOINT_URL=http://localhost:4566 AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test TOOL_RUNTIME_BASE_URL=http://localhost:18084 ./gradlew :services:agent-orchestrator:bootRun --args='--server.port=18081'` → `POST /v1/agent-runs` (agent `00000000-0000-4000-8000-000000000101`, workspace `00000000-0000-4000-8000-000000000001`)
- 환경: JDK 21, Compose PostgreSQL·Floci·usage-service·llm-gateway·llm-provider, 호스트 Ollama(`qwen2.5:1.5b`)

## 결정 승인

소유자 승인 (2026-11-27): 구현과 병합이 완료된 결정으로 승인, 이후 변경은 새 ADR

## 개정 (2026-11-27)

- 결정 1: `OUTCOME_UNKNOWN` 대사. 모델 호출 결과 조회 API 부재로 `AgentRunReconciler`가 진입 후 `reconcile.after`(2m) 경과 Run을 `FAILED`(`OUTCOME_UNRESOLVED`)로 종료하고 쿼터 예약 해제. 다중 인스턴스 경합은 조건부 갱신으로 판정. 같은 키 재요청은 `504 OUTCOME_UNRESOLVED` [G-09]
- 결정 2: 모델 `finish_reason=LENGTH`는 `INCOMPLETE`(`OUTPUT_LIMIT_REACHED`). 잘린 응답을 `output`에 기록, 실제 사용량 확정(capture) [G-14]

```mermaid
stateDiagram-v2
    IN_PROGRESS --> INCOMPLETE: "finish_reason LENGTH (OUTPUT_LIMIT_REACHED) → capture"
    IN_PROGRESS --> OUTCOME_UNKNOWN: "모델 호출 timeout·응답 유실"
    OUTCOME_UNKNOWN --> FAILED: "reconcile.after 경과 (OUTCOME_UNRESOLVED) → release"
    INCOMPLETE --> [*]
    FAILED --> [*]
```
