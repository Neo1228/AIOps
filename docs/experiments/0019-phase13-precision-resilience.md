# EXP-0019: Phase 13 — 자기 해소 장애 호출 억제와 감시 재연결

- 날짜: 2026-12-01
- Phase / 작업: Phase 13 (이슈 #147)
- 코드 버전: 시험 `feat/phase13-precision` (P13-01·02 적용 후)
- 관련 ADR: ADR-0015. 새 기술·의존성 0건

## 질문

- 신호가 조치 없이 정상화되는 장애의 호출 없는 종료 가능 여부
- 지속되는 장애는 호출을 유지하는가 (억제 과잉 여부)
- DB 일시 단절로 감시·분류 프로세스 종료 문제의 재연결 차단 가능 여부

## 조건

| 항목 | 값 |
| --- | --- |
| 시험 | 지연 60초(자기 해소) 1회, 지연 150초(지속) 1회. 시험 사이 240초 대기(이전 시험 잔여 지표 제거) |
| 장애 | S06 `provider.latency` 15초 (llm-gateway read timeout 10초 초과) |
| 장애 단계 | baseline 20 · inject 10 · hold 60/150 · remove 10 · recover 20 s, 1 RPS |
| 자기 해소 확인 | runbook 없는 원인은 조치 계획 시점부터 `--resolution-window-seconds`(120초)까지 신호 정상 재확인. 정상 = VERIFIED(`SIGNALS_NORMAL`, 호출 없음), 계속 이상 = PAGED |
| 자율도 | L3 = 충분 + 반복 + 최근 실행 VERIFIED + 정의 지문 일치. runbook 없음 = L1 |
| 사전 예열 | llm-provider 소형 모델 요청 3회(첫 1.5 s, 이후 0.1 s) |
| 감시 재연결 | `watch`·`work`가 DB 연결 오류 시 1·2·4·8·10초 백오프 재연결, 같은 run_id 유지 (단위 테스트) |
| 환경 | 호스트 macOS arm64, Docker Compose, Ollama(qwen2.5, 11435), 절전 방지 |
| 반복 | 시험당 장애 1건, 각 4.5·5분 |

## 결과

| 지표 | 자기 해소 (hold 60 s) | 지속 (hold 150 s) |
| --- | --- | --- |
| 실행 | `r-20261201-a3a7` | `r-20261201-db73` |
| MTTD | 39.0 s | 41.1 s |
| 조치 실행 | 0건 | 0건 |
| 종료 | VERIFIED `SIGNALS_NORMAL` | PAGED `NO_RUNBOOK` |
| 종료 시각 | 주입 해제 65초 후 | 주입 해제 4초 후 |
| MTTR (시작 → 확인 완료) | 135.4 s | 미해당 |
| 사람 개입 (호출 + 승인) | 0 | 1 (호출) |
| 잘못된 자동 조치 | 0 | 0 |
| 장애 대표 Incident | 1 (9건 상관) | 1 (9건 상관) |

| 집계 구분 (정의) | 자기 해소 | 지속 |
| --- | --- | --- |
| 조치 자동 처리 = runbook 실행 + VERIFIED + 사람 0 | 0 | 0 |
| 자기 해소 확인 = 조치 실행 0 + VERIFIED + 사람 0 | 1 | 0 |
| 사람 호출 | 0 | 1 |

- `remediation_trial.py`의 `auto_resolved`·`auto_resolved_ratio`는 자기 해소 확인 포함. Phase 9~11의 `auto_resolved_ratio`(조치 실행 기반)와 다른 정의이므로 직접 비교 제외.
- MTTR 135.4 s는 조치 효과가 아니라 "주입 시작 → 신호 정상 확인" 시각.

## 해석

- **호출 억제**: 지연 60초 장애는 주입 해제 후 65초에 신호 정상으로 확인되어 호출 0건으로 종료. 첫 계획 시점(주입 해제 직후)에는 지연 지표 창이 아직 남아 있었지만, 확인 상한 120초 재확인으로 호출 0건.
- **지속 장애 호출 유지**: 지연 150초 장애는 확인 상한까지 신호가 정상화되지 않아 호출 1건. 지속 장애 호출 유지.
- **감시 재연결**: DB 단절 시 프로세스 종료를 막는 재연결 경로를 단위 테스트(재시도·포기·종료 신호)로 확인. 실제 DB 단절 재현 시험은 미실행.
- 두 시험 모두 조치 실행 0건(runbook 없는 원인), 오조치 0건.

## 한계와 위협 요인

- 조건별 1회 실행. 확인 상한 120초·지연 지표 창 60초의 상호작용은 실행별 지표 도착에 따라 변동.
- 자기 해소를 `VERIFIED`(조치 없음)로 기록하는 정의 변경 → 자동 처리율 집계에 포함. 위 표에서 조치 자동과 분리해 표기.
- 자기 해소 판정은 Prometheus 현재 값(서비스별 신호)만 사용, 로그·trace 정상 여부는 미확인.
- 실제 DB 단절 복구는 단위 테스트만. 운영에서 재연결 중 감지 기준선 재학습으로 몇 분의 감지 공백 발생 가능.
- 두 시험 모두 runbook 없는 원인. 조치 가능한 원인의 자기 해소(조치 불필요) 판정은 미측정.

## 원시 데이터

- `experiments/runs/p13e/p13e.json`, `experiments/runs/p13f/p13f.json`, 로그 `p13e-logs/`·`p13f-logs/{watch,work,load,approvals}.log`, 내보내기 `export.json`·`remediation.json`
- 실행: S06 `r-20261201-a3a7`(자기 해소), `r-20261201-db73`(지속) + 정답 `evaluation/ground-truth/<run_id>.json` (평가기 측만 읽음, git 제외)
- DB 스키마: `p8_p13e`, `p8_p13f`
- 시험: `intelligence/tests/test_remediation.py`(자기 해소 확인·지속 호출), `test_monitor_reconnect.py`(재연결)

## 재현 명령

```bash
# 선행: make up, make llm-up, intelligence-db(localhost:5433), 모델 예열 3회
# 자기 해소
caffeinate -dimsu uv run --project intelligence python experiments/tools/remediation_trial.py --name p13e \
    --hold-seconds 60 --scenario evaluation/scenarios/S06-provider-latency.toml \
    --quiet-seconds 90 --gap-seconds 60 --traces-dir infra/otel/output \
    --out experiments/runs/p13e/p13e.json
# (240초 대기 후) 지속
caffeinate -dimsu uv run --project intelligence python experiments/tools/remediation_trial.py --name p13f \
    --hold-seconds 150 --scenario evaluation/scenarios/S06-provider-latency.toml \
    --quiet-seconds 90 --gap-seconds 60 --traces-dir infra/otel/output \
    --out experiments/runs/p13f/p13f.json
```
