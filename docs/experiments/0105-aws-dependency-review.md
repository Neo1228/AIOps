# EXP-0105: AWS 의존 구성 요소(SQS·SSM·Bedrock·Floci)와 대체 후보 실측 비교

- 날짜: 2026-12-11
- Phase / 작업: Phase 16 AWS 의존 평가
- 코드 버전: `a9e23dcb`(`main`) + 미커밋 변경 (`experiments/tools/queue_bench.py`, ADR-0079)
- 관련 ADR: ADR-0079(proposed), ADR-0002, ADR-0010, ADR-0011, ADR-0044, ADR-0046, ADR-0051, ADR-0067

## 질문

- 모델 사용량 이벤트 경로에서 SQS(Floci)를 PostgreSQL outbox(`FOR UPDATE SKIP LOCKED`)나 Redis Streams consumer group으로 바꾸면 지연·처리량·유실·중복·DLQ·redrive·관측 비용에 측정 가능한 우위가 있는가
- SSM `GetParameter` 읽기 지연은 PostgreSQL·Redis·파일 읽기 대비 어느 정도이며, 현재 수요(요청 경로 밖 주기 조회)에서 문제가 되는가
- Floci가 실제 AWS 의미(visibility timeout, DLQ, 자연 중복, 처리량 한도, 보존 버전)를 어디까지 재현하는가
- 결과가 SQS·SSM·Bedrock·Floci 각각의 유지·교체·보류 판단을 바꾸는가

## 조건

| 항목 | 값 |
| --- | --- |
| 환경 | Compose 프로젝트 `aiops` 실행 중 스택(장애 주입 0건), Colima VM, 호스트 macOS arm64. 측정 시작 시 호스트 load average 6.25(타 작업 공유) |
| 서버 | `floci/floci:2.5.0-compat`(저장 모드 기본 `memory`), `redis:7.4-alpine`(`appendonly yes`, `appendfsync everysec`, master 단일 경로), `postgres:17`(`synchronous_commit on`, `fsync on`, 임시 DB `bench_queue_<tag>`) |
| 클라이언트 | `experiments/tools/queue_bench.py`, Python 3.13.16 스레드, boto3 1.44.22(JSON 프로토콜, 운영 Java SDK와 동일), psycopg 3.3.10, redis-py 8.2.0, 호스트 `127.0.0.1` 포트 포워딩 |
| 메시지 | `ModelUsageRecorded` v1 계약 필드 전부 + `payload.bench_*` 필드, 512 B와 4,096 B(패딩) |
| 지연 시나리오 | 50 msg/s 개방 루프 단일 생산자, 소비자 1개(수신 10건 배치, 대기 5 s), 400건 + 워밍업 30건, 후보 5종(SQS, Redis, PG 폴링 20 ms·100 ms, PG LISTEN/NOTIFY) |
| 처리량 시나리오 | 2,000건 폭주, 생산자/소비자/배치 = 1/1/1, 1/1/10, 4/4/1, 4/4/10, 후보 3종(PG 폴링 20 ms) |
| 의미 시나리오 | visibility 2 s, maxReceive 3, 정상 60 + 1회 실패 20 + 독극물 5, redrive, 적체 조회 20회, 같은 `event_id` 2회 발행 100건 |
| 설정 읽기 | 8개 파라미터 순차 1,000회, 새 클라이언트 첫 호출 30회, 쓰기 직후 읽기 300회, 8 스레드 동시 읽기 2,000회 |
| 반복 횟수 | 3 (전 시나리오) |
| 총 규모 | 처리량 72회 실행 144,000건, 지연 30회 실행 12,900건. 소요 약 13분 35초 (`run.log`) |
| 객체 | 접두사 `bench_` + 실행 태그(`b832ebbe`). 이 실행이 만든 큐·Redis 키·임시 DB·SSM 파라미터·임시 파일만 삭제 |

## 결과

### 1. 지연: 발행 시작 → 수신, ms (반복별 중앙값의 중앙값 [최소–최대])

