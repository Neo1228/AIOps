# EXP-0004: S06 LLM 제공자 지연과 trace 원인 근거

- 날짜: 2026-11-27
- Phase / 작업: P0-16 (이슈 #12)
- 코드 버전: main `19334f8` 이후 (P0-11 관측 환경 포함)
- 관련 ADR: ADR-0006 (llm-gateway), ADR-0011 (계측), ADR-0005 (trace 저장)

## 질문

- 제공자 지연이 엣지에서 S03과 같은 증상(504 `UPSTREAM_TIMEOUT`)으로 보이는지
- trace 기준 원인 위치(llm-gateway → llm-provider 호출) 특정의 일관성
- 5회 반복 시 증상·회복의 편차

## 조건

| 항목 | 값 |
| --- | --- |
| 시나리오 | S06 (`evaluation/scenarios/S06-provider-latency.toml`) |
| 메커니즘 | `provider.latency` 15,000 ms (llm-gateway → llm-provider read timeout 10s 초과) |
| 부하 | 1 RPS, 시드 42, 관측 창 10초 |
| 단계 | 단계당 30초, 총 150초 |
| 반복 | 5회, 실행 사이 20초 대기 |
| 환경 | Apple M3 Pro, Docker Desktop, Compose 전체(관측 포함), 호스트 Ollama |

## 결과

단계별 요약 (`make exp-summary RUNS="…" TRACES=infra/otel/output/traces.jsonl`)

| run_id | baseline 성공률 / p95 | 주입·유지 성공률 / p50 | 해제 구간 성공률 | 회복(초) |
| --- | --- | --- | --- | --- |
| r-20261127-568c | 1.0 / 1,270.9 ms | 0.0 / 10,230.0 ms | 0.867 | 32.0 |
| r-20261127-9269 | 1.0 / 715.9 ms | 0.0 / 10,139.9 ms | 0.933 | 31.0 |
| r-20261127-bebe | 1.0 / 857.6 ms | 0.0 / 10,242.9 ms | 0.833 | 35.0 |
| r-20261127-c360 | 1.0 / 750.9 ms | 0.0 / 10,130.5 ms | 0.833 | 32.0 |
| r-20261127-85f6 | 1.0 / 1,016.2 ms | 0.0 / 10,166.8 ms | 0.733 | 36.0 |

- 주입·유지 구간 엣지 응답: 5회 × 60건 전부 504 `UPSTREAM_TIMEOUT`
- 회복 시간: 최소 31.0초, 중앙값 32.0초, 최대 36.0초 (5회 모두 회복)

trace 원인 위치 (주입·유지 구간 엣지 504 trace의 가장 깊은 오류 span, 5회 합계 300건)

| 서비스 · span | 건수 |
| --- | --- |
| llm-gateway · `POST /v1/model-invocations` (서버 span, 제공자 호출 timeout으로 오류) | 246 |
| llm-gateway · `POST` (llm-provider 호출 client span) | 46 |
| llm-provider · `POST` (Ollama 호출) | 8 |
| 그 밖의 서비스 | 0 |

하위 서비스 span 비교 (주입·유지 구간 엣지 504 trace, 5회 합계, S03은 EXP-0005 같은 조건 5회)

| 근거 | S06 (이 실험) | S03 (EXP-0005) |
| --- | --- | --- |
| 엣지 504 trace | 300 | 292 |
| usage-service `POST /v1/quota-reservations` 서버 span 중앙값 | 25 ms | 30,004 ms |
| llm-gateway 서버 span 수·중앙값 | 300 · 10,029 ms | 0 |
| 오류가 기록된 orchestrator client span 대상 포트 | 8082 (llm-gateway) 300 | 8083 (usage-service) 103 |

## 해석

- 엣지 증상: 504 `UPSTREAM_TIMEOUT`, 지연 약 10.1~10.2초. S03(EXP-0003, 약 2.05초)과 오류 코드 동일, 지연 수준 상이
- 원인 위치: 300건 전부 llm-gateway·llm-provider 경계. trace만으로 하위 서비스 단위 원인 위치 특정 가능
- usage-service·tool-runtime 오류 span 0건: S03과 구분되는 근거
- 해제 후 회복 31~36초: 해제 전에 llm-provider가 받은 지연 요청(15초 대기 후 Ollama 호출)이 해제 뒤에도 처리되며 Ollama 대기열 형성. 해제 구간 504는 llm-provider 쪽 span에서 발생 (해제 구간 trace 원인 전부 llm-provider)
- 엣지 오류 메시지 기준 분류(Phase 1 기준선)는 S03·S06을 같은 장애로 묶을 가능성이 높고, trace 원인 위치·하위 지표는 두 장애를 분리하는 근거

## 한계와 위협 요인

- 회복 지연의 원인(Ollama 대기열)은 trace 정황 기반 추정. Ollama 측 대기열 지표 미수집
- 실행 r-20261127-bebe는 같은 호스트의 빌드·테스트(`make check`, 13:51~13:54 UTC)와 시간 중첩. 결과 범위가 다른 실행과 같아 분석에 포함
- 같은 호스트에서 다른 Docker 스택(외부 프로젝트) 동시 실행. 자원 경합의 영향 미측정
- 지연 수준 차이는 timeout 설정값에서 비롯되며, 설정이 같으면 지연으로도 구분 불가

## 원시 데이터

- `experiments/runs/r-20261127-568c/`, `r-20261127-9269/`, `r-20261127-bebe/`, `r-20261127-c360/`, `r-20261127-85f6/` (load, metrics, logs)
- trace: `infra/otel/output/traces.jsonl` (git 제외, 실행 시각 기준 선택)
- 정답: `evaluation/ground-truth/<run_id>.json`

## 재현 명령

```bash
make up
make llm-up
make exp-run SCENARIO=evaluation/scenarios/S06-provider-latency.toml PHASE_SECONDS=30 RPS=1
make exp-summary RUNS="<run_id>" TRACES=infra/otel/output/traces.jsonl
make llm-down
```
