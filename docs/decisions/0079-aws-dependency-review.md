---
id: ADR-0079
title: AWS 의존 구성 요소(SQS·SSM·Bedrock·Floci) 유지·대체 평가
status: accepted
tech: []
date: 2026-12-11
phase: Phase 16
supersedes:
---

## 문제

- target의 AWS 의존 4종(SQS `model-usage-events`, SSM Parameter Store, Bedrock Agent Runtime Retrieve, 에뮬레이터 Floci)의 유지·대체 판단 근거 부재
- ADR-0002가 SQS를 "구성 결정"으로 선택하면서 지연·처리량·중복·DLQ 측정 0건. SSM 읽기 지연과 대체 후보 비교 0건. ADR-0044의 Bedrock은 실호출 0건
- 실제 수요(0.117 msg/s, 아래 측정)에 비해 AWS 의존이 과한 구성인지, PostgreSQL outbox(L1)·Redis Streams가 측정 또는 구조상 우위인지 판단 불가
- Floci가 실제 AWS 의미(visibility timeout, DLQ, 중복 전달, 처리량 한도, 보존 버전)를 어디까지 재현하는지 목록 0건

## 기존 방식

### 구성 요소별 감사 (코드·계약·인프라 grep)

| 구성 요소 | 계약·구성 | 실패 동작 | 비용·운영·락인 |
| --- | --- | --- | --- |
| SQS `model-usage-events` | `contracts/events/model-usage-recorded.v1.schema.json`(`event_id` uuid, 소비자 `event_id` 멱등, 순서 가정 금지, 속성 `traceparent`). 큐: VisibilityTimeout 30 s, DLQ `model-usage-events-dlq`, maxReceiveCount 5 (`infra/aws/init/ready.d/01-aiops-target-resources.sh`), 보존 345,600 s(실측 `GetQueueAttributes`) | 발행 실패: 예외 미전파·이벤트 유실, 경고 로그와 `messaging.client.sent.messages{error.type}` (Outbox 미구현, `SqsModelUsageEventPublisher`). 소비 실패: 계약 위반·예약 불일치·미등록 예약·저장 실패는 ack 없음 → 5회 수신 뒤 DLQ (`ModelUsageEventListener`). 수신 실패: 1 s 백오프 재시도, 큐 부재여도 기동 유지 | 실제 AWS: 요청 과금, 월 100만 요청 무료. 가정 산식 월 약 177만 요청(아래). 락인: `software.amazon.awssdk` 참조 target 22개 파일 중 SQS는 발행 어댑터 1·소비 어댑터 3(poller·tracing·depth sampler)과 테스트. 발행은 도메인 포트 `ModelUsageEventPublisher`, 소비는 전송 비종속 `ModelUsageEventListener`(`MessageDisposition`) 뒤에 위치 |
| SSM Parameter Store | `docs/architecture/target-system.md` §9: 경로 `/aiops/target/<service>/<kebab-key>`, 문자열 8개. 실행 중 반영(5 s 주기 `GetParameter`): usage-service `db-max-pool-size`, agent-orchestrator 하위 서비스 timeout 3개, llm-gateway provider timeout. 기동 시 1회: chat-api, `agent-run-timeout`, `reservation-ttl` | 조회 실패·부재: `Optional.empty` → 현재 값 유지 또는 `application.yml` 대체값, 경고 로그 `ssm_parameter_lookup_failed`·`ssm_parameter_not_found`, 호출 상한 2 s (`SsmParameterStore`) | 읽기 어댑터는 `SsmParameterStore`(46줄)+`SsmClients`(37줄). 그러나 SSM은 target 밖 제어면: experiments 15개 파일(장애 주입 `config.parameter`, 복원 확인), intelligence 소스 15개·시험 8개 파일(변경 이력 `GetParameterHistory`, 조치 `ssm-put`·`ssm-restore`, 온톨로지 노드 `config-store:ssm-parameter-store`) (`docs/evidence/2026-12-11/aws-review/coupling.txt`) |
| Bedrock Agent Runtime | `intelligence` CLI `search`, `BEDROCK_KNOWLEDGE_BASE_ID`·`AWS_REGION`, `boto3` 지연 import (`bedrock_knowledge_base_incident_matcher.py`, ADR-0044) | 호출 예외: CLI 오류 종료. PG 자동 폴백 0건(ADR-0044 남은 한계). 인덱싱은 S3 동기화에 위임, 어댑터 `index`는 무동작 | 호출은 CLI 경로 한정, 상시 프로세스 0개. 단위 시험은 시험 코드 안 대역 클라이언트 사용. 실호출·KB·자격 증명 0건 (EXP-0073). Floci 서비스 목록에 `bedrock-agent-runtime` Retrieve 부재(문서 기준, 실호출 미확인) |
| Floci | `floci/floci:2.5.0-compat`, 포트 4566, `mem_limit` 768 MiB(실사용 194~220 MiB), init 훅 `ready.d`, healthcheck가 큐·파라미터 조회 | 기동 실패 시 SQS·SSM 동시 중단. 환경에 `FLOCI_STORAGE_MODE` 미설정 → 문서상 기본값 `memory` | 서비스 컨테이너 1개가 SQS와 SSM을 함께 제공. SQS만 교체해도 컨테이너 0개 감소(SSM 의존 유지) |

