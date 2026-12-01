# EXP-0018: Phase 12 — runbook 정의 지문 가드 회귀 확인

- 날짜: 2026-12-01
- Phase / 작업: Phase 12 (이슈 #145)
- 코드 버전: 시험 `feat/phase12-runbook-fingerprint` (P12-01·02 적용 후)
- 관련 ADR: ADR-0015. 새 기술·의존성 0건

## 질문

- runbook 정의(값·적용 조건·등급)가 바뀌면 이전 검증 이력으로 L3 자율 조치되는 경로의 차단 가능 여부
- 정의 지문 저장이 정상 조치 흐름(신규 L2 → 반복 L3)을 방해하지 않는가

## 조건

| 항목 | 값 |
| --- | --- |
| 시험 순서 | 감시자·Worker·승인 모사 기동 → 무장애 75 s → S03 → 장애 사이 90 s 잠잠·60 s 무장애 → S03 |
| 장애 | S03 `db.connection-hold` 10개(풀 최대 10 전체) |
| 장애 단계 | baseline 20 · inject 10 · hold 150 · remove 10 · recover 20 s, 1 RPS |
| 정의 지문 | 조치 시점 runbook 정의(이름·서비스·신호·조치·되돌림·적용 조건·등급·영향 범위·확인 시간) SHA-256 |
| 자율도 | L3 = 충분 + 반복 + 같은 서명·runbook의 가장 최근 실행 결과 VERIFIED **그리고 정의 지문 일치** |
| 사전 예열 | llm-provider 소형 모델 요청 3회(첫 1.6 s, 이후 0.1 s) |
| 환경 | 호스트 macOS arm64, Docker Compose 스택, Ollama(qwen2.5, 11435), 절전 방지 |
| 반복 | 장애 2건 1회, 10.7분 |

## 결과

| 지표 | S03 1회차 | S03 2회차 |
| --- | --- | --- |
| 실행 | `r-20261201-ec56` | `r-20261201-1bf9` |
| 분류 근거 | 신규·충분 | 반복·충분 |
| 자율도 | L2 승인 | L3 자율 |
| 조치 | 풀 10 → 20 | 풀 10 → 20 |
| MTTD | 41.5 s | 29.1 s |
| 조치 실행 (시작 기준) | 76.2 s | 59.5 s |
| MTTR | 109.1 s | 99.5 s |
| 사람 개입 (호출 + 승인) | 1 (승인) | 0 |
| 장애 대표 Incident (구성 결정) | 1 (10건 상관) | 1 (11건 상관) |
| 저장된 정의 지문 | `c294a12c4a646f21f33d5b266a8311345af078408677fdf676390c179194a01b` | 동일 |

| 통합 지표 | 값 |
| --- | --- |
| 장애당 사람 개입 | 0.5 (1/2) |
| 자동 처리율 | 0.5 (1/2) |
| 잘못된 자동 조치 | 0 |
| 귀속되지 않은 Incident·조치 | 0 |
| SSM 원복 | 1건 (2회차 상향 20 → 10) |

## 해석

- **회귀 없음**: Phase 11(같은 조건)과 같은 자율도 경로(신규 L2 승인 → 반복 L3 자율), 사람 개입 0.5회/장애, 오조치 0. MTTR은 109.1·99.5 s로 Phase 11(121.5·122.6 s)보다 짧았지만 실행 1회씩의 변동이며 개선으로 해석 제외.
- **지문 기록**: 두 조치 모두 같은 지문으로 저장. 지문은 정의에서만 계산되므로 실행 간 값 동일.
- **정의 변경 차단**: 정의 값을 바꾼 카탈로그로 같은 서명을 계획하면 L2 승인으로 회귀하는 단위 테스트 통과(`test_definition_change_requires_approval_again`). 지문이 값 변경에 따라 달라지는 테스트도 포함.
- 정의 변경을 시험 중에 재현하려면 실행 중 runbook 파일 교체가 필요해 회귀 시험에 포함하지 않음 → 정책 검증은 단위 테스트 범위.

## 한계와 위협 요인

- 정의 변경 차단은 단위 테스트로만 확인. 운영 중 runbook 파일 교체 시나리오는 미측정.
- 지문은 조치 시점 정의만 기록하며, 정의 변경 이력(누가·언제)은 미기록.
- 장애 2건 1회 실행. MTTR 변동은 실행 간 차이로 원인별 미분해.
- 승인 모사 즉시 처리 → 실제 MTTR에는 사람 반응 시간 추가.

## 원시 데이터

- `experiments/runs/p12/p12.json`, 로그 `experiments/runs/p12/p12-logs/{watch,work,load,approvals}.log`, 내보내기 `export.json`·`remediation.json`, 시나리오 사본 `scenario-{1,2}.toml`
- 실행: S03 `r-20261201-ec56`·`1bf9` + 정답 `evaluation/ground-truth/<run_id>.json` (평가기 측만 읽음, git 제외)
- DB 스키마: `p8_p12` (`runbook_fingerprint` 기록 확인)
- 시험: `intelligence/tests/test_remediation.py` (지문 계산·정의 변경 L2 회귀·최근 결과 가드)

## 재현 명령

```bash
# 선행: make up, make llm-up, intelligence-db(localhost:5433), 모델 예열 3회
caffeinate -dimsu uv run --project intelligence python experiments/tools/remediation_trial.py --name p12 \
    --scenario evaluation/scenarios/S03-db-connection-pool-exhaustion.toml \
    --scenario evaluation/scenarios/S03-db-connection-pool-exhaustion.toml \
    --quiet-seconds 90 --gap-seconds 60 \
    --traces-dir infra/otel/output --out experiments/runs/p12/p12.json
```
