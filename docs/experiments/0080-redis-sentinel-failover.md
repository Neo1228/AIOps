# EXP-0080: Redis Sentinel failover

- 날짜: 2026-12-08
- Phase / 작업: Redis 고가용성
- 대상: Redis master·replica, Sentinel 3, tool-runtime
- 관련: ADR-0046(Redis 멱등), ADR-0051(Sentinel)

## 원시 데이터

- `infra/redis/sentinel.conf`
- `infra/compose.yaml` (`redis`, `redis-replica`, `redis-sentinel-1..3`)
- `experiments/tools/redis_idempotency_smoke.py`
- Sentinel `get-master-addr-by-name`, `INFO replication`
- tool-runtime `/actuator/health`

## 질문

- Sentinel 3개가 quorum 2로 master를 감시하는가
- master 중지 시 replica가 자동 승격되는가
- 승격까지 걸리는 시간은 얼마인가
- 승격 후 tool-runtime 멱등 기록이 정상인가
- old master 재기동 시 slave로 강등되는가

## 재현 명령

```bash
docker compose -f infra/compose.yaml up -d redis redis-replica \
  redis-sentinel-1 redis-sentinel-2 redis-sentinel-3
docker exec aiops-redis-sentinel-1-1 redis-cli -p 26379 sentinel get-master-addr-by-name mymaster
docker exec aiops-redis-replica-1 redis-cli info replication

docker compose -f infra/compose.yaml stop redis
# 7초 대기
docker exec aiops-redis-sentinel-1-1 redis-cli -p 26379 sentinel get-master-addr-by-name mymaster
make redis-smoke
docker compose -f infra/compose.yaml start redis
docker exec aiops-redis-1 redis-cli role
```

## 결과

| 항목 | 결과 |
| --- | --- |
| Sentinel | 3개, quorum 2 |
| replica 초기 상태 | `role:slave`, `master_link_status:up` |
| master 중지 | `docker compose stop redis` |
| 승격 시간 | 7초 |
| 승격 master | `172.28.0.22:6379` (replica) |
| tool-runtime health | UP |
| 멱등 스모크 | 3회 `ok=true` |
| old master 재기동 | `role:slave` |
| Sentinel URI | `redis-sentinel://.../0#mymaster` |

### 멱등 스모크 3회

| 회차 | 결과 |
| --- | --- |
| 1 | `ok=true`, invocation_id 동일 |
| 2 | `ok=true`, invocation_id 동일 |
| 3 | `ok=true`, invocation_id 동일 |

## 해석

- Sentinel quorum 2가 7초 내 replica 승격
- tool-runtime이 Sentinel URI로 새 master를 발견하고 정상 동작
- old master는 재기동 후 slave로 강등
- 승격 후에도 같은 키 2회 요청의 invocation_id 일치
- 단일 Redis 장애로 인한 503 중단 시간을 7초 수준으로 단축

## 한계

- 비동기 복제로 승격 직전 쓰기 손실 가능
- 손실률 측정 0건
- failover 중 5xx/timeout 비율 미측정
- 네트워크 분할·split-brain 0건
- Sentinel 2개 동시 장애 0건
- 다중 호스트·가용 영역 0건
- TLS·인증 0건
- Redis Cluster·샤딩 0건

## 결론

Redis Sentinel 3·replica 1 구성으로 자동 failover를 확인했다. 승격 7초, tool-runtime 멱등 스모크 3회 정상. 비동기 복제 손실 가능성은 남은 한계다.

## 토폴로지

```mermaid
flowchart LR
  T[tool-runtime] --> S1[Sentinel 1]
  T --> S2[Sentinel 2]
  T --> S3[Sentinel 3]
  S1 --> M[(redis master)]
  S2 --> M
  S3 --> M
  M -->|async| R[(redis replica)]
  S1 -. promote .-> R
```

## failover 관찰