### 가정 산식: 실제 AWS 요청 수

| 항목 | 값 | 근거 |
| --- | --- | --- |
| 이벤트 수 | 일 10,117건 | 측정값 0.1171 msg/s × 86,400 s (아래 측정 1) |
| 메시지당 요청 | 3 (Send·Receive·Delete) | 가정: 수신 배치 미적용 |
| 유휴 long polling | 일 17,280 (5 s 대기) | 설정값 `wait-time: 5s`, 상한 가정 |
| 적체 gauge | 일 11,520 (큐 2개 × 15 s) | `SqsQueueDepthSampler` 설정값 |
| 합계 | 일 약 59,151, 월 약 1,774,524 | 가정값. 월 100만 요청 무료 한도 초과 예상, 요금 단가는 가격 페이지가 동적 렌더링이라 미확인 |

## 측정 근거

원시 데이터: `docs/evidence/2026-12-11/aws-review/` (`raw-*.jsonl`, `summary.md`, `run.log`, `env.jsonl`). 재현 명령은 `## 재현 조건`. 같은 호스트 Python 클라이언트(스레드, GIL)가 Floci SQS·PostgreSQL 17·Redis 7.4(실행 중 스택, 장애 주입 0건)를 같은 크기·건수로 호출. 절대값은 Java 서비스 값이 아니며 상대 비교만 유효. 측정 시작 시 호스트 load average 6.25(타 작업 공유, 잡음 요인).

### 1. 실제 수요 (`prod-metrics/`)

| 항목 | 값 |
| --- | --- |
| 발행 성공 | 4,136건(`error.type` 오류 0건), 기동 후 9시간 48분 42초 |
| 수신 | 4,138건: 처리 성공 4,136 + `INTERNAL_ERROR` 2 |
| 평균 처리 시간 | 19.79 ms (`messaging_process_duration_seconds_sum` 81.86 s / 4,136) |
| 적체·DLQ | 전 큐 0건 (`aiops_sqs_queue_messages`) |
| 평균 수요 | 0.1171 msg/s. SQS(Floci) 단건 최저 처리량 341 msg/s의 1/2,912 |
| 실재 재전달 | `INTERNAL_ERROR` 2건은 같은 메시지: DB 연결 실패 `receive_count=1`(15:34:31) → `receive_count=2`(15:35:01), 30 s 간격 (`prod-metrics/usage-service-retained-events.log`) |

### 2. 지연: 발행 시작 → 수신 (50 msg/s 개방 루프, 400건+워밍업 30건, 반복 3회, ms, 반복별 중앙값의 중앙값 [최소–최대])

