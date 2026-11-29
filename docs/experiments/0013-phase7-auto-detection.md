# EXP-0013: Phase 7 — 감지·분류 자동화 (상시 감시자 → 알림 큐 → 실시간 근거 → Incident → 사람 호출 정책)

- 날짜: 2026-11-29
- Phase / 작업: P7-01·P7-02 구현, P7-03 측정 1차 (이슈 #133)
- 코드 버전: `781ecc5` (`feat/phase7-auto-detection`)
- 관련 ADR: ADR-0015 (AX 운영 자동화 방향). 새 기술·의존성 0건 (Prometheus HTTP API는 표준 라이브러리 `urllib`)

## 질문

- 사람 명령 0건으로 장애 감지 → Incident 생성 가능 여부와 MTTD
- 무장애 구간 오탐, 장애 미탐 수
- 사람 호출 정책(새 원인·판단 보류만 호출, 반복 원인 자동 종료)의 호출 수

## 조건

| 항목 | 값 |
| --- | --- |
| 시험 순서 | 감시자·Worker 기동 → 무장애 부하 120 s(1 RPS, seed 7) → S03 실행 1회(단계 20 s × 5, 1 RPS) → 종료 대기 60 s → 정지·결과 저장 |
| 장애 | S03 `db.connection-hold` 10개 (usage-service 풀 최대 10 전체), 주입 15:21:34.573Z · 해제 15:22:14.500Z (정답 파일 기준) |
| 감시자 | `monitor watch` 기본값: 평가 간격 15 s(scrape 간격), 집계 구간 60 s, 평가 지연 5 s, 기준 = 이상 아닌 최근 20 표본 중앙값(warmup 4), 연속 2 표본 이상 = 알림, 신호 5종 전부 |
| Worker | `monitor work` 1개, lease 60 s, trace = Collector 출력 `traces.jsonl` 증분 읽기, onset 30 s 전부터 |
| 저장 | 시험 전용 스키마 `p7_s03_1` (이전 Incident·원인 서명 0건에서 시작) |
| 귀속 규칙 (평가기) | Incident 그룹 최초 onset ∈ [주입, 해제 + 60 s] → 장애 귀속, 그 밖 = 오탐 집계 |
| 환경 | 호스트 macOS arm64 11코어·18 GiB, Docker 29.5.2 (8 vCPU·12.6 GiB), Ollama 기동(qwen2.5, 호스트), 다른 Compose 스택 동시 실행(메모리 부족 상태). 실행 전후 usage-service OOMKilled 미발생(StartedAt 15:16:23Z 동일) |
| 반복 | 1회 (장애 주입 1회) |

## 결과

| 지표 | 값 |
| --- | --- |
| 미탐 수 | 0 / 1 |
| MTTD (주입 → 첫 Incident) | 46.8 s |
| 주입 → 첫 알림 전송 | 45.5 s (onset 15:22:00 = 주입 후 25.4 s, 연속 2번째 표본 +15 s, 평가 지연 +5 s) |
| 알림 → Incident (근거 수집·a7 판정) | 약 1.3 s |
| 오탐 수 (무장애 구간 Incident) | 0 |
| 알림 / Incident | 10 / 10 (신호·서비스별 그룹 10개) |
| Incident 원인 후보 | usage-service 9건 (`POST /v1/quota-reservations` timeout 6·http_500 3), llm-provider latency 1건. 근거 종류 전부 TRACE |
| 사람 호출 (PAGE) | 3 (전부 NEW_SIGNATURE: usage-service timeout, usage-service http_500, llm-provider latency) |
| 자동 종료 (AUTO_CLOSE) | 7 |
| 사람 명령 (감시자·Worker 기동 후) | 0 |
| 수동 절차 사람 명령 (실행당, ROADMAP 기준선 정의) | 3 (`ingest`·`collect-evidence`·`classify`, 실행 종료 후 run_id 지정 필요) |

감지 신호 (값 / 기준 / 임계):

| 신호 | 서비스 | onset | 값 | 기준 | 임계 |
| --- | --- | --- | --- | --- | --- |
| POOL_PENDING | usage-service | 15:22:00 | 32 | 0 | 1 |
| TIMEOUT | chat-api · agent-orchestrator | 15:22:00 | 40 · 36 | 0 | 1 |
| ERROR_RATIO | chat-api · agent-orchestrator | 15:22:00 | 0.70 · 0.63 | 0 | 0.2 |
| LATENCY_P95 | chat-api · agent-orchestrator | 15:22:00 | 9.23 s · 2.81 s | 0.90 s · 0.81 s | 1.79 s · 1.63 s |
| POOL_TIMEOUT | usage-service | 15:22:30 | 18.6 | 0 | 1 |
| LATENCY_P95 | usage-service · llm-gateway | 15:22:30 | 28.6 s · 4.16 s | 0.04 s · 0.65 s | 0.54 s · 1.29 s |

## 해석

- 사람 명령 0건으로 감지 → 알림 큐 → 실시간 trace 근거 → a7 판정 → Incident → 호출 결정까지 진행. 수동 절차는 실행 종료 후 사람이 run_id를 지정해야 시작 → 수동 MTTD는 사람 반응 시간에 종속(미측정)
- MTTD 46.8 s 중 약 25 s = 지표 노출 지연(15 s scrape + 60 s 구간 집계의 첫 이상 평가 시각), 15 s = 지속 조건(연속 2 표본). 단축 후보: 평가 간격·scrape 간격 축소, 지속 조건 1 표본(오탐 증가 측정 필요)
- 사람 호출 3건 중 2건은 같은 서비스·연산(`usage-service POST /v1/quota-reservations`)의 오류 유형 차이(timeout·http_500). 원인 서명에서 오류 유형 제외 시 2건(같은 데이터 사후 계산, 정책 변경은 별도 측정 후 결정)
- llm-provider latency 1건 = 해제 직후 대기 요청 일괄 처리로 LLM 지연 증가(2차 증상)를 원인으로 판정. 지연(LATENCY) 근거는 "관련 오류" 한정이 없어 정상 LLM 호출이 가장 느린 trace로 선택 → 지연 계열 근거 규칙 한계
- 신호·서비스별 그룹(10개) → 같은 장애가 Incident 10건. 반복 서명 자동 종료로 호출은 3건까지 축소. 장애 단위 Incident 묶기(서비스 횡단 시간 상관)는 미구현

## 한계와 위협 요인

- 반복 1회, 장애 1종(S03). S06·S10 미실행 (장애 주입 1회 제한). 다른 장애 유형의 MTTD·근거 정확도 미측정
- 오탐 관찰 구간 짧음: 무장애 부하 120 s + S03 baseline 20 s. 지연·오류율 신호는 warmup 4 표본(60 s) 후부터 판정 → 실제 오탐 판정 가능 구간 약 80 s. 장시간 무장애 오탐률 미측정
- 임계 상수(오류율 +0.2, p95 2배·+0.5 s, 증가량 +1)는 가정값. 민감도 미측정
- 이전 부하 상태 영향: 감시자 시작 시 기준 학습 구간(300 s)에 부하 없음 → 지연·오류율 기준은 무장애 부하 구간 표본으로만 형성
- 기준 학습 중 장애가 있으면 기준 오염 (중앙값으로 일부 완화). 지속 수준 변화(새 정상)는 기준에 미흡수 → 이상 상태 유지(재알림 없음)
- 단일 호스트 메모리 부족 상태 (OOMKilled 미발생 확인, 지연 값에 경합 영향 가능)
- Ollama 미가동 상태에서는 모든 요청이 약 28 s 후 504 (사전 점검, 이 시험 조건 아님): 지연·timeout 신호가 부하 시작마다 발화 → Ollama 미가동 시 측정 가능 신호는 커넥션 풀 계열뿐

## 원시 데이터

- 결과: `experiments/runs/p7/s03-1.json` (git 제외), 감시자·Worker 로그 `experiments/runs/p7/s03-1-logs/{watch,work}.log`, 사람 호출 `pages.jsonl`, 감지·Incident·분류 결정 내보내기 `export.json`, 부하·장애 실행 출력 `no-fault-load.log`·`fault-1.log`
- 실행: 무장애 부하 `experiments/runs/r-20261129-cfb3`, S03 `experiments/runs/r-20261129-1b8a` + 정답 `evaluation/ground-truth/r-20261129-1b8a.json` (평가기 측만 읽음, git 제외)
- DB 스키마: `p7_s03_1` (intelligence-db, `automation_decision` 감사 기록 포함)
- 시험: `intelligence/tests/test_monitoring.py`(감지 규칙 합성 시계열·멱등 키·그룹 키·실시간 근거·호출 정책), `intelligence/tests/integration/test_postgres_monitoring.py`(V0011 감사 기록·감지 → Incident → 호출 정책)

## 재현 명령

```bash
# 선행: 대상 시스템(make up)·Ollama(make llm-up) 기동, intelligence-db(localhost:5433). 주 작업 사본 Collector 출력 경로 지정
uv run --project intelligence python experiments/tools/detection_trial.py --name s03-1 \
    --scenario evaluation/scenarios/S03-db-connection-pool-exhaustion.toml --phase-seconds 20 --rps 1 \
    --no-fault-seconds 120 --cooldown-seconds 60 \
    --traces-dir /Users/mz01-juwannam/Documents/AIOps/infra/otel/output --out experiments/runs/p7/s03-1.json
cd intelligence && uv run pytest tests/test_monitoring.py && uv run pytest -m integration tests/integration/test_postgres_monitoring.py
```
