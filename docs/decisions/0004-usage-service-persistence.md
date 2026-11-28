---
id: ADR-0004
title: usage-service 저장 방식 — JdbcClient, Flyway, Compose PostgreSQL 통합 테스트
status: accepted
tech: []
date: 2026-11-27
phase: P0
supersedes:
---

## 문제

- usage-service 쿼터 예약·확정·해제의 PostgreSQL 저장 필요 (P0-05)
- 같은 워크스페이스 동시 예약에서 한도 초과 예약 방지 필요
- 장애 분석 근거로 실행 SQL, 커넥션 풀 지표, 스키마 변경 이력의 관측 필요 (S03 커넥션 풀 고갈, S04 행 잠금 경합, S05 느린 쿼리의 재현 위치)
- DB 어댑터 검증 구현 방식 필요. Testcontainers는 게이트 기술

## 기존 방식

해당 없음 — usage-service 첫 저장 구현. P0-04까지 Compose의 DB 접속 환경 변수(`SPRING_DATASOURCE_*`)만 존재.

## 측정 근거

해당 없음 — 구성 결정. 예약 지연과 커넥션 풀 사용량은 P0-15(S03) 착수 시 측정. 동시 예약 정합성 근거는 통합 테스트 결과(`## 도입 결과`).

## 요구사항

- 예약 상태 전이의 조건부 UPDATE 원자 처리 (design-conventions §4 저장 규칙)
- 쿼터 부족 시 `429 QUOTA_EXCEEDED`, 동시 예약 합계의 한도 초과 0건
- 실행 SQL의 코드 노출: 느린 쿼리·잠금 경합 실험의 해석 근거
- 스키마 변경의 버전 기록 (PROJECT.md §7.2 변경 추적 데이터)
- HikariCP 지표(`hikaricp_connections_*`)의 `/actuator/prometheus` 노출
- `make check`의 DB 비의존 유지 (Docker 미기동 환경 통과)

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 캐시·조정 L0: 미도입, 정합성은 조건부 UPDATE·unique 제약 (기술 단계표 캐시·조정). DB 접근 계층·스키마 관리 도구는 단계표 밖 구현 선택 |
| 하위·대체 기술과 검토한 대안 | JPA(Hibernate): 쿼터 행 원자 갱신에 네이티브 쿼리 필요, flush 시점과 지연 로딩의 실행 SQL 은닉으로 S05 원인 해석 방해 → 기각. `schema.sql`: 기동마다 재실행, 버전 기록 부재 → 변경 추적 데이터 미확보로 기각. `SELECT ... FOR UPDATE`: 같은 정합성, 왕복 2회와 애플리케이션 계산 구간 동안 행 잠금 유지 → 조건부 UPDATE 1회 대비 잠금 보유 시간 증가(가정)로 미선택. PostgreSQL advisory lock(L2): 행 잠금으로 충분, 상향 근거 미측정 → 미도입. 내장 DB(H2): `ON CONFLICT`, 부분 인덱스, `timestamptz` 방언 차이로 검증 의미 저하 → 기각. Testcontainers: 게이트 기술, Compose PostgreSQL로 같은 엔진·버전 검증 가능 → 미도입 |
| 상향 조건 | advisory lock(L2): 같은 워크스페이스 동시 예약의 행 잠금 대기 p95가 agent-orchestrator → usage-service read timeout(2s, design-conventions §6 초기값·가정)의 절반 초과 측정 시. Testcontainers: CI의 Compose 기동 불가, 또는 테스트 간 DB 상태 간섭으로 재현 실패 확인 시 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| DB 접근: Spring `JdbcClient` (선택) | SQL 그대로 노출, 조건부 UPDATE·`ON CONFLICT` 직접 작성, 의존성 최소(`spring-boot-starter-jdbc`) | 행 매핑 수작업 | 미해당 |
| DB 접근: JPA(Hibernate) | 엔티티 매핑 자동화, `@Version` 기반 낙관적 동시성 제어 | 실행 SQL 은닉, 원자 갱신의 네이티브 쿼리 필요, 엔티티 애너테이션의 domain 순수성 규칙 충돌 | 미해당 |
| 스키마: Flyway (선택) | 버전별 이력(`flyway_schema_history`), 시드 마이그레이션 분리 | 의존성 2개 추가(`spring-boot-starter-flyway`, `flyway-database-postgresql`) | 미해당 |
| 스키마: `schema.sql` | 추가 의존성 부재 | 버전 기록 부재, 기동마다 재실행 | 미해당 |
| 쿼터 갱신: 조건부 UPDATE 1회 (선택) | 왕복 1회, 행 잠금 보유 구간 최소 | 잔여량 규칙의 SQL 술어·도메인 코드 중복 | `## 도입 결과` |
| 쿼터 갱신: `SELECT ... FOR UPDATE` | 잔여량 계산의 도메인 코드 단독 위치 | 왕복 2회, 잠금 보유 구간 증가 | 미측정 |
| DB 테스트: Compose PostgreSQL 통합 테스트 (선택) | 운영 구성과 같은 PostgreSQL 17, 추가 기술 부재 | `make up` 선행 필요, 테스트 간 DB 공유 | `## 도입 결과` |
| DB 테스트: Testcontainers | 테스트별 격리 DB | 게이트 기술, Docker 필수 | 미해당 |
| 미도입 (메모리 저장) | 단순 구조 | 재기동 시 유실, 커넥션 풀 고갈(S03) 재현 불가 | 미해당 |