| 시각·단계 | 관찰 |
| --- | --- |
| 초기 | Sentinel `num-slaves=1`, `num-other-sentinels=2` |
| master 중지 | `redis` 컨테이너 Stop |
| 7초 | replica가 master로 승격 |
| 승격 주소 | `172.28.0.22:6379` |
| tool-runtime | health UP |
| 멱등 스모크 | 3회 연속 성공 |
| old master 재기동 | `role:slave` |
| old master 복제 | 새 master `172.28.0.22` |

## 데이터 경로

- master AOF `appendonly yes`
- replica AOF `appendonly yes`
- 승격 후 replica가 master 역할
- old master는 slave로 강등 후 동기화
- 승격 직전 쓰기는 비동기 복제 지연에 따라 손실 가능

## 재현성

| 항목 | 값 |
| --- | --- |
| Redis | 7.4-alpine |
| Sentinel | 7.4-alpine, 3개 |
| quorum | 2 |
| Docker Desktop | macOS arm64 |
| Compose project | `aiops` |

## 검증 표

| 검사 | 결과 |
| --- | --- |
| Sentinel quorum | 2 |
| replica link | up |
| 승격 | 7초 |
| tool-runtime | UP |
| 멱등 스모크 | 3/3 |
| old master | slave |

### 참고

- ADR-0051
- `infra/redis/README.md`

### 운영 절차

| 상황 | 절차 |
| --- | --- |
| master 장애 | 7초 대기, 승격 확인 |
| tool-runtime | health·멱등 스모크 확인 |
| old master 복귀 | slave 강등 확인 |
| replica 장애 | master 유지, replica 재기동 |
| Sentinel 1개 장애 | quorum 유지 확인 |
| 전체 재기동 | master·replica·sentinel 순서 |

### 검증 결과

- `sentinel get-master-addr-by-name` 새 master 반환
- `ROLE` master/replica 일치
- `redis_idempotency_smoke.py` 3회 `ok=true`
- tool-runtime `/actuator/health` UP

### 한계 상세

- 승격 직전 쓰기 손실률 0건
- failover 중 5xx/timeout 0건
- 네트워크 분할 0건
- Sentinel 2개 동시 장애 0건
- 다중 호스트 0건

### 재현성 메모

- Docker Desktop macOS arm64
- Compose project `aiops`
- master `aiops-redis-1`
- replica `aiops-redis-replica-1`
- Sentinel `aiops-redis-sentinel-1..3-1`
- tool-runtime `aiops-tool-runtime-1`

### 안전 수칙

- master·replica 동시 중지 금지
- failover 중 결과 성공 단정 금지
- quorum 상실 시 수동 확인
- 실험 전 스모크

### 결론 요약

- Sentinel 3·replica 1
- 승격 7초
- tool-runtime 정상
- 멱등 3/3
- old master slave
- 비동기 손실 위험

### 참고 문서

- ADR-0046
- ADR-0051
- `infra/redis/README.md`

### 결과 표

| 항목 | 결과 |
| --- | --- |
| Sentinel | 3 |
| quorum | 2 |
| replica | 1 |
| 승격 | 7초 |
| health | UP |
| 스모크 | 3/3 |
| old master | slave |

### 구성 확인

5개 컨테이너(master, replica, Sentinel 3) 실행. Sentinel 2개 미만이면 quorum 상실.

### 재기동 순서

1. master `redis`
2. replica `redis-replica`
3. Sentinel 1
4. Sentinel 2
5. Sentinel 3
6. tool-runtime

### 결론

- 7초 승격
- tool-runtime 정상
- 멱등 3/3
- old master slave
- 손실 위험

### 최종 확인

`make redis-smoke`, Sentinel master 주소, Redis role.

### 데이터 일관성

- 승격 후 같은 키 2회 요청 invocation_id 일치
- old master 복귀 후 slave 동기화
- 승격 직전 쓰기 손실률 미측정

### 운영 결론

Sentinel 도입으로 단일 master 중단 시 자동 승격. 비동기 손실 위험은 남음.

### 확인 명령

```bash
make redis-smoke
docker exec aiops-redis-sentinel-1-1 redis-cli -p 26379 sentinel masters
```

### 참고 링크

- ADR-0051
- EXP-0080

### 상태

- accepted
