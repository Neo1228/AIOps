# EXP-0113: 알림 폭증 대규모 재생 - PostgreSQL 작업 큐 한계와 브로커 도입 근거

- 날짜: 2026-12-12 (호스트 시각 기준 2026-12-11)
- Phase / 작업: Phase 17 후속 / 규모 시험(알림 폭증)
- 코드 버전: 커밋 전 작업 트리 (`experiments/tools/scale_alertstorm_*` 추가)
- 관련 ADR: ADR-0084(Kafka 트리거), ADR-0079, EXP-0011, EXP-0110

> 상태: 부분 결과. 미실행 항목은 `미측정` 표기(`## 한계와 미측정` 절).

## 질문

- 실제 도착 시간 구조(군집·일주기)와 실제 서비스 호출 의존 형태를 보존한 재생에서, PostgreSQL 작업 큐 수신(E2)의 천장과 처음 실패하는 요구는 무엇인가
- 그 부하에서 Redis Streams·Redpanda(Kafka API) 수신 버퍼가 실제로 이기는가(비용·안정성·운영 복합 기준)
- ADR-0084 재검토 트리거 중 무엇이 발화하는가

## 데이터 (R3: 내려받은 원본, 저장소 제외)

저장 위치: `~/.local/state/aiops/datasets/<이름>/`. 총 약 0.55 GB(상한 3 GB 이내).

| 데이터 | URL | 라이선스 | 크기 | sha256 | 내려받은 날 | 용도 |
| --- | --- | --- | --- | --- | --- | --- |
| Azure Functions Invocation Trace 2021 (rar) | `https://github.com/Azure/AzurePublicDataset/raw/master/data/AzureFunctionsInvocationTraceForTwoWeeksJan2021.rar` | CC-BY 4.0 (저장소 LICENSE, 문서 표기 CC-BY Attribution) | 18,444,269 B (압축 해제 txt 305,388,316 B, 1,980,951행) | rar `8bb5d1c82e89e467062b6582996232df24edfebadbaf3287a8c985ca178ba92d`, txt `d56368ef194baa8d418304bd2f87cca67668ced0d117bd89ad4ef3cf836457d2` | 2026-12-11 (UTC 01:54) | 도착 시간 구조(군집·일주기). 14일 2주 호출 종료 시각 |
| Alibaba cluster-trace-microservices-v2022 `CallGraph_0.tar.gz` | `https://aliopentrace.oss-cn-beijing.aliyuncs.com/v2022MicroservicesTraces/CallGraph/CallGraph_0.tar.gz` | 저장소 `alibaba/clusterdata`에 LICENSE 파일 없음(raw 404), 이용 조건 문장 미확인, 재배포 금지로 취급 | 223,061,338 B (해제 csv 1,427,792,239 B, 13,332,356행) | `df1fff9628d9e993440b2826912aa37e71d37cbddf9b9249389b2b71afbad2f9` | 2026-12-11 | 서비스 호출 의존 형태(um→dm 간선 35,811개, 서비스 13,851개) |

- 원문 주의: Azure 데이터는 문서에 "Invocation timestamps have been modified from those in the actual production trace" 명시
- Alibaba 라이선스 항목은 확인 불가를 그대로 기록: LICENSE 404, 원 저장소 README의 이용 조건 문장 0건. 이 저장소에는 데이터를 넣지 않고 파생 통계(`dataset-summary.json`)만 추적
- 후보 비교: Alibaba v2021 `MSCallGraph`·MSRTQps 합 25+19 GiB 규모(전체 시리즈 수십 GiB, 약 3 GB 상한 초과), v2022 MCRRTUpdate는 파일 URL 404(경로 변경), RCAEval·LogHub는 다른 에이전트가 사용 중이라 제외

## 데이터 가공 재현

```bash
uv run --with numpy --with pandas python experiments/tools/scale_alertstorm_dataset.py \
    --out docs/evidence/2026-12-12/alert-storm/dataset-summary.json
```

## 원본 데이터 구조 (측정값, `docs/evidence/2026-12-12/alert-storm/dataset-summary.json`)

| 항목 | 값 |
| --- | --- |
| Azure 호출 수·기간 | 1,980,951건, 13.99일, 평균 1.638건/s |
| 도착 간격 | 평균 0.611 s, 변동계수 3.46, p50 0.156 s, p99 8.16 s |
| 군집 정도(분산지수 IDC, 푸아송 = 1) | 1 s 창 6.17, 60 s 창 227.0, 600 s 창 1,656.9, 3,600 s 창 6,456.5 |
| 최대/평균 | 1 s 창 186.8배(최대 306건), 60 s 창 34.2배, 1시간 창 7.8배(최대 46,040건) |
| 호출 집중 | 상위 5개 app이 전체의 27.0·16.6·15.1·7.2·6.3 %, 1 % 초과 app 14개 |
| Alibaba 호출 그래프 | 13,332,356행, 서비스 13,851, 서비스 간(rpc·http·mq) 간선 35,811, 호출자 수 p50 1·p90 5·p99 20·최대 2,000 |

