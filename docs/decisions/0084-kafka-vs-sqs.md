---
id: ADR-0084
title: 사용량 이벤트 경로의 Kafka API 브로커 도입 평가 (SQS 유지, Kafka는 측정 트리거 뒤 단계)
status: proposed
tech: [kafka]
date: 2026-12-12
phase: Phase 16
supersedes:
---

## 문제

- ADR-0079는 SQS의 대체 후보를 PG outbox·Redis Streams로만 측정하고 상위 단계(L3 SNS+SQS, L4 Kafka)는 "독립 소비자 2개 이상·재생 요구 0건"으로 보류. Kafka 자체의 측정 0건
- 재생(과거 이벤트 재독)과 키 단위 순서는 SQS가 제공하지 않는 성질이고 PROJECT.md §10.2는 처리량이 낮아도 재생·독립 소비가 Kafka 도입 근거가 됨을 명시. 이 성질이 이 저장소의 사용량 이벤트 경로에 실제로 필요한지, 필요하면 얼마의 비용인지 판단 불가
- 판단 대상: 사용량 이벤트(`ModelUsageRecorded`, llm-gateway → usage-service)를 Kafka API 브로커로 옮길지, SQS 유지 + 보류 조건을 둘지, 기각할지
- R2: `kafka`는 `GATED_TECH`. 운영 Compose 도입은 accepted ADR 필수. 이 ADR은 `proposed`이며 Compose·서비스 코드 변경 0건

## 기존 방식

| 항목 | 현황 | 근거 |
| --- | --- | --- |
| 전송 | SQS(Floci 에뮬레이터) 표준 큐 `model-usage-events`, VisibilityTimeout 30 s, DLQ maxReceiveCount 5, 보존 345,600 s | `infra/aws/init/ready.d/01-aiops-target-resources.sh`, ADR-0079 |
| 계약 | `contracts/events/model-usage-recorded.v1.schema.json`: `event_id` uuid, 소비자 `event_id` 멱등, **순서 가정 금지** | 계약 `description` |
| 발행자 | llm-gateway `SqsModelUsageEventPublisher`(발행 실패 시 이벤트 유실·경고, Outbox 없음) | ADR-0079 |
| 소비자 | usage-service **단일 소비자**(`SqsModelUsageEventPoller` → `ModelUsageEventListener`, `processed_event` unique로 멱등). 독립 소비자 그룹 0개 | `target-system/services/usage-service/.../reservation/api` |
| Incident Intelligence | 이 이벤트를 **소비하지 않음**. 알림은 HTTP 수신 → PG 작업 테이블(`FOR UPDATE SKIP LOCKED`, E2). 온톨로지 `topology.toml`이 `queue:model-usage-events`를 의존 위상으로 기술할 뿐 | `intelligence/src` grep(SQS·`model-usage` 참조 0건), `topology.toml:39,47,97`, EXP-0011 |
| 재생 원본 | 사용량 기록의 원본은 usage-service DB(`usage` 기록, `processed_event`). 이벤트를 다시 흘릴 필요가 생겨도 DB에서 재구성 가능한 형태 | ADR-0010 |
| 실제 수요 | 평균 0.1171 msg/s(일 10,117건), 평균 처리 19.79 ms, 적체·DLQ 0건 | `docs/evidence/2026-12-11/aws-review/prod-metrics/` |

## 측정 근거

원시 데이터: `docs/evidence/2026-12-12/kafka-vs-sqs/`. 보고서: EXP-0110. 같은 `queue_bench.py` 하네스로 SQS(Floci)·PG outbox·Redis Streams(버려지는 `bench-redis`)·Apache Kafka 4.1.0(KRaft 단일 브로커, 힙 512 MiB)·Redpanda v25.2.10 측정. 반복 3회, 512 B, 유실·중복 전 후보 0(90회 처리량 실행 828,000건).

**절대값 경고: SQS 수치는 Floci 에뮬레이터 값이며 실제 AWS SQS 성능이 아님. 측정 중 호스트 load average 14.75~52.71(EXP-0105는 6.25)이라 EXP-0105 절대값과 비교 금지. 같은 실행 안의 상대 비교만 유효.**

### 1. 같은 실행 안의 상대 비교 (512 B, 중앙값)

