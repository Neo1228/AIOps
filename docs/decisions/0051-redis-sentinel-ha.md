---
id: ADR-0051
title: Redis Sentinel 고가용성 - 멱등 기록 단일 장애점 제거
status: superseded
tech: ["redis"]
date: 2026-12-08
phase: Phase 16
supersedes:
superseded_by: ADR-0081
---

## 문제

- tool-runtime 멱등 기록의 단일 Redis 인스턴스 의존
- Redis 중지 시 툴 실행 503 `UPSTREAM_UNAVAILABLE`, 재시도 시 멱등 기록 상실
- ADR-0046: 다중 인스턴스 동시 요청·Redis 장애 주입 미측정

## 측정 근거

| 측정 | 결과 | 원시 경로 |
| --- | --- | --- |
| Sentinel 수 | 3, quorum 2 | `sentinel masters` |
| replica | 1, `master_link_status=up` | `INFO replication` |
| master 중지→승격 | 7초 | `sentinel get-master-addr-by-name` |
| 승격 후 tool-runtime | health UP | `/actuator/health` |
| 승격 후 멱등 스모크 | 3회 연속 `ok=true` | `redis_idempotency_smoke.py` |
| old master 재기동 | slave로 강등 | `ROLE` |
| Sentinel URI | `redis-sentinel://…/0#mymaster` | `REDIS_URI` |

## 기존 방식

| 방식 | 한계 |
| --- | --- |
| 단일 Redis | 프로세스·호스트 장애 시 전체 멱등 기록 중단 |
| 수동 replica + `REPLICAOF` | 승격 자동화·quorum·클라이언트 발견 부재 |
| Redis Cluster | 샤딩·다중 키 연산 제약, 현재 데이터 규모에 과도 |
| DB 멱등 테이블 | Redis 이점(원자 선점·TTL) 상실 |

## 요구사항

- master 장애 시 자동 승격
- quorum 2, split-brain 방지
- tool-runtime의 Sentinel 기반 master 발견
- 승격 후 멱등 기록 읽기·쓰기 정상
- 복제 지연·데이터 손실 위험 명시
- 로컬 Compose 재현

## 기술 후보

| 후보 | 장점 | 단점 |
| --- | --- | --- |
| Redis Sentinel | 자동 failover, 클라이언트 표준 지원 | 비동기 복제, 최근 쓰기 손실 가능 |
| Redis Cluster | 샤딩·고가용성 | 다중 키·Lua 제약, 운영 복잡 |
| 단일 Redis + 재시작 | 단순 | 장애 중단 |
| DB 멱등 테이블 | 트랜잭션 일관성 | 원자 선점·TTL 구현 비용 |

## 선정 이유

현재 멱등 키는 단일 키 Lua 연산이며 데이터 규모가 작다. Sentinel은 기존 키 구조·Lua를 유지하면서 자동 승격을 제공한다. Cluster는 샤딩 요구가 없어 과도하다.

## 결정

- Redis master 1, replica 1, Sentinel 3 (quorum 2)
- Sentinel `down-after-milliseconds=5000`, `failover-timeout=60000`
- tool-runtime `REDIS_URI=redis-sentinel://sentinel-1:26379,sentinel-2:26379,sentinel-3:26379/0#mymaster`
- replica AOF 활성
- Sentinel 설정은 컨테이너 시작 시 `/tmp`로 복사
- Redis master 포트 6379 유지

```mermaid
flowchart LR
  T[tool-runtime] -->|sentinel URI| S1[Sentinel 1]
  T --> S2[Sentinel 2]
  T --> S3[Sentinel 3]
  S1 --> M[(Redis master)]
  S2 --> M
  S3 --> M
  M -->|async replication| R[(Redis replica)]
  S1 -. failover .-> R
```

## 단계 검토

| 구분 | 단계 | 기술 | 검토 결과 |
| --- | --- | --- | --- |
| 하위 | L0 | 단일 Redis | 단순, 장애 중단 |
| 하위 | L1 | 수동 replica | 승격 자동화 0건 |
| 대체 | L2 | Redis Cluster | 샤딩 요구 0건, 과도 |
| 채택 | L3 | Redis Sentinel | 자동 승격·quorum·클라이언트 표준 |
| 상위 | L4 | Cluster + Sentinel | 샤딩·다중 키 요구 발생 시 |

