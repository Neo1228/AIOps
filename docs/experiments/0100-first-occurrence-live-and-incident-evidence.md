# EXP-0100: 첫 발생 자율 조치 실주입과 신규 Incident 증거 캡처

- 날짜: 2026-12-09
- 작업: ADR-0072 검증, ADR-0069 후속(신규 Incident 증거 캡처), ADR-0063 개정(trace crop)
- 환경: 로컬 Docker Compose `aiops`, Colima(launchd 기동), LLM 미사용 구간은 규칙 기반 판정

## 질문

- 승인 선언 없는 runbook에서 첫 발생 DB 풀 고갈이 실제로 L3 VERIFIED가 되는가
- 첫 발생 provider 지연은 L2로 유지되는가
- 신규 Incident로 채팅 에이전트가 `incident_list` → `capture_evidence`를 끝까지 수행하는가

## 조건

| 항목 | 값 |
| --- | --- |
| 시험 | `remediation_trial.py --name p29`, 스키마 `p8_p29` |
| 장애 | DB 커넥션 점유 1회 + provider 응답 지연 1회 |
| runbook | `docs/evidence/2026-12-09/first-occurrence-live/testbed-undeclared.toml` (`requires_approval` 미선언) |
| 간격 | `--quiet-seconds 90 --gap-seconds 60` |

## 결과

| 장애 | run_id | 수준 | 상태 | 사람 개입 | 주입 → 확인 |
| --- | --- | --- | --- | --- | --- |
| DB 커넥션 점유 | `r-20261209-9212` | L3 | VERIFIED | 0 | 97.3 s |
| provider 응답 지연 | `r-20261209-b90d` | L2 | VERIFIED | 1 (승인) | 187.6 s (MTTR 무효: 실험기 해제 후 확인) |

- 자동 처리 1/2, 잘못된 자동 조치 0건
- 사전 재생(EXP-0097) 예측과 일치: 선언 없는 runbook의 첫 DB 풀 고갈 L3, provider 지연 L2

### 채팅 증거 캡처 (신규 Incident)

| 항목 | 값 |
| --- | --- |
| 질문 | `p8_p29 실험 범위의 최근 인시던트를 incident_list로 조회하고, 가장 최근 인시던트의 원인 시각대 지표 증거 사진(capture_evidence)과 Grafana 링크까지 포함해 설명해줘.` |
| 실행 | HTTP 201, Run `878caafd-0353-40de-97b2-60224db5019a`, 22.181 s, 5스텝 (MODEL, `incident_list`, MODEL, `capture_evidence`, MODEL) |
| 증거 | 패널 `p95 지연`, trace `46 spans, 5 services, 16.71s`, metrics·trace 이미지 링크, Grafana 링크 |
| 종료 | `OUTPUT_LIMIT_REACHED`(출력 512 토큰), 답변은 Grafana 링크에서 잘림 |

- EXP-0094의 미해결 항목(신규 Incident 증거 캡처 502)이 해소: 최근 7일 내 Incident는 캡처 성공

## 교정

| 발견 | 조치 |
| --- | --- |
| trace PNG 1080×1909, 하단 절반이 빈 영역 | 뷰포트 높이 2400 + 패널 clip 상한 1400, 결과 1080×1400 전체 waterfall |
| 출력 512 토큰에서 답변 잘림 | V23 `assistant-basic` `max_output_tokens` 512→1024 |

- V23 적용 후 같은 질문 1회 재측정: Run `4e6e3a09-ead5-44a6-9d59-ae0b4caf3d3c` COMPLETED, 5스텝, 24.041 s, 출력 778 토큰, 답변 1259자, Grafana·trace 링크 포함 (원시 `incident-evidence-p29-v23.json`, N=1)

## 한계

- 표본 장애 2건, 간격 변동 미측정
- 채팅 재측정 N=1, 응답 분산 미측정
- 시험 중 LLM 호출은 에이전트 채팅 구간 한정
- Colima VM은 launchd 기동 이후 생존 구간 안에서 실행

## 원시 데이터

- `docs/evidence/2026-12-09/first-occurrence-live/p29.json`, `chat-incident-evidence.json`
- `docs/evidence/20261209T112000-f8ac1a62-1796815200000-aiops-target-system-4/`
- `experiments/runs/p29/` (git 제외, 로그 `stdout.log`)

## 재현 명령

```bash
caffeinate -dimsu uv run --project intelligence python experiments/tools/remediation_trial.py --name p29 \
  --scenario evaluation/scenarios/S03-db-connection-pool-exhaustion.toml \
  --scenario evaluation/scenarios/S06-provider-latency.toml \
  --runbooks docs/evidence/2026-12-09/first-occurrence-live/testbed-undeclared.toml \
  --quiet-seconds 90 --gap-seconds 60 --traces-dir infra/otel/output --out experiments/runs/p29/p29.json
python3 docs/evidence/2026-12-09/step-limit/probe.py --agent-id 00000000-0000-4000-8000-000000000101 \
  --label incident-evidence-p29 --runs 1 --out /tmp/e2e-p29 --prompt "<위 질문>"
```