| 지표 | SQS(Floci) | PG outbox | Redis Streams | Kafka `acks=all` | Kafka `acks=1` | Redpanda |
| --- | --- | --- | --- | --- | --- | --- |
| 지연 수신 p50 / p95 ms (50 msg/s) | 20.5 / 151.3 | 17.6 / 84.1 | 6.1 / 90.2 | 6.1 / 24.3 | 7.9 / 45.0 | 5.3 / 52.8 |
| 종단 간 msg/s, 20,000건 1/1/10 | 1,210 | 1,364 | 6,154 | 1,221 | 1,147 | 3,170 |
| 종단 간 msg/s, 20,000건 4/4/10 | 3,351 | 4,832 | 11,609 | 3,580 | 4,927 | 8,182 |
| 같은 키 순서 역전(20,000건, 키 16개) | 223~253 | 816~1,365 | 70~166 | **0** | — | **0** |
| 처음부터 재독(20,000건 보존 뒤 새 그룹, 1 소비자) | 불가 | 0.9 s(보존 변형) | 2.5 s(보존 변형) | 2.8 s | — | 0.7 s |
| 소비자 정지 3 s 뒤 적체 해소(1,000 msg/s) | 1/3회만 3.2 s | 2.2 s | 0.7 s | 못함 0/3(동기 커밋), 0.1 s(비동기 커밋) | — | 0.6 s |
| 브로커 최대 메모리 | 공유 Floci 59~151 MiB | 공유 PG 208~250 MiB | 최대 11 MiB | 약 521 MiB, cgroup 1 GiB 도달 | 동일 | 125 MiB |

- 처리량·지연: 이 조건에서 Kafka의 우위는 **관측되지 않음**. 동기 커밋 Kafka는 SQS와 같은 처리량 대역, Redis Streams가 최고
- 상한 참고: Kafka 배포본 JVM 도구(GIL 없음, 4 파티션, 1회): 생산 512 B `acks=all` 109,517 rec/s, 소비 183,999 rec/s. 최대 속도 포화 부하라 지연 비교 불가
- Kafka 고유로 확인된 성질: 같은 키 순서 0 역전, 새 그룹의 처음부터 재독 가능(보존 로그). 둘 다 SQS 표준 큐에 부재
- 같은 `event_id` 발행 중복: Kafka·Redpanda 200/200 전달(응용 중복은 막지 못함). 소비자 멱등 필요는 불변
- 미실행 격자(시간 제한): 4,096 B, 200 msg/s, 배치 1, 생산자 16, 100,000건 폭주와 재생. 실행기 구현 완료(EXP-0110 `한계`)

### 2. 공식 문서의 SQS 한도 (실제 AWS, 미측정, 문서 인용)

