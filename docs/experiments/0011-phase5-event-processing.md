# EXP-0011: Phase 5 — 알림 폭증 처리 (E1 동기 분석 vs E2 PostgreSQL 큐)

- 날짜: 2026-11-29
- Phase / 작업: P5-01~P5-05 (이슈 #126)
- 코드 버전: `f83c72b` 기반 `feat/phase5-event-processing` (측정 코드 = 이 보고서와 같은 커밋)
- 관련 ADR: ADR-0013 (분석 DB·마이그레이션). Kafka·Redis ADR 미작성 (상향 근거 미충족, 아래 해석)

## 질문

- 알림 폭증(초당 50~2,000건, 재전송 30%)에서 E1 동기 분석 대비 E2 PostgreSQL 큐의 유실·중복 분석·처리 지연 차이
- Worker 강제 종료·DB 저장 실패에서 E2의 유실 0·중복 기록 0 유지 여부
- Kafka·Redis 상향 필요 여부 (PROJECT.md §12.2: DB 큐 대비 운영상 이점, DB 부하·응답 시간 병목)

## 조건

| 항목 | 값 |
| --- | --- |
| 알림 원본 | 분석 DB `public` 스키마(30 run, 오류 Event 6,556건) 중 시작 순 첫 5 run(`r-20261127-568c`, `9269`, `bebe`, `c360`, `85f6`)의 오류 Event 2,186건과 Event 근거(`collect-evidence` 결과) |
| 재생 (P5-01) | 발생 시각 순 + 50칸 위치 지터(뒤섞임), 고유 알림 30%(656건)를 200칸 안 뒤에 1회 재전송 → 전송 2,842건. 고정 간격 open loop, seed 42 |
| 멱등 키·그룹 키 | `<run_id>/<source>`, a2 지문 해시 + 발생 시각 5분 고정 창 → 24그룹(구성원 4~133건, 평균 91건). 정답 미사용 |
| 분석 단위 | 그룹 구성원·근거 조회 → a7-v2 그룹 원인 후보 → 구성원별 a7 지문·판정 → 분석·Incident·판정 저장 (한 트랜잭션, LLM 미사용) |
| 수신 서버 모형 | 처리 프로세스 N개(요청 1건씩 동기 처리) + 대기열 64, 초과 = 즉시 거절(503). 발신 timeout 2 s, 거절·timeout·429·오류는 지수 지연(0.1 s × 2^k, 상한 2 s, 절반 지터) 재시도 최대 6회(Backpressure 시나리오 12회), 상한 도달 = 발신 포기 |
| E1 | 처리 프로세스 8개, 요청 안에서 알림 저장 + 분석 (멱등 키 미사용: 재전송도 분석) |
| E2 | 수신 프로세스 4개 + Worker 프로세스 4개(합계 8). 수신 = 적체 확인 + 알림 INSERT `ON CONFLICT DO NOTHING` + 그룹 작업 UPSERT. Worker = `FOR UPDATE SKIP LOCKED` 획득, lease 5 s, 시도 상한 3, 첫 분석 대기(group_wait) 0.5 s, 적체 상한 2,000, 획득 실패 시 0.05 s 대기 |
| 장애 (P5-04) | 강제 종료: w1의 3번째 분석 커밋 직전 `os._exit(137)`, lease 3 s. DB 저장 실패: (그룹·분석 종류·시도) 해시 30%를 커밋 전 `statement_timeout`(QueryCanceled)으로 실패 → 시도 상한 3 → DLQ → `alerts reprocess-dlq` + 정상 Worker 1개 |
| 환경 | 호스트 macOS arm64 11코어(발신·서버·Worker), Docker Desktop 8 vCPU·12.6 GiB, PostgreSQL 17.12(`intelligence-db`), 시나리오별 새 스키마 `p5_<이름>`, 반복 1회 |
| DB 측정 | docker stats CPU%(100% = vCPU 1개, 약 1 s 간격), `pg_stat_database` commit 증가율, `pg_stat_activity` Lock 대기 수, `SELECT 1` 왕복(0.5 s 간격) |
| 지표 정의 | 유실 = 고유 알림 중 판정 미저장 수. 중복 분석 = 그룹별 전체 분석(FULL) 수 - 1의 합. 처리 지연 = 최초 전송 → 판정 시각. 응답 = 최초 전송 → 수용 응답(재시도 포함) |

## 결과

### E1 vs E2 (재전송 30%)

| 방식 / 속도(건/s) | 유실 | 발신 포기 | 전체 분석 | 중복 분석 | 같은 알림 재분석 | 처리 지연 p50 / p95 (ms) | 응답 p95 (ms) | 서버 대기 최대 | 미판정 최대 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| E1 / 50 | 0 | 0 | 2,842 | 2,818 | 656 | 8.6 / 20.5 | 27.5 | 3 | 1 |
| E1 / 200 | 0 | 0 | 2,842 | 2,818 | 656 | 7.2 / 52.8 | 70.2 | 16 | 7 |
| E1 / 500 | **120** | 205 | 2,637 | 2,613 | 571 | 211.9 / 2,516.7 | 2,627.3 | 72 (상한) | 7 |
| E1 / 1,000 | **390** | 661 | 2,181 | 2,157 | 385 | 247.8 / 2,776.6 | 2,825.8 | 72 (상한) | 8 |
| E2 / 50 | 0 | 0 | 24 (+ATTACH 542) | **0** | 0 | 332.7 / 533.7 | 6.0 | 1 | 21 |
| E2 / 200 | 0 | 0 | 24 (+ATTACH 193) | **0** | 0 | 293.4 / 524.3 | 12.6 | 12 | 71 |
| E2 / 500 | 0 | 0 | 24 (+ATTACH 146) | **0** | 0 | 297.6 / 515.4 | 9.5 | 7 | 163 |
| E2 / 1,000 | 0 | 0 | 24 (+ATTACH 108) | **0** | 0 | 294.7 / 529.5 | 32.2 | 24 | 288 |
| E2 / 2,000 (수신 8) | 0 | 0 | 24 (+ATTACH 7) | **0** | 0 | 359.9 / 554.6 | 35.3 | 39 | 712 |

- 고유 알림 2,186건, 그룹 24개. E2 그룹당 전체 분석 1회(24/24), 판정 2,186건 = 고유 알림 수(중복 판정 0)
- E1 500·1,000건/s: 대기열 초과 거절(503) 시도 5,119·8,539회, 발신 timeout 0회(대기열 상한이 먼저 거절). 같은 알림 재분석 = 재전송 알림 전부(멱등 키 미사용)
- E2 2,000건/s: 거절(503) 22회 → 재시도로 전부 수용
- ATTACH = 분석 완료 그룹의 후속 알림 반영(새 알림만 판정 저장, 전체 분석 아님). 발신 지연(예정 → 실제 전송) p95 ≤ 7.0 ms

### DB 부하

| 시나리오 | DB CPU 평균 / 최대 % (표본) | commit TPS 전체 평균 / 구간 최대 | Lock 대기 최대 | SELECT 1 p50 / p95 (ms) | 작업 획득 p95 (ms) | 분석 시간 p50 / p95 (ms) |
| --- | --- | --- | --- | --- | --- | --- |
| E1 / 50 | 17.6 / 35.0 (113) | 110 / 275 | 0 | 0.75 / 2.64 | — | 7.7 / 19.2 |
| E1 / 200 | 50.7 / 88.0 (28) | 414 / 843 | 0 | 0.83 / 4.89 | — | 6.7 / 27.1 |
| E1 / 500 | 113.7 / 145.4 (16) | 654 / 1,715 | 0 | 1.63 / 6.50 | — | 13.6 / 31.0 |
| E1 / 1,000 | 112.2 / 147.4 (11) | 786 / 1,952 | 0 | 1.32 / 5.29 | — | 12.2 / 25.4 |
| E2 / 50 | 8.9 / 37.1 (114) | 177 / 362 | 0 | 0.63 / 1.27 | 1.84 | 8.0 / 16.0 |
| E2 / 200 | 19.3 / 80.1 (29) | 340 / 689 | 0 | 0.61 / 6.04 | 3.35 | 8.4 / 36.0 |
| E2 / 500 | 28.8 / 63.7 (12) | 682 / 1,359 | 0 | 0.64 / 1.91 | 3.33 | 11.2 / 20.2 |
| E2 / 1,000 | 42.5 / 74.2 (6) | 1,220 / 2,347 | 1 | 0.83 / 1.62 | 3.20 | 14.0 / 22.5 |
| E2 / 2,000 | 30.3 / 89.7 (3) | 1,045 / 2,093 | 1 | 1.11 / 1.20 | 4.09 | 22.3 / 30.5 |

- 작업 획득 p95 = Worker 4개 중 최댓값. 획득 실패(폴링) 횟수: 50건/s 3,958회(57 s, 약 69회/s), 200건/s 995회, 1,000건/s 203회
- 분석 시간 = 구성원·근거 조회 + 판정 (저장 제외). 측정 단위: E1 알림 1건, E2 FULL·ATTACH 1회

### 장애 상황 (E2, 200건/s)

| 시나리오 | 주입 | 복구·처리 | 유실 | 중복 분석·판정 | 처리 지연 p95 / 최대 (ms) |
| --- | --- | --- | --- | --- | --- |
| 강제 종료 | w1 1.2 s에 exit 137 (ATTACH 1차 시도 커밋 직전) | lease 3 s 만료 → w2 재획득(attempt 2, `recovered` 1) → 종료 3.0 s 후 완료 | 0 | 0 / 0 | 542.8 / 3,023.2 |
| DB 저장 실패 | 47회 (w1 12, w2 9, w3 14, w4 12) | 재시도 45회, DEAD 2건(DLQ, 미판정 알림 91건) → `reprocess-dlq` 2건 → 정상 Worker 0.3 s 안 완료 | 0 (재처리 전 91) | 0 / 0 | 1,055.1 / 15,166.5 |
| Backpressure | 1,000건/s, Worker 1, 적체 상한 100, 발신 재시도 12회 | 거절(429) 12,115회·대기열 초과(503) 1,010회 시도 → 전부 수용 | 0 | 0 / 0 | 7,186.1 / 9,400.5 |

- 실패·종료 시도의 잔존 기록 0: Worker별 저장된 분석 행 = 완료 보고 수 (강제 종료: w2 90/90, w3 76/76, w4 76/76. DB 저장 실패: w1 53/53, w2 59/59, w3 52/52, w4 59/59, 재처리 Worker 2/2)
- Backpressure 최대 미판정 230건(상한 100 초과): 적체 값 0.1 s 재사용과 동시 수신 중 요청 몫. 응답 p95 7,120 ms

### 첫 분석 대기(group_wait) 비교 (E2, 200건/s)

| group_wait | ATTACH 반영 | 처리 지연 p50 / p95 (ms) | 미판정 최대 | DB CPU 평균 % |
| --- | --- | --- | --- | --- |
| 0.5 s | 193 | 293.4 / 524.3 | 71 | 19.3 |
| 2 s | 58 | 1,164.7 / 1,991.2 | 308 | 12.0 |

## 해석

- 유실: E1은 500건/s부터 유실(120건, 1,000건/s 390건). 요청 안 분석으로 처리 프로세스 8개가 포화(대기 72 = 상한) → 거절·재시도 상한 도달. E2는 50~2,000건/s 전부 유실 0. 수신이 분석과 분리되어 수신 응답 p95 6~35 ms 유지
- 중복 분석: E1은 알림 수만큼 분석(2,842회, 중복 2,818회, 재전송 656건 재분석). E2는 그룹당 전체 분석 1회(중복 0), 판정 중복 0 → Phase 5 완료 조건(유실 0, 그룹당 분석 1회, Worker 강제 종료 복구) 충족
- 처리 지연: 저부하(50~200건/s)에서는 E1 우위(p95 20~53 ms vs E2 520~530 ms). E2 지연 하한 = group_wait 0.5 s(묶음 대기). 폭증(500건/s 이상)에서 E1 p95 2.5~2.8 s + 유실, E2 p95 0.52~0.55 s 유지 → 폭증 구간 p95 약 80% 감소. group_wait 2 s는 ATTACH 반영 193 → 58회, 대신 p95 524 → 1,991 ms
- 분석 비용 환산 (가정: 분석 1회 = Agent 실행 20 s, PROJECT.md §10.4, ATTACH는 Agent 재실행 없음): 200건/s 기준 E1 2,842회 × 20 s = 56,840 s, E2 24회 × 20 s = 480 s → 99.2% 감소. 실제 Agent 분석이면 E1 포화 속도는 이번 측정(분석 10~14 ms) 대비 큰 폭 하락(추정)
- 장애: 강제 종료 작업은 lease 만료(3 s) 뒤 다른 Worker가 재획득해 한 번만 완료(유실·중복 0). DB 저장 실패는 트랜잭션 롤백 → 재시도, 시도 상한 초과분은 DLQ → `reprocess-dlq`로 회복(최종 유실 0). Backpressure는 거절과 발신 재시도로 유실 없이 유입 억제, 대가는 지연(p95 7.2 s)
- DB 부하: 같은 속도에서 E2 DB CPU가 E1의 절반 이하(1,000건/s 평균 42.5% vs 112.2%). E2 병목 후보는 DB가 아닌 group_wait(지연)·Worker 수(적체)·Python 수신 프로세스 수(2,000건/s 503 22회). Lock 대기 최대 1(단발), 획득 p95 ≤ 4.1 ms(장애 시나리오 7.2 ms), `SELECT 1` p95 ≤ 6.5 ms

### Kafka·Redis 상향 판단

| 기술 | 재검토 조건 (수치) | 이번 측정 | 판정 |
| --- | --- | --- | --- |
| Kafka (E3) | 같은 알림 흐름을 각자 위치로 소비하는 독립 소비자 ≥ 2 (분석·검색 색인·평가) | 소비자 1 (그룹 분석) | 미충족 |
| Kafka | DB 보존 범위 밖 알림 원문 재생 필요 | 재생 원본 = `event` 테이블 SQL 조회(이번 재생기)로 충족 | 미충족 |
| Kafka | 지속 유입 > 2,000건/s(E2 무유실 측정 상한) 또는 E2 수신 응답 p95 > 100 ms 지속 | 2,000건/s 1.4 s 폭증: 유실 0, 응답 p95 35 ms (§10.4 피크 가정 200건/s의 10배) | 미충족 |
| Kafka | 작업 획득 p95 > 50 ms 또는 Lock 대기 지속(표본 과반 ≥ 1) | 획득 p95 ≤ 7.2 ms, Lock 대기 최대 1 (단발) | 미충족 |
| Redis | DB CPU 지속 ≥ 560%(8 vCPU의 70%) 또는 `SELECT 1` p95 > 20 ms | DB CPU 최대 147%(E1 1,000건/s), E2 최대 90%. `SELECT 1` p95 ≤ 6.5 ms | 미충족 |
| Redis | 멱등 확인(`INSERT … ON CONFLICT`)이 수신 응답의 과반 + 응답 p95 > 100 ms | E2 응답 p95 6~35 ms (Python 수신 포함) | 미충족 |

- 결론: E2 PostgreSQL 큐 유지, Kafka·Redis 게이트 유지(ADR 미작성). 위 조건 중 하나라도 충족 시 E2 같은 조건 재측정 후 ADR(proposed)
- Redis Lock은 도입 시에도 정합성 근거로 미사용 (PROJECT.md §10.3): 이번 중복 차단은 전부 DB 제약(알림 PK, 그룹·지문 Incident 유일, E2 그룹 전체 분석 부분 유일 인덱스)과 조건부 UPDATE

## 한계와 위협 요인

- 반복 1회, 폭증 길이 1.4~57 s(50건/s만 57 s). 지속 부하·장시간 적체 미측정
- 단일 호스트: 발신·서버·Worker·DB 같은 기기(CPU 경합). 발신 지연 p95 ≤ 7.0 ms → 발신 측 왜곡 미미
- 분석 단위 = 결정적 a7 판정(10~20 ms), 근거는 사전 수집분 조회(수집 비용 제외). LLM Agent 분석 시간(§10.4 가정 20 s)과 큰 차이 → E1 포화 속도·E2 Worker 수 산정은 분석 시간에 따라 변동
- docker stats 약 1 s 간격: 3 s 이하 시나리오(1,000·2,000건/s) 표본 3~11개 → CPU 최대 과소 추정 가능. commit TPS 구간 값은 통계 반영 주기(약 1 s) 영향 → 전체 평균 병기
- 그룹 키 고정 창: 창 경계에서 같은 장애 분할, 창 크기 민감도 미측정. 그룹 24개로 소규모
- ATTACH 반영은 구성원 전체 판정 재계산(조회 비용 포함), Agent 재실행 없음은 가정. 앞서 부분 맥락으로 판정된 알림은 미갱신 → E1·E2 판정 분포 1건 차이(DEFERRED 0~1건)
- E1 서버 = 프로세스 풀 + 대기열 상한 모사(HTTP 미사용) → 연결 관리·HTTP timeout 동작 미포함. E1 timeout 0회(대기열 상한 거절 선행)
- E2 적체 상한은 0.1 s 재사용 값 기준 → 상한 초과(100 → 230) 허용
- 처리 지연 기준 시각 = 판정 결정 시각(커밋 직전), 커밋까지 차이 미측정(분석 시간 p95 ≤ 40 ms 범위)

## 원시 데이터

- 결과: `experiments/runs/p5-20261129/<시나리오>.json` (git 제외), 요약 `summary.jsonl`, 시나리오별 소요 `wall.txt`(합계 245 s), 오류 출력 `<시나리오>.log`
- DB 스키마: `p5_e1_r50`, `p5_e1_r200`, `p5_e1_r500`, `p5_e1_r1000`, `p5_e2_r50`, `p5_e2_r200`, `p5_e2_r500`, `p5_e2_r1000`, `p5_e2_r2000`, `p5_e2_r200_gw2000`, `p5_e2_kill`, `p5_e2_dbfail`, `p5_e2_backpressure` (intelligence-db)
- 시험: `intelligence/tests/test_alert_processing.py`(단위), `intelligence/tests/integration/test_postgres_alert_processing.py`(멱등·`SKIP LOCKED` 동시 획득·lease 복구·저장 실패 롤백·DLQ)

## 재현 명령

```bash
# 선행: intelligence-db(localhost:5433) 기동, public 스키마에 ingest·collect-evidence 완료
T="uv run --project intelligence python experiments/tools/alert_burst.py"
OUT=experiments/runs/p5-20261129
for r in 50 200 500 1000; do $T --name e1-r$r --mode sync --rate $r --server-processes 8 --out $OUT/e1-r$r.json; done
for r in 50 200 500 1000; do $T --name e2-r$r --mode queue --rate $r --server-processes 4 --workers 4 --out $OUT/e2-r$r.json; done
$T --name e2-r2000 --mode queue --rate 2000 --server-processes 8 --workers 4 --out $OUT/e2-r2000.json
$T --name e2-r200-gw2000 --mode queue --rate 200 --server-processes 4 --workers 4 --group-wait-ms 2000 --out $OUT/e2-r200-gw2000.json
$T --name e2-kill --mode queue --rate 200 --server-processes 4 --workers 4 --kill-worker-on-analysis 3 --lease-seconds 3 --out $OUT/e2-kill.json
$T --name e2-dbfail --mode queue --rate 200 --server-processes 4 --workers 4 --write-failure-rate 0.3 --max-attempts 3 --reprocess-dlq --out $OUT/e2-dbfail.json
$T --name e2-backpressure --mode queue --rate 1000 --server-processes 4 --workers 1 --backlog-limit 100 --max-send-attempts 12 --out $OUT/e2-backpressure.json
make test-integration   # 또는 cd intelligence && uv run pytest -m integration tests/integration/test_postgres_alert_processing.py
```
