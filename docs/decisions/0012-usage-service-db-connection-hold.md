---
id: ADR-0012
title: usage-service DB 커넥션 풀 고갈 재현 — 내부 커넥션 점유 스위치 db.connection-hold (관리 API, TTL 필수)
status: accepted
tech: []
date: 2026-11-27
phase: P0
supersedes:
---

## 문제

- 장애 시나리오 S03(usage-service DB 커넥션 풀 고갈, 엣지 `504 UPSTREAM_TIMEOUT`)의 재현 메커니즘 `db.connection-hold` 구현 방식 미결정 (P0-15, 이슈 #11). 실험 실행기는 결정 전 S03 실행 거부
- 재현 조건: 원인은 usage-service HikariCP 풀(`usage-db`)의 커넥션 부족이어야 하고, 증상은 커넥션 대기(`hikaricp_connections_pending`)·획득 timeout(`hikaricp_connections_timeout_total`)과 호출 측 timeout 전파로 관측 필요
- 다른 시나리오(S05 느린 SQL, S10 설정 변경)와 원인·증상이 겹치면 Incident Intelligence 평가의 정답 구분 불가
- Hikari `connectionTimeout` 미설정(라이브러리 기본값 암묵 의존): design-conventions §6 "timeout 명시" 규칙 위반, timeout 예산 표 누락

## 기존 방식

- target-system.md §7: `db.connection-hold`의 후보만 기재 (커넥션 점유 스위치, pool 축소, `pg_sleep`)
- 풀 크기: `aiops.target.usage-service.db-max-pool-size`(기본 10) → `spring.datasource.hikari.maximum-pool-size` (ADR-0004). SSM 미연동, 시작 시 1회 결정
- 장애 주입 선례: llm-provider `PUT/GET/DELETE /admin/faults` (TTL 필수, 메커니즘 이름 기준, 상태 1개)
- usage-service 커넥션 획득 대기 상한: 미설정 → HikariCP 기본값 30s

## 측정 근거

- 결정 전 측정 0건 (재현 수단 부재). 결정 후 실행 확인 결과는 `## 도입 결과`
- 원시 데이터: 실행 확인 출력 (이 ADR `## 도입 결과` 표, 재현 명령 `## 재현 조건`). 엣지 전파 측정(EXP-0003)은 Compose 재빌드 후 실험 실행기로 수행

## 요구사항

- 원인 위치 고정: usage-service Hikari 풀 고갈. PostgreSQL 서버 연결 한도·SQL 지연과 구분
- 재기동 없이 주입·해제 (재기동 자체가 관측 신호 오염)
- TTL 필수(1~1800초), 만료·해제 요청·프로세스 종료 시 자동 반환 (AGENTS.md R6)
- 메커니즘 이름만 사용, 시나리오 ID·원인 라벨의 로그·지표·span 기록 0건 (AGENTS.md R4)
- 운영 경로와 분리, 기본 비활성 (로컬 Compose 환경에서만 활성)
- 대기 요청이 timeout으로 종료 (무한 대기 금지), 값은 timeout 예산 표에 기록
- 게이트 기술 미사용

## 단계 검토

| 단계 | 후보 (현재·하위·대체) | 검토 시나리오 | 판단 |
| --- | --- | --- | --- |
| L0 | 풀 크기 축소(SSM `db-max-pool-size`=1) + 부하 증가 | 설정 변경 장애(S10)와 원인이 겹침, 시작 시 1회 조회라 재기동 필요 → 재기동 자체가 관측 신호를 오염 | 기각 |
| L1 | DB 측 연결 점유(외부 psql 세션 다수) | PostgreSQL `max_connections` 고갈이라 Hikari 풀 고갈과 다른 현상(신규 연결 실패) | 기각 |
| L1 | 쿼리 지연(`pg_sleep`) | 느린 SQL(S05) 증상과 겹침, 풀 고갈이 원인이 아니라 결과 | 기각 (S05에서 사용) |
| L2 | usage-service 내부 커넥션 점유 스위치 `db.connection-hold` (관리 API, TTL 필수) | Hikari 풀 N개 중 K개를 TTL 동안 점유 → 나머지 요청이 커넥션 대기 → orchestrator→usage read timeout(2s) 초과 → 엣지 504 `UPSTREAM_TIMEOUT` | 채택 |

- 상향 조건: 해당 없음 — 장애 주입 수단 결정. 점유 대상 확대(다른 서비스 DB 풀)는 해당 서비스 풀 고갈 시나리오 등재 시 같은 방식 복제

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| 내부 커넥션 점유 스위치 (선택) | 원인이 Hikari 풀에 한정, 재기동 없음, K·TTL 조절, 풀 지표에 직접 반영 | 대상 서비스에 주입 코드 추가(기본 비활성 패키지 분리) | `## 도입 결과` |
| 풀 크기 축소 + 부하 증가 | 코드 변경 0건 | 재기동 필요, 설정 변경 장애(S10)와 원인 중복 | 미해당 |
| 외부 psql 세션 다수 | 대상 서비스 변경 0건 | PostgreSQL 서버 연결 한도 고갈(신규 연결 실패)이라 다른 현상, 다른 서비스 DB 연결까지 영향 | 미해당 |
| `pg_sleep` 쿼리 지연 | 실제 쿼리 경로 사용 | S05 증상과 중복, 풀 고갈이 결과로만 발생 | 미해당 |
| 미도입 | 변경 0건 | Phase 0 재현 대상 S03 미충족 | 미해당 |

## 선정 이유

| 결정 | 근거 |
| --- | --- |
| 관리 API | `PUT /admin/faults/db-connection-hold {"connections": K, "ttl_seconds": T}`, `GET`, `DELETE`(204, 멱등). 응답 `active`, `connections`, `max_connections`, `remaining_seconds`, `expires_at` (llm-provider `/admin/faults`와 같은 `active` 기준) |
| 점유 방식 | `DataSource`에서 커넥션 K개 대여, 트랜잭션·쿼리 없이 보유 (Hikari `active` K 증가). 획득은 전부 또는 없음: 일부 획득 후 실패 시 획득분 반환, 500 `INTERNAL_ERROR`. 점유 1건 유지: 새 PUT은 기존 점유 반환 후 획득 |
| 검증 | `1 <= K <= db-max-pool-size`, `1 <= T <= 1800` 밖이면 400 `INVALID_REQUEST`, 획득 시도 0건 |
| 반환 경로 | TTL 만료(데몬 스레드 1개 `ScheduledThreadPoolExecutor`의 1회 작업), `DELETE`, 애플리케이션 종료(Spring 컨텍스트 종료 = JVM shutdown hook → `DbConnectionHold.close()`, DataSource 종료보다 먼저). 종료 시 대기 중 만료 작업은 미실행·즉시 정지. 강제 종료(SIGKILL)는 프로세스 소멸로 DB 연결 종료 |
| 분리·기본 비활성 | 패키지 `aiops.target.usage.fault`, 설정 `aiops.target.usage-service.fault-injection.enabled`(기본 false). Compose `usage-service`만 `AIOPS_TARGET_USAGESERVICE_FAULTINJECTION_ENABLED=true`. 비활성 시 컨트롤러·빈 미등록(404) |
| 관측 흔적 제거 (R4) | 주입 상태 로그 미기록. `/admin/**` 요청은 `ObservationPredicate`로 HTTP 서버 관측 제외 → `http_server_requests` 지표·span 미생성. 효과는 풀 지표·요청 지연·`event=db_access_failed` 로그로만 관측 |
| Hikari `connectionTimeout` | 30s 명시 (HikariCP 기본값, 실험용 조정 아님). 하위 timeout < 상위 timeout 원칙의 예외: 라이브러리 기본값 유지. 영향: 풀 고갈 시 호출 측 read timeout(orchestrator 2s)이 먼저 발생해 엣지 504, usage-service 대기 요청은 최대 30s Tomcat 스레드 점유 후 500 `INTERNAL_ERROR`(호출 측 포기 뒤라 미전달). 대기 상한을 2s 미만으로 낮추면 usage-service 500 → orchestrator 502 `UPSTREAM_UNAVAILABLE`로 증상 변화 → 값 변경은 별도 결정 |
| 실험 파라미터 | K = 풀 최대 크기(10): 일부 점유는 요청당 커넥션 1개·수 ms 사용의 1 RPS 부하에서 대기 미발생 |

```mermaid
sequenceDiagram
    participant R as 실험 실행기
    participant U as usage-service
    participant P as Hikari 풀 usage-db
    participant O as agent-orchestrator
    R->>U: "PUT /admin/faults/db-connection-hold (K=10, TTL)"
    U->>P: "커넥션 10개 대여, 보유"
    O->>U: "POST /v1/quota-reservations"
    U->>P: "커넥션 대기 (pending 증가)"
    O-->>O: "read timeout 2s → 504 UPSTREAM_TIMEOUT"
    P-->>U: "30s 후 획득 timeout (timeout_total 증가)"
    R->>U: "DELETE (또는 TTL 만료·종료)"
    U->>P: "보유 커넥션 반환"
```

## 도입 결과

같은 조건 전후 비교 대상 부재(첫 구현). 확인 결과 (2026-11-27, macOS arm64, Compose PostgreSQL 사용):

| 검사 | 명령 | 결과 |
| --- | --- | --- |
| 단위·slice 테스트 | `make check` | 통과. 점유 단위 18건(만료 작업 실행 시 반환, 해제·교체·종료 시 반환과 만료 작업 취소, 지난 만료 작업 무해, 부분 획득 실패 시 전량 반환, K·TTL 경계), 관리 API slice 13건(400·500 매핑, 멱등 DELETE), 비활성 기본값(404, 빈 미등록), `/admin/` 요청의 `http_server_requests` 미기록 |
| DB 통합 테스트 | `make test-integration` (`DbConnectionHoldIntegrationTests`, 풀 3·`connection-timeout` 1s 별도 컨텍스트) | 통과. 전체 점유 중 예약 요청: pending 1 이상 관측, 1s 이상 대기 후 500 `INTERNAL_ERROR`, `hikaricp.connections.timeout` 증가. DELETE 후 예약 201, TTL 1s 만료 후 예약 201, K=4 거부 400 |
| 실행 확인 | `SERVER_PORT=18083` bootRun (풀 10, `connection-timeout` 30s) | PUT K=10·TTL 120s → `active` 10. 예약 6건 동시 요청: 1s 시점 `pending` 6, 클라이언트 2s timeout 5건 모두 timeout(orchestrator read timeout 모사), 35s 클라이언트 1건은 30.05s 후 500 `INTERNAL_ERROR`, `timeout_total` 0 → 6, `event=db_access_failed` 로그 6줄. DELETE 후 예약 201(0.05s), `active` 0·`pending` 0. TTL 2s 점유 → 3.2s 후 `active:false`. K=11·TTL 누락 400. 점유 3개 유지 상태 SIGTERM → Hikari 종료 즉시 완료. `/actuator/prometheus`의 `/admin/` 문자열 0건 |

- 엣지 504 전파·실험 보고서(EXP-0003): Compose 재빌드 후 `make exp-run SCENARIO=evaluation/scenarios/S03-db-connection-pool-exhaustion.toml`로 측정

## 트레이드오프

- 대상 서비스에 주입 코드 존재 (기본 비활성, 별도 패키지). 활성 환경에서 관리 API 인증 없음 → 로컬 Compose 한정 (호스트 바인딩 127.0.0.1)
- 점유 PUT은 획득 완료까지 응답 지연 (사용 중 커넥션 반환 대기, 상한 `connectionTimeout` × 미획득 수)
- `connectionTimeout` 30s: 풀 고갈 동안 대기 요청이 Tomcat 스레드 점유 (1 RPS 기준 최대 약 30개), 호출 측 포기 뒤에도 usage-service 처리 지속

## 남은 한계

- 점유는 풀 커넥션 수만 조절. 커넥션 누수(반환 누락) 패턴, 부분 점유의 간헐 대기 재현은 별도 실험 필요
- 관리 API 응답 시각은 서버 시계 기준. 실험 실행기 단계 시각과 별도
- (해소, 2026-11-28) 풀 크기 SSM 연동(`/aiops/target/usage-service/db-max-pool-size`): 실행 중 주기 조회로 Hikari 풀에 반영, 점유 상한은 요청 시점의 현재 풀 최대 크기 기준 (`docs/architecture/target-system.md` §9)
- `connectionTimeout` 하위 < 상위 원칙 예외 유지 여부는 S03 실험 결과(대기 스레드 수, 복구 시간) 확인 후 재검토

## 재현 조건

```sh
make check
make up
make test-integration
cd target-system && SERVER_PORT=18083 AIOPS_TARGET_USAGESERVICE_FAULTINJECTION_ENABLED=true \
  AIOPS_TARGET_USAGEEVENTS_CONSUMER_ENABLED=false ./gradlew :services:usage-service:bootRun
curl -s -X PUT localhost:18083/admin/faults/db-connection-hold -H 'Content-Type: application/json' \
  -d '{"connections": 10, "ttl_seconds": 120}'
curl -s localhost:18083/actuator/prometheus | grep -E '^hikaricp_connections_(active|pending|timeout_total)'
curl -s -X DELETE localhost:18083/admin/faults/db-connection-hold
```

- 환경: macOS arm64, Docker Compose, PostgreSQL 17, Spring Boot 4.2, HikariCP(Spring Boot BOM)

## 결정 승인

소유자 승인 (2026-11-27): 단계 검토 표의 메커니즘 결정(P0-15 명세) 확정, 이후 변경은 새 ADR