| 항목 | 한도 | 출처 |
| --- | --- | --- |
| 표준 큐 처리량 | 동작(`SendMessage`·`ReceiveMessage`·`DeleteMessage`)당 초당 호출 수 "매우 높음, 사실상 무제한" | [SQS 할당량: 메시지](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/quotas-messages.html) |
| FIFO 큐 | 파티션당 동작별 300 TPS(고처리량 모드 미사용). 배치 사용 시 동작별 3,000 msg/s(10건 × 300 호출) | 같은 문서 |
| FIFO 고처리량 모드 | 비배치 호출 기준 US East(N. Virginia)·US West(Oregon)·Europe(Ireland) 최대 70,000 TPS, 일부 리전은 이보다 낮음(US East(Ohio)·Europe(Frankfurt) 19,000 TPS) | 같은 문서 |
| 메시지 크기 | 최대 1,048,576 B(1 MiB). 이전 256 KiB 한도는 현재 문서 기준으로 1 MiB로 상향. 그 이상은 Extended Client Library(S3 참조) | 같은 문서(확인일 2026-12-12) |
| 보존 | 기본 4일, 최소 60 s, **최대 1,209,600 s(14일)** | 같은 문서 |
| 재생 | 삭제된 메시지를 다시 읽는 API 부재. `DeleteMessage`는 메시지를 큐에서 제거하고 보존 기간을 넘긴 메시지는 자동 삭제([API 레퍼런스](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/APIReference/API_DeleteMessage.html)). DLQ 재이동(`StartMessageMoveTask`)은 DLQ 안의 메시지에 한정 | 위 링크 |
| Kafka 재독 | 소비자가 오프셋을 되감아 재소비 가능 | [Kafka 설계 문서](https://kafka.apache.org/41/design/design/) |

### 3. 이 프로젝트의 트래픽과 가정 수요 (Little의 법칙 L = λW, PROJECT.md §10.4 방식)

W는 측정 평균 처리 시간 19.79 ms(`prod-metrics`). 아래 1,000·10,000 msg/s는 **가정**(측정 아님). 크기 512 B 가정(계약 필드 전부 약 0.5 KiB).

| 항목 | 현재(측정 λ=0.1171) | 가정 1,000 msg/s | 가정 10,000 msg/s |
| --- | --- | --- | --- |
| 동시 처리 중 메시지 L = λW | 0.0023 | 19.79 | 197.9 |
| 일 메시지 수 | 10,117 | 86,400,000 | 864,000,000 |
| 로그 증가율(512 B) | 60 B/s, 약 5 MB/일 | 0.512 MB/s, 약 44 GB/일 | 5.12 MB/s, 약 442 GB/일 |
| 14일 보존 용량(512 B) | 약 73 MB | 약 0.62 TB | 약 6.2 TB |
| SQS 요청 수(송신·수신·삭제 각 1회, 배치 10 가정) | 0.35 호출/s(미배치 3 호출/메시지) | 300 호출/s | 3,000 호출/s |
| Floci 측정 처리량(3,351 msg/s, 20,000건 4/4/10) 대비 | 약 3.5e-5배 | 0.30배 | 2.98배(초과) |
| SQS 표준 큐(문서) | 한도 대비 무시 | 한도 내(사실상 무제한) | 한도 내(사실상 무제한) |
| 소비자 병렬도 필요(처리 19.79 ms, 가동률 60% 가정) | 1 | 약 33 | 약 330 |

- 요약: 현재 수요는 SQS·PG·Redis·Kafka 어느 쪽이든 병목이 아님. 1,000 msg/s는 **실제 SQS 표준 큐 한도 안**이고 Kafka 없이 가능. 10,000 msg/s에서 비로소 에뮬레이터(Floci) 한계를 넘지만 이는 Floci의 한계이며 실제 AWS 표준 큐의 한계가 아님. 이 규모에서 Kafka는 14일 보존 시 6.2 TB로 디스크 설계가 필요해짐(Kafka 비용 항목)
- 현재 수요 대비 비율: 측정 수요 0.1171 msg/s는 Floci 20,000건 4/4/10 처리량(3,351 msg/s, EXP-0110)의 약 1/28,600

## 요구사항

| 요구 | 기준 | 근거 |
| --- | --- | --- |
| 멱등 | 같은 `event_id` 재전달에도 사용량 변화 0 | ADR-0010, 계약 |
| DLQ·redrive | 처리 실패 5회 뒤 DLQ, 재처리 경로 | ADR-0002·0010 |
| 관측·trace | 수신·실패·적체 지표, `traceparent` 전파 | ADR-0011·0067 |
| 운영 복잡도 | 컨테이너 수 증가 0 우선, 서비스별 DB 원칙 유지 | ADR-0002, ADR-0081 |
| 재생 필요성 | 사용량 이벤트의 재독이 실제 요구인지(독립 소비자 2개 이상, 새 분석 알고리즘 재처리) | PROJECT.md §10.2, 기술 단계표 L3·L4 |
| 게이트 | `kafka`는 accepted ADR 필수(R2), 단계적 도입(R13) | `tools/guardrails/guardrails.py` |

## 단계 검토

| 단계 | 기술 | 검토 결과 | 상향 조건 |
| --- | --- | --- | --- |
| L2 **현재(대상 시스템)** | SQS(Floci), 표준 큐 | 유지. 현재 수요 0.1171 msg/s, 독립 소비자 1개, 재생 요구 0건. 가정 1,000 msg/s도 실제 표준 큐 한도 안. 요구(멱등·DLQ·trace) 기구축(ADR-0002·0010·0011·0067) | 아래 `재검토 조건` |
| 하위: PG outbox (L1) | PostgreSQL `SKIP LOCKED` 작업 테이블 | 기각(대체 용도), 보류(전단 보강 용도). ADR-0079 결론 유지: llm-gateway에 DB 없음, 메시지당 죽은 튜플 2개. 이번 측정에서도 유실·중복 0, 20,000건 4/4/10 4,832 msg/s, 보존 변형 재독 0.9 s로 **재생은 L1에서도 가능**(확인 뒤 삭제하지 않는 설계 필요) | 발행 유실 카운터 > 0 관측 시 전단 보강 |
| 동급 대체: Redis Streams | consumer group | 기각(ADR-0079 유지). 이번 측정 최고 처리량(11,609 msg/s)·적체 해소 0.7 s이나 공유 Redis 장애 반경, 네이티브 DLQ 부재. 재생은 `XDEL` 생략 시 가능(2.5 s) | 별도 ADR |
| L3 | SNS + SQS fan-out | 보류(상향 조건 미충족). 독립 소비자 2개 이상이 먼저 필요해질 때 Kafka보다 낮은 단계. 실제 AWS에서 소비자별 SQS 큐 추가만으로 fan-out 가능(코드 변경 최소) | 독립 소비자 2개 이상 |
| L4 상위: Kafka (Apache Kafka 4.1.0 KRaft) | 로그 기반 브로커, 파티션·소비자 그룹 | **보류(트리거 뒤 단계)**. 측정으로 확인된 고유 이점: 같은 키 순서 0 역전, 보존 로그의 새 그룹 재독(20,000건 2.8 s). 처리량·지연 우위는 이 조건에서 관측 안 됨. 비용: 컨테이너 +1(힙 512 MiB, cgroup 1 GiB 도달), 코드 약 1,640줄 교체(아래), 메시지별 확인·DLQ·visibility timeout 부재(재구현). 현재 이 이점을 쓸 소비자 0개 | 아래 `재검토 조건`의 트리거 중 하나 |
| 대체: Redpanda | Kafka API 호환 단일 바이너리 | 보류(Kafka 채택 시 비교 후보). 같은 클라이언트에서 메모리 125 MiB(Kafka 약 521 MiB의 약 1/4), 처리량·재독이 Kafka보다 높거나 같게 측정(20,000건 4/4/10 8,182 msg/s, 재독 0.7 s)되나 단일 노드·반복 3·혼잡 호스트 조건이라 일반화 금지. 같은 게이트(`kafka` 키가 `redpanda`도 포함), 라이선스(BSL)·운영 성숙도 미평가 | Kafka 도입 ADR 단계에서 재측정 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| SQS(Floci) 유지 + 트리거 설정 (선택) | 계약·관측·trace·DLQ 기구축, 컨테이너 0 추가, 실제 AWS 표준 큐 한도(문서) 안 | 재생 불가, 키 순서 없음, Floci 메모리 저장 | 지연 p50 20.5 ms(혼잡 호스트), 처리량 1,210~3,351 msg/s(Floci) |
| Kafka 즉시 도입 | 키 순서, 재독, 독립 소비자 그룹, JVM 상한 109,517 rec/s | 컨테이너 +1(약 521 MiB, 한도 1 GiB), 코드 약 1,640줄, DLQ·재전달 시간 제한 재구현, 운영(오프셋·파티션·보존) | 위 표 1. 우위는 순서·재독에 한정 |
| Redpanda | Kafka API, 메모리 1/4 | 같은 코드 비용, 라이선스·성숙도 미평가 | 메모리 125 MiB, 8,182 msg/s |
| 보존 변형 PG/Redis(재생만 필요할 때) | 컨테이너 0 추가, 재독 0.9~2.5 s | 확인 뒤 삭제하지 않는 설계, 용량 관리 직접 | 재독 확인 |
| 현상 유지(미도입, 트리거 미설정) | 변경 0 | 재생 요구 발생 시 판단 지연 | — |

## 선정 이유

1. 처리량이 근거가 아님: 현재 수요 0.1171 msg/s는 이번 같은 실행의 Floci 처리량(3,351 msg/s, 20,000건 4/4/10)의 약 1/28,600. 가정 1,000 msg/s도 SQS 표준 큐 문서상 한도 안. Kafka가 필요한 수준은 문서 한도가 아니라 10,000 msg/s 이상에서 에뮬레이터 한계를 넘는 경우뿐이고 실제 AWS에서는 SQS 표준 큐로 처리 가능
2. 재생·독립 소비는 Kafka의 진짜 근거이나 이 저장소에는 **현재 요구 0건**: 소비자는 usage-service 하나, Incident Intelligence는 이 이벤트를 소비하지 않음, 재처리 원본은 usage DB. PROJECT.md §10.2의 "저 TPS라도 재생·독립 소비가 근거" 조건 미충족
3. 이번 측정으로 확인된 Kafka 이점은 키 순서와 재독 가능성. 둘 다 SQS FIFO(메시지 그룹) 또는 보존 변형 PG/Redis로 낮은 단계에서 일부 대체 가능(R13). 재독만을 위한 Kafka 도입은 단계 건너뛰기
4. 비용이 비대칭: 컨테이너 +1(힙 512 MiB, 한도 1 GiB), 교체 대상 코드 약 1,640줄(ADR-0079 추정 재사용: usage-service 소비 main 484 + 시험 712, llm-gateway 발행 main 189 + 시험 252), 계약 전송 바인딩 수정(계약 선행), 가드레일 `kafka` accepted ADR + `infra/inventory.toml` 등재 + 이미지 해시 고정. 이점을 쓸 소비자가 0개인 상태에서 비용만 발생
5. 따라서 **Kafka 도입 기각이 아니라 보류**: 아래 측정 가능한 트리거 중 하나가 관측되면 이 ADR을 재측정(같은 하네스)하고 accepted 후보로 올림

### 요구사항별 평가

| 요구 | SQS(현행) | Kafka | Redpanda |
| --- | --- | --- | --- |
| 멱등 | 소비자 `processed_event` 필수 | 동일(응용 중복 200/200 전달) | 동일 |
| DLQ·redrive | 네이티브 | 없음: 재시도 토픽·DLQ 토픽 직접 구현 | 동일 |
| 메시지별 재전달·visibility | 네이티브 | 없음: 오프셋 커밋 단위(배치), 개별 재시도는 별도 설계 | 동일 |
| 순서 | 표준 큐 미보장 | 키 단위 0 역전(측정) | 동일(측정) |
| 재생 | 불가(문서) | 가능(측정, 20,000건 2.8 s) | 가능(측정, 0.7 s) |
| 운영 복잡도 | Floci 공유 | 컨테이너 +1, 파티션·보존·오프셋 | 컨테이너 +1 |
| R2·R13 | 허용 목록 내 | 게이트(accepted ADR 필요) | 게이트 |

## 도입 결과

- 서비스 코드·계약·Compose·인프라·`infra/inventory.toml` 변경 0건(평가 전용). **R2에 따라 `infra/compose.yaml`에 Kafka 미추가**
- 산출물: `experiments/tools/queue_bench.py`의 `kafka`·`kafka-summary` 명령(기존 백엔드·결과 형식 호환, PEP 723 의존성 `confluent-kafka>=2.6` 추가), 원시 데이터 `docs/evidence/2026-12-12/kafka-vs-sqs/`, 보고서 EXP-0110
- 측정 객체 정리: `bench-kafka`·`bench-redpanda`·`bench-redis` 컨테이너(`--rm`, 종료 시 `docker rm -f`), `bench_` 토픽·큐·키·임시 DB. 종료 후 `docker ps -a --filter name=bench-` 0건

## 트레이드오프

- 보류의 비용: 재생이 필요해지는 시점에 도입·마이그레이션 작업(코드 약 1,640줄, 계약 바인딩, 이중 발행 기간)이 그때 발생. 트리거를 수치로 두어 판단 지연 최소화
- 즉시 도입 대비 이점: 컨테이너 +1과 약 1,640줄 교체 비용을 이점 사용 소비자 없이 부담하는 상황 회피
- 측정 방법의 비용: Python 스레드 클라이언트의 동기 `flush()` 발행이 Kafka 배치 이점을 가림(JVM 도구 109,517 rec/s와 약 20배 격차는 클라이언트 한계 증거). 따라서 "Kafka가 SQS보다 느리지 않다"가 아니라 "이 하네스에서 우위가 안 보인다"가 정확한 표현

## 남은 한계

- SQS 값은 Floci 에뮬레이터 값. 실제 AWS SQS 지연·한도·자연 중복·순서 미측정. 문서 한도는 인용만(확인일 2026-12-12, 메시지 크기 상한이 256 KiB에서 1 MiB로 문서 기준 상향됨)
- 호스트 load average 14.75~52.71 공유로 지연 p95·p99 신뢰 낮음, 반복 3회, 신뢰구간 미산출. EXP-0105와 절대값 비교 불가
- 미실행: 4,096 B, 200 msg/s, 배치 1, 생산자 16, 100,000건 폭주·재생, 정지 5 s 적체 전체 격자, Kafka 브로커 장애·복제·리더 선출·장기 보존·디스크 사용량·다중 브로커
- Redpanda 라이선스·성숙도·운영 비용 미평가. Kafka와 Redpanda 선택은 도입 ADR 단계 과제
- SQS FIFO(메시지 그룹 ID)의 순서 보장·처리량은 이번 실행에서 미측정(문서 한도만)
- 1,000·10,000 msg/s는 가정 수요. 이 규모로의 확장 계획은 문서에 부재

### 재검토 조건 (트리거)

| 트리거 | 기준 | 현재 값 | 다음 단계 |
| --- | --- | --- | --- |
| 독립 소비자 증가 | 같은 `ModelUsageRecorded`를 usage-service 외에 독립 소비자 1개 이상 추가(감사 기록·분석·평가) | 소비자 1, 추가 요구 0건 | 먼저 L3 SNS+SQS fan-out 측정, 한계 시 Kafka |
| 재생 요구 | 새 분석 알고리즘·집계 재계산이 usage DB가 아닌 이벤트 재처리를 요구하고 SQL 재구성이 불가 | 0건(원본 DB 존재) | 먼저 보존 변형 PG(L1) 측정, 한계 시 Kafka |
| 키 단위 순서 | 같은 예약·워크스페이스 이벤트의 순서가 정합성 요건이 되어 계약의 "순서 가정 금지" 변경 | 0건 | 먼저 SQS FIFO 측정 |
| 지속 처리량 | 실제 AWS 표준 큐 기준 지속 수신율이 목표값(가정) 300 msg/s 초과(SQS 한도가 아닌 소비자 병렬도·비용 기준) | 0.1171 msg/s | 소비자 병렬화 먼저, 그다음 Kafka |
| 적체 | 소비 용량 부족으로 적체가 N분 이상 지속(`aiops_sqs_queue_messages` 알림) | 0건 | 소비자 병렬화 먼저 |

위 트리거 중 하나가 관측되면 같은 하네스(`queue_bench.py kafka`)로 해당 조건을 재측정한 뒤 이 ADR을 갱신하거나 후속 ADR을 `proposed`로 작성한다.

## 재현 조건

- 코드 버전: `69d9757`(`main`) + 미커밋 변경
- 환경: Compose 프로젝트 `aiops` 실행 중(장애 주입 0건), Colima VM 10 CPU·12.64 GiB, `apache/kafka:4.1.0`, `docker.redpanda.com/redpandadata/redpanda:v25.2.10`, `redis:7.4-alpine`, `floci/floci:2.5.0-compat`, `postgres:17`. 호스트 macOS arm64, Python 3.13.16, confluent-kafka 2.16.2 (`env-kafka.jsonl`)

```bash
uv run --script experiments/tools/queue_bench.py kafka --repeats 3 --phases lite,latency,backpressure,replay,ordering,dedupe,perf --out docs/evidence/2026-12-12/kafka-vs-sqs
uv run --script experiments/tools/queue_bench.py kafka-summary --out docs/evidence/2026-12-12/kafka-vs-sqs
uv run --script experiments/tools/queue_bench.py cleanup
docker ps -a --filter name=bench-   # 0건
```

- 근거 문서: [SQS 할당량](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/quotas-messages.html), [SQS DeleteMessage](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/APIReference/API_DeleteMessage.html), [Kafka 설계](https://kafka.apache.org/41/design/design/)
