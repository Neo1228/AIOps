# EXP-0075: Redis 공유 멱등 기록

- 날짜: 2026-12-08
- Phase / 작업: tool-runtime Redis 멱등
- 대상: `RedisIdempotencyStore`, `/v1/tool-executions`

## 질문

- 두 store 인스턴스가 같은 키를 공유하는가
- 완료 결과가 두 번째 인스턴스에서 재사용되는가
- 같은 키 2회 요청이 같은 invocation_id를 반환하는가
- Redis 키가 TTL과 함께 저장되는가

## 원시 데이터

- `target-system/services/tool-runtime/build/test-results/test/`
- `RedisIdempotencyStoreTests`
- 실호출: Redis key `aiops:tool-runtime:idempotency:redis-smoke-*`
- ADR: `docs/decisions/0046-redis-shared-idempotency.md`

## 재현 명령

```bash
cd target-system
./gradlew :services:tool-runtime:test --tests '*RedisIdempotencyStoreTests' --console=plain
cd ..
docker compose -f infra/compose.yaml up -d redis
docker compose -f infra/compose.yaml up -d --build tool-runtime
# 같은 Idempotency-Key로 POST /v1/tool-executions 2회
docker exec aiops-redis-1 redis-cli --scan --pattern 'aiops:tool-runtime:idempotency:*'
```

## 결과

| 항목 | 결과 |
| --- | --- |
| 공유 claim | 두 번째 store가 처리 중 기록 반환 |
| 공유 완료 | 두 번째 store가 COMPLETED 결과 반환 |
| release | 다음 claim 빈 값 |
| 실 API 2회 | 같은 invocation_id |
| Redis 키 | 1건 저장 |
| tool-runtime health | UP |
| 전체 검사 | `make check` 통과 |

## 해석

- Lua GET-SET으로 선점 원자성 확보
- JSON 기록에 요청·완료 실행 포함
- TTL 10분, 완료 시 TTL 갱신
- Redis 연결은 첫 실행 시 생성

## 한계

- Redis 장애·지연 주입 0건
- 다중 tool-runtime 인스턴스 실제 부하 0건
- AOF 복구 시간 미측정
- Redis 메모리 상한·eviction 정책 미설정
- 멱등 기록 암호화·접근 제어 0건

## health·스모크

| 항목 | 결과 |
| --- | --- |
| Redis ping | 성공 UP |
| Redis 실패 | DOWN |
| Redis 예외 | 503 `UPSTREAM_UNAVAILABLE` |
| `make redis-smoke` | `ok=true`, `reused=true` |
| Redis 키 | 1건 |

### 추가 한계

- Redis health DOWN 시 실행 실패의 사용자 영향 미측정
- Redis 장애 주입·복구 시간 0건
- 다중 tool-runtime 동시 요청 0건

### 운영 메모

- Redis AOF 활성, `redis-data` 볼륨
- TTL 10분, 키 prefix `aiops:tool-runtime:idempotency:`
- health ping 성공/실패를 UP/DOWN으로 노출
- 장애 시 503, 같은 키 재시도는 복구 후 재사용
- 운영 스캔은 진단 목적 한정