## 조건

| 항목 | 값 |
| --- | --- |
| 환경 | macOS arm64 호스트 + Colima VM(10 CPU, 약 12.6 GiB). **다른 에이전트 작업과 호스트를 공유**: 측정 시작 시 load average 25~53(코어 10개). 모든 절대값은 이 혼잡 조건의 값이며 EXP-0011(조용한 호스트, 같은 수신 코드 2,000건/s 무유실)과 직접 비교 금지 |
| 일회용 컨테이너 | `pgvector/pgvector:pg17`(`-m 1g --cpus 4`, shared_buffers 256MB, max_connections 200, 기본 fsync·synchronous_commit), `redis:7.4-alpine`(`-m 512m --cpus 2`, AOF), `redpanda v25.2.10`(`-m 1g --cpus 2`, 파티션 4, acks=all). 공유 스택(`aiops-*`)·`infra/compose.yaml` 변경 0건 |
| 수신 코드 | `incident_intelligence` 라이브러리 그대로: `QueuedIngest` → `PostgresAlertRepository.enqueue`(알림 INSERT `ON CONFLICT DO NOTHING` + 그룹 작업 UPSERT) + `Watch._emit`과 같은 Event·근거 INSERT 한 트랜잭션. 알림 수신 HTTP 경로는 저장소에 없음(`intelligence-api`는 읽기 전용, `contracts`에 수신 API 없음) → 라이브러리 호출을 수신 경로로 측정 |
| 알림 생성 | 도착 시각 = Azure 실제 호출 종료 시각(연속 구간을 목표 평균 속도로 시간 축소, 간격 비율·군집 보존), 알림이 속한 app마다 Alibaba 호출 그래프에서 근원 서비스 1개를 고르고 그 호출자(최대 12)에 호출 수 가중으로 전파, 오류 유형은 함수 색인 홀짝, 10 % 재전송(0.05~2 s 뒤). 서비스 이름은 숫자 없는 식별자(`ms-<문자>`)로 변환 |
| 정답 정의 | 합성: 정답 장애 = (app, 5분 창), 기대 그룹 = 고유 (오류 유형, 서비스, 5분 창)를 하네스가 독립 산술로 계산. 데이터의 장애 라벨 0건 |
| 분석 | 실제 `alerts work` Worker 프로세스 4개(lease 5 s), 근거 행은 수신 트랜잭션에서 합성(METRIC) |
| 도구 | `experiments/tools/scale_alertstorm_{dataset,run,pgbench,consumers,summarize}`, `scale_alertstorm_matrix.sh`, `scale_alertstorm_pgbench.sh` |

## 측정 1: PostgreSQL 수신 자체 한계 (pgbench, 컨테이너 내부 unix socket)

Python 하네스는 이 호스트에서 클라이언트 쪽이 먼저 포화되므로(아래 측정 2), PG 자체 한계는 컨테이너 안 `pgbench`로 같은 SQL을 열린 루프(`-R`)로 실행해 얻었다. 32 클라이언트·4 스레드·30 s. 그룹 분포 zipf(s=1.2)·120 그룹(Azure 상위 app 점유율과 유사한 쏠림). `single` = 알림 1건당 트랜잭션(현행 형태), `batch` = 100건당 트랜잭션(제안 변형, 현행 코드 아님). 표의 "제안"은 알림/s(batch는 tx/s × 100).

원시: `docs/evidence/2026-12-12/alert-storm/pgbench/`, 표는 `scale_alertstorm_summarize.py` 출력. 재현: `bash experiments/tools/scale_alertstorm_pgbench.sh docs/evidence/2026-12-12/alert-storm/pgbench 200 1000 5000 20000 0`.