상향 조건: 멱등 키 처리량이 단일 master 한계를 넘거나, 샤딩·다중 키 원자성이 필요할 때.

## 도입 결과

| 항목 | 결과 |
| --- | --- |
| Sentinel | 3, quorum 2 |
| replica | 1, link up |
| 승격 | 7초 |
| tool-runtime | 승격 후 health UP |
| 멱등 스모크 | 3회 `ok=true` |
| old master | slave 강등 |
| Sentinel URI | tool-runtime 연결 성공 |

## 트레이드오프

- Redis 컨테이너 5개 (master·replica·sentinel 3)
- 비동기 복제로 최근 쓰기 손실 가능
- Sentinel quorum·네트워크 분할 운영 복잡
- failover 중 짧은 쓰기 실패 가능
- replica 읽기 분산은 미적용

## 남은 한계

- 승격 직전 쓰기 손실률 미측정
- 네트워크 분할·split-brain 시나리오 0건
- Sentinel 자체 장애 1개 시 quorum 유지 시험만, 2개 장애 미측정
- Redis Cluster·샤딩 0건
- TLS·인증 0건
- 다중 호스트·가용 영역 0건
- failover 중 5xx/timeout 비율 미측정

## 재현 조건

```bash
docker compose -f infra/compose.yaml up -d redis redis-replica redis-sentinel-1 redis-sentinel-2 redis-sentinel-3
docker exec aiops-redis-sentinel-1-1 redis-cli -p 26379 sentinel get-master-addr-by-name mymaster
docker compose -f infra/compose.yaml stop redis
# 7초 후 승격 확인
make redis-smoke
docker compose -f infra/compose.yaml start redis
```

## 결정 승인

소유자 승인 (2026-12-08): 구현과 검증 완료로 승인.

## Sentinel 구성 근거

- quorum 2: Sentinel 1개 장애에도 과반 유지, 2개 동시 장애 시 승격 불가
- `down-after-milliseconds=5000`: 일시 지연의 장애 오판 방지
- `failover-timeout=60000`: 재승격 폭주 방지
- `parallel-syncs=1`: 승격 후 replica 동기화 부하 제한
- `resolve-hostnames=yes`: Compose 서비스 이름 사용
- master·replica AOF: 재기동 후 데이터 복구 시도

## 클라이언트 발견

```mermaid
sequenceDiagram
  participant T as tool-runtime
  participant S as Sentinel quorum
  participant M as master
  T->>S: get master by mymaster
  S-->>T: master address
  T->>M: Redis 명령
  M-->>T: 응답
```

- Lettuce `redis-sentinel://` URI가 Sentinel 목록과 master 이름 파싱
- master 주소 변경 시 Lettuce 재연결
- `REDIS_URI` 환경 변수 1개로 교체

## 장애 모드

| 장애 | 영향 | 대응 |
| --- | --- | --- |
| master 중지 | 7초 승격 | replica 승격, 클라이언트 재연결 |
| replica 중지 | 복제 중단 | master 유지, replica 복구 후 동기화 |
| Sentinel 1개 중지 | quorum 유지 | 나머지 2개 감시 |
| Sentinel 2개 중지 | 승격 불가 | 단일 장애점으로 축소 |
| 네트워크 분할 | split-brain 가능성 | quorum·down-after로 완화, 미측정 |
| 최근 쓰기 손실 | 멱등 키 유실 가능 | TTL·재실행 정책으로 완화, 측정 필요 |

## 대안 비교

| 대안 | 승격 자동화 | 다중 키 | 운영 복잡도 | 판단 |
| --- | --- | --- | --- | --- |
| 단일 Redis | 0건 | 지원 | 하 | 장애 중단 |
| 수동 replica | 수동 | 지원 | 중간 | 자동화 0건 |
| Sentinel | 자동 | 지원 | 중 | 채택 |
| Cluster | 자동 | 제약 | 상 | 샤딩 요구 0건 |

## 운영 검증

