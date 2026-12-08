---
id: ADR-0046
title: tool-runtime 멱등 기록 Redis 공유 저장
status: accepted
tech: ["redis"]
date: 2026-12-08
phase: Phase 16
supersedes:
---

## 문제

- tool-runtime 멱등 기록이 프로세스 메모리(`InMemoryIdempotencyStore`)에 한정
- 재기동 시 기록 유실, 두 인스턴스가 같은 Idempotency-Key를 각자 선점해 툴 중복 실행 가능성
- 일괄 실행 API도 호출별 키를 쓰므로 다중 인스턴스에서 같은 문제
- 툴 부수 효과가 늘어나면 중복 실행 비용이 커짐

## 기존 방식

- `InMemoryIdempotencyStore`: `LinkedHashMap`, 상한 10,000, TTL 10분
- tool-runtime 단일 인스턴스 전제 (ADR-0007 남은 한계)
- 재시작 후 같은 키 재요청은 새 실행

## 측정 근거

- `InMemoryIdempotencyStoreTests` 단일 인스턴스 4건
- 두 store 인스턴스가 같은 키를 각자 선점하는 한계 시험 0건
- Redis 도입 후 같은 키 2회 요청이 같은 invocation_id를 반환하는 실호출 1건
- Redis 지연·장애 주입·다중 인스턴스 처리량 미측정

## 요구사항

- 두 인스턴스가 같은 키를 원자적으로 공유
- 처리 중·완료 기록을 TTL로 저장
- 같은 키·다른 요청은 기존 `IdempotencyKeyReusedException` 유지
- 실패·timeout·입력 오류 시 키 해제
- Redis 장애 시 tool-runtime 기동은 가능하되 실행 시 명확한 오류
- Redis는 로컬 Compose, AOF 영속

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 외부 Redis 저장소. 기술 단계표의 캐시·조정 L1(외부 키-값 저장소) |
| 하위·대체 기술과 검토한 대안 | (1) 메모리 유지: 단일 인스턴스·재기동 유실 → 기각. (2) PostgreSQL 공유 테이블: tool-runtime DB 의존·스키마 추가, TTL·원자 선점을 직접 구현 → 보류. (3) sticky session·단일 인스턴스: 수평 확장 불가 → 기각. (4) Redis: TTL·원자 Lua·다중 인스턴스 공유 → 선택 |
| 상향 조건 | Redis 지연이 툴 timeout을 잠식하거나 Redis 장애가 실행 전체를 막으면 PostgreSQL/전용 저장소·서킷브레이커 검토. 다중 리전이 필요하면 Redis Cluster 검토 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| Redis 공유 저장 (선택) | 원자 선점·TTL·다중 인스턴스 | 외부 의존·운영 | EXP-0075 |
| 메모리 유지 | 의존성 0 | 중복·유실 | 미해당 |
| PostgreSQL 테이블 | 기존 DB | 스키마·TTL·청소 | 보류 |
| 단일 인스턴스 고정 | 변경 0 | 확장 불가 | 미해당 |

## 선정 이유

- `RedisIdempotencyStore`가 `IdempotencyStore` 포트 구현, 실행 서비스 변경 최소화
- `claim`은 Lua `GET`-없으면 `SET PX`로 원자 선점
- `complete`는 같은 키에 완료 JSON·TTL, `release`는 DEL
- Lettuce 연결은 첫 사용 시 생성해 테스트 문맥 기동의 Redis 의존 0건
- Compose Redis AOF·healthcheck, tool-runtime depends_on

## 도입 결과

| 검사 | 명령 | 결과 |
| --- | --- | --- |
| Redis 공유 단위 | `./gradlew :services:tool-runtime:test --tests '*RedisIdempotencyStoreTests'` | 통과 |
| 실제 API 2회 | 같은 Idempotency-Key | 같은 invocation_id |
| Redis 키 | `redis-cli --scan` | `aiops:tool-runtime:idempotency:<key>` |
| 기동 | `docker compose up -d --build tool-runtime` | health UP |
| 전체 검사 | `make check` | 통과 |

- Redis 장애·지연·다중 인스턴스 동시 요청 처리량 미측정
- Redis AOF 복구 시간 미측정

## 트레이드오프

- 외부 Redis 운영·메모리·영속 비용
- Redis 장애 시 툴 실행 실패 (메모리 폴백 없음)
- JSON 직렬화로 기록 크기 증가
- TTL 10분, Redis maxmemory 정책 미설정

## 남은 한계

- Redis 장애 주입·서킷브레이커 0건
- 다중 tool-runtime 인스턴스 실제 부하 시험 0건
- Redis Cluster·고가용성 0건
- 키 해제·TTL 경계 시험 일부만 수행
- 멱등 기록 암호화·접근 제어 0건

## 재현 조건

- 커밋: 이 ADR과 같은 PR
- 명령: `docker compose up -d redis`, `docker compose up -d --build tool-runtime`, 같은 키로 `POST /v1/tool-executions` 2회
- Redis: `redis:7.4-alpine`, 127.0.0.1:6379, AOF
- 환경: JDK 21, Docker Compose

## 결정 승인

소유자 승인 (2026-12-08): 구현과 검증 완료로 승인.

## 추가 검증: health·장애 응답·스모크

| 항목 | 결과 |
| --- | --- |
| Redis health | `ping()` 성공 UP, 실패 DOWN |
| Redis 예외 응답 | 503 `UPSTREAM_UNAVAILABLE` |
| 스모크 | `make redis-smoke` `ok=true`, 같은 invocation_id |
| Redis 키 | `aiops:tool-runtime:idempotency:<key>` |
| tool-runtime health | `/actuator/health` UP |

- Redis health DOWN과 앱 기동 상태 독립
- Redis 예외의 503 `UPSTREAM_UNAVAILABLE` 매핑
- 스모크: 같은 키 2회 invocation_id 비교
- 다중 인스턴스 동시 요청·Redis 장애 주입 미측정

## 운영 메모

- Compose Redis: AOF 활성, 재기동 후 기록 복구 시도
- Redis 키 TTL 10분, 툴 timeout 1초 대비 충분
- health indicator: ping만 수행, 실행 경로와 독립
- Redis 장애 503: 클라이언트 재시도 대상, 같은 키 재시도는 복구 후 멱등 재사용
- `redis-cli --scan`: 로컬 진단용, 운영 스캔 명령 미사용