| 후보 | 크기 | 발행 호출 p50 | 수신까지 p50 | 수신까지 p95 | 확인(ack)까지 p95 | 유실 | 중복 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| SQS(Floci) | 512 B | 3.8 [3.7–3.9] | 3.8 [3.8–3.9] | 7.0 [7.0–7.2] | 12.5 [12.0–13.0] | 0 | 0 |
| Redis Streams | 512 B | 1.8 [1.8–2.0] | 1.8 [1.7–2.0] | 3.9 [3.7–4.0] | 6.4 [6.2–6.8] | 0 | 0 |
| PG + LISTEN/NOTIFY | 512 B | 3.6 [3.4–3.7] | 4.8 [4.4–4.8] | 8.7 [8.4–8.8] | 10.4 [10.3–10.5] | 0 | 0 |
| PG 폴링 20 ms | 512 B | 2.2 [1.8–2.2] | 14.2 [14.0–14.6] | 29.3 [29.0–30.3] | 32.2 [30.9–32.6] | 0 | 0 |
| PG 폴링 100 ms | 512 B | 2.8 [1.8–2.8] | 55.1 [53.9–55.7] | 105.2 [104.8–106.1] | 106.9 [106.2–108.0] | 0 | 0 |
| SQS(Floci) | 4,096 B | 3.8 [3.7–4.0] | 3.9 [3.8–4.0] | 8.7 [8.1–10.2] | 14.1 [13.2–14.1] | 0 | 0 |
| Redis Streams | 4,096 B | 1.7 [1.7–1.9] | 1.7 [1.6–1.9] | 4.1 [3.7–4.5] | 6.7 [5.9–7.1] | 0 | 0 |
| PG + LISTEN/NOTIFY | 4,096 B | 3.9 [3.4–3.9] | 5.2 [4.5–5.2] | 9.2 [8.2–10.4] | 10.6 [10.2–11.8] | 0 | 0 |
| PG 폴링 20 ms | 4,096 B | 2.5 [1.9–2.7] | 15.1 [14.7–15.6] | 31.1 [30.0–31.2] | 33.5 [32.2–34.0] | 0 | 0 |
| PG 폴링 100 ms | 4,096 B | 2.3 [2.3–2.7] | 53.6 [52.6–55.2] | 104.7 [103.4–106.2] | 106.7 [104.9–108.2] | 0 | 0 |

### 2. 처리량: 종단 간 msg/s (중앙값 [최소–최대])

| 크기 | P/C/배치 | SQS(Floci) | PG outbox | Redis Streams |
| --- | --- | --- | --- | --- |
| 512 B | 1/1/1 | 352 [317–361] | 892 [848–983] | 1,328 [1,269–1,391] |
| 512 B | 1/1/10 | 2,240 [2,149–2,760] | 6,412 [6,126–7,679] | 9,432 [8,802–10,232] |
| 512 B | 4/4/1 | 712 [683–718] | 2,408 [2,377–2,486] | 3,472 [3,355–3,480] |
| 512 B | 4/4/10 | 5,361 [4,898–5,482] | 17,321 [14,600–17,533] | 14,668 [12,645–15,248] |
| 4,096 B | 1/1/1 | 341 [336–369] | 992 [898–1,037] | 1,296 [1,184–1,327] |
| 4,096 B | 1/1/10 | 2,662 [2,597–2,821] | 6,366 [5,917–7,964] | 5,951 [5,131–6,733] |
| 4,096 B | 4/4/1 | 669 [651–702] | 2,218 [2,195–2,336] | 3,043 [2,860–3,053] |
| 4,096 B | 4/4/10 | 3,982 [3,836–4,649] | 8,612 [8,388–9,444] | 11,135 [10,103–11,257] |

| 지표 | 값 |
| --- | --- |
| 72회 실행·144,000건 유실 | 0 |
| 중복 전달 | 0 |
| 클라이언트 오류 | 0 |
| 종료 시 잔여 메시지 | 0 (72회 전부) |
| 단일 생산자·단일 소비자 수신 순서 역전 | SQS 0, Redis 0, PG 단건 0, PG 배치 10건 1,450 (6/6 실행) |
| PG 죽은 튜플 / 관계 크기 | 2,000건 실행 후 3,801~4,000 / 1.65~2.73 MB (메시지당 2개: 청구 `UPDATE` + 확인 `DELETE`) |
| 최대 CPU(`docker stats` 거친 표본) | Floci 161.8 %, Redis 13.8 %, PostgreSQL 39.8 % |

### 3. 의미 검증 (visibility 2 s, maxReceive 3)

| 항목 | SQS(Floci) | PG outbox | Redis Streams |
| --- | --- | --- | --- |
| 정상 60·1회 실패 20 처리 완료 | 80/80 (3회 전부) | 80/80 | 80/80 |
| 1회 실패 재전달 간격 중앙값 | 2.03 s (2.01~2.06) | 2.02 s (2.01~2.03) | 2.06 s (2.05~2.14) |
| 독극물 전달 횟수 | 3·3·3·3·3, 수신 횟수 단조 증가 | 동일 | 동일 |
| DLQ 이동 | 5/5, 첫 전달 후 약 6.1 s | 5/5, 약 6.1 s | 5/5, 약 7.3 s |
| redrive | 5/5, 0.004~0.008 s | 5/5, 0.001~0.002 s | 5/5, 0.004~0.013 s |
| 적체 조회 1회 p50 | 1.1~1.8 ms | 0.4~1.0 ms | 0.3~1.8 ms |
| ack 후 재처리(중복 처리) | 0 | 0 | 0 |

