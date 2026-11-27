# STATUS

- 세션 시작 시 확인, 종료 시 갱신
- 인계 메모는 최근 5개만 유지

## 현재

| 항목 | 내용 |
| --- | --- |
| Phase | 0 — 최소 장애 실험 환경 구축 |
| 진행 중 작업 | 미지정 (P0-05 완료, 브랜치 `feat/p0-05-usage-service`, 이슈 #1) |
| 다음 작업 | P0-06 llm-gateway 제공자 호출과 사용량 이벤트 |

## 열린 질문

결정 시 근거를 커밋이나 ADR에 남기고 목록에서 삭제.

| # | 작업 | 질문 | 기본안 |
| --- | --- | --- | --- |
| 1 | P0-10 | 확정(capture) 이후 도착한 `ModelUsageRecorded` 처리 | 쿼터 사용량 직접 가산 (target-system.md §5) |
| 2 | P0-11 | Trace 저장소: Collector file exporter / Jaeger / Tempo | ADR-0005에서 비교 (ADR-0004는 usage-service 저장 방식) |
| 3 | P0-08 | `max_steps` 초과 `INCOMPLETE`의 확정(capture) 토큰 수: 실제 사용량 합계 vs 예약량 | 실제 사용량 합계 (`ModelUsageRecorded` 기준) |
| 4 | P0-15 | `db.connection-hold` 메커니즘: 커넥션 점유 스위치 / pool 축소 / `pg_sleep` | P0-15 착수 시 비교 |

## 인계 메모 (최신순)

- 2026-11-27 — P0-06 완료(ADR-0006: JDK `HttpClient`, 시작 시 SSM 1회 조회, SQS 직접 발행, 프로세스 메모리 멱등 기록). `POST /v1/model-invocations`, timeout `504 UPSTREAM_TIMEOUT`, 연결 실패 `503`·오류 응답 `502 UPSTREAM_UNAVAILABLE`, 제공자 404 `MODEL_NOT_FOUND`, `ModelUsageRecorded` SQS 발행(`traceparent` 속성, 실패 시 로그·`messaging.client.sent.messages{error.type}`). `make check` 통과, 18182 포트 실행 확인(SSM `PT10S` 적용, SQS 수신, 50ms timeout 504). 후속: SSM 값 변경의 재시작 없는 반영, GenAI 지표·span(P0-11), llm-provider 응답 `model` 별칭 복원과 이벤트 `response_model` 설명 차이 확인, Outbox(Phase 5)
- 2026-11-27 — P0-07 완료(ADR-0007 proposed, 이슈 #3, 브랜치 `feat/p0-07-tool-runtime`). `GET /v1/tools`, `POST /v1/tool-executions`, 툴 `calculator`·`knowledge_search`(번들 문서 6종 BM25)·`current_time`, 미등록 툴 `404`, 입력 `422`, 툴별 timeout(기본 1s, `knowledge_search` 2s) 초과 `504`, 프로세스 메모리 멱등 기록. `make check` 통과, 18084 실제 기동 curl 확인. 후속: `execute_tool` span·`gen_ai.execute_tool.duration`(P0-11), timeout 설정 SSM 연동, ADR-0007 승인
||||||| parent of fc052e8 (docs(llm-gateway): ADR-0006 제공자 호출·설정 조회·사용량 이벤트 발행 (#2) [P0-06])
- 2026-11-27 — Ollama 상시 실행 대신 `make llm-up`/`make llm-down` 수동 기동·종료. LLM 호출 실험 전 `make llm-up` 필수
- 2026-11-27 — P0-05 완료(ADR-0004: `JdbcClient`, Flyway, Compose PostgreSQL 통합 테스트). 예약 API 4종, 조건부 UPDATE 전이와 이력, 쿼터 행 원자 갱신, `429 QUOTA_EXCEEDED`, HikariCP 지표(`pool="usage-db"`). `make check`·`make test-integration`(19건) 통과. 후속: 만료 sweeper 스케줄(도메인 `expire`·`listExpiredReservationIds`만 존재), 쿼터 기간 갱신(V2 시드 기간 2027-01-01까지), `db-max-pool-size` SSM 연동(P0-15), 사건 로그 JSON 출력·`trace_id`(P0-11)
- 2026-11-27 — P0-04 완료. `make up` 컨테이너 8개 healthy, Floci SQS·SSM 확인, 컨테이너 → 호스트 Ollama 연결 확인, `make down` 정리 확인. 측정값은 ADR-0002 도입 결과
- 2026-11-27 — P0-03 완료. 호스트 Ollama 0.40.18 설치, qwen2.5 1.5b·3b 준비. EXP-0001: p95 1초 미만, 출력 일치율 1.0, 지연 주입·TTL 해제 확인
- 2026-11-27 — P0-02 완료. 계약 lint 통과, `libs/contract-testing`으로 Java enum과 `common.yaml` 일치 검사(AgentRun·AgentStep·QuotaReservation·ErrorCategory). Java 패키지 접두사 `aiops`, Gradle 데몬 비활성화
- 2026-11-27 — P0-01 완료. `make check` 전체 통과(guardrails 9개 검사, Java·Python 테스트, lint 11종). P0-03 llm-provider 구현 완료, 지연·출력 일치율 측정은 호스트 Ollama 설치 후 진행. `make up` 미실행