| 변형 / 제안 알림/s | 달성 알림/s | 지연 평균 ms | 스케줄 지연 평균 / 최대 ms | PG CPU 최대 % (4 vCPU = 400) | 메모리 최대 MiB | Lock 대기 최대 | 일 후 job 죽은 튜플(vacuum 전) | job 테이블 크기(120~240 행) |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | --- |
| single / 200 | 196.8 | 52.6 | 21.8 / 662 | 111.8 | 127 | 10 | 1,165 | 296 KiB |
| single / 1,000 | 627.8 | 5,615 | **5,565 / 11,837** | 265.6 | 139 | 23 | 1,576 | 408 KiB |
| single / 5,000 | 811.6 | 10,142 | 10,103 / 25,211 | 308.5 | 149 | 25 | 2,969 | 536 KiB |
| single / 20,000 | 591.0 | 15,141 | 15,087 / 29,037 | 216.0 | 150 | 25 | 2,027 | 400 KiB |
| single / 무제한 | 942.7 | 33.9 | — | 377.8 | 129 | 23 | 2,780 | 560 KiB |
| batch100 / 1,000 | 969.3 | 129 | 2.6 / 45 | 121.2 | 143 | 7 | 930 | 200 KiB |
| batch100 / 5,000 | 2,033 | 9,522 | 8,035 / 17,325 | 159.7 | 183 | 31 | 0(autovacuum 정리) | **3,384 KiB** |
| batch100 / 20,000 | 2,069 | 11,699 | 10,243 / 25,824 | 165.3 | 197 | 31 | 26,404 | **3,608 KiB** |
| batch100 / 무제한 | 960.5 | 3,233 | — | 143.9 | 195 | 31 | 15,924 | 1,776 KiB |

- 처음 실패하는 요구: **수신 지연**. single은 제안 200/s에서 스케줄 지연 평균 22 ms로 통과, 1,000/s에서 달성 628/s·스케줄 지연 평균 5.6 s로 실패. 천장은 약 0.6~0.95k 알림/s(단일 트랜잭션, 이 혼잡 호스트). 유실·실패 트랜잭션 0, 교착 0, 롤백 0(전 실행)
- single 무제한의 CPU 최대 377.8 %(4 vCPU의 94 %)로 **CPU 포화**. batch는 CPU 120~165 %로 포화 전에 **그룹 작업 행 잠금**에 걸림: 31 클라이언트 대기, 무제한에서 오히려 처리량 하락(960/s < 제한 있음 2,069/s). 같은 120개 job 행을 32 트랜잭션이 정렬 순서로 갱신하는 직렬화(핫 행). 클라이언트 수 축소(예 4)는 미측정
- 비대: batch 5,000·20,000에서 job 테이블 120 행이 vacuum 전 3.4~3.6 MiB(live 데이터는 수십 KiB), 죽은 튜플 최대 26,404, HOT 갱신 비율 batch 62~70 %(single 98 %). 수동 `VACUUM`(alert_group_job) 1.0~6.2 s 소요, 이후 죽은 튜플 0. 파일 크기는 vacuum 뒤에도 유지(`VACUUM FULL`·재생성 미측정)
- WAL: single 무제한 63.3 MB/28,296건 = 2.24 KB/알림, batch 5,000 161.9 MB/64,700건 = 2.50 KB/알림
- p99 드리프트: 30 s 시험이라 장시간 드리프트는 미측정. 과부하 구간의 진행 보고에서 지연이 단조 증가(single/5,000: 14.6 s → 18.0 s → 23.4 s, `pgbench-single-r5000.pgbench`)

## 측정 2: Incident Intelligence 수신·분석 전체 경로 (Python 하네스)

원시: `docs/evidence/2026-12-12/alert-storm/pg1-r{200,1000,5000}.json`. 재현: `bash experiments/tools/scale_alertstorm_matrix.sh ladder`. `pg1-r20000`은 PG 준비 확인 경쟁으로 시작 실패(`pg1-r20000.log`), 하네스 수정 뒤 미재실행.

| 실행 | 제안 /s | 수용 알림 | 달성 /s | e2e p50 / p95 / p99 s | 판정 저장/저장 | 유실 | 그룹/기대 | 정답 장애 | 중복 FULL 분석 | 판정 지연 p95 / p99 s | 획득 p95 ms | PG CPU 평균 / 최대 % | PG 메모리 MiB |
| --- | ---: | ---: | ---: | --- | --- | ---: | --- | ---: | ---: | --- | ---: | --- | ---: |
| pg1-r200 | 200 | 2,069 | 17.0 | 60.8 / 109.2 / 110.1 | 2,069/2,069 | 0 | 80/80 | 18 | 0 | 6.2 / 10.6 | 351.6 | 10.8 / 22.0 | 89.6 |
| pg1-r1000 | 1,000 | 1,695 | 18.7 | 44.3 / 83.2 / 86.7 | 1,695/1,695 | 0 | 113/113 | 26 | 0 | 4.3 / 7.7 | 302.5 | 15.2 / 46.2 | 88.4 |
| pg1-r5000 | 5,000 | 1,276 | 21.0 | 34.8 / 55.0 / 60.0 | 1,276/1,276 | 0 | 70/70 | 15 | 0 | 28.2 / 50.8 | 471.6 | 14.6 / 29.1 | 88.5 |

