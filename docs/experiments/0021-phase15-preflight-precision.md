# EXP-0021: Phase 15 — 시험 사전 점검과 클라이언트 오류 호출 정밀도

- 날짜: 2026-12-01
- Phase / 작업: Phase 15 (이슈 #151)
- 코드 버전: `feat/phase15-preflight`
- 관련 ADR: ADR-0015. 새 기술·의존성 0건

## 질문

- 클라이언트 오류(4xx)·쿼터 초과 같은 정상 업무 조건에서 사람 호출이 0건인가 (사람 호출 정밀도)
- 장기 시험 전에 환경 실패(스택·DB·Prometheus·모델)의 조기 판별 가능 여부

## 조건

| 항목 | 값 |
| --- | --- |
| 사전 점검 | `make exp-preflight`: JVM 5서비스 readiness, llm-provider `/health`, PostgreSQL 5432·intelligence DB 5433, Prometheus `up` 시리즈, Ollama 모델, llm-provider 모델 별칭(`aiops-chat-*`) |
| 시험 순서 | 감시자·Worker 기동 → 무장애 75 s → S01(무효 입력 30%) → 장애 사이 90 s 잠잠·60 s 무장애 → S02(쿼터 초과) |
| 장애 | S01 `invalid_ratio = 0.3`(chat-api 400), S02 쿼터 소진 워크스페이스(429) |
| 장애 단계 | baseline 20 · inject 10 · hold 150 · remove 10 · recover 20 s, 1 RPS |
| 감지 | ERROR_RATIO = 5xx 요청/전체 요청(`/actuator` 제외), 임계 `max(b + 0.2, 0.1)` |
| 사전 예열 | llm-provider 소형 모델 요청 3회(첫 1.6 s, 이후 0.1 s) |
| 환경 | 호스트 macOS arm64, Docker Compose, Ollama(qwen2.5, 11435), 절전 방지 |
| 반복 | 장애 2건 1회, 9.7분 |

## 결과

| 지표 | S01 무효 입력 30% | S02 쿼터 초과 |
| --- | --- | --- |
| 실행 | `r-20261201-5b5b` | `r-20261201-7688` |
| 알림 수 | 0 | 0 |
| Incident | 0 | 0 |
| 사람 호출·승인 | 0·0 | 0·0 |
| 조치 기록 | 0 | 0 |
| MTTD | 미해당 | 미해당 |

| 집계 | 값 |
| --- | --- |
| 장애당 사람 개입 | 0 (0/2) |
| 잘못된 자동 조치·귀속되지 않은 조치 | 0·0 |
| 알림·Incident·분류 결정 총계 | 0·0·0 |

- 사전 점검은 1차 실행에서 모델 별칭 확인 실패(`aiops-chat-*` 없음, Ollama 태그는 원본 모델명)를 잡아 종료 코드 1을 반환. 점검 항목을 Ollama 모델 존재 + llm-provider 별칭으로 분리한 뒤 전 항목 PASS.

## 해석

- **호출 정밀도**: 4xx(무효 입력·쿼터 초과)는 오류율 지표(5xx)에 포함되지 않아 알림·Incident·호출 0건. 정상 업무 조건을 장애로 오인한 호출 0건.
- **사전 점검이 실패를 조기 발견**: 첫 점검 실행에서 모델 별칭 검사가 실제로 실패해 시험 전 원인 확인 가능. 점검이 없으면 시험 후반에 콜드스타트·모델 부재로 인한 무효화 경로.
- 두 장애 모두 조치 대상이 아니므로 자동 처리·MTTR 미해당. 호출 정밀도 지표만 확인.

## 한계와 위협 요인

- 조건별 1회 실행. S01·S02 외 클라이언트 오류(413, 422 등) 미포함.
- 4xx와 5xx가 섞인 구간(부분 실패)에서 오탐 여부는 미측정. ERROR_RATIO가 5xx만 세므로 4xx 비율이 높아도 5xx 비율이 임계 초과 시 알림 발생.
- 사전 점검은 정적 상태 확인이며, 시험 중 단절(DB 복구 등)은 재연결로 대응(EXP-0019). 절전은 안내만 하고 강제 미적용.
- 정상 쿼터 소진은 업무 조건이지만 운영 알림 체계에서 별도 감시 대상 후보 — 이 프로젝트의 장애 정의(5xx·지연·포화)에는 미해당.

## 원시 데이터

- `experiments/runs/p15/p15.json`, 로그 `p15-logs/{watch,work,load,approvals}.log`, 내보내기 `export.json`(알림 0·Incident 0·결정 0)·`remediation.json`(0)
- 실행: S01 `r-20261201-5b5b`, S02 `r-20261201-7688` + 정답 `evaluation/ground-truth/<run_id>.json` (평가기 측만 읽음, git 제외)
- DB 스키마: `p8_p15`
- 도구: `experiments/tools/preflight.py` (`make exp-preflight`)

## 재현 명령

```bash
# 선행: make up, make llm-up
make exp-preflight
for i in 1 2 3; do curl -s -X POST http://localhost:8090/v1/chat/completions \
  -H 'content-type: application/json' \
  -d '{"model":"aiops-chat-small","messages":[{"role":"user","content":"warmup"}]}' -o /dev/null; done
caffeinate -dimsu uv run --project intelligence python experiments/tools/remediation_trial.py --name p15 \
    --scenario evaluation/scenarios/S01-invalid-input-30pct.toml \
    --scenario evaluation/scenarios/S02-quota-exceeded.toml \
    --quiet-seconds 90 --gap-seconds 60 \
    --traces-dir infra/otel/output --out experiments/runs/p15/p15.json
```