## 선정 이유

| 결정 | 근거 |
| --- | --- |
| `JdbcClient` | 실행 SQL이 저장소 코드에 그대로 존재 → 느린 쿼리·잠금 경합 주입 위치와 DB span 해석의 일치. domain 계층 애너테이션 불필요 |
| Flyway | `V1__` 스키마, `V2__` 실험용 워크스페이스 시드 분리. 마이그레이션 버전 자체가 변경 이력 데이터. Spring Boot 4의 자동 구성 모듈 분리로 `spring-boot-starter-flyway` + PostgreSQL 지원 모듈(`flyway-database-postgresql`) 사용 |
| 쿼터 갱신: 조건부 UPDATE 1회 | `UPDATE token_quota SET reserved_tokens = reserved_tokens + :n ... WHERE workspace_id = :id AND limit_tokens - used_tokens - reserved_tokens >= :n`. READ COMMITTED에서도 대기 후 갱신 행 기준 술어 재평가 → 동시 예약의 한도 초과 불가. 행 잠금은 같은 워크스페이스 예약 직렬화 지점(S04 재현 위치)으로 유지 |
| 예약 트랜잭션 순서 | 멱등 키 조회 → 워크스페이스 존재 확인 → 예약 행 INSERT → 전이 이력 INSERT → 쿼터 행 UPDATE(마지막) → COMMIT. 쿼터 행 잠금 보유 구간을 UPDATE~COMMIT으로 축소. 쿼터 부족 시 롤백으로 예약 행 미생성 |
| 상태 전이 | `UPDATE quota_reservation SET status = :to, version = version + 1 ... WHERE reservation_id = :id AND status = :from AND version = :version`. 갱신 행 0이면 재조회 후 재판정, 최대 3회(종료 상태의 같은 요청은 200, 다른 종료 상태는 409) |
| 멱등성 | `quota_reservation.idempotency_key` unique 제약 + `INSERT ... ON CONFLICT DO NOTHING`. 같은 키·같은 본문(workspace_id, run_id, requested_tokens 일치) → 기존 예약 반환, 다른 본문 → `422 IDEMPOTENCY_KEY_REUSED`. 같은 키 동시 요청은 unique 인덱스 대기 후 기존 예약 반환. 재판정 3회 안에 미확정 시 `409 IDEMPOTENCY_REQUEST_IN_PROGRESS`. 키 범위는 서비스 전역(호출자 agent-orchestrator 1개, 키 값 UUID 전제) |
| 확정 사용량 | `input_tokens + output_tokens`가 예약량 초과여도 실제 사용량 그대로 기록. 잔여량은 0 하한(`TokenQuota.remainingTokens`). 근거: 이미 소비된 토큰의 과금 누락 방지 |
| 테스트 분리 | `make check`: domain 단독 테스트, application 테스트(`InMemory*` 포트 대역), Spring MVC slice 테스트. `make test-integration`: Gradle `integrationTest` 소스 세트·태스크, Compose PostgreSQL(`usage` DB) 연결. DB 미기동 시 건너뛰기 대신 실패 |
| 커넥션 풀 크기 | `aiops.target.usage-service.db-max-pool-size`(기본 10) → `spring.datasource.hikari.maximum-pool-size`. SSM 파라미터 `/aiops/target/usage-service/db-max-pool-size`와 같은 이름. SSM 연동은 P0-15 착수 시. 이후 실행 중 SSM 반영 구현(1~50, `docs/architecture/target-system.md` §9) |