| 후보 | 크기 | 발행 호출 p50 | 수신까지 p50 | 수신까지 p95 | 확인(ack)까지 p95 | 유실 | 중복 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| SQS(Floci) | 512 B | 3.8 [3.7–3.9] | 3.8 [3.8–3.9] | 7.0 [7.0–7.2] | 12.5 [12.0–13.0] | 0 | 0 |
| Redis Streams | 512 B | 1.8 [1.8–2.0] | 1.8 [1.7–2.0] | 3.9 [3.7–4.0] | 6.4 [6.2–6.8] | 0 | 0 |
| PG outbox + LISTEN/NOTIFY | 512 B | 3.6 [3.4–3.7] | 4.8 [4.4–4.8] | 8.7 [8.4–8.8] | 10.4 [10.3–10.5] | 0 | 0 |
| PG outbox 폴링 20 ms | 512 B | 2.2 [1.8–2.2] | 14.2 [14.0–14.6] | 29.3 [29.0–30.3] | 32.2 [30.9–32.6] | 0 | 0 |
| PG outbox 폴링 100 ms | 512 B | 2.8 [1.8–2.8] | 55.1 [53.9–55.7] | 105.2 [104.8–106.1] | 106.9 [106.2–108.0] | 0 | 0 |
| SQS(Floci) | 4,096 B | 3.8 [3.7–4.0] | 3.9 [3.8–4.0] | 8.7 [8.1–10.2] | 14.1 [13.2–14.1] | 0 | 0 |
| Redis Streams | 4,096 B | 1.7 [1.7–1.9] | 1.7 [1.6–1.9] | 4.1 [3.7–4.5] | 6.7 [5.9–7.1] | 0 | 0 |
| PG outbox + LISTEN/NOTIFY | 4,096 B | 3.9 [3.4–3.9] | 5.2 [4.5–5.2] | 9.2 [8.2–10.4] | 10.6 [10.2–11.8] | 0 | 0 |
| PG outbox 폴링 20 ms | 4,096 B | 2.5 [1.9–2.7] | 15.1 [14.7–15.6] | 31.1 [30.0–31.2] | 33.5 [32.2–34.0] | 0 | 0 |
| PG outbox 폴링 100 ms | 4,096 B | 2.3 [2.3–2.7] | 53.6 [52.6–55.2] | 104.7 [103.4–106.2] | 106.7 [104.9–108.2] | 0 | 0 |

### 3. 처리량: 2,000건 폭주, 종단 간 msg/s (생산자/소비자/배치, 반복 3회, 중앙값 [최소–최대])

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

- 72회 실행·144,000건: 유실 0, 중복 전달 0, 오류 0, 잔여 메시지 0 (3개 후보 전부)
- 단일 생산자·단일 소비자 수신 순서 역전: SQS·Redis 0건. PG 배치 10건 청구 시 6/6 실행 1,450건. `UPDATE … RETURNING`의 행 순서 미보장 때문이고 계약상 순서 가정 금지
- PG 청구·확인 방식(lease `UPDATE` + `DELETE`)은 메시지당 죽은 튜플 2개: 2,000건 실행 후 `n_dead_tup` 3,801~4,000, 관계 크기 1.65~2.73 MB (autovacuum 부하 후보)
- Docker 표본 최대 CPU(`docker stats` 2 s 이상 간격, 거친 표본): Floci 161.8 %, Redis 13.8 %, PostgreSQL 39.8 %

### 4. 의미 검증 (visibility 2 s, maxReceive 3, 정상 60 + 1회 실패 20 + 독극물 5, 반복 3회)

| 항목 | SQS(Floci) | PG outbox | Redis Streams |
| --- | --- | --- | --- |
| 1회 실패 메시지 재전달 간격 | 2.03 s (2.01~2.06) | 2.02 s (2.01~2.03) | 2.06 s (2.05~2.14) |
| 독극물 전달 횟수 | 3·3·3·3·3, 수신 횟수 단조 증가 | 동일 | 동일 |
| DLQ 이동 | 5/5, 첫 전달 후 약 6.1 s | 5/5, 약 6.1 s | 5/5, 약 7.3 s |
| redrive | 5/5, 0.004~0.008 s (`StartMessageMoveTask`) | 5/5, 0.001~0.002 s (`UPDATE`) | 5/5, 0.004~0.013 s (`XRANGE`+`XADD`) |
| DLQ·재전달 구현 | 큐 속성 `RedrivePolicy` 1개 | `attempts` 열과 SQL 1문 | `XAUTOCLAIM`+`XPENDING`+`XADD`/`XACK`/`XDEL` 파이프라인 약 15줄 |
| 적체 조회 1회 p50 | 1.1~1.8 ms (`GetQueueAttributes`) | 0.4~1.0 ms (`count` 전수 조회, 큐 크기 비례) | 0.3~1.8 ms (`XINFO GROUPS`) |
| 같은 `event_id` 2회 발행 | 200건 전달(표준) / 100건(FIFO, 5분 창) | 100건(unique 제약) | 200건 전달 |

### 5. 설정 읽기: 1,000회 순차, 반복 3회 (ms, 중앙값 [최소–최대])