- **해석 주의**: 제안 속도와 무관하게 17~21 알림/s만 수용. PG CPU 평균 11~15 %·메모리 90 MiB로 PG는 한가함 → 이 수치는 PG 한계가 아니라 **혼잡 호스트의 클라이언트·포트 포워딩 한계**(단일 연결 `SELECT 1` 왕복 약 11 ms, 최소 INSERT 트랜잭션 약 55/s, 탐침 값은 전용 보정 필드 도입 전 임시 측정이라 원시 파일 없음). 수신 천장은 측정 1이 근거
- 정확성(유효): 유실 0, 그룹 수 = 독립 산술 기대값(3/3 일치), 그룹당 전체 분석(FULL) 1회, 판정 중복 0, 10 % 재전송 중복 키 전부 `DUPLICATE`
- 그룹화 충실도: 알림 Incident가 정답 장애(app, 5분 창)의 4.3~4.7배(80 대 18, 113 대 26, 70 대 15) — 수신 그룹화는 서비스 지문 단위라 서비스 간 전파 장애를 하나로 묶는 기능 부재(상관은 이후 triage 단계). 정답은 합성 정의
- a2 정규화 한계 발견: 이름 첫 자리 이후 숫자를 `<num>`으로 치환해 `MS_58845`·`MS_51234`가 같은 지문(`MS_5<num>`)이 됨 → 서비스명이 숫자만 다른 환경에서 서로 다른 서비스 알림이 한 그룹으로 합쳐짐(첫 실행 18그룹 대 기대 41, 이후 이름을 문자로 바꿔 해결). 해당 규칙 변경은 이 EXP 범위 밖

## 측정 3: 수신 버퍼 후보 (Redis Streams·Redpanda) — 같은 재생, 일회용 컨테이너

수신 프로세스가 브로커에 쓰고(Redpanda: 비동기 `produce` + `acks=all`, Redis: 알림당 `XADD`), 소비자 2개가 500건 단위 마이크로배치로 PG에 적재(`ingest_batch`)한 뒤 확인(커밋·`XACK`). 그 뒤는 같은 `alerts work` Worker 4개. 제안 1,000건/s·30 s(재전송 10 % 포함 33,052건 전송).

| 실행 | 달성 /s | 수신 e2e p50 / p95 / p99 s | 판정 저장/고유 | 유실 | 그룹/기대 | 판정 지연 p95 / p99 s | 배수 s | PG CPU 평균/최대 %, 메모리 | 브로커 CPU 평균/최대 %, 메모리 MiB |
| --- | ---: | --- | --- | ---: | --- | --- | ---: | --- | --- |
| kafka-r1000 (Redpanda) | 1,026 | 1.15 / 8.51 / 15.68 | 30,000/30,000 | 0 | 243/243 | 15.4 / 17.5 | 5.3 | 36.0 / 141.6, 124 MiB | 10.6 / 28.9, 164.5 |
| redis-r1000 (Streams) | 638 | 9.72 / 17.91 / 21.13 | 30,000/30,000 | 0 | 243/243 | 6.7 / 11.6 | 1.2 | 38.4 / 118.1, 107 MiB | 5.2 / 15.5, 7.0 |

- 같은 클라이언트(호스트 Python 프로세스 12개)가 PG 직접 수신에서는 17~21/s였으나(측정 2) 브로커 앞에서는 638~1,026/s. 차이는 브로커 쪽 비동기 배치 쓰기와 수신 호출당 서비스 시간(Redis p50 5.95 ms)이며 **클라이언트 모드가 다르므로**(Redpanda 비동기 배치, Redis 알림당 동기 호출) 두 브로커의 우열은 이 표로 판정 불가
- 수신 천장은 두 브로커 모두 **클라이언트 한계로 미도달**(Redpanda 달성 1,026/s는 제안 1,000/s + 재전송, 브로커 CPU 최대 28.9 %). EXP-0110의 같은 Redpanda·Kafka 도구 값(JVM 109,517 rec/s Kafka)은 상한 참고일 뿐 이 재생의 측정값 아님
- 브로커가 PG의 한계를 올리지 못함: 소비자 → PG 적재가 `batch100`과 같은 SQL이므로 종단 천장은 PG batch의 약 2.0~2.1k/s(측정 1, 핫 행 잠금). 브로커의 이득은 **수신 지연의 분리**(제안 1,000/s에서 single PG 수신은 스케줄 지연 5.6 s인 반면 Redpanda는 1,026/s 수용, 적체는 소비자 쪽에서 5.3 s 안에 배수)
- 정확성: 유실 0, 중복 판정 0, 그룹 일치, 중복 FULL 분석 0(두 브로커)

