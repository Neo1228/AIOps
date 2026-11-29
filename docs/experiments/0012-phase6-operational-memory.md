# EXP-0012: Phase 6 — 운영 경험 재사용 (지식 0건 vs 과거 장애·조사 전략·반박 근거)

- 날짜: 2026-11-29
- Phase / 작업: P6-01~P6-04 (이슈 #128)

## 질문

- 승인된 과거 경험을 Planner에 넣으면 정확도·도구 호출·토큰·시간이 달라지는지 (PROJECT.md §8.4)
- 학습에 쓰지 않은 원인에서도 효과가 있는지, 정답 재생과 조사 전략 개선의 구분

## 조건

| 항목 | 값 |
| --- | --- |
| Agent | Phase 4 safe 모드, 호스트 Ollama `qwen2.5:3b` (포트 11435, 문맥 16K) |
| 지식 원천 | S03·S10 train 실행 4회(r-20261128-8d68, 6283, r-20261129-fecd, 2eef) Investigation 8건. S06(제공자 지연) 원인 전체 학습 제외 |
| 추출 | 정답 미참조 자동 추출: EPISODE 8, STRATEGY 7, REFUTATION 4 후보 |
| 승인 | **자동 승인, 사람 검토 0건**: 평가기 측 대역(`train-split-reviewer-standin`)이 train 정답과 출처 원인 대조 → 14건 승인 (§8.3 담당자 승인의 대역) |
| 평가 Incident | eval 조건 실행별 첫 Incident 5건: 학습한 원인 3건(S03 풀 6 dc31, S03 풀 16 62b0, S10 풀 3 e376), 학습하지 않은 원인 2건(S06 12 s fff0, S06 20 s 5fc7) |
| 비교군 | none, episodes(과거 원인 포함), strategies(도구 순서만, 서비스 이름 0건), strategies+refutations |

## 결과

| 비교군 | 학습한 원인 정답 | 학습한 원인 도구 호출 평균 | 학습한 원인 토큰 평균 | 학습하지 않은 원인 정답 | 지식 주입 Incident |
| --- | --- | --- | --- | --- | --- |
| none | 2/3 | 4.0 | 4,439 | 1/2 | 0 |
| episodes | 2/3 | 4.0 | 4,701 | 1/2 | 2 |
| strategies | 2/3 | **1.7** | **3,302** | 1/2 | 2 |
| strategies+refutations | 2/3 | **1.7** | **3,314** | 1/2 | 2 |

- 지식 주입 Incident: S03 2건(dc31, 62b0)만. S10 e376·S06 2건은 서명(오류 유형·연산) 일치 지식 0건 → 지식 0건과 같은 결과
- 주입된 S03 2건: strategies 도구 호출 3·6 → 1·1, 토큰 4,931·5,368 → 3,448·3,440, 정답 유지
- 오답 e376(원인 usage-service, 판정 agent-orchestrator)은 모든 비교군 동일 (지식 주입 0건)
- 학습하지 않은 원인(S06): 지식 검색 0건, 4개 비교군 결과 동일(fff0 정답, 5fc7 출력 무효)

## 해석

- 조사 전략 재사용: 학습한 원인에서 정확도 변화 없이 도구 호출 약 58%·토큰 약 26% 감소 (Incident 2건 기준). 서비스 이름 없는 전략이라 정답 재생과 무관
- 과거 장애 기록(episodes): 이미 정답인 Incident에만 주입 → 정확도 효과 측정 불가, 토큰 소폭 증가
- 학습하지 않은 원인: 서명 일치 검색이라 지식 전이 0건. 피해(무효과)도 이득도 없음 → §8.4 "새로운 장애에서의 개선" 미입증
- Phase 6 완료 조건(변화의 정량 제시) 충족: 비용 감소는 학습한 원인 한정, 일반화 효과 0

## 한계와 위협 요인

- Incident 5건, 지식 주입 2건: 경향 수준
- 승인 대역은 출처 원인의 정답 여부만 확인, 전략 효율·적용 조건 미검토. 사람 검토 0건
- 검색이 오류 유형·연산 토큰 일치 방식 → 다른 원인으로의 전이 구조적 불가. 원인 무관 조사 전략(예: trace 우선) 일반화는 미설계
- REFUTATION은 기각 서비스 이름 포함(부분적 정답 정보)

## 원시 데이터

- 결과: `/tmp/p6/*.jsonl`, 지식 `/tmp/p6/approved.txt` (git 제외), DB 스키마 `p6`

## 재현 명령

```bash
make intel ARGS="investigate --runs-dir experiments/runs --run <S03·S10 train run_id…> --per-run 2 --mode safe --knowledge none --label p6-train --out /tmp/p6/train.jsonl"
make intel ARGS="knowledge extract --label p6-train"
make intel ARGS="knowledge export --status CANDIDATE --out /tmp/p6/candidates.jsonl"
uv run --project evaluation python -m aiops_evaluation --knowledge-candidates /tmp/p6/candidates.jsonl --decisions-out /tmp/p6/decisions.jsonl --ground-truth-dir evaluation/ground-truth --out /tmp/p6/review.json
make intel ARGS="knowledge review --decisions /tmp/p6/decisions.jsonl"
for k in none episodes strategies strategies+refutations; do make intel ARGS="investigate --runs-dir experiments/runs --run <eval run_id…> --per-run 1 --mode safe --knowledge $k --label p6-eval-$k --out /tmp/p6/eval-$k.jsonl"; done
```
