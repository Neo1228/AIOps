# EXP-0032: 근거 대기 90초 — 포화 근거 편입 지연과 조기 호출

- 날짜: 2026-12-07
- Phase / 작업: Phase 17 후속 (대표 원인 선정 안정성)
- 관련: EXP-0031, `run_remediation.DEFAULT_EVIDENCE_WINDOW`

## 질문

- 같은 장애의 두 번째 포화 알림이 상관 정착으로 늦게 편입될 때, 60초 대기 상한이 근거 부족 호출(L1)로 이어지는가
- 대기 상한 60초와 90초가 승인 경로 진입·MTTR에 차이를 만드는가

## 기존 방식

- 근거 부족·포화 근거 없는 대표는 대표 감지 후 60초까지 계획 보류 (`DEFAULT_EVIDENCE_WINDOW`)
- 60초가 지나면 현재 구성원 근거로 신뢰도를 계산해 L1 호출 또는 조치

## 측정 근거

| 시험 | 상한 | 감지 | 승인 요청 | 결과 | 원시 데이터 |
| --- | --- | --- | --- | --- | --- |
| p18c | 60초 | 05:02:06 | — | 신뢰도 부족 → PAGE (05:03:10) | `experiments/runs/p18c/` |
| p19c | 60초 | 04:40:35 | 04:41:05 | 승인 → VERIFIED | `experiments/runs/p19c/` |
| p20a | 90초 | 04:59:36 | 05:00:21 | 승인 → VERIFIED | `experiments/runs/p20a/` |
| p20b | 90초 | 05:08:36 | 05:09:06 | 승인 → VERIFIED | `experiments/runs/p20b/` |
| p21a | 60초 | 05:17:20 | 05:18:05 | 승인 → VERIFIED | `experiments/runs/p21a/` |
| p21b | 60초 | 05:25:51 | 05:26:51 | 승인 → VERIFIED, 경계 플래그 1 | `experiments/runs/p21b/` |

| 시험 | MTTD | MTTR | PAGE | 승인 지연 | Incident |
| --- | --- | --- | --- | --- | --- |
| p20a | 25.7초 | 156.7초 | 0 | 31초 | 1 |
| p20b | 32.8초 | 153.0초 | 0 | 32초 | 1 |
| p21a | 27.9초 | 163.4초 | 0 | 32초 | 1 |
| p21b | 34.9초 | 148.3초 | 0 | 32초 | 1 |

- p18c: `POOL_TIMEOUT` 알림 onset 05:03:00, CORRELATE 판정 05:03:20. 감지 05:02:06 기준 60초 상한(05:03:06)이 판정보다 14초 먼저 끝나 호출로 진행.
- p19c는 90초로 기록했지만 실제 실행은 CLI 기본값 60초. `monitor_cli`의 `--evidence-window-seconds` 기본값이 상수와 별개로 60인 것이 원인. 이번에 기본값을 상수에서 파생하도록 수정.
- p21b는 감지 후 정확히 60초(05:26:51)에 승인 요청. 60초 경계에서 포화 근거 충족.
- 네 시험 모두 PAGE 0, 승인 1, 확인 완료가 해제 전(MTTR 유효), 오조치 0. p21b는 경계 onset으로 `incident_before_fault_start` 플래그 1건, MTTR에는 영향 0건.

### 무효 시험

| 시험 | 문제 | 처리 |
| --- | --- | --- |
| p19, p19b | 두 프로세스가 같은 스택에 동시 실행(적용·해제 시각 5초 차). 알림·조치 중첩 | 결과 사용 금지, 스키마 `p8_p19`·`p8_p19b` 제거. 원시 파일은 보존 |

## 해석

- 60초 상한은 상관 정착이 늦은 경우 두 번째 포화 근거를 놓쳐 조기 호출 가능성(p18c 1건).
- 90초로 늘린 단일 시험은 승인 경로 진입, MTTR 유효.
- 인과 분리 제한적. p19c는 계획 시점이 29초라 60초 조건에서도 통과 가능성. 60초 대비 90초의 효과를 같은 조건 비교 실행 0건.

## 한계와 위협 요인

- p18c는 승인 경로 측정용으로 설계된 시험이 아니며, 60초 조건 실패 사례 1건.
- p19c 1회. 알림 도착·상관 정착 편차가 커서 반복 측정 필요.
- 대기 상한 증가는 근거 부족 장애의 호출을 최대 30초 지연. 지연 비용은 미측정.
- 중첩 실행 2건은 무효. 시험 실행기 동시 실행 방지 장치 0건.

## 원시 데이터

- `experiments/runs/{p20a,p20b,p21a,p21b}/` (JSON·로그·export·remediation)
- `experiments/runs/p19c/` (60초), `experiments/runs/p18c/` (60초 실패)
- 무효: `experiments/runs/p19/`, `p19b/`
- DB 스키마: `p8_p20a`, `p8_p20b`, `p8_p21a`, `p8_p21b`, `p8_p19c`

## 재현 명령

```bash
make up && make llm-up && make exp-preflight
for spec in "p20a 90" "p20b 90" "p21a 60" "p21b 60"; do set -- $spec
  caffeinate -dimsu uv run --project intelligence python experiments/tools/remediation_trial.py --name $1 \
    --scenario evaluation/scenarios/S03-db-connection-pool-exhaustion.toml \
    --runbooks intelligence/runbooks/testbed-approval.toml \
    --approval-delay-seconds 30 --hold-seconds 300 --evidence-window-seconds $2 \
    --quiet-seconds 90 --gap-seconds 60 \
    --traces-dir infra/otel/output --out experiments/runs/$1/$1.json
  sleep 60
done
```
