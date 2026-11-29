# EXP-0009: Phase 3 — 장애 유발 변경 추적 (시간 근접 b0 vs 근거 기반 b1)

- 날짜: 2026-11-29
- Phase / 작업: P3-00~P3-05 (이슈 #118)
- 관련: EXP-0008 (a7-v2 원인 후보 재사용)

## 질문

- 장애 직전·직후의 무관한 변경 사이에서 실제 원인 변경 선택 가능 여부
- 시간 근접 순위(b0) 대비 Phase 2 원인 후보(a7-v2)를 쓰는 순위(b1)의 Top-1·Top-3 차이

## 조건

| 항목 | 값 |
| --- | --- |
| 시나리오 | S10 설정 변경: usage-service `db-max-pool-size` 10 → 2(train)·3(eval) + 커넥션 점유 2·3개. 무관 변경 train 4개·eval 5개(chat-api·agent-orchestrator·llm-gateway 파라미터 + usage-service `reservation-ttl`), 시각은 원인 앞(−18~−2 s)·뒤(0.2~1.8 s) 창에서 시드별 무작위 |
| 실행 | 조건별 3회, `SEED_BASE=100`, 단계 20 s, 1 RPS, 다른 작업 없는 호스트 (2026-11-28 16:41~16:55 UTC) |
| 입력 | 관측 변경 기록(`changes.jsonl` + SSM 이력). 원인 표시는 정답 파일에만 (R4) |
| b0 | Incident 시작 시각과 가까운 순 |
| b1 | 변경 대상 = a7-v2 원인 후보 서비스 > trace 경로 서비스 > 기타, 같은 등급은 변경 키 단어와 해당 서비스 지표 신호 단어 일치 수, 다음 시간 근접 |
| 규칙 설계 | train 한정 |

## 결과

실행 6회 모두 완료·복원 확인, 엣지 504 36~41건/실행, 변경 기록 10·12줄/실행

| 분리 | 방식 | 채점 Incident | Top-1 | Top-3 | 원인 순위 분포 |
| --- | --- | --- | --- | --- | --- |
| train (3회) | b0 | 44 | 0.000 | 0.341 | 2위 1, 3위 14, 4위 20, 5위 9 |
| train (3회) | b1 | 44 | 0.659 | 0.977 | 1위 29, 2위 6, 3위 8, 5위 1 |
| eval (3회) | b0 | 17 | 0.000 | 0.824 | 3위 14, 4위 1, 5위 2 |
| eval (3회) | b1 | 17 | 0.824 | 0.882 | 1위 14, 2위 1, 5위 2 |

- 원인 변경 이전에 시작한 Incident 21건은 채점 제외(평가기 `started before causal change`)
- b1 1위가 원인 변경이 아닌 경우: 원인 후보가 `llm-provider` timeout인 Incident → trace 경로 서비스(agent-orchestrator) 변경이 1위
- 처리 시간: Incident당 b0 0.40 ms, b1 0.49 ms

## 갱신 (2026-11-29): LLM 상류 소멸 실행 제외와 재실행

- 발견: S10 첫 배치 중 공용 pidfile 밖 Ollama 인스턴스 소멸 → r-20261128-5115·bf48·b4d7·4107에서 llm-provider 502 `UPSTREAM_UNAVAILABLE` 실행당 13~55건. 위 결과 표의 b1 1위 오류(원인 후보 `llm-provider` timeout 21건)의 원인
- 조치: 4회 무효 처리, `tools/ollama.sh` 소유 확인(외부 인스턴스 기동·종료 거부, 배치 사용 중 종료 거부), `run_batch.sh` 실행 전후 LLM 상류 확인, `resources.jsonl`에 Ollama pid
- 재실행: 조건별 3회, `SEED_BASE=200`, 소유 Ollama pid 36086 고정, 502 0건 (r-20261129-2eef, 17ee, 1f82, bbea, fecd, e376) + 첫 배치 유효 2회(e928, 2798)

| 분리 | 방식 | 채점 Incident | Top-1 | Top-3 | 원인 순위 분포 |
| --- | --- | --- | --- | --- | --- |
| train (4회) | b0 | 69 | 0.000 | 0.667 | 3위 46, 4위 7, 5위 8, 후보 밖 8 |
| train (4회) | b1 | 69 | 0.783 | 0.884 | 1위 54, 2위 7, 후보 밖 8 |
| eval (4회) | b0 | 57 | 0.000 | 0.947 | 3위 54, 4위 3 |
| eval (4회) | b1 | 57 | 0.947 | 1.000 | 1위 54, 2위 3 |

- 실행 단위 Top-1 (실행의 Incident 다수결 아님, 평가기 `run_top_k`): eval b1 4/4
- "후보 밖" 8건: Incident 시작 300 s 창 밖의 원인 변경 (창 설정 한계)
- 판정 유지: b1 Top-3 > b0 (train 0.884 > 0.667, eval 1.000 > 0.947), Phase 3 완료 조건 충족. 첫 배치 결과 표는 LLM 소멸 실행 포함으로 대체

## 해석

- b0은 Top-1 0: 무관 변경이 원인보다 장애 시작에 가깝게 놓이는 조건에서 시간 근접 단독 실패
- b1은 Top-3 train 0.977·eval 0.882로 b0 초과 → Phase 3 완료 조건 충족
- 같은 서비스 decoy(`reservation-ttl`)와의 구분은 변경 키 단어 `pool`과 지표 신호(`POOL_SATURATION`·`hikaricp`) 일치에 의존. 실제 운영 키 명명이 지표와 무관하면 이 근거 소실 → 시간 근접으로 후퇴

## 경합 가설 시험 (P3-00)

| 조건 | 실행 | 엣지 504 | 호스트 load (시작·종료) |
| --- | --- | --- | --- |
| 분석 작업 0건 | r-20261128-bc0b, afd2 (S01) | 0, 0 | 3.99·6.70, 7.22·12.89 |
| 분석 작업 동시 (근거 수집·판정 반복, 분리된 분석 DB) | r-20261128-d636, 331a (S01) | 0, 0 | 12.58·8.27, 7.44·7.68 |

- 분석 DB 분리 후 동시 분석 작업으로 504 미발생. EXP-0008 2회차 원인 미상 504의 원인은 계속 미확정(당시 공유 DB, 이번 표본 2회씩)

## 한계와 위협 요인

- 실행 6회, Incident 61건은 실행 내 상관(독립 표본 아님)
- 원인 변경 종류 1종(풀 크기). 다른 종류의 원인 변경·여러 원인 동시 변경 미측정
- b1의 같은 서비스 구분 근거가 키 명명과 지표 이름의 단어 일치에 의존
- 변경 기록 원천: Floci SSM 이력은 최근 5개 버전만 보관 → 실행 변경 로그와 병합

## 원시 데이터

- 실행: `experiments/runs/r-20261128-{e928,2798,5115,bf48,b4d7,4107}/` (`changes.jsonl`, `resources.jsonl`, `traces.jsonl.gz`), 정답 `evaluation/ground-truth/`
- 배치 기록: `run_batch.sh -n 3`, SEED_BASE=100

## 재현 명령

```bash
SEED_BASE=100 experiments/tools/run_batch.sh -n 3 evaluation/scenarios/S10-config-change.toml evaluation/scenarios/S10-config-change-pool3.toml
make intel ARGS="ingest --runs-dir experiments/runs --run-id <run_id…>"
make intel ARGS="collect-evidence --runs-dir experiments/runs --run-id <run_id…>"
make intel ARGS="classify --method a7 --reset"
make intel ARGS="collect-changes --runs-dir experiments/runs --run-id <run_id…> --ssm-endpoint-url http://127.0.0.1:4566"
make intel ARGS="rank-changes --method b1 --out /tmp/b1.jsonl"
make eval-changes RANKINGS=/tmp/b1.jsonl SPLIT=eval
```