| 출처 | p50 | p95 | p99 |
| --- | --- | --- | --- |
| SSM `GetParameter` (SDK 재사용) | 1.0 [1.0–1.0] | 1.8 [1.5–1.8] | 2.9 [2.2–3.2] |
| SSM, 클라이언트 새로 생성 첫 호출 | 3.7 [3.6–4.7] | 6.9 [6.3–7.2] | 13.2 [6.7–31.3] |
| PostgreSQL `SELECT` (상시 연결) | 0.3 [0.3–0.3] | 0.5 [0.4–0.5] | 0.7 [0.4–0.8] |
| Redis `GET` | 0.3 [0.3–0.3] | 0.4 [0.3–0.5] | 0.7 [0.5–0.7] |
| 파일 읽기 | 0.1 [0.1–0.1] | 0.1 [0.1–0.1] | 0.2 [0.1–0.2] |

- SSM 쓰기 직후 읽기 낡은 값: 300회 × 3 = 900회 중 0건
- SSM 8 스레드 동시 읽기 2,000회: 1,885~2,120 reads/s, 오류 0건. AWS 표준 한도 40 TPS의 Floci 강제 0건
- 현재 SSM 정상 상태 수요: 5개 파라미터 / 5 s = 1.0 TPS (표준 한도 40 TPS의 2.5 %, 요청 경로 밖 백그라운드 조회)

### 6. Floci 충실도 (공식 문서 대 관측)

