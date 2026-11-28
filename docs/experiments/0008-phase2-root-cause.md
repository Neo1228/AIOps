# EXP-0008: Phase 2 — 근본 원인 근거 기반 반복 판정 (a4 전문 검색, a7 trace·지표)

- 날짜: 2026-11-28
- Phase / 작업: P2-01~P2-05 (이슈 #115)
- 기준선: EXP-0007 (A2 정규화 지문)

## 질문

- 같은 엣지 증상(504 `UPSTREAM_TIMEOUT`)의 서로 다른 원인(S03 커넥션 풀 고갈, S06 LLM 제공자 지연)을 반복 판정에서 분리 가능한지
- 하위 단계(전 서비스 로그 전문 검색, a4)로 충분한지, trace·지표 근거(a7)가 추가로 필요한지

## 방식

| 방식 | 지문·검색 | 근거 범위 |
| --- | --- | --- |
| a2 (기준선) | 정규화 메시지 지문 정확 일치 | 오류 Event 1건의 메시지 |
| a4 | a2 묶기 + Incident 문서(시간 범위 내 전 서비스 WARN·ERROR 로그) PostgreSQL 전문 검색, 점수 ≥ 0.085면 REPEAT | 전 서비스 로그 |
| a7 | a2 지문 + 원인 후보(trace 최심 오류 span·지연 기여 span의 서비스·연산·오류 유형, trace 부재 시 지표 신호) | trace·지표 |

- 규칙·임계값 설계: train 분리 실행만 사용 (a4 임계값 F1 최대 구간 0.0838~0.0870의 중앙). 예외: a7 설계 초기 eval 실행 1회 trace 1건 열람·전체 오류 span 계수 1회 (규칙 미반영, 이후 train으로 재확인)
- LLM 미사용 (R5)

## 데이터

| 항목 | 값 |
| --- | --- |
| 분석 대상 | 실행별 trace 보유 유효 실행 56회 중 정답 채점 53회, 오류 Event 10,007건 |
| 재수집 | 12개 조건 × 2회(1회차 12:47~13:05, 2회차 13:05~13:52 UTC) + 재실행 1회(batch2) |
| 무효 처리 | 2회차 14회: 주입 없는 정책 거절 실행에서 원인 미상 504(6ab9 2, 0758 21, a3bc 39, 6ee2 7, 84a1 8건) → 정답 라벨 불성립. 원인 미확정: 같은 시간 동시 분석 작업(공유 PostgreSQL·호스트), 직전 S06 잔류 가설은 재현 시험 1쌍(r-20261128-4416 S06 20 s → 5f13 S01)에서 504 0건 |
| 실패 1회 | r-20261128-02be: 해제 단계 DELETE ReadTimeout → 해제 단계 재시도 추가 |
| 규칙 설계 후 실행 (unseen) | batch2 12회, 그중 eval 조건 7회 |

## 결과

| 분리 | 방식 | Precision | Recall | False Merge (Incident) | False Merge (반복 묶음) | S03↔S06 연결 | p95 (ms/Event) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 전체 53회 | a2 | 0.788 | 0.813 | 0.174 | 0.50 (14/28) | 26 | 0.07 |
| 전체 53회 | a4 | **0.858** | **0.869** | 0.174 | 0.67 (4/6) | 20 | 0.03 |
| 전체 53회 | a7 | 0.855 | 0.826 | **0.125** | **0.35** (16/46) | **15** | 11.4 |
| train 26회 | a2 / a4 / a7 | 0.885 / 0.921 / 0.947 | 0.920 / 0.936 / 0.910 | 0.178 / 0.178 / 0.122 | — | 6 / 7 / 0 | — |
| eval 27회 | a2 / a4 / a7 | 0.690 / 0.795 / 0.763 | 0.706 / 0.802 / 0.741 | 0.170 / 0.170 / 0.129 | 0.52 / 0.67 / 0.36 | 20 / 13 / 15 | — |
| unseen eval 7회 | a2 / a4 / a7 | 0.547 / 0.571 / 0.587 | 0.537 / 0.593 / 0.543 | 0.246 / 0.246 / 0.176 | 0.61 / 0.80 / 0.44 | 12 / 13 / 15 | — |

전 서비스 로그 BM25 1순위 검색(측정 도구, Incident 문서): S03·S06 질의 273건 중 원인 일치 250건(0.916), 1순위 동점 원인 혼합 0건

## 해석

- 기준선 대비: 전체 53회에서 a4·a7 모두 Precision·Recall 상승, S03↔S06 연결 감소(26 → 20·15). a7만 반복 묶음 False Merge 감소(0.50 → 0.35)
- 하위 단계 a4의 성능이 a7과 비슷: 구분력의 상당 부분이 trace 자체보다 하위 서비스 로그까지 근거 범위 확대에서 발생
- 일반화 미확인: 규칙 설계 후 실행(unseen eval 7회)에서 세 방식 모두 Precision 0.55~0.59, S03↔S06 연결 a7 15건으로 기준선(12건) 초과. 표본 7회로 결론 불가
- 잔존 오연결의 직접 원인(a7 후보 분포): S06 실행 일부의 원인 후보가 `usage-service POST /v1/quota-reservations timeout`, 이전 수집 S03 실행 일부가 `llm-provider timeout`(게이지 대기 도입 전 잔류). 후보 1개만 쓰는 규칙이 2차 증상을 원인으로 선택
- 초기 41회 측정의 "a7 S03↔S06 연결 0건"은 데이터 부분집합 결과, 전체 데이터에서 재현 실패

## Phase 2 완료 조건 판정

| 기준 | 결과 |
| --- | --- |
| S03↔S06 연결 감소 | 전체 충족(26 → 15), unseen 미충족(12 → 15) |
| 반복 묶음 False Merge 감소 | a7 충족(0.50 → 0.35), a4 미충족 |
| Recall 기준선 이상 | a7 0.826 ≥ 0.813 충족 |
| 판정 | 이 시점 부분 충족 → P2-06 후 충족 (아래 갱신 절) |

## P2-06 설계: Incident 단위 원인 후보 (a7 규칙 판 `a7-v2`)

- 대상: 위 해석의 잔존 오연결 직접 원인(후보 1개 규칙의 2차 증상 선택). 학습 분리 사례: S03 실행 6283 해제 뒤 `llm-provider POST /v1/chat/completions timeout` 62건(trace 9개, 주 원인 `usage-service` trace 42개), S06 실행 직전 잔류 결과 미확인 정리 작업 `agent-orchestrator …Lambda.run latency` 실행당 52~65건(trace 2~3개), 호출 측 지표 `agent-orchestrator chat timeout`
- 규칙: 실행(Incident 경계) 안 후보를 서비스별 집계, (근거 등급, 고유 trace 지지, 시작 시각) 순 주 원인 서비스 선택. 다른 서비스 후보는 주 원인 뒤 시작이면 2차 증상(주 원인 후보로 대체), 같은 등급·지지 비율 0.5 이상이면 근거 충돌(DEFERRED), 더 이른 약한 후보는 독립 유지. 상세: `intelligence/README.md` 원인 후보 근거 표
- 방식 이름: a7 유지, 판정 근거 `judgment.evidence.rule = "a7-v2"` 기록 (근거: `intelligence/README.md`)
- 지표 시작 순서 단독 미채택: S06의 지표 신호는 호출 측 timeout counter(요청 완료 시 기록)라 원인 서비스보다 호출 측을 먼저 지목. 지표 후보는 trace 부재 Event의 등급 1 후보로만 참여

학습 분리 30회(정답 조건 키 train, 무효 목록 제외)만 수집한 임시 스키마 결과. 평가 분리 실행 미수집이라 위 결과 표 train 행(전체 수집 기준)과 다른 값:

| 규칙 | Precision | Recall | S03↔S06 연결 | False Merge (반복 묶음) | False Merge (Incident) | Coverage |
| --- | --- | --- | --- | --- | --- | --- |
| a2 (참고) | 0.760 | 0.690 | 24 | 0.529 (9/17) | 0.181 | 1.000 |
| a7 v1 (EXP-0008) | 0.867 | 0.715 | 15 | 0.370 (10/27) | 0.121 | 0.981 |
| 변형: 최다 지지만 (`majority`) | 0.967 | 0.779 | 0 | 0.115 (3/26) | 0.122 | 0.981 |
| 변형: 최초 시작만 (`earliest`) | 0.946 | 0.663 | 2 | 0.133 (4/30) | 0.131 | 0.981 |
| 변형: 근거 등급 미사용 (`no-tier`) | 0.967 | 0.775 | 0 | 0.080 (2/25) | 0.121 | 0.981 |
| **a7 v2 (채택)** | **0.967** | 0.775 | **0** | **0.080 (2/25)** | 0.121 | 0.981 |

- v1 → v2: 반복 판정 FP 22 → 5, FN 57 → 43, 2차 증상 대체 178건·독립 유지 280건·충돌 보류 0건(`judgment.evidence.selection`), Coverage 동일(DEFERRED 117건 = 근거 없는 실행), p95 5.40 → 5.37 ms
- 최초 시작만: S06 실행의 직전 잔류 지연 후보가 주입보다 먼저 시작 → 주 원인 오선택, Recall 0.663. 시작 시각은 2차 증상 판별에만 사용
- 최다 지지만: Recall +0.004, 반복 묶음 False Merge 1건 증가(잔류 후보까지 주 원인으로 흡수). 시작 시각 조건 유지
- 근거 등급: 학습 분리 결과 동일(고유 trace 지지 차이로 이미 분리). 오류 없는 지연 후보의 주 원인 선택 방지 장치로 유지, 효과 미측정
- 충돌 비율 0.5: 학습 분리 경쟁 서비스 지지 비율 최대 0.21(6283) → 미도달, 미검증 가정값
- 잔존 FP 5건: 전부 NOISE 관련(NOISE→S06 2, NOISE→S03 1, S06→NOISE 1, NOISE→NOISE 1)
- 한계: 실행 = Incident 근사 의존(원인 2개 동시 장애는 지지 비슷하면 보류, S12 미측정), 평가 분리·unseen 미측정
- 학습 분리 실행: 2026-11-27 a410 1c5e 4e92 ee5a 568c 9269 bebe c360 85f6 e816 0932 e5e7 969b ea1f 72f1 7d9d b0a4 3598 1bc4 c87c bd26 1c70, 2026-11-28 69fe bc8e 8d68 d824 f396 6283 89ba 5f13 (`r-<날짜>-<접미>`)

```bash
# 빈 스키마(INTELLIGENCE_DATABASE_URL에 search_path 지정), train-runs.txt = 위 학습 분리 실행 30개
make intel ARGS="ingest --runs-dir experiments/runs --run-id $(cat train-runs.txt)"
make intel ARGS="collect-evidence --runs-dir experiments/runs --run-id $(cat train-runs.txt)"
make intel ARGS="classify --method a7 --reset"   # v1: 커밋 61945fd, v2: 이 절 커밋
make intel ARGS="export --method a7 --out /tmp/a7.jsonl"
uv run --project evaluation python -m aiops_evaluation --judgments /tmp/a7.jsonl --split train --score-runs train-runs.txt
uv run --project intelligence python experiments/tools/a7_rule_variants.py majority classify --method a7 --reset   # 변형
```

## 갱신 (2026-11-29): a7-v2 신규 실행 검증과 Phase 2 완료

- 규칙 a7-v2(P2-06 설계 절) 고정 후, 다른 작업 없이 eval 8개 조건 × 2회 신규 실행 16회 (r-20261128-d9b7, d107, c170, 35ff, 62b0, 78a6, 8629, 5d62, 108f, 2946, 3206, db2d, 066d, dc31, e6cf, 5d89). 16회 모두 완료·정리 확인, 실행 간 대기 게이지 조건 충족
- 신규 실행 중 채점 14회(오류 Event 0건 2회: S03 점유 8개 조건)

| 범위 | 방식 | Precision | Recall | 반복 묶음 False Merge | S03↔S06 연결 |
| --- | --- | --- | --- | --- | --- |
| 신규 14회 | a2 | 0.825 | 0.825 | 0.50 (7/14) | 10 |
| 신규 14회 | a4 | 1.000 | 1.000 | 0.67 (2/3) | 0 |
| 신규 14회 | a7-v2 | 1.000 | 0.987 | 0.00 (0/24) | 0 |
| eval 41회 | a2 / a4 / a7-v2 | 0.731 / 0.859 / 0.916 | 0.743 / 0.863 / 0.873 | 0.52 / 0.67 / 0.065 | 30 / 13 / 0 |
| 전체 67회 | a2 / a4 / a7-v2 | 0.794 / 0.884 / 0.936 | 0.815 / 0.893 / 0.899 | 0.50 / 0.67 / 0.083 | 36 / 20 / 0 |

- 완료 조건: S03↔S06 연결 감소(10 → 0), 반복 묶음 False Merge 감소(0.50 → 0.00), Recall 기준선 이상(0.825 → 0.987) → **충족, Phase 2 완료**
- a4: 신규 실행에서 Precision·Recall 1.0이나 반복 묶음 혼합 2/3, 전체 연결 20건 → 원인 분리는 a7-v2가 안정
- 비용: a7-v2 Event당 p95 약 14 ms(근거 수집 포함), a2·a4 0.02 ms 미만. LLM 토큰 0

재현: 위 재현 명령에 `--score-runs <신규 16회 run_id 파일>`, 무효 실행 목록 `evaluation/invalidated-runs.toml`

## 한계와 위협 요인

- 시간 구간 라벨: 주입 없는 원인 미상 장애(2회차)를 POLICY·NOISE로 라벨 → 해당 구간 무효 처리, 원인 미확정
- unseen 표본 7회
- a7 처리 시간은 근거 수집 포함(Event당 11 ms 안팎), a4·a2는 1 ms 미만
- a4 `ts_rank_cd`는 희귀도 가중 부재 (BM25 대비 약점)

## 원시 데이터

- 실행: `experiments/runs/<run_id>/`(trace `traces.jsonl.gz`), 정답 `evaluation/ground-truth/`, 무효 목록 `evaluation/invalidated-runs.toml`
- 배치 기록: 1·2회차 `run_batch.sh -n 2` 12개 조건, batch2 `-n 1` (run_id: e852, 5f4b, d824, cdf0, f396, 3217, 56e5, 1e0d, 6283, fff0, 5fc7, 89ba)

## 재현 명령

```bash
make intel ARGS="ingest --runs-dir experiments/runs --run-id <유효 실행…>"
make intel ARGS="collect-evidence --runs-dir experiments/runs --run-id <유효 실행…>"
for m in a2 a4 a7; do make intel ARGS="classify --method $m --reset"; make intel ARGS="export --method $m --out /tmp/$m.jsonl"; done
make eval JUDGMENTS=/tmp/a7.jsonl SPLIT=eval
uv run --project evaluation python -m aiops_evaluation --judgments /tmp/a7.jsonl --split eval --score-runs <batch2 run_id 파일>
python3 experiments/tools/text_retrieval_probe.py --runs-dir experiments/runs --ground-truth-dir evaluation/ground-truth --judgments /tmp/a2.jsonl
```