### 안정성: 강제 종료와 복구 (SIGKILL → 재기동)

| 실행 | 종료 대상 | 종료·재기동(초) | 유실 | 중복 판정 | 중복 FULL 분석 | 적체 최대 | 판정 지연 p95 / p99 s | 회복 |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- | --- |
| pg1-killworker (제안 200/s, 달성 18.6/s) | Worker w1(분석 중) | 15.0 / 27.2 | 0 | 0 | 0 | 60 | 5.0 / 8.4 | lease 5 s 뒤 다른 Worker 인수, 최종 판정 1,679/1,679 |
| kafka-killconsumer (제안 200/s, 달성 208/s) | 소비자 c0(적재 중) | 15.0 / 24.4 | 0 | 0 | 0 | 1,980 | 9.5 / 10.4 | 파티션 재배정 뒤 적체 정점(재기동 후 약 5 s), 31.8 s에 0, 소비 9,881 = 수용 9,881 |
| 소비자 재분배 시험(통제된 경계 종료, 30,000건) | Kafka: r2 강제 종료 후 r3 합류·r2b 재기동 | — | 0 | 0 | — | — | 최대 정지(소비자별 최대 간격) 4.25 s | 중복 0·누락 0 |
| 같은 시험(Redis) | r2 강제 종료, `XAUTOCLAIM`(유휴 3 s) | — | 0 | 0 | — | — | 0.84 s | 중복 0·누락 0 |

- 재분배 시험의 종료는 배치 커밋 직후라서 **배치 중간 종료의 중복 재전달은 이 시험의 검증 범위 밖**(미측정). 미확인 배치 재전달이 있더라도 PG `ON CONFLICT DO NOTHING`과 알림 멱등 키가 흡수하는 구조는 `kafka-killconsumer`의 중복 판정 0이 지지하나, 종료 시점의 배치 중간 여부는 미기록
- Redis 소비자 강제 종료 수신 실행(`redis-killconsumer`)은 시간 부족으로 미실행

### 독립 소비자·재생·재분배 (도입 서류 시나리오, 이벤트 150 B, 1,000,000건)

같은 이벤트 100만 건을 PG 보존 테이블(소비자별 커서), Redis Streams, Redpanda에 적재하고 분석·색인·평가 3개가 각자 전부 읽는 경우와 새 알고리즘의 처음부터 재생을 측정. 소비 측 작업은 JSON 파싱 + 그룹 키 집계(Python). 원시: `consumers-1m-{pg,redis,kafka}.json`. 재현: `uv run --project intelligence --with redis --with confluent-kafka python experiments/tools/scale_alertstorm_consumers.py run --backend <pg|redis|kafka> --events 1000000 --skip-rebalance --out ...`.

| 항목 | PG (4 vCPU) | Redis Streams (2 vCPU) | Redpanda (2 vCPU) |
| --- | --- | --- | --- |
| 적재 100만 건 (배치) | 25.7 s (38.9k/s) | 36.0 s (27.8k/s, 파이프라인) | **4.8 s (208k/s)** |
| 소비자 1개 전부 읽기 | 17.0 s | 45.8 s | 32.8 s (노이즈, 3개 동시 20.2 s보다 느림) |
| 독립 소비자 3개 동시, 각자 완료 | **46.5~46.6 s (1개 대비 2.7배)** | 72.3~73.4 s (1.6배) | 20.2~20.6 s (**단독 대비 증가 없음**) |
| 새 알고리즘 처음부터 재생 | **8.7 s** | 55.9 s | 12.2 s |
| 점유 메모리(컨테이너, 읽기 후) | 203.6 MiB | 126.8 MiB | 214.0 MiB |
| 저장 크기 | 테이블 157 MB(157 B/행) | 메모리 상주(AOF 포함 미측정) | 디스크 184.6 MB(사전 할당 포함, 150k·1M 동일값이라 증가율 정보 없음) |

- 구조적으로 브로커가 이기는 구간은 하나: **전체 이력을 읽는 독립 소비자가 3개 이상 동시**일 때 PG는 4 vCPU를 나눠 쓰며 선형 이상으로 느려지고(2.7배) Redpanda는 단독과 동일. 재생(처음부터 1개 소비자)은 PG 보존 테이블이 가장 빠름(8.7 s, 커서 `id >`), 재생 요구 단독의 브로커 근거는 약한 수준
- 호스트 노이즈가 커서(단독 32.8 s > 3개 동시 20.2 s) 단독 대 동시 비율은 정성적으로만 사용. 반복 1회, 신뢰구간 미산출