| 같은 `event_id` 2회 발행(100건) | 수용 | 전달 합계 | 2회 전달된 `event_id` |
| --- | --- | --- | --- |
| SQS 표준 | 200 | 200 | 100 |
| SQS FIFO(`MessageDeduplicationId`) | 200 | 100 | 0 |
| PG outbox(`UNIQUE(event_id)`) | 100 | 100 | 0 |
| Redis Streams | 200 | 200 | 100 |

### 4. 설정 읽기: 1,000회 순차 (ms, 중앙값 [최소–최대])

| 출처 | p50 | p95 | p99 |
| --- | --- | --- | --- |
| SSM `GetParameter` (SDK 재사용) | 1.0 [1.0–1.0] | 1.8 [1.5–1.8] | 2.9 [2.2–3.2] |
| SSM, 클라이언트 새로 생성 첫 호출 | 3.7 [3.6–4.7] | 6.9 [6.3–7.2] | 13.2 [6.7–31.3] |
| PostgreSQL `SELECT` | 0.3 [0.3–0.3] | 0.5 [0.4–0.5] | 0.7 [0.4–0.8] |
| Redis `GET` | 0.3 [0.3–0.3] | 0.4 [0.3–0.5] | 0.7 [0.5–0.7] |
| 파일 읽기 | 0.1 [0.1–0.1] | 0.1 [0.1–0.1] | 0.2 [0.1–0.2] |

| 항목 | 값 |
| --- | --- |
| 쓰기 직후 읽기 낡은 값 | 0/300 × 3회 |
| 8 스레드 동시 읽기 | 3회 1,885 / 1,889 / 2,120 reads/s, 오류 0 |
| AWS 표준 한도(합산 40 TPS) 대비 | 에뮬레이터가 한도 미강제. 현재 정상 상태 수요 1.0 TPS(5개 파라미터 / 5 s)는 한도의 2.5 % |

### 5. 실제 수요와 재전달 (Prometheus·로그, 읽기 전용)

| 항목 | 값 |
| --- | --- |
| 가동 | usage-service·llm-gateway 2026-12-10T06:51:34Z 기동, 측정 2026-12-10T16:40:16Z (35,322 s) |
| 발행 성공 / 실패 | 4,136 / 0 (`UPSTREAM_TIMEOUT` 0, `UPSTREAM_UNAVAILABLE` 0) |
| 수신 | 4,138 = 성공 4,136 + `INTERNAL_ERROR` 2 |
| 평균 처리 시간 | 19.79 ms |
| 평균 수요 | 0.1171 msg/s (SQS 단건 최저 341 msg/s의 1/2,912, 지연 시험 50 msg/s의 1/427) |
| 실재 재전달 | 같은 메시지 `receive_count=1`(15:34:31) → `2`(15:35:01), 사유 `CannotCreateTransactionException: Could not open JDBC Connection`, 30 s 간격 |
| 적체·DLQ | 0건 (`aiops_sqs_queue_messages`) |

### 6. Floci 읽기 전용 확인

| 항목 | 값 |
| --- | --- |
| 큐 속성(`model-usage-events`) | VisibilityTimeout 30, maxReceiveCount 5 → `model-usage-events-dlq`, 보존 345,600 s, `ReceiveMessageWaitTimeSeconds` 0(소비자가 호출별 5 s 지정) |
| SSM 파라미터 이력 | 8개 중 7개 1건, `db-max-pool-size` 3건 (Floci 보존 기본 5, AWS 최대 100) |
| 저장 상태 | `/app/data`에 SQS·SSM 상태 파일 0건, 환경 `FLOCI_STORAGE_MODE` 미설정(문서상 기본 `memory`) |

## 해석

