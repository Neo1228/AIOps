# STATUS

- 세션 시작 시 확인, 종료 시 갱신
- 인계 메모는 최근 5개만 유지

## 현재

| 항목 | 내용 |
| --- | --- |
| Phase | 0 — 최소 장애 실험 환경 구축 |
| 진행 중 작업 | 미지정 (P0-01 완료) |
| 다음 작업 | P0-05 usage-service 쿼터 예약·확정·해제 |

## 열린 질문

결정 시 근거를 커밋이나 ADR에 남기고 목록에서 삭제.

| # | 작업 | 질문 | 기본안 |
| --- | --- | --- | --- |
| 1 | P0-05 | DB 접근: `JdbcClient` vs JPA | `JdbcClient` (SQL 노출로 S05 느린 쿼리 실험에 유리) |
| 2 | P0-05 | 스키마 관리: Flyway vs `schema.sql` | Flyway (Migration 버전이 변경 추적 데이터, PROJECT.md §7.2) |
| 3 | P0-05 | DB 테스트: Testcontainers(게이트) vs Compose DB 통합 테스트 | 결정 전까지 DB 없는 단위 테스트 |
| 4 | P0-05 | 확정(capture) 이후 도착한 `ModelUsageRecorded` 처리 | 쿼터 사용량 직접 가산 (target-system.md §5) |
| 5 | P0-11 | Trace 저장소: Collector file exporter / Jaeger / Tempo | ADR-0004에서 비교 (ADR-0003은 LLM 백엔드) |
| 6 | P0-08 | `max_steps` 초과 `INCOMPLETE`의 확정(capture) 토큰 수: 실제 사용량 합계 vs 예약량 | 실제 사용량 합계 (`ModelUsageRecorded` 기준) |
| 7 | P0-15 | `db.connection-hold` 메커니즘: 커넥션 점유 스위치 / pool 축소 / `pg_sleep` | P0-15 착수 시 비교 |

## 인계 메모 (최신순)

- 2026-11-27 — P0-04 완료. `make up` 컨테이너 8개 healthy, Floci SQS·SSM 확인, 컨테이너 → 호스트 Ollama 연결 확인, `make down` 정리 확인. 측정값은 ADR-0002 도입 결과
- 2026-11-27 — P0-03 완료. 호스트 Ollama 0.40.18 설치, qwen2.5 1.5b·3b 준비. EXP-0001: p95 1초 미만, 출력 일치율 1.0, 지연 주입·TTL 해제 확인
- 2026-11-27 — P0-02 완료. 계약 lint 통과, `libs/contract-testing`으로 Java enum과 `common.yaml` 일치 검사(AgentRun·AgentStep·QuotaReservation·ErrorCategory). Java 패키지 접두사 `aiops`, Gradle 데몬 비활성화
- 2026-11-27 — P0-01 완료. `make check` 전체 통과(guardrails 9개 검사, Java·Python 테스트, lint 11종). P0-03 llm-provider 구현 완료, 지연·출력 일치율 측정은 호스트 Ollama 설치 후 진행. `make up` 미실행
- 2026-11-27 — 업계 표준 명명 정렬(`naming-reference.md` §10 19건: `llm-gateway`, 확정 `capture`, `QUEUED`·`IN_PROGRESS`·`INCOMPLETE`, `ToolExecution`, RFC 9457 오류 형식, OTel GenAI 관측 이름). 기술 단계표와 R13(단계적 기술 도입), ADR `## 단계 검토` 필수 절 추가. 프로젝트 이름 AIOps 고정
- 2026-11-27 — P0-01 진행. 분산 AIP 구조(ADR-0002), 설계 규칙, 명명 기준, OMP 하네스, 품질 게이트, Gradle 멀티 프로젝트 골격, 외부 LLM 제공자(llm-provider), Compose·Floci 구성 작성
