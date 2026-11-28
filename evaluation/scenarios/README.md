# scenarios

시나리오 정의 파일 위치. 실험 실행기(`experiments/src/aiops_experiments/runner/`)의 입력.

| 파일 | 시나리오 | 메커니즘 | 실행 가능 |
| --- | --- | --- | --- |
| `S01-invalid-input.toml` | S01 정상 입력 오류 | `request.invalid-payload` | 가능 |
| `S02-quota-exceeded.toml` | S02 정상 비즈니스 정책 거절(쿼터 소진) | `request.low-quota-workspace` | 가능 |
| `S03-db-connection-pool-exhaustion.toml` | S03 usage-service DB 커넥션 풀 고갈 | `db.connection-hold` | 가능 |
| `S06-provider-latency.toml` | S06 LLM 제공자 응답 지연 | `provider.latency` | 가능 |

## 파라미터 변형 (P1-07)

파일 이름: `<시나리오 ID>-<기본 설명>-<변형 표시>.toml`. 메커니즘·기대 원인은 기본 파일과 동일, 파라미터·사전 조건만 차이. 학습·평가 분리: 기본 파일 = 학습, 변형 파일 = 평가 ([`docs/guides/evaluation.md`](../../docs/guides/evaluation.md) §4).

| 파일 | 기본 대비 변경 |
| --- | --- |
| `S01-invalid-input-30pct.toml`, `S01-invalid-input-70pct.toml` | 무효 입력 비율 0.5 → 0.3, 0.7 |
| `S02-quota-exceeded-20pct.toml` | 소량 한도 워크스페이스 송신 비율 0.5 → 0.2 |
| `S03-db-connection-pool-exhaustion-8conn.toml` | 점유 커넥션 10 → 8 (풀 최대 10) |
| `S03-db-connection-pool-exhaustion-pool6.toml`, `S03-db-connection-pool-exhaustion-pool16.toml` | 사전 조건으로 풀 최대 10 → 6, 16, 점유 커넥션 = 풀 크기(전체 고갈 유지) |
| `S06-provider-latency-12s.toml`, `S06-provider-latency-20s.toml` | 지연 15초 → 12초, 20초 (read timeout 10초 초과 유지) |

반복 실행: `experiments/tools/run_batch.sh -n <반복> -l <기록 파일> <시나리오 파일>...` (기본 `PHASE_SECONDS=20 RPS=1`)

시나리오 목록과 target 대응: [`docs/architecture/target-system.md`](../../docs/architecture/target-system.md) §6.

## 형식

- 파일 이름: `<시나리오 ID>-<kebab-case 설명>.toml`
- 형식: TOML (Python 표준 라이브러리 `tomllib`)

| 키 | 필수 | 내용 |
| --- | --- | --- |
| `id` | 필수 | 시나리오 ID (`S` + 숫자 2자리, 기획서 범위 `S01`~`S14`) |
| `title` | 필수 | 시나리오 이름 |
| `ttl_margin_seconds` | 선택 | 주입 TTL 여유(초). 기본 30 |
| `[expected_root_cause]` `service`, `description` | 필수 | 기대 근본 원인 위치와 설명 |
| `[load]` `rps`, `seed`, `invalid_ratio`, `window_seconds` | `rps`, `seed` 필수 | 고정 RPS, 메시지 선택 시드, 기본 무효 입력 비율(기본 0), 관측 구간 길이(기본 10초, 단계와 무관한 고정 주기) |
| `[phases]` `baseline`, `inject`, `hold`, `remove`, `recover` | 필수 | 단계별 길이(초). 순서 고정, 5개 전부 필요 |
| `[[injections]]` `mechanism`, `params` | 1개 이상 | 주입 메커니즘과 파라미터 |
| `[[preconditions]]` `mechanism`, `params` | 선택 | 사전 조건: baseline 전 적용·반영 확인, 실행 종료 후 원래 값 복원. 평가 조건 키에 포함 |

## 메커니즘과 파라미터

| 메커니즘 | `params` | 실행기 동작 |
| --- | --- | --- |
| `provider.latency` | `latency_ms` | llm-provider `PUT /admin/faults` |
| `provider.error-rate` | `error_rate` | 같은 API. 다른 provider 메커니즘과 PUT 1회로 병합 |
| `provider.response-drop` | `drop_response_rate` | 같은 API |
| `request.invalid-payload` | `ratio` | 부하 생성기 무효 입력 비율 변경 (대상 시스템 상태 변경 없음) |
| `request.low-quota-workspace` | `ratio` | 부하 생성기의 소량 한도 워크스페이스(`...0002`, 1,000 토큰) 송신 비율 변경. 예약 거절은 사용량 미변경(대상 시스템 상태 변경 없음). `invalid_ratio` + `ratio` ≤ 1 |
| `db.connection-hold` | `connections` (정수, 1~usage-service 풀 최대 크기) | usage-service `PUT /admin/faults/db-connection-hold`: 커넥션 N개 점유 (ADR-0012). 시나리오당 1개 |

- 주입 TTL: `inject` + `hold` 길이 + `ttl_margin_seconds`. 관리 API 상한(llm-provider·usage-service 공통) 1800초 초과 시 실행 거부
- 메커니즘 이름 기준: `docs/architecture/target-system.md` §7. 대상 시스템에 넘기는 값은 메커니즘 파라미터와 TTL 한정 (AGENTS.md R4)

## 사전 조건과 파라미터

| 메커니즘 | `params` | 실행기 동작 |
| --- | --- | --- |
| `ssm.parameter` | `name`(반영 확인 지표가 정의된 SSM 파라미터), `value`(문자열 정수) | SSM `PutParameter`(Overwrite), 원래 값 기록·복원. `/aiops/target/usage-service/db-max-pool-size`: 값 1~50, usage-service `hikaricp_connections_max` = 값 확인(최대 30초), `db.connection-hold` 점유 수 ≤ 값 |

```toml
[[preconditions]]
mechanism = "ssm.parameter"
params = { name = "/aiops/target/usage-service/db-max-pool-size", value = "6" }
```

## 예

```toml
id = "S06"
title = "LLM 제공자 응답 지연"

[expected_root_cause]
service = "llm-provider"
description = "제공자 응답 지연의 엣지 504 전파"

[load]
rps = 1.0
seed = 42
window_seconds = 10

[phases]
baseline = 60
inject = 30
hold = 60
remove = 30
recover = 60

[[injections]]
mechanism = "provider.latency"
params = { latency_ms = 15000 }
```