## 도입 서류 (기술별)

원칙: 각 기술이 이기는 가장 강한 현실 시나리오를 먼저 두고 측정한 뒤, 이기지 못하면 손익분기 조건을 적는다. 편향 방지를 위해 이기는 구간과 지는 구간을 모두 표기.

### Redpanda·Kafka (브로커 로그)

| 항목 | 내용 |
| --- | --- |
| 1 구조적으로 필요한 시나리오 | 같은 알림 이력을 분석·색인·평가가 각자 소비(독립 소비자 3개 이상), 새 분석 알고리즘의 이력 재생(PROJECT.md §10.2), 서비스 키 단위 순서, 보존 적체, 소비자 확장 |
| 2 구축·측정 | 위 3개 독립 소비자·재생·재분배(Redpanda 단일 노드). 이긴 항목: 적재 208k/s(PG 38.9k/s의 5.4배), 독립 소비자 3개 동시 20.2 s(PG 46.5 s). 진 항목: 처음부터 재생 12.2 s(PG 8.7 s), 컨테이너 +1·메모리 164~264 MiB, DLQ·메시지별 재전달 부재(EXP-0110) |
| 3 확장성 | 파티션 4개·소비자 그룹으로 소비자 수평 확장, 재분배 중 최대 정지 4.25 s(cooperative-sticky, 세션 6 s), 중복 0·누락 0(통제 경계). 다중 브로커·복제·리더 선출·장기 보존은 미측정 |
| 4 복합 비용·안정성·운영 | 컨테이너 +1, MSK 표준 3대 `kafka.m7g.large` 월 약 $455.33 + 저장 GB당 월 $0.10(AWS MSK 요금 페이지 예시, US East(N. Virginia), 확인일 2026-12-11, **가정**: 이 프로젝트에 맞는 규모로 재산정하지 않음). 안정성: 소비자 강제 종료 뒤 유실 0, 정점 적체 1,980건이 재기동 후 약 7 s에 0. 운영: 파티션·오프셋·보존·스키마 호환 관리 추가 |
| 5 이행 계획 | 1) `contracts/events/alert-received.v1.schema.json` 신설(계약 선행, 시나리오 낱말 금지) 2) 이중 발행: 수신 트랜잭션이 PG 큐 등록을 유지한 채 브로커에도 발행, 대조 작업이 `alert` 테이블과 토픽 건수·`alert_key` 집합 일치 확인 3) 소비자 그룹 하나가 PG 마이크로배치 적재를 대체(플래그) 4) 전환: 이중 발행 1주 불일치 0이면 PG 직접 적재 경로 끔 5) 롤백: 플래그를 PG 직접 적재로 되돌림, 브로커 미소비분은 `alert` 테이블 기준으로 재생. **채택 트리거는 아래 표**. 현재 충족 항목 0건 |

### Redis Streams

| 항목 | 내용 |
| --- | --- |
| 1 필요한 시나리오 | 낮은 메모리로 빠른 수신 버퍼, 소비자 그룹, 대기열 적체 흡수 |
| 2 측정 | 수신 서비스 시간 p50 5.95 ms, 달성 638/s(클라이언트 한계), 브로커 메모리 7.0 MiB·33,052건에 3.6 MB. 졌다: 100만 건 독립 소비자 3개 72.3 s, 재생 55.9 s(PG 8.7 s), 적재 27.8k/s |
| 3 확장성 | 단일 노드·메모리 상한(항목당 약 110 B). 소비자 그룹·`XAUTOCLAIM` 재분배 정지 0.84 s, 중복 0·누락 0(통제 경계). 클러스터·AOF 복구는 미측정 |
| 4 복합 비용·안정성·운영 | 컨테이너 +1(7~127 MiB), 수신 지연 분리 이득은 Redpanda와 같은 구조. 네이티브 DLQ 부재(ADR-0079). ElastiCache 요금은 이 조사에서 미확인 → 미산정 |
| 5 이행 | Redpanda와 같은 이중 발행 단계. 차이: 보존 크기 제한(`MAXLEN`) 정책을 계약에 포함 |

### Debezium·Transactional Outbox·Schema Registry·Temporal

