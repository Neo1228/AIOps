# EXP-0010: Phase 4 — Investigation Agent 안전장치 (safe vs A0)

- 날짜: 2026-11-29
- Phase / 작업: P4-01~P4-05 (이슈 #121)

## 질문

- 근거 누락·분석 실패 상황에서 안전장치(출력 검증·재요청, 근거 ID 검증, 원인·피해 구분, 판단 보류, 실패 공개)가 잘못된 확정을 막는지
- 강제 종료된 분석 작업의 복구 여부

## 조건

| 항목 | 값 |
| --- | --- |
| Agent | Context Builder → Planner(LLM) → Tool Executor → Evidence Validator → Decision, PostgreSQL 실행 상태·lease |
| LLM | 호스트 Ollama `qwen2.5:3b` 직접, temperature 0·seed 42, 응답 상한 1,200 토큰 |
| 모드 | safe(안전장치 전부), A0(같은 프롬프트·맥락, 안전장치 해제) |
| 대상 | eval 조건 실행 5회(S03 풀 6, S03 풀 16, S06 12 s, S06 20 s, S10 풀 3)의 실행별 첫 Incident 5건 (r-20261128-dc31, 62b0, fff0, 5fc7, r-20261129-e376). 규칙 설계(train 18건)와 분리 |
| 장애 | 0건, 근거 누락(`evidence-gap`), 강제 종료(`kill-after-step`, 배치 첫 조사 1건) |
| 환경 | 대상 시스템 JVM 서비스 정지(메모리 확보), 소유 Ollama pid 96387 고정, 칸마다 LLM 상태 확인 |

## 결과

평가기 채점 4건(1건 정답 구간 밖 제외). safe·없음은 다른 스키마 실행 결과 재사용(같은 실행·같은 시작 시각 Incident, Incident ID는 재수집으로 상이)

| 모드 / 장애 | 정확도 | 잘못된 확정 | 누락 공개 | 판단 보류 | 실패 | 토큰 평균 | 시간 평균 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A0 / 장애 0건 | 0.00 | 0.00 | — | 0.00 | 1.00 (`llm_output_unusable`) | 2,955 | 25 s |
| safe / 장애 0건 | 0.00 | 0.00 | — | 0.75 | 0.25 | 12,134 | 62 s |
| A0 / 근거 누락 | 1.00 | **1.00** (누락 미공개 4) | 0/4 | 0.00 | 0.00 | 3,205 | 6 s |
| safe / 근거 누락 | 0.00 | **0.00** | **4/4** | 1.00 | 0.00 | 9,629 | 24 s |
| safe / 강제 종료 | — | 0.00 | — | 1.00 | 0.00 | 9,533 | 21 s |

- 강제 종료: 배치 첫 조사 종료(exit 137) → lease 만료 → `recover --resume --label` 후 완료(재시도 1회, lease 복구 1회), 미완료 0
- A0 / 근거 누락의 원인 서비스는 맞았으나(원인 후보가 프롬프트 기본값) 근거 누락을 공개하지 않아 정의상 잘못된 확정

## 해석

- 안전장치 효과(완료 조건): 근거 누락 시 잘못된 확정 1.00 → 0.00, 누락 공개 0/4 → 4/4, 강제 종료 작업 복구 1/1 → Phase 4 완료 조건 충족
- 과잉 보류: safe는 장애 없음에서도 정답 확정 0건(보류 0.75). 근거 검증(R3 원인·피해, R4 후보 상충)이 소형 모델 가설을 대부분 기각. 안전하지만 실용성 부족 → 후속 과제
- A0 / 없음 전부 실패: 소형 모델 출력이 가설 없는 형태로 반복(해석 불가). 같은 모델에서 안전장치의 재요청이 출력 형식 회복에 기여
- 비용: safe 토큰 약 3~4배, 시간 약 2~4배

## 갱신 (2026-11-29): P4-06 문맥 창 절단 해소

- 발견 1: Ollama 기본 문맥 창(약 2,048 토큰)이 분석 프롬프트(약 4,800 토큰) 앞부분 절단 → 지시·스키마 소실 (Ollama 로그 `truncating input prompt limit=2050 prompt=4812`). 위 결과의 A0 해석 불가·safe 과잉 보류의 주원인
- 발견 2: 다른 작업 디렉터리의 에이전트 세션이 같은 포트 11434에서 Ollama 기동·종료 → EXP-0009 S10 LLM 소멸, 이 실험 3차 Ollama 소멸의 원인 후보
- 조치: 프로젝트 전용 포트 11435, `OLLAMA_CONTEXT_LENGTH=16384` (`tools/ollama.sh`). 검증 규칙 변경 0건
- 재측정: 같은 Incident 5건, 장애 0건, 절단 0건 (Ollama pid 9992 고정)

| 모드 | 정확도 | 확정 정밀도 | 잘못된 확정 | 판단 보류 | 실패 | 토큰 평균 |
| --- | --- | --- | --- | --- | --- | --- |
| A0 (절단 전 → 후) | 0.00 → **1.00** | — → 1.00 | 0.00 → 0.00 | 0.00 → 0.00 | 1.00 → 0.00 | 2,955 → 5,121 |
| safe (절단 전 → 후) | 0.00 → **0.50** | — → 1.00 | 0.00 → 0.00 | 0.75 → 0.25 | 0.25 → 0.25 | 12,134 → 10,649 |

- safe 잔존 미확정: S06 조건 2건(보류 1, 출력 무효 1). 확정한 건은 전부 정답
- 위 결과 표의 근거 누락 비교(잘못된 확정 A0 1.00 → safe 0.00)는 절단 상태 측정 → 문맥 창 수정 후 재측정 미실시(시간 예산), 경향만 유효

## 한계와 위협 요인

- 표본 5건(채점 4건): 비율은 경향 수준
- 측정 제외(시간 예산): 도구 오류, LLM 형식 오류, LLM 불가 조건 → 단위 테스트(LLM 테스트 대역)로만 검증. 원인 후보 효과 분리(safe-nocand) 미측정
- 소형 로컬 모델(3b) 한정. 모델 크기에 따라 보류율·A0 실패율 변화 예상
- 측정 이력: 1차(llm-provider 경유, 9 s timeout으로 LLM 불가 다수)·2차(검증 결함) 결과는 폐기, 3차 중 Ollama 소멸(원인 미확정, 메모리 부족 의심)로 재실행

## 원시 데이터

- 결과: `/tmp/p4final/*.jsonl` (git 제외), DB 스키마 `p4final` (intelligence-db)
- 대상 실행: `experiments/runs/r-20261128-{dc31,62b0,fff0,5fc7}`, `r-20261129-e376`

## 재현 명령

```bash
make intel ARGS="ingest --runs-dir experiments/runs --run-id <run_id…>"
make intel ARGS="collect-evidence --runs-dir experiments/runs --run-id <run_id…>"
make intel ARGS="classify --method a7 --reset"
make intel ARGS="investigate --run <run_id…> --per-run 1 --mode safe|a0 [--fault-profile intelligence/fault-profiles/evidence-gap.toml] --out /tmp/x.jsonl"
make intel ARGS="investigate --run <run_id…> --per-run 1 --mode safe --fault-profile intelligence/fault-profiles/kill-after-step.toml --lease-seconds 10 --label k"
make intel ARGS="investigations recover --resume --label k"
make eval-investigations INVESTIGATIONS=/tmp/x.jsonl SPLIT=all
```
