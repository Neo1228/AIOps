# EXP-0033: runbook 원인 확장 — 제공자 지연은 단일 파라미터로 해소 불가

- 날짜: 2026-12-07
- Phase / 작업: Phase 17 후속 (runbook 원인 확장)
- 관련: EXP-0004(S06 기준선), EXP-0019(자기 해소), `intelligence/runbooks/testbed.toml`

## 질문

- S06 제공자 지연(15초)을 운영 파라미터 조치로 자동 해소 가능한가
- llm-provider read timeout 상향이 타임아웃 오류를 정상화하는가

## 기존 방식

- S06 원인(`llm-provider POST /v1/chat/completions`)은 runbook 없음 → L1 호출
- llm-gateway 제공자 read timeout 10초(SSM), agent-orchestrator의 llm-gateway 호출 상한 12초, chat-api의 agent-orchestrator 호출 상한 25초

## 측정 근거

| 시험 | 조치 | 결과 | 원시 데이터 |
| --- | --- | --- | --- |
| p22b | runbook 서비스 불일치(원인 `llm-provider`, runbook `llm-gateway`) | runbook 미선택 → `NO_RUNBOOK` PAGE | `experiments/runs/p22b/` |
| p22c | 제공자 read timeout 10초→11초 (runbook `raise-provider-read-timeout`) | 적용 11초 확인, 확인 실패 → PAGE·rollback | `experiments/runs/p22c/` |

- p22c: 주입 07:34:34, runbook 실행 07:36:51, 게이트웨이 로그 `provider read timeout changed: PT10S -> PT11S` 07:36:52. 확인 실패 07:39:54, 해제 07:39:44. 롤백으로 10초 복원(07:39:58 로그).
- 주입 지연 15초(시나리오 `latency_ms = 15000`). 11초 상향으로는 제공자 응답 전에 게이트웨이가 다시 타임아웃.
- 11초 → 15초 초과 필요. 그러나 agent-orchestrator의 llm-gateway 호출 상한이 12초라 게이트웨이를 16초로 올려도 오케스트레이터가 먼저 중단.
- 에지 상한 25초는 여유. 필요한 사슬: 게이트웨이 16초 + 오케스트레이터 17초 동시 상향.

## 해석

- 단일 SSM 파라미터 조치로는 S06(15초)을 해소 불가. 두 서비스의 상한을 함께 올려야 하고, 현재 runbook은 단일 단계만 지원.
- 원인 서비스(`llm-provider`)와 조치 대상(`llm-gateway`)이 상이. runbook 일치 조건은 원인 서비스 기준이므로 서비스 표기 정합 필요(p22b에서 확인).
- 확인 신호를 TIMEOUT·ERROR_RATIO로 한정해도, 지연 자체가 상한을 넘으면 오류가 계속 발생해 실패.
- 롤백 정상 동작(11초→10초).

## 한계와 위협 요인

- p22c는 런타임 갱신이 가능한 임시 빌드로 수행. 코드는 재현 결과 확인 후 되돌림(기본은 시작 시 1회 조회).
- 1회 시험. 공급자 지연 편차는 EXP-0004에서 10.1~10.2초(10초 주입), 이번 15초 시나리오 1종.
- 오케스트레이터 상한 12초는 정적. 사슬 상향 시나리오는 미시험.

## 결정

| 결정 | 근거 |
| --- | --- |
| 제공자 지연 runbook 도입 보류 | 단일 파라미터로 확인 성공 불가. 실패 시 PAGE·롤백만 발생 |
| 다음 선행 작업 | 다단계 runbook(2개 파라미터 원자 적용) + agent-orchestrator 런타임 상한 갱신. 그 전 재시험 금지 |

## 원시 데이터

- `experiments/runs/p22c/p22c.json`, `p22c-logs/{watch,work,load,pages}.log`·`export.json`·`remediation.json`
- 게이트웨이 로그: `docker logs aiops-llm-gateway-1 | grep provider_read_timeout`
- 무효/미선택: `experiments/runs/p22b/`
- DB 스키마: `p8_p22b`, `p8_p22c`

## 재현 명령

```bash
make up && make llm-up && make exp-preflight
caffeinate -dimsu uv run --project intelligence python experiments/tools/remediation_trial.py --name p22c \
  --scenario evaluation/scenarios/S06-provider-latency.toml \
  --runbooks intelligence/runbooks/testbed.toml \
  --hold-seconds 300 --quiet-seconds 90 --gap-seconds 60 \
  --reset-parameter /aiops/target/llm-gateway/llm-provider-read-timeout \
  --traces-dir infra/otel/output --out experiments/runs/p22c/p22c.json
```