| 항목 | 결과 |
| --- | --- |
| Sentinel 3 | quorum 2 |
| replica | link up |
| master 중지 | 7초 승격 |
| tool-runtime | health UP |
| 멱등 스모크 | 3회 |
| old master | slave |
| Sentinel URI | 연결 성공 |

## 롤백

Sentinel 장애·복잡도가 실험을 방해하면 `REDIS_URI`를 `redis://redis:6379`로 되돌리고 Sentinel·replica를 제거한다. 멱등 기록 데이터는 master 볼륨에 유지된다.

## 측정 상세

| 단계 | 시간 |
| --- | --- |
| master 중지 | 0초 |
| Sentinel down 판정 | 5초 |
| 승격 완료 | 7초 |
| tool-runtime 재연결 | 승격 후 즉시 |
| 멱등 스모크 3회 | 3/3 성공 |

## 참고

- `infra/redis/README.md`
- `docs/experiments/0080-redis-sentinel-failover.md`

## 운영 주의

- Sentinel 재시작 시 template 복사, failover 상태 유지 확인
- master 승격 직전 쓰기 손실 가능
- 멱등 키 TTL 10분
- 손실 시 중복 실행 가능
- quorum 2, Sentinel 1개 장애 허용
- Sentinel 2개 동시 장애 시 승격 불가
- 다중 호스트·가용 영역 0건

## 확장 조건

| 조건 | 다음 단계 |
| --- | --- |
| 단일 master 처리량 한계 | Redis Cluster |
| 다중 가용 영역 | Sentinel 분산 |
| TLS·인증 | Redis TLS |
| 샤딩·다중 키 | Cluster 설계 |

## 모니터링·검증

| 항목 | 명령 |
| --- | --- |
| master | `sentinel get-master-addr-by-name` |
| replica | `sentinel replicas mymaster` |
| Sentinel | `sentinel masters` |
| Redis role | `ROLE` |
| tool-runtime | `/actuator/health` |
| 멱등 | `make redis-smoke` |

## 재현성 메모

- Docker Desktop macOS arm64
- Compose project `aiops`
- master `aiops-redis-1`
- replica `aiops-redis-replica-1`
- Sentinel `aiops-redis-sentinel-1..3-1`
- tool-runtime `aiops-tool-runtime-1`

## 안전 수칙

- master·replica 동시 중지 금지
- failover 중 툴 결과 성공 단정 금지
- quorum 상실 시 수동 확인
- 멱등 키 손실 가능성 고려
- 실험 전 `make redis-smoke`

## 결론 요약

- Sentinel 3·replica 1
- 승격 7초
- tool-runtime 정상
- 멱등 3/3
- old master slave
- 비동기 손실 위험

## 참고 문서

- ADR-0046
- `infra/redis/README.md`
- `docs/experiments/0080-redis-sentinel-failover.md`

## 결과 표

| 항목 | 결과 |
| --- | --- |
| Sentinel | 3 |
| quorum | 2 |
| replica | 1 |
| 승격 | 7초 |
| health | UP |
| 스모크 | 3/3 |
| old master | slave |

## 구성 확인

5개 컨테이너(master, replica, Sentinel 3) 실행. Sentinel 2개 미만이면 quorum 상실.

## 재기동 순서

1. master `redis`
2. replica `redis-replica`
3. Sentinel 1
4. Sentinel 2
5. Sentinel 3
6. tool-runtime

## 결론

- 7초 승격
- tool-runtime 정상
- 멱등 3/3
- old master slave
- 손실 위험

## 최종 확인

`make redis-smoke`, Sentinel master 주소, Redis role.

## 데이터 일관성

- 승격 후 같은 키 2회 요청 invocation_id 일치
- old master 복귀 후 slave 동기화
- 승격 직전 쓰기 손실률 미측정

## 운영 결론

Sentinel 도입으로 단일 master 중단 시 자동 승격. 비동기 손실 위험은 남음.

## 확인 명령

```bash
make redis-smoke
docker exec aiops-redis-sentinel-1-1 redis-cli -p 26379 sentinel masters
```

## 부록

- ADR-0046
- EXP-0080

## 상태

- superseded: ADR-0081 (단일 Redis로 환원, 2026-12-12)
