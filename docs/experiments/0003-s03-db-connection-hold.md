# EXP-0003: S03 usage-service DB 커넥션 풀 고갈

- 날짜: 2026-11-27
- Phase / 작업: P0-15 (이슈 #11)
- 코드 버전: `feat/p0-15-db-connection-hold` (main `92c5654` 기준 리베이스)
- 관련 ADR: ADR-0012 (주입 메커니즘), ADR-0004 (usage-service 저장 방식)

## 질문

- usage-service의 커넥션 풀 고갈이 엣지(chat-api)에서 어떤 증상으로 보이는지
- 같은 증상(504 `UPSTREAM_TIMEOUT`)인 S06과 구분할 근거가 어디에 남는지

## 조건

| 항목 | 값 |
| --- | --- |
| 시나리오 | S03 (`evaluation/scenarios/S03-db-connection-pool-exhaustion.toml`) |
| 메커니즘 | `db.connection-hold`, 커넥션 10개(풀 전체) 점유, TTL = inject + hold + 여유 |
| 풀 설정 | HikariCP 최대 10, `connection-timeout` 30s (라이브러리 기본값 유지, ADR-0012) |
| 호출 측 timeout | agent-orchestrator → usage-service read timeout 2s |
| 부하 | 1 RPS, 시드 42, 관측 창 10초 |
| 단계 | 단계당 30초 (`PHASE_SECONDS=30`), 총 150초 |
| 반복 | 1회 (P0-17에서 5회) |
| 환경 | Apple M3 Pro, Docker Desktop, Compose 전 서비스, 호스트 Ollama |

## 결과

run_id `r-20261127-ee5a` (`make exp-summary RUNS=r-20261127-ee5a`)

| 단계 | 요청 | 성공률 | p50 (ms) | p95 (ms) | 오류 |
| --- | --- | --- | --- | --- | --- |
| baseline | 30 | 1.0 | 478.9 | 916.0 | 0건 |
| inject | 30 | 0.0 | 2,053.1 | 2,129.8 | `UPSTREAM_TIMEOUT` 30 |
| hold | 30 | 0.033 | 2,060.5 | 2,121.6 | `UPSTREAM_TIMEOUT` 29 |
| remove | 30 | 1.0 | 682.6 | 5,408.0 | 0건 |
| recover | 30 | 1.0 | 473.3 | 703.5 | 0건 |

회복 시간: 12.0초 (해제 시작부터 연속 5건 성공 + 지연 ≤ baseline p95 × 1.5)

usage-service HikariCP 지표 (고정 주기 스냅샷, 10초 간격)

| 스냅샷 | pending | active | timeout_total (누적) |
| --- | --- | --- | --- |
| b0~b2 | 0 | 0 | 35 |
| b3 | 1 | 10 | 35 |
| b4 | 11 | 10 | 35 |
| b5 | 22 | 10 | 35 |
| b6 | 35 | 10 | 35 |
| b7 | 35 | 10 | 46 |
| b8 | 35 | 10 | 57 |
| b9 | 19 | 9 | 70 |
| b10~b15 | 0 | 0 | 70 |

`timeout_total`의 시작값 35는 같은 컨테이너의 이전 실행(`r-20261127-805d`, 아래 무효 실행) 누적분

## 해석

- 엣지 증상: 504 `UPSTREAM_TIMEOUT`, 지연 약 2.05초(호출 측 read timeout 2s). S06(EXP 실행 `r-20261127-1c5e`)과 같은 오류 코드, 다른 지연 수준(S06은 약 10.1초, llm-gateway → llm-provider 10s timeout)
- 원인 근거는 usage-service에만 존재: pending 증가(최대 35), active = 풀 최대(10), 30초 뒤 `timeout_total` 증가(+35)
- 대기 요청이 30초 동안 Tomcat 스레드를 점유. 호출 측은 2초에 포기, usage-service 내부 대기는 지속 (ADR-0012 예외 기록과 일치)
- 해제 직후 대기 요청이 한꺼번에 처리되며 p95 5.4초, 12초 후 baseline 범위 복귀
- 오류 메시지만 보면 S03·S06 구분 불가, 지연 수준과 하위 서비스 지표에서 구분 가능 → Phase 1 분류기 기준선의 한계 검증 데이터

## 한계와 위협 요인

- 1회 실행. 편차는 P0-17에서 측정
- 관측 환경(P0-11) 병합 전 실행이라 trace 근거 부재. P0-17 반복 실행에서 확보
- 무효 실행 1건: `r-20261127-805d`는 실행 중 다른 작업이 호스트 Ollama를 종료해 baseline 성공률 0.2. 메커니즘 동작(주입·유지 구간 `UPSTREAM_TIMEOUT` 29건씩)은 확인됐으나 비교 기준 오염으로 결과에서 제외
- 지연 수준 차이는 timeout 설정값에서 비롯되며, 설정이 같으면 지연으로도 구분 불가

## 원시 데이터

- `experiments/runs/r-20261127-ee5a/load.jsonl` (요청 150건)
- `experiments/runs/r-20261127-ee5a/metrics/` (서비스 5개 × 스냅샷 16회)
- `experiments/runs/r-20261127-ee5a/logs/`
- 정답: `evaluation/ground-truth/r-20261127-ee5a.json`
- 무효 실행: `experiments/runs/r-20261127-805d/`

## 재현 명령

```bash
make up
make llm-up
make exp-run SCENARIO=evaluation/scenarios/S03-db-connection-pool-exhaustion.toml PHASE_SECONDS=30 RPS=1
make exp-summary RUNS="<run_id>"
make llm-down
```
