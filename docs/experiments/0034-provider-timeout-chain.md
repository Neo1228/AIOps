# EXP-0034: 다단계 timeout 상향으로 제공자 지연 자동 조치

- 날짜: 2026-12-07
- Phase / 작업: 이슈 #184
- 관련 ADR: ADR-0020
- 관련 실험: EXP-0004(S06 기준선), EXP-0033(단일 상향 실패)

## 질문

- 게이트웨이·오케스트레이터 상한을 함께 올리는 다단계 runbook이 S06 15초 지연을 자동 해소하는가
- 런타임 갱신이 재시작 없이 조치를 반영하는가
- 확인 신호를 오류로 한정하면 지연 잔존에도 VERIFIED가 되는가

## 조건

| 항목 | 값 |
| --- | --- |
| 장애 | S06 `provider.latency` 15,000ms |
| runbook | `raise-provider-timeout-chain`: 게이트웨이 17s + 오케스트레이터 18s |
| 확인 | TIMEOUT·ERROR_RATIO (LATENCY 제외), 180초 |
| 장애 단계 | baseline 20 · inject 10 · hold 300 · remove 10 · recover 20 s, 1 RPS |

## 결과

| 시험 | 조치 | 결과 | 원시 데이터 |
| --- | --- | --- | --- |
| p23 | 시작 시점 DB 미기동 | 무효 | `experiments/runs/p23/` |
| p24 | 16s + 17s | 조치 후 요청 15.4~16.2초, 일부 504 → 확인 실패·롤백 | `experiments/runs/p24/` |
| p25 | 17s + 18s | PAGE 0, VERIFIED, MTTR 219.5초 | `experiments/runs/p25/` |

- p25: 주입 08:09:25, MTTD 40.8초, 조치 실행 08:11:38, 확인 완료 08:13:04(MTTR 219.5초), 해제 08:14:35.
- 요청: 전체 360건 중 201 199건·504 161건. 조치 후 08:11:50부터 대부분 201(15.4~16.9초), 08:12:08~11에 504 4건, 이후 201 지속.
- 사람 개입 0, PAGE 0, 오조치 0, 자동 해소 1. 유효성 플래그 `multiple_incidents`(해제 후 잔여 신호 조치 1건).
- 런타임 반영: 게이트웨이 `PT10S -> PT17S`, 오케스트레이터 `PT12S -> PT18S` 로그. 종료 후 10s·12s 원복 로그.

## 해석

- 두 상한 동시 상향이 15초 지연 성공의 조건. 16초는 추론·큐 지연이 더해져 16.2초까지 상승해 일부 실패.
- 조치 후 오류 신호가 사라져 확인 성공. 지연 신호는 주입 지속으로 남지만 확인 대상에서 제외.
- 롤백은 p24에서 두 파라미터를 원복했고, p25 성공 후에는 실험기 원복이 10s·12s로 원복.

## 한계와 위협 요인

- p25 1회. 상한 여유 1초 미만(17.1초 요청 504)으로 부하·모델 상태에 따라 실패 가능.
- 해제 후 잔여 Incident가 별도 조치로 이어짐. 장애당 Incident 2건.
- 느린 응답을 17초까지 기다리므로 스레드·커넥션 점유 증가. 부하 상한 미측정.
- p23은 환경(DB 미기동) 문제로 무효.

## 원시 데이터

- `experiments/runs/p25/p25.json`, `p25-logs/{watch,work,load,pages}.log`·`export.json`·`remediation.json`
- 요청 기록: `experiments/runs/r-20261207-4d7f/load.jsonl`
- 무효·중간: `experiments/runs/p23/`, `experiments/runs/p24/`
- DB 스키마: `p8_p23`, `p8_p24`, `p8_p25`

## 재현 명령

```bash
make up && make llm-up && make exp-preflight
caffeinate -dimsu uv run --project intelligence python experiments/tools/remediation_trial.py --name p25 \
  --scenario evaluation/scenarios/S06-provider-latency.toml \
  --runbooks intelligence/runbooks/testbed.toml \
  --hold-seconds 300 --quiet-seconds 90 --gap-seconds 60 \
  --reset-parameter /aiops/target/llm-gateway/llm-provider-read-timeout \
  --reset-parameter /aiops/target/agent-orchestrator/llm-gateway-read-timeout \
  --traces-dir infra/otel/output --out experiments/runs/p25/p25.json
```