## 도입 결과

같은 조건 전후 비교 대상 부재(첫 구현). 검증 결과 (2026-11-27, 커밋 `0bf4352` 기준, macOS arm64, Compose PostgreSQL 17.12):

| 검사 | 명령 | 결과 |
| --- | --- | --- |
| DB 비의존 테스트 | `make check` | 통과 (usage-service 단위·application·MVC slice·ArchUnit·계약 테스트 포함) |
| DB 통합 테스트 | `make test-integration` | 4개 클래스 19건 통과: `JdbcTokenQuotaRepositoryTests` 7, `JdbcQuotaReservationRepositoryTests` 8, `QuotaReservationServiceConcurrencyTests` 2, `DatabasePoolMetricsTests` 2 |
| 동시 예약 원자성 | `QuotaReservationServiceConcurrencyTests` | 한도 100, 스레드 8개로 10 토큰 예약 20건 동시 실행 → 성공 10건, `QuotaExceededException` 10건, `reserved_tokens` 100. 같은 멱등 키 20건 → 예약 1건 |
| DB 미기동 시 실패 | `SPRING_DATASOURCE_URL=jdbc:postgresql://localhost:5499/usage ./gradlew :services:usage-service:integrationTest` | 19건 전부 실패, 빌드 실패(건너뛰기 없음) |
| HikariCP 지표 | `curl -s localhost:8083/actuator/prometheus` | `hikaricp_connections_active`·`_idle`·`_pending`·`_max`·`_timeout_total` 노출, 태그 `pool="usage-db"` |

- 예약 지연·잠금 대기 시간은 미측정 (P0-15에서 측정)

## 트레이드오프

- 잔여량 규칙의 이중 위치: `TokenQuota`(도메인, 테스트 대역(test double) 기준)와 SQL 술어(운영). 일치 여부는 통합 테스트로 확인
- 행 매핑 코드의 수작업 유지
- 통합 테스트의 Compose 의존: `make up` 선행, 실험 환경과 같은 `usage` DB 공유 → 테스트는 무작위 워크스페이스 ID 사용 후 정리
- 실패 응답 미저장: 쿼터 부족으로 롤백된 요청의 같은 키 재요청은 재평가(잔여량 회복 시 성공 가능)

## 남은 한계

- 쿼터 기간 갱신(rollover) 미구현: 워크스페이스당 쿼터 행 1개, 기간 경계 미검사
- 만료(`EXPIRED`) 정리 작업(sweeper) 스케줄 미구현: 도메인 메서드와 만료 대상 조회만 존재
- 같은 워크스페이스 고빈도 예약 시 쿼터 행 잠금 경합(S04 재현 대상). 대응은 측정 후 단계표 L2 검토
- `trace_id` 컬럼과 Problem `trace_id`는 OTel 도입(P0-11) 전까지 빈 값. 사건 로그의 JSON 구조화 출력도 P0-11
- 예약 응답 본문은 커밋 후 재조회 값: 응답 직전의 다른 요청 전이(예: 확정)가 반영될 가능성
- V2 시드 기간 종료(2027-01-01) 이후 기간 의미 상실. 기간 갱신 구현 전 새 마이그레이션으로 기간 연장 필요

## 재현 조건

```sh
make check              # DB 비의존 테스트
make up                 # Compose PostgreSQL + usage-service (Flyway V1, V2 적용)
make test-integration   # Gradle integrationTest: localhost:5432/usage (사용자 usage)
```

- 환경: macOS arm64, Docker Compose, PostgreSQL 17 (`infra/compose.yaml`)
- DB 자격 증명: `infra/postgres/init/01-databases.sql`