| 기술 | 측정 여부 | 근거와 손익분기 |
| --- | --- | --- |
| Outbox | 부분 | 현행 E2 큐가 이미 "저장과 같은 트랜잭션에서 작업 등록"인 PG outbox 형태. 수신 트랜잭션 손실 0·중복 0(측정 1·2) |
| Debezium(CDC) | **미측정** | Kafka Connect·Debezium 이미지 미기동. 브로커(위) 채택 전에는 CDC 도착지 부재. 손익분기: 브로커 채택 + PG 테이블을 단일 진실로 유지해야 하는 경우. PG 내장 논리 디코딩의 WAL 부하는 미측정(WAL 2.2~2.5 KB/알림은 쓰기 기준 상한 참고) |
| Schema Registry | **미측정** | Redpanda 내장 레지스트리 미사용. 현재는 JSON Schema(`contracts/events/*.schema.json`) 계약 + 테스트 시점 검증. 손익분기: 소비자가 3개 이상이고 독립 배포되어 스키마 진화 호환 검사가 필요한 경우 |
| Temporal·내구 실행 | **미측정** | Worker 강제 종료에서 유실 0·중복 분석 0(`pg1-killworker`), lease 5 s·시도 상한·DLQ로 충족. 손익분기: 사람 승인 대기 등 장기 타이머(EXP-0031 정책)가 코드 상수를 넘어 재개 가능한 상태 보존을 요구하는 경우 |

### 복합 판정 행렬 (측정값만, 가정은 표기)

| 기준 | PG 단일 트랜잭션 수신(현행) | PG 마이크로배치(제안 변형) | Redis Streams 버퍼 | Redpanda 버퍼 | SQS |
| --- | --- | --- | --- | --- | --- |
| 수신 천장(이 호스트) | 0.63~0.94k/s (CPU 포화 378 %) | 2.0~2.1k/s (핫 행 잠금 포화) | 미도달(638/s 클라이언트 한계), 단 종단은 PG batch 2k/s | 미도달(1,026/s 클라이언트 한계), 종단 동일 | 미측정(Floci 값만 EXP-0110) |
| 비용: 컨테이너 +, 메모리 | +0, PG 127~150 MiB | +0, PG 143~197 MiB | +1, 7 MiB | +1, 165~265 MiB | 관리형, 요금은 가정(요청당 과금, 미확인) |
| 비용: 월 요금(가정) | 기존 DB 포함(별도 산정 안 함) | 동일 | ElastiCache 미확인 | MSK 3대 약 $455.33 + 저장 | 미확인 |
| 안정성: 유실·중복 | 0·0 | 0·0(소비자 경로 동일 SQL) | 0·0 | 0·0 | 미측정 |
| 안정성: 강제 종료 | Worker 종료 유실 0 | 미측정 | 통제 경계 중복 0 | 소비자 종료 유실 0, 회복 약 7 s | 미측정 |
| 안정성: 비대·정리 | job 테이블 120 행이 3.6 MiB, 수동 VACUUM 1~6 s | 동일 | `MAXLEN` 필요 | 보존 정책 필요 | 미해당 |
| 운영 복잡도 | 낮은 수준(기존) | 낮은 수준(코드 변경 1곳) | 중 | 높은 수준(오프셋·파티션·보존·스키마) | 중 |
| 독립 소비자 3개(100만) | 46.5 s(2.7배) | 동일 | 72.3 s | 20.2 s | 미해당 |

## ADR-0084 트리거 판정 (복합 기준, 알림 수신 경로에 적용)

ADR-0084는 사용량 이벤트 경로의 트리거다. 알림 수신 경로(E2)에는 같은 형태의 조건을 아래처럼 적용했다. "발화" = 측정된 수치가 기준을 넘음.

| 트리거 | 기준 | 측정 | 발화 |
| --- | --- | --- | --- |
| 지속 처리량(PG 단일 트랜잭션) | 수신 스케줄 지연 p95 > 100 ms | 제안 200/s: 평균 21.8 ms·최대 662 ms(통과 경계), 1,000/s: 평균 5.6 s | **발화(제안 ≥ 약 600/s)**. 현재 수요(<1/s)와 PROJECT.md §10.4 평균 200/s는 미충족 |
| 지속 처리량(PG 마이크로배치) | 같은 기준 | 제안 1,000/s: 평균 2.6 ms, 2,000/s 초과에서 실패 | 미발화(제안 ≤ 약 1,000/s). 브로커 이전에 배치로 약 2배 확장 |
| 독립 소비자 증가 | 같은 이력을 전부 읽는 독립 소비자 ≥ 3 | PG 3개 동시 46.5 s(단독 17.0 s의 2.7배), Redpanda 20.2 s | **조건부**: 현재 독립 소비자 1이라 미발화, 3개가 되면 발화(측정) |
| 재생 요구 | 새 알고리즘의 이력 재처리가 SQL로 불가 | PG 재생 100만 건 8.7 s(Kafka 12.2 s, Redis 55.9 s) | 미발화 |
| 적체 안정성 | 소비 중단 뒤 적체 해소 | Redpanda 소비자 재기동 후 약 7 s에 0 | 미발화(PG Worker 종료에서도 유실 0) |
| 비대·정리 | 핫 행 비대가 수신 지연에 영향 | job 테이블 3.6 MiB(120 행), vacuum 1~6 s | 부분: 수신 지연과의 인과는 미측정 |

