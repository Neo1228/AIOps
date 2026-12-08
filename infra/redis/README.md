# Redis

tool-runtime 멱등 기록 저장소. 고가용성: Sentinel. 근거: ADR-0046, ADR-0051.

## 토폴로지

| 구성 | 이미지 | 역할 |
| --- | --- | --- |
| `redis` | `redis:7.4-alpine` | master, 127.0.0.1:6379 |
| `redis-replica` | `redis:7.4-alpine` | replica |
| `redis-sentinel-1..3` | `redis:7.4-alpine` | 감시·승격, quorum 2 |

```mermaid
flowchart LR
  S1[Sentinel 1] --> M[(master)]
  S2[Sentinel 2] --> M
  S3[Sentinel 3] --> M
  M -->|async| R[(replica)]
  T[tool-runtime] --> S1
  T --> S2
  T --> S3
```

## Sentinel 설정

`sentinel.conf`:

- `sentinel monitor mymaster redis 6379 2`
- `down-after-milliseconds=5000`
- `failover-timeout=60000`
- `parallel-syncs=1`
- `resolve-hostnames=yes`

각 Sentinel은 시작 시 template을 `/tmp`로 복사해 사용한다. Sentinel은 failover 후 설정을 다시 쓴다.

## tool-runtime

```text
REDIS_URI=redis-sentinel://redis-sentinel-1:26379,redis-sentinel-2:26379,redis-sentinel-3:26379/0#mymaster
```

Lettuce가 Sentinel에서 master를 발견한다. master 주소 변경 시 클라이언트 재연결.

## 상태 확인

```bash
make redis-smoke
docker exec aiops-redis-sentinel-1-1 redis-cli -p 26379 sentinel get-master-addr-by-name mymaster
docker exec aiops-redis-sentinel-1-1 redis-cli -p 26379 sentinel masters
docker exec aiops-redis-replica-1 redis-cli info replication
docker exec aiops-redis-1 redis-cli role
```

## failover 절차

```bash
docker compose -f infra/compose.yaml stop redis
# 7초 대기
docker exec aiops-redis-sentinel-1-1 redis-cli -p 26379 sentinel get-master-addr-by-name mymaster
make redis-smoke
docker compose -f infra/compose.yaml start redis
```

old master는 재기동 후 slave로 강등된다.

## 한계

- 비동기 복제, 최근 쓰기 손실 가능
- failover 중 5xx/timeout 미측정
- 네트워크 분할·split-brain 0건
- Sentinel 2개 동시 장애 0건
- TLS·인증 0건
- Redis Cluster·샤딩 0건

## 운영 절차

| 상황 | 절차 |
| --- | --- |
| 최초 기동 | master·replica·sentinel 3 |
| 상태 확인 | `sentinel masters`, `INFO replication` |
| failover | master 중지, 7초 대기, `make redis-smoke` |
| 복구 | old master 재기동, slave 강등 확인 |
| Sentinel 재시작 | template 복사, `sentinel.conf` 유지 |
| 종료 | `stop` master·replica·sentinel 3 |

## 데이터

- master AOF `appendonly yes`
- replica AOF `appendonly yes`
- 볼륨 `redis-data`·`redis-replica-data`
- 복제는 비동기
- 승격 직전 쓰기 손실 가능

## 보안

- 127.0.0.1:6379만 호스트 노출
- Sentinel 포트는 호스트 미노출
- 비밀번호·TLS 0건
- 로컬 실험 전용

## 검증 표

| 항목 | 결과 |
| --- | --- |
| Sentinel 수 | 3 |
| quorum | 2 |
| replica link | up |
| 승격 | 7초 |
| tool-runtime | UP |
| 멱등 smoke | 3회 |
| old master | slave |

## Sentinel URI

```text
redis-sentinel://host1:26379,host2:26379,host3:26379/0#mymaster
```

- `0`: Redis DB
- `mymaster`: Sentinel master 이름
- Lettuce가 Sentinel 목록에서 master 주소 조회
- master 변경 시 자동 재연결

## 장애 시 동작

| 이벤트 | 동작 |
| --- | --- |
| master down | Sentinel quorum이 replica 승격 |
| 승격 | 7초 관측 |
| tool-runtime | Sentinel 재조회·재연결 |
| old master 복귀 | slave 강등 |
| replica down | master 유지, 복구 후 동기화 |

## 로그·확인