| 항목 | 실제 AWS | Floci 2.5.0 관측 | 영향 |
| --- | --- | --- | --- |
| visibility timeout·수신 횟수·DLQ·redrive·FIFO 중복 제거 | [SQS 개발자 안내서](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-visibility-timeout.html), [DLQ](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-dead-letter-queues.html), [FIFO 5분 중복 제거 창](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/FIFO-queues-exactly-once-processing.html) | 위 측정 4와 일치 (2 s 설정 → 2.03 s, 3회 전달 뒤 DLQ, redrive 5/5, FIFO 200→100) | 재전달·DLQ 시험의 의미 신뢰 가능 |
| 표준 큐 자연 중복·순서 뒤바뀜 | [at-least-once, 순서 최선](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/standard-queues.html) | 156,900건(처리량 144,000 + 지연 12,900) 중복 0, 단일 소비자 역전 0 | 분산 큐의 자연 중복은 미재현. 중복 경로는 ack 없음 강제 재전달로만 시험 |
| short polling 서버 표본 | [부분 서버 표본, 빈 응답 가능](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-short-and-long-polling.html) | long polling만 사용·측정 | short polling 동작 미검증 |
| 내구성 | 다중 AZ 저장 (표준 큐 문서) | 기본 저장 모드 `memory`([저장 모드](https://floci.io/floci/configuration/storage/)), `/app/data`에 SQS·SSM 상태 파일 0건 (`floci-storage-state.txt`) | Floci 재시작 시 큐 메시지·SSM 값 소실 추정. 재시작 시험 미실행(공유 스택) |
| SSM 처리량 한도 | [표준 40 TPS 합산](https://docs.aws.amazon.com/systems-manager/latest/userguide/parameter-store-throughput.html) | 한도 미강제 (측정 5) | 실제 AWS 전환 시 인스턴스 수 × 조회 빈도 재산정 필요 |
| SSM 버전 보존 | [최대 100개](https://docs.aws.amazon.com/general/latest/gr/ssm.html) | 기본 5개 (`FLOCI_SERVICES_SSM_MAX_PARAMETER_HISTORY`, [SSM 문서](https://floci.io/floci/services/ssm)). 현재 파라미터 이력 최대 3개 (`floci-readonly-probe.txt`) | 변경 6회째부터 오래된 버전 소실: Incident Intelligence 이력 조회에 영향 |
| 읽기 일관성 | AWS 문서의 보장 문구 미조사 | 쓰기 직후 읽기 낡은 값 0/900 | 미확인 |
| `bedrock-agent-runtime` Retrieve | 관리형 RAG | [서비스 목록](https://floci.io/floci/services/)에 Retrieve 부재(문서 기준) | 실호출 시험 불가, 실제 AWS 계정 필요 |
| IAM·서명 | 자격 증명 필수 | 임의 키(`test`), IAM 강제 기본 꺼짐 | 실제 AWS 전환 시 권한 경로 신규, 미검증 |

## 요구사항

| 요구 | 기준 | 근거 |
| --- | --- | --- |
| 멱등 | 같은 `event_id` 재전달에도 사용량 변화 0 | ADR-0010 `processed_event` unique, 계약 |
| DLQ·redrive | 처리 실패 5회 뒤 DLQ, 재처리 경로 | ADR-0002·0010 |
| 관측 | 수신·처리 실패·중복·적체 지표 유지 | ADR-0011·0067 |
| trace 전파 | `traceparent` 메시지 속성, `send`·`process` span | ADR-0011 |
| 운영 복잡도 | 컨테이너 수 증가 0, 서비스별 DB 원칙 유지 | ADR-0002, `docs/architecture/target-system.md` |
| 게이트 | AWS 서비스는 `ALLOWED_AWS_SERVICES`, 게이트 기술은 accepted ADR (R2), 단계적 도입 (R13) | `tools/guardrails/guardrails.py` |
| 테스트베드 충실도 | 실험이 SQS·SSM 의미(재전달·DLQ·설정 변경 주입)를 요구 | ADR-0002 §단계 검토 |

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 비동기 메시징 L2 SQS (target, ADR-0002). 설정 저장: SSM(IaC L0 Floci init 스크립트). 검색: Bedrock `search`(ADR-0044) |
| 하위 대안: 동기 HTTP (L0) | 기각: ADR-0002가 이미 기각(모델 호출 경로의 usage 지연 전파). 이번 측정이 뒤집을 근거 0건. SQS 발행 호출 p50 3.8 ms는 비동기 위임 유지 비용으로 허용 범위 가정 |
| 하위 대안: PostgreSQL outbox (L1) | 기각(대체 용도): llm-gateway에 DB가 없어 별도 DB 신설 또는 usage DB 공유 필요(서비스별 DB 원칙 충돌, ADR-0002). 측정상 폴링 20 ms는 수신 p50 14.2 ms, LISTEN/NOTIFY는 4.8 ms로 SQS 3.8 ms와 동급, 처리량은 SQS의 2.2~3.4배이나 수요(0.117 msg/s)가 병목이 아님. 메시지당 죽은 튜플 2개. 보류(전단 보강 용도): 발행 유실 보강용 outbox는 유실 0건(전송 오류 카운터 0) 확인 전까지 미도입 |
| 동급 대체: Redis Streams | 기각: 측정상 지연 p50 1.8 ms·처리량 SQS의 3.8배(512 B, 1/1/1)로 우위이나 수요가 병목이 아니며, 같은 Redis는 tool-runtime 멱등 기록(ADR-0046·0051)과 공유되어 장애 영향 범위 확대. Redis 문서상 비동기 복제는 failover 시 확인된 쓰기 유실 가능([복제](https://redis.io/docs/latest/operate/oss_and_stack/management/replication/)), AOF `everysec`는 최대 1초 유실([영속성](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/)). 네이티브 DLQ·maxReceiveCount 부재로 직접 구현(약 15줄 + 시험). 게이트 기술 용도 변경은 새 ADR 필요(ADR-0046·0051은 멱등 기록 용도) |
| 상위: SNS+SQS fan-out(L3), Kafka/Kinesis(L4) | 보류: 독립 소비자 2개 이상·재생 요구 0건 (상향 조건 미충족) |
| SSM 대체: PostgreSQL·Redis·파일 | 기각: 읽기 p50 0.1~0.3 ms로 SSM 1.0 ms보다 3~10배 빠르나 수요가 1.0 TPS 백그라운드. 구조적 결합이 결정: 장애 주입·복원, Incident Intelligence 이력·조치·온톨로지가 SSM API(`GetParameterHistory`, `PutParameter`)에 결합. 대체 시 읽기 어댑터(83줄)보다 제어면 38개 파일(실험 15 + intelligence 소스 15 + 시험 8) 재작성이 필요 |
| Bedrock 대체: PG 전문·하이브리드 검색 | 보류: 이미 `search-pg` 존재(ADR-0044). Bedrock 품질·지연·비용 측정 0건이라 비교 불가. 판단은 실측 뒤 |
| 선택 | SQS·SSM·Floci 유지, Bedrock 변경 없이 보류. 대체 권고 0건 |
| 상향·재검토 조건 | 아래 `## 남은 한계`의 재검토 표 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| SQS(Floci) 유지 (선택) | 계약·관측·trace·DLQ 기구축(ADR-0002·0010·0011·0067), 실제 AWS와 API 동일, 설정은 속성 1개 | 단건 처리량 최저(341 msg/s), 자연 중복 미재현, 메모리 저장 | 위 측정 2~4 |
| PostgreSQL outbox + `SKIP LOCKED` | 컨테이너 0개 추가, 쓰기와 같은 트랜잭션 가능, 발행 단계 `event_id` 중복 제거 100/200, redrive SQL 1문 | llm-gateway DB 부재, 메시지당 죽은 튜플 2개, 큐 깊이 조회 O(n), 폴링 지연 하한 | 지연 4.8~55.1 ms, 처리량 892~17,321 msg/s |
| Redis Streams consumer group | 최저 지연(1.8 ms), 높은 단건 처리량, fan-out 소비자 그룹 구조 | 비동기 복제 유실 창, 네이티브 DLQ 부재, XACK 뒤 삭제 별도(XDEL), 공유 Redis 장애 영향 확대 | 지연 1.8 ms, 처리량 1,296~14,668 msg/s |
| SSM → PG·Redis·파일 | 지연 0.1~0.3 ms | 제어면 결합 38개 파일, 이력 API 상실 | 위 측정 5 |
| Bedrock 유지 (선택, 변경 없음) | 사용 시 관리형 RAG, 상시 비용 0 | 실측 0건 | 미측정 |
| Floci 유지 (선택) | 계정·비용 없음, SQS+SSM 단일 컨테이너 | 저장 모드 memory, SSM 이력 5개, 한도 미강제 | 위 측정 6 |
| 현상 유지(미도입) | 변경 0건 | 위 한계 존속 | — |

## 선정 이유

1. SQS: 3개 후보 모두 유실 0·중복 0·DLQ 5/5·redrive 5/5. 성능 우위(Redis·PG가 SQS 대비 지연 동급~낮음, 처리량 2.2~4.9배)는 실제 수요 대비 2,912배 여유(SQS 단건 최저 기준) 안에서 결정 요인이 아님. 대체 시 이득은 측정되지 않았고, 이미 구축한 DLQ·지표·trace·계약 시험(교체 대상 main 673줄, 시험 964줄)을 재작성해야 함. R13 기준 하위 단계(L1 PG outbox)의 한계가 target 시나리오에서 측정으로 입증된 바 없고, 상위(L3·L4)의 상향 조건도 미충족이므로 현 단계 유지.
2. SSM: 지연 열세(1.0 ms 대 0.1~0.3 ms)는 요청 경로 밖(5 s 주기 백그라운드 조회)이라 영향 0. 결정 요인은 구조: SSM API가 장애 주입·복원, 변경 이력, 조치 실행기의 계약. 읽기 어댑터만 교체하는 부분 대체는 쓰기·이력 측과 값 불일치 위험이 있어 구조적 이득 0건.
3. Floci: SQS와 SSM을 한 컨테이너가 제공하므로 하나만 대체해도 컨테이너 감소 0. 충실도 한계(저장 모드, SSM 이력 5개, 한도 미강제, 자연 중복 미재현)는 대체 근거가 아니라 후속 설정 점검 대상.
4. Bedrock: 실호출 0건이라 비교 불가. 어댑터는 지연 import이고 상시 비용·프로세스 0이므로 유지 비용 0. ADR-0044 상향 조건(동일 평가셋 Recall@10, P95, 비용) 측정 전 확대 금지.

### 요구사항별 평가

| 요구 | SQS(현행) | PG outbox | Redis Streams |
| --- | --- | --- | --- |
| 멱등 | 소비자 `processed_event` 필수. 표준 큐 발행 중복 제거 0건(200/200) | 소비자 멱등 여전히 필요(lease 만료 재전달). 발행 단계 unique 제거 100/200 | 소비자 멱등 필요. 발행 중복 제거 0건(200/200) |
| DLQ·redrive | 네이티브, 시험 통과 | 직접 구현(SQL), 시험 통과 | 직접 구현(약 15줄), 시험 통과 |
| 관측 지표 | 기구축(gauge·process duration·중복) | 재구현. 깊이 조회는 테이블 크기에 비례 | 재구현. `redis_exporter` 스트림 지표 사용 여부 미확인 |
| trace 전파 | `traceparent` 메시지 속성 + `SqsConsumerTracing`(69줄) + `MessageTraceContext` 구축 완료 | 열 1개와 어댑터 재작성, `MessageTraceContext` 재사용 | 스트림 필드와 어댑터 재작성, `MessageTraceContext` 재사용 |
| 운영 복잡도 | Floci 컨테이너 유지(SSM과 공유) | 컨테이너 0 추가, DB 신설 또는 공유, vacuum 부하 | 컨테이너 0 추가, 공유 Redis 장애 반경 확대 |
| R2·R13 | 허용 목록 내 | 하위 단계(L1), 게이트 아님 | 게이트(Redis): 현 accepted ADR은 멱등 기록 용도. 메시지 버스 용도는 새 ADR 필요 |
| 서비스별 DB 원칙 | 유지 | llm-gateway DB 신설 필요 | 영향 0건(DB 아님) |

## 도입 결과

- 서비스 코드·계약·Compose·인프라 변경 0건 (평가 전용). 대체 권고 0건
- 산출물: 측정 도구 `experiments/tools/queue_bench.py`, 원시 데이터 `docs/evidence/2026-12-11/aws-review/`, 보고서 EXP-0105
- 측정 객체 정리: 큐·Redis 키·임시 DB·임시 SSM 파라미터·임시 파일, 이름 접두사 `bench_`, 실행 종료 시 이 실행이 만든 것만 삭제. 종료 후 잔여 0건(큐 목록 비어 있음, Redis 키 0, 임시 DB 0, `/tmp` 파일 0)

## 트레이드오프

- 유지 결정의 비용: Floci 저장 모드·SSM 이력 한도·한도 미강제 한계 존속. 실제 AWS 요청 수 월 약 177만(가정)으로 무료 한도 초과 예상
- 측정 방법의 비용: Python 클라이언트가 서버보다 먼저 포화하는 조건의 가능성 때문에 Redis·PG의 높은 배치 처리량은 하한. 절대값 일반화 금지

## 남은 한계

- 실제 AWS SQS·SSM·Bedrock 호출 0건: 실제 AWS의 지연·처리량·자연 중복·순서·한도는 미측정. 위 Floci 수치는 실제 AWS 성능의 예측값이 아님
- 호스트 부하(load average 6.25)와 Colima VM 공유로 반복 간 편차 존재. 반복 3회, 신뢰구간 미산출
- Floci 재시작 시 큐·SSM 값 소실은 추정(문서와 파일 목록 기반), 재시작 시험 미실행
- 배치·동시성 외 조건(대용량 메시지 > 4 KiB, 큐 적체 100만 건, 소비자 장애 중 적체 증가)과 Redis failover 중 유실률 미측정(장애 주입 금지 범위)
- SQS CloudWatch 지표(`ApproximateAgeOfOldestMessage` 등)와 Bedrock 지연·비용 미측정
- PG outbox는 lease 방식 한 가지만 측정(트랜잭션 유지 방식 미측정)

### 재검토 조건

| 대상 | 조건 | 기준 |
| --- | --- | --- |
| SQS → Redis Streams·SNS+SQS | 같은 이벤트의 독립 소비자 2개 이상, 또는 재생 요구 | 기술 단계표 L3 상향 조건 |
| SQS → PG outbox(전단 보강) | 발행 실패 카운터 `messaging.client.sent.messages{error.type}` > 0 이 실제로 관측되고 유실이 쿼터 정합성에 영향 | 현재 0건(4,136건 중) |
| SQS 성능 | 지속 수신율이 측정 한계(341 msg/s)의 10 % 초과 | 목표값(가정): 약 34 msg/s, 현재 수요의 약 290배 |
| SSM | 실제 AWS 전환(Phase 8) 시 인스턴스 수 × 조회 빈도 재산정 | 표준 40 TPS 합산 한도, 현재 1.0 TPS |
| Bedrock | 동일 평가셋 Recall@10·P95·비용 측정 | ADR-0044 상향 조건 |
| Floci | 저장 모드 변경과 SSM 이력 한도 상향의 효과 시험 | 별도 승인 필요(아래 후속 제안) |

## 후속 제안 (미실행, 승인 대기)

| 제안 | 근거 | 위험·비고 |
| --- | --- | --- |
| `FLOCI_SERVICES_SSM_MAX_PARAMETER_HISTORY`를 100으로 상향 | AWS 최대 100 대 Floci 기본 5. 이력 조회 충실도 | 인프라 설정 변경, 공유 스택 재시작 필요, 효과 미측정 |
| Floci 저장 모드를 `persistent` 또는 `hybrid`로 변경 검토 | 기본 `memory`. 재시작 시 큐 메시지·SSM 변경값 소실 추정 | 재시작 시험과 init 훅 상호작용(기존 파라미터 보존 로직) 확인 선행 |
| 대체 권고 0건이므로 마이그레이션 구현 제안 0건 | — | 아래 변경 범위 추정은 참고 한정 |

## 대체 시 변경 범위 추정 (참고, 미권고)

가장 유리한 후보(Redis Streams)를 가정한 코드 범위. 측정이 아닌 줄 수 기반 추정(`code-touch-estimate.txt`, `wc -l`).

| 영역 | 교체 대상 | 줄 수 |
| --- | --- | --- |
| usage-service 소비 | `SqsModelUsageEventPoller` 262, `SqsConsumerTracing` 69, `SqsQueueDepthSampler` 109, `AwsProperties`·`UsageEventsProperties` 44 (`ModelUsageEventListener` 120·`MessageDisposition` 9는 전송 비종속이라 유지) | 484 |
| usage-service 시험 | poller·tracing·sampler 시험과 AWS JSON 서버 대역, 통합 시험 | 712 |
| llm-gateway 발행 | `SqsModelUsageEventPublisher` 128, `TracedModelUsageEventPublisher` 61 (포트 `ModelUsageEventPublisher`는 유지) | 189 |
| llm-gateway 시험 | 발행 시험과 AWS JSON 서버 대역 | 252 |
| 빌드 | usage-service·llm-gateway `build.gradle.kts`: `awssdk:sqs` 제거, Redis 클라이언트 추가 (현재 게이트 기술 해당 서비스 미사용) | 2개 파일 |
| 관측 | `aiops_sqs_queue_messages` 이름 의존: `infra/prometheus/rules/target-system.yml` 3곳, Grafana `target-system.json` 8곳, `InfraMetricsTool` 7곳 | 18곳 |
| shared-ssm·agent-orchestrator·tool-runtime | SSM은 유지하므로 변경 0. tool-runtime은 SQS·SSM 미사용 | 0 |

계약 선행 순서(가정 절차): ① `contracts/events/model-usage-recorded.v1.schema.json` 불변 확인과 전송 바인딩(스트림 키·필드·`traceparent`) 기술 → ② Redis 용도 확장 ADR accepted(단계 검토 포함) → ③ 발행·소비 어댑터를 기존 포트 뒤에 추가하고 설정 플래그로 선택 → ④ 이중 발행·SQS 소비 유지 상태에서 Redis 소비 병행(소비자 멱등 덕에 중복 안전) → ⑤ 전환. 롤백: 플래그를 SQS로 되돌림(큐·DLQ 유지, Redis 스트림 보존). 이 절차의 이중 경로 안전성은 미시험.

## 재현 조건

- 코드 버전: `a9e23dcb`(브랜치 `main`) + 미커밋 변경
- 환경: Compose 프로젝트 `aiops` 실행 중, `floci/floci:2.5.0-compat`, `redis:7.4-alpine`(`appendfsync everysec`), `postgres:17`(`synchronous_commit on`, `fsync on`). 호스트 macOS arm64, Python 3.13.16, boto3 1.44.22, psycopg 3.3.10, redis-py 8.2.0 (`env.jsonl`)
- 선행: `make up`. LLM·장애 주입 불필요

```bash
uv run --script experiments/tools/queue_bench.py all --repeats 3 --n-burst 2000 --n-latency 400 --rate 50 --out docs/evidence/2026-12-11/aws-review
uv run --script experiments/tools/queue_bench.py summary --out docs/evidence/2026-12-11/aws-review
uv run --script experiments/tools/queue_bench.py cleanup   # 접두사 bench_ 잔여물 정리
```

- 실제 수요: `docs/evidence/2026-12-11/aws-review/prod-metrics/` (Prometheus 쿼리 `sum by (error_type)(messaging_client_sent_messages_total)` 등)
- 충실도 읽기 전용 확인: `floci-readonly-probe.txt`, `floci-storage-state.txt`
- 결합 파일 목록: `coupling.txt`, `code-touch-estimate.txt`
- 근거 문서: [SQS 표준 큐](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/standard-queues.html), [Floci SQS](https://floci.io/floci/services/sqs), [Parameter Store 처리량](https://docs.aws.amazon.com/systems-manager/latest/userguide/parameter-store-throughput.html), [PostgreSQL `SELECT … FOR UPDATE SKIP LOCKED`](https://www.postgresql.org/docs/17/sql-select.html), [Redis Streams](https://redis.io/docs/latest/develop/data-types/streams/), [transactional outbox](https://microservices.io/patterns/data/transactional-outbox.html)