- 결론: 브로커 도입을 지지하는 단일 지표 0건. 처음 실패하는 요구는 수신 지연(PG 단일 트랜잭션 약 600/s)이며 **마이크로배치(기존 기술)가 먼저**, 그다음이 독립 소비자 3개 이상(Redpanda가 측정에서 이긴 유일 구간)

## 한계와 미측정

- 호스트 혼잡(load average 25~53)으로 절대값 신뢰 낮음, 클라이언트 한계로 Python 하네스에서 수신 천장 미도달(브로커·PG 직접 모두). PG 천장은 컨테이너 내부 pgbench로만 얻었고 pgbench가 같은 cgroup(4 vCPU)을 공유
- **미측정**: 부하별 지속 10분 이상 실행(실제 실행은 20~120 s 오퍼 구간), 일주기 압축(`--scenario diurnal`, 구현 완료), 10배 스파이크(`--scenario spike`, 구현 완료·미실행), 부하별 p99 장시간 드리프트, 5,000/20,000건/s 종단(분석 포함) 측정, `pg1-r20000`(시작 실패, 수정 뒤 미재실행), 마이크로배치 수신의 Worker 분석 지연, 클라이언트 수 축소의 핫 행 완화 효과, Redis 소비자 강제 종료 수신 실행, 배치 중간 종료 재전달, Debezium·Schema Registry·Temporal 전부, SQS·ElastiCache 요금(가정 미확인), Redis·Redpanda의 진짜 수신 천장, 전환 이행 계획의 실제 이중 발행 실행
- 정답은 합성 정의(app·5분 창), 데이터의 장애 라벨 0건. Azure 시각은 원 공개자가 변경한 값(문서 표기). Alibaba 호출 그래프는 첫 3분 구간, 서비스 이름은 가공
- 반복 1회, 신뢰구간 미산출. 요금은 AWS MSK 페이지 예시 인용값(2026-12-11 확인)이며 SQS 요청 단가는 페이지 표가 렌더링되지 않아 미확인

## 원시 데이터

| 경로 | 내용 |
| --- | --- |
| `docs/evidence/2026-12-12/alert-storm/dataset-summary.json` | 두 데이터의 구조 통계 |
| `docs/evidence/2026-12-12/alert-storm/pgbench/` | pgbench 출력·docker stats·샘플·실행 뒤 통계(`*.pgbench`, `*.stats`, `*.samples`, `*.json`, `*.json.vacuum`) |
| `docs/evidence/2026-12-12/alert-storm/{pg1-*,kafka-*,redis-*}.json` | Python 하네스 실행 결과(시계열 요약 포함), `*.log` 실행 출력 |
| `docs/evidence/2026-12-12/alert-storm/consumers-*.json`, `rebalance-*.json` | 독립 소비자·재생·재분배 |
| `~/.local/state/aiops/datasets/` | 내려받은 원본(저장소 제외, 위 manifest 표) |

## 재현 명령

```bash
uv run --with numpy --with pandas python experiments/tools/scale_alertstorm_dataset.py --out docs/evidence/2026-12-12/alert-storm/dataset-summary.json
bash experiments/tools/scale_alertstorm_pgbench.sh docs/evidence/2026-12-12/alert-storm/pgbench 200 1000 5000 20000 0
bash experiments/tools/scale_alertstorm_matrix.sh ladder     # pg1-r200~20000
bash experiments/tools/scale_alertstorm_matrix.sh broker2    # kafka·redis r1000, pg1-killworker, kafka-killconsumer
uv run --project intelligence --with redis --with confluent-kafka python experiments/tools/scale_alertstorm_consumers.py run --backend kafka --events 1000000 --skip-rebalance --out docs/evidence/2026-12-12/alert-storm/consumers-1m-kafka.json
python3 experiments/tools/scale_alertstorm_summarize.py docs/evidence/2026-12-12/alert-storm
docker ps -a --filter name=nrv-alertstorm --filter name=nrv-consumers   # 0건
```