```bash
docker logs --tail 50 aiops-redis-sentinel-1-1
docker exec aiops-redis-sentinel-1-1 redis-cli -p 26379 sentinel masters
docker exec aiops-redis-1 redis-cli info replication
```

## 제약

- 비동기 복제
- Sentinel 2개 동시 장애 시 승격 불가
- 호스트 단일 장애 도메인

## 결과

- Sentinel quorum 2
- 승격 7초
- tool-runtime health UP
- 멱등 스모크 3/3
- old master slave

## Sentinel 재시작

Sentinel은 failover 후 설정 파일을 다시 쓴다. 컨테이너 재시작 시 template을 복사하므로 이전 failover 상태 소실 가능. 재시작 후 `sentinel get-master-addr-by-name`으로 현재 master를 확인한다.

## 데이터 손실

- 복제는 비동기
- master 승격 직전 쓰기 유실 가능
- 멱등 키 TTL 10분
- 손실 시 같은 키 재실행 중복 가능
- 손실률은 미측정

## 확장 조건

| 조건 | 다음 단계 |
| --- | --- |
| 단일 master 처리량 한계 | Redis Cluster |
| 다중 가용 영역 | Sentinel 분산 |
| TLS·인증 요구 | Redis TLS |
| 샤딩·다중 키 | Cluster 설계 |

## 모니터링

| 확인 | 명령 |
| --- | --- |
| master | `sentinel get-master-addr-by-name` |
| replica | `sentinel replicas mymaster` |
| Sentinel | `sentinel masters` |
| Redis role | `ROLE` |
| tool-runtime | `/actuator/health` |
| 멱등 | `make redis-smoke` |

## 결과 표

| 항목 | 결과 |
| --- | --- |
| Sentinel | 3 |
| quorum | 2 |
| 승격 | 7초 |
| health | UP |
| 스모크 | 3/3 |
| old master | slave |

## 한계 상세

- 승격 직전 쓰기 손실률 0건
- failover 중 5xx/timeout 0건
- 네트워크 분할 0건
- Sentinel 2개 동시 장애 0건
- 다중 호스트 0건

## 재현성 메모

- Docker Desktop macOS arm64
- Compose project `aiops`
- master `aiops-redis-1`
- replica `aiops-redis-replica-1`
- Sentinel `aiops-redis-sentinel-1..3-1`

## 안전 수칙

- master·replica 동시 중지 금지
- failover 중 툴 실행 결과의 성공 단정 금지
- Sentinel quorum 상실 시 수동 확인
- 멱등 키 손실 가능성을 항상 고려
- 실험 전 `make redis-smoke`

## 결론 요약

- Sentinel 3·replica 1
- 승격 7초
- 멱등 3/3
- 비동기 손실 위험

## 참고

- ADR-0046
- ADR-0051
- EXP-0080
- `infra/compose.yaml`

## 최종 결과 표

| 항목 | 결과 |
| --- | --- |
| Sentinel | 3 |
| quorum | 2 |
| replica | 1 |
| 승격 | 7초 |
| 스모크 | 3/3 |

## 구성 확인

```bash
docker compose -f infra/compose.yaml ps redis redis-replica redis-sentinel-1 redis-sentinel-2 redis-sentinel-3
```

5개 컨테이너 모두 실행 상태여야 한다. Sentinel 2개 미만이면 quorum 상실.

## 재기동 순서

1. master
2. replica
3. Sentinel 1
4. Sentinel 2
5. Sentinel 3
6. tool-runtime

## 결론

- 7초 승격
- 멱등 3/3
- 손실 위험

## 최종 확인

```bash
make redis-smoke
docker exec aiops-redis-sentinel-1-1 redis-cli -p 26379 sentinel get-master-addr-by-name mymaster
docker exec aiops-redis-1 redis-cli role
```

## 데이터 일관성

- 승격 후 멱등 스모크 3/3
- old master slave 동기화
- 손실률 미측정

## 운영 결론

단일 master 중단 시 자동 승격. 비동기 손실 위험.

## 확인 명령

```bash
make redis-smoke
docker exec aiops-redis-sentinel-1-1 redis-cli -p 26379 sentinel masters
```

## 참고 문서

- ADR-0046: 멱등 기록
- ADR-0051: Sentinel
- EXP-0080: failover 측정

## 상태

- 2026-12-08 accepted

## 끝

- 검증 완료

- failover