| 질문 | 답 |
| --- | --- |
| 대체 후보의 우위 | 지연: Redis p50 1.8 ms < PG+NOTIFY 4.8 ms ≈ SQS 3.8 ms < PG 폴링 14~55 ms. 처리량: Redis·PG가 SQS(Floci)의 2.2~4.9배. 그러나 평균 수요가 0.117 msg/s로 SQS 단건 최저 처리량의 1/2,912. 성능은 결정 요인 아님 |
| 신뢰성·의미 | 3개 후보 모두 유실 0·중복 0·DLQ 5/5·redrive 5/5. SQS는 네이티브, PG·Redis는 직접 구현 필요(Redis 약 15줄). 발행 중복 제거는 PG `UNIQUE`와 SQS FIFO만 제공 |
| 구조적 비용 | PG: llm-gateway에 DB 없음(서비스별 DB 원칙), 메시지당 죽은 튜플 2개. Redis: tool-runtime 멱등 기록과 같은 인스턴스 공유(장애 반경 확대), Redis 문서상 비동기 복제의 failover 유실 가능. Floci: SQS 대체해도 SSM 때문에 컨테이너 0개 감소 |
| SSM | 읽기 1.0 ms는 대체 후보(0.1~0.3 ms)보다 느리나 요청 경로 밖 1.0 TPS. SSM API는 장애 주입·복원·이력·조치 실행기의 계약(결합 38개 파일). 대체 이득 0건 |
| Floci 충실도 | 재전달·DLQ·redrive·FIFO 중복 제거는 문서와 일치. 자연 중복·순서 뒤바뀜·short polling 표본·SSM 한도는 미재현. 저장 모드 memory와 SSM 이력 5개는 추정·문서 기반 한계 |
| Bedrock | 측정 불가(KB·자격 증명 0건, Floci 미지원). 판단 보류 |
| 결론 | 대체 권고 0건. SQS·SSM·Floci 유지, Bedrock 변경 없이 보류 (ADR-0079 proposed) |

## 한계와 위협 요인

- 클라이언트가 호스트 Python 스레드(GIL)라 서버보다 클라이언트가 먼저 포화하는 조건 존재 가능성. Redis·PG 배치 처리량은 하한. Java 서비스 값 아님
- 호스트 load average 6.25와 VM 공유로 반복 간 편차 존재. 반복 3회라 신뢰구간 미산출
- 실제 AWS SQS·SSM 호출 0건: 실제 AWS 지연·한도·자연 중복·순서는 미측정. Floci 수치는 실제 AWS 성능의 예측값이 아님
- Floci 재시작 시 큐·SSM 값 소실은 추정(문서와 파일 목록). 재시작 시험은 공유 스택 보호를 위해 미실행
- 장애 주입 금지 범위라 Redis failover 유실률, 소비자 장애 중 적체 증가, 큐 100만 건 적체, 4 KiB 초과 메시지 미측정
- PG outbox는 lease 방식만 측정(청구 트랜잭션 유지 방식 미측정). 폴링 간격은 20 ms·100 ms 2개
- `docker stats` 표본이 2 s 이상 간격이라 CPU 최대값은 거친 하한
- 벤치마크 실행 뒤 `queue_bench.py`의 서식 정렬과 람다 변수 바인딩 수정(동작 변경 0건). 정렬본 스모크(지연 30건 × 1회)로 동작 확인, 전체 재측정 미실행
- Floci·SQS 요금 단가 미확인(가격 페이지 동적 렌더링). 월 요청 수 177만은 가정 산식(ADR-0079)

## 원시 데이터

- `docs/evidence/2026-12-11/aws-review/raw-latency.jsonl`, `raw-throughput.jsonl`, `raw-semantics.jsonl`, `raw-dedupe.jsonl`, `raw-config-read.jsonl`
- `docs/evidence/2026-12-11/aws-review/summary.md`(원시 → 표 변환 출력), `run.log`, `env.jsonl`(버전·설정·시작 시 자원)
- `docs/evidence/2026-12-11/aws-review/prod-metrics/`(Prometheus 질의 결과 JSON, 재전달 로그, 기동 시각)
- `docs/evidence/2026-12-11/aws-review/floci-readonly-probe.txt`, `floci-storage-state.txt`, `coupling.txt`, `code-touch-estimate.txt`

## 재현 명령

```bash
# 선행: make up (스택 실행 중). 장애 주입·LLM 불필요
uv run --script experiments/tools/queue_bench.py all --repeats 3 --n-burst 2000 --n-latency 400 --rate 50 --out docs/evidence/2026-12-11/aws-review
uv run --script experiments/tools/queue_bench.py summary --out docs/evidence/2026-12-11/aws-review
# 접두사 bench_ 잔여물 정리 (정상 종료 시 이미 정리됨)
uv run --script experiments/tools/queue_bench.py cleanup
# 실제 수요 (Prometheus 19090)
curl -s --data-urlencode 'query=sum by (error_type)(messaging_client_sent_messages_total)' http://127.0.0.1:19090/api/v1/query
docker logs aiops-usage-service-1 2>&1 | grep model_usage_event_retained
```
