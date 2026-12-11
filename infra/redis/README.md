# Redis

tool-runtime 멱등 기록 저장소. 단일 인스턴스. 근거: ADR-0046, 단일 구성 전환: ADR-0081 (Sentinel·replica ADR-0051 폐지).

## 토폴로지

| 구성 | 이미지 | 역할 |
| --- | --- | --- |
| `redis` | `redis:7.4-alpine` | 단일 인스턴스, 127.0.0.1:6379, AOF, 볼륨 `redis-data` |
| `redis-exporter` | `oliver006/redis_exporter` | 지표 노출(Prometheus job `redis`) |

```mermaid
flowchart LR
  T[tool-runtime] -->|redis://redis:6379| R[(redis)]
  X[redis-exporter] --> R
  P[Prometheus] --> X
```

## tool-runtime

```text
REDIS_URI=redis://redis:6379
```

Redis 중지 시 툴 실행은 503 `UPSTREAM_UNAVAILABLE`. 재기동 뒤 AOF에서 멱등 기록 복구. 멱등 키 TTL 10분이라 기록 유실의 영향은 중복 실행 가능성으로 한정.

## 상태 확인

```bash
make redis-smoke
docker exec aiops-redis-1 redis-cli role
docker exec aiops-redis-1 redis-cli --scan --pattern 'aiops:tool-runtime:idempotency:*'
```

## 한계

- 자동 승격 0건: Redis 프로세스·호스트 중단 중 툴 실행 503 (상향 조건: ADR-0081)
- TLS·인증 0건
- 로컬 실험 전용, 호스트 노출은 127.0.0.1:6379만

## 정리 대상 볼륨

Compose가 더 이상 참조하지 않는 `aiops_redis-replica-data`는 사용자 승인 뒤 수동 삭제 (ADR-0081).
