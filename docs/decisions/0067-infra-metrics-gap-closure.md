---
id: ADR-0067
title: 인프라 지표 공백 해소 - SQS 적체·컨테이너 자원·알림 상태
status: accepted
tech: []
date: 2026-12-09
phase: Phase 16
supersedes:
---

## 문제

- ADR-0066 `## 남은 한계` 4건 중 3건: SQS 큐 적체, 컨테이너 CPU·메모리, Alertmanager 알림 상태 조회 경로 0건
- Floci(AWS 에뮬레이터) `/metrics` 404: 큐 적체 시계열 미존재
- `model-usage-events` 소비 지연·DLQ 이동을 관측할 지표 0건 (`messaging.client.consumed.messages`는 소비 건수만 제공)
- 컨테이너 메모리 한도(대부분 768 MiB) 접근 여부 지표 0건
- `infra_metrics` 도구가 위 세 영역 수치를 인용할 preset 0건

## 기존 방식

| 방식 | 한계 |
| --- | --- |
| 소비 카운터·처리 시간 histogram | 큐에 쌓인 메시지 수·DLQ 이동 구분 불가 |
| `docker stats`·`docker inspect` 수동 조회 | 시계열·알림·에이전트 인용 불가 |
| Alertmanager UI·API 수동 조회 | `infra_metrics` preset 부재, 에이전트가 알림 상태를 수치로 인용 불가 |

## 측정 근거

| 항목 | 결과 | 원시 경로 |
| --- | --- | --- |
| Floci `/metrics` | HTTP 404 | `docs/evidence/2026-12-09/infra-gaps/floci-probe.txt` |
| Floci `GetQueueAttributes` | `ApproximateNumberOfMessages`·`NotVisible`·`Delayed` 응답 | 같은 파일 |
| Floci CloudWatch `ListMetrics`·`GetMetricStatistics` | `AWS/SQS` 지표 구현 (1분 단위 집계, 적체 반영 지연 최소 1분) | 같은 파일, `floci-cloudwatch-notvisible.xml` |
| Alloy v1.8.3 내장 cAdvisor, Docker 29.5.2(containerd 이미지 스토어, overlayfs snapshotter) | 컨테이너 0건, 루트 cgroup만 노출. 로그 `Failed to create existing container` 64건 | `cadvisor-candidates-working-set.txt` (절 A) |
| cAdvisor `ghcr.io/google/cadvisor:v0.61.1` 단독 | 컨테이너 33건(`docker_only`) 노출 | 같은 파일 (절 B) |
| Alloy v1.22.0 내장 cAdvisor + `/run/containerd` 마운트 + `containerd_namespace=moby` | 컨테이너 43건 노출 | 같은 파일 (절 C) |
| 채택 후 `job="cadvisor"` 시계열 | 462개, 지표 이름 17종, scrape 시간 0.059 s, 수집 샘플 2,100 → 보존 432 | `cadvisor-series.txt` |
| Prometheus head series | 39,538 → 42,733 (+3,195, 아래 주석) | `prom-tsdb-status-before.json`, `prom-tsdb-status-after.json` |
| SQS 적체 시험 (무효 메시지 10건 주입) | 소비 큐 in_flight 10 → 150~157초 후 DLQ visible 10, 알림 `SqsDeadLetterQueueNotEmpty` firing | `sqs-depth-timeline.tsv` |
| `infra_metrics` 신규 preset 6종 | 6/6 `COMPLETED`, 비어 있지 않은 응답 | `tool-runtime/*.json` |
| Grafana 신규 panel 6개(id 24~29) | 6/6 시계열 존재 (series 2·2·18·17·6·29) | `grafana-panel-check.json` |

- head series 증가 +3,195에는 `metric_relabel_configs` 적용 전 약 2분간 수집된 시계열(2,667~2,699개)의 WAL 재생분 포함. 정상 상태 증가분은 `job="cadvisor"` 462개 (`cadvisor-series.txt`)
- Alloy v1.8.3·v0.61.1·v1.22.0 비교 시 같은 Docker 호스트(Ubuntu 24.04.4, 커널 6.8.0-117-generic, aarch64)에서 수행 (`docker-host.txt`)

## 요구사항

- 큐 적체(소비 큐·DLQ, visible·in_flight)를 Prometheus 시계열로 제공
- 컨테이너 CPU·메모리·네트워크·디스크 I/O를 Prometheus 시계열로 제공
- Alertmanager 알림 상태를 `infra_metrics`로 조회 (신규 인프라 0건)
- DLQ 적체와 메모리 한도 근접 알림 규칙
- 신규 지표를 Grafana panel로 표시
- Prometheus 시계열 증가를 지표 종류·컨테이너 범위 제한으로 억제

## 단계 검토

| 영역 | 하위·대체 기술 | 판정 |
| --- | --- | --- |
| 현재 단계 | 서비스 Actuator + 서비스별 Prometheus scrape (ADR-0011, ADR-0066) | 큐 적체·컨테이너 자원 지표 0건 |
| SQS 1 | 소비 서비스(usage-service) 내 `GetQueueAttributes` gauge (Micrometer) | **채택**: 새 컨테이너 0개, SQS 클라이언트·자격 증명 재사용, 15초 주기 |
| SQS 2 | 수작업 폴링 스크립트·cron | 기각: 시계열·알림 경로와 분리, 수명 주기 관리 별도 필요 |
| SQS 3 | Alloy 내장 `prometheus.exporter.cloudwatch`(YACE 내장) | 기각: 문서상 endpoint 재지정 인자 부재라 Floci 연결 불가(미검증), 1분 집계 지연 동일. 전용 SQS exporter 컴포넌트 0건 |
| SQS 4 | CloudWatch exporter(YACE v0.69.0, prometheus-community) 컨테이너 | 상향 조건부 보류: Floci CloudWatch는 `AWS/SQS` 지표를 반환하지만 1분 집계 지연과 컨테이너 1개 추가 발생. 실 AWS 이전 시 재검토 |
| 컨테이너 1 | Alloy 내장 `prometheus.exporter.cadvisor` (이미 운영 중인 Alloy 재사용) | **채택**: 새 컨테이너 0개, Alloy를 v1.22.0으로 상향하고 containerd 소켓 마운트 필요 |
| 컨테이너 2 | 독립 cAdvisor v0.61.1 컨테이너 | 대체안: 동작 확인(33건), 컨테이너 1개 추가와 인벤토리 등재 필요. 1이 동작하므로 불필요 |
| 컨테이너 3 | Docker API 폴링 exporter | 기각: cgroup 기반 CPU 사용률·네트워크 계열 미제공, 자체 구현 필요 |
| 알림 상태 | Alertmanager 지표(`alertmanager_alerts`)·`ALERTS` 시계열 (ADR-0066에서 이미 수집) | **채택**: 신규 인프라 0개, preset 추가만 |
| 상향 조건 | 실 AWS 이전, 또는 SQS 지표가 usage-service 밖 소비자에도 필요 | YACE·CloudWatch 경로 재검토 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| **usage-service SQS gauge** | 컨테이너 0개, 기존 클라이언트 재사용, 15초 해상도, 조회 실패 시 NaN으로 "측정 불가" 구분 | 소비 서비스 장애 시 지표 동반 소실 | 시험 10건: Prometheus 반영 지연 최대 약 21초 |
| YACE 컨테이너 | 실 AWS 이전 시 코드 재사용 | CloudWatch 1분 집계, 컨테이너·IAM 추가 | Floci `GetMetricStatistics` 동작 확인, 도입 보류 |
| 폴링 스크립트 | 구현 단순 | 알림·시계열 경로 분리 | 미시험 (기각) |
| Alloy v1.8.3 내장 cAdvisor | 컨테이너 0개 | Docker 29 containerd 이미지 스토어에서 컨테이너 0건 | 컨테이너 시계열 0건 |
| **Alloy v1.22.0 내장 cAdvisor** | 컨테이너 0개, 라벨·지표 종류 제어 | privileged, 호스트 마운트 필요 | 컨테이너 43건, 채택 후 462 시계열 |
| 독립 cAdvisor v0.61.1 | 공식 이미지 | 컨테이너 1개 추가 | 컨테이너 33건 |
| 미도입 | 변경 0건 | 공백 지속 | 미해당 |

## 선정 이유

SQS 적체는 큐를 소비하는 usage-service 안에서 `GetQueueAttributes`를 15초마다 호출하는 gauge가 가장 낮은 단계다. SQS 클라이언트와 큐 이름이 이미 있어 컨테이너·의존성이 늘지 않고, 호출 실패 시 gauge를 NaN으로 두어 "0건"과 "측정 불가"를 구분한다. Floci는 CloudWatch를 구현하지만 1분 집계 지연이 있어 DLQ 이동을 15초 단위 관측이 불가하고 컨테이너가 늘어, 실 AWS 이전 시점으로 보류한다.

컨테이너 자원은 이미 운영 중인 Alloy가 `prometheus.exporter.cadvisor`를 내장해 새 컨테이너 없이 해결된다. Alloy v1.8.3은 이 Docker 호스트(containerd 이미지 스토어)에서 컨테이너를 식별하지 못했고, `/run/containerd` 소켓과 `containerd_namespace = "moby"`를 지정한 Alloy v1.22.0에서 동작했다. 독립 cAdvisor v0.61.1도 동작하지만 컨테이너가 하나 늘어 후순위로 둔다. 알림 상태는 ADR-0066에서 이미 수집하는 `alertmanager_alerts`·`ALERTS`로 충분해 preset만 추가한다.

Prometheus가 Alloy HTTP 서버의 컴포넌트 경로(`/api/v0/component/prometheus.exporter.cadvisor.docker/metrics`)를 직접 scrape한다. `remote_write` 수신 활성(`--web.enable-remote-write-receiver`)이나 Alloy 쪽 `prometheus.scrape` 중간 단계가 필요 없고, 기존 Prometheus 보존 정책·알림 경로를 그대로 사용한다.

## 도입 결과

| 항목 | 결과 |
| --- | --- |
| SQS 지표 | `aiops_sqs_queue_messages{messaging_destination_name,state=visible\|in_flight\|delayed}`, 소비 큐·DLQ, 15초 주기, 호출 상한 2초 |
| 컨테이너 지표 | Prometheus job `cadvisor`, `name=~"aiops-.+"`와 호스트 합계, 지표 17종 (cpu·memory·network·fs I/O·한도) |
| Alloy | v1.8.3 → v1.22.0, `privileged: true`, 호스트 마운트 5개(`/`, `/sys`, `/var/lib/docker`, `/dev/disk`, `/run/containerd`) |
| 알림 규칙 | `SqsDeadLetterQueueNotEmpty`(DLQ visible > 0, 2분), `ContainerMemoryNearLimit`(working set / 한도 > 0.9, 5분). `promtool check rules` 16 rules SUCCESS |
| `infra_metrics` preset | `sqs_queue_messages`, `container_memory_mb`, `container_cpu_percent`, `alerts_firing`, `alertmanager_alerts_by_state`, `alertmanager_cluster_members` (6종) |
| Grafana | `aiops-target-system` panel id 24~29 추가 (SQS 적체, DLQ 적체, 메모리 working set, CPU, 메모리/한도, 네트워크) |
| 에이전트 지시 | `V21__infra_gap_prompt.sql`: `assistant-basic` system_prompt에 preset 안내 한 문장 |
| 시계열 | `job="cadvisor"` 462개 (측정: `cadvisor-series.txt`) |
| 부수 효과 | Alloy 사용량 정상 상태 CPU 1.72%, 메모리 104.3 MiB (`docker-stats-after.txt`, 전 값 미측정). Loki 로그 수집은 Alloy 교체 후에도 2분간 356줄 유지 (`loki-after-alloy-upgrade.json`) |

SQS 적체 시험 요약(무효 메시지 10건 주입, `maxReceiveCount` 5, visibility 30초):

| 경과(s) | Floci 소비 큐 | Floci DLQ | Prometheus 소비 큐 in_flight | Prometheus DLQ visible |
| --- | --- | --- | --- | --- |
| 1 | in_flight 10 | 0 | 0 | 이전 시험 잔여 20 (정리 반영 전) |
| 11~147 | in_flight 10 | 0 | 10 | 0 |
| 157 | in_flight 0 | visible 10 | 10 | 0 |
| 178~294 | 0 | visible 10 | 0 | 10 |

- 소비 큐 체류 약 150초 = visibility 30초 × `maxReceiveCount` 5 (설정값과 일치)
- DLQ 이동(157초) → Prometheus 반영(178초) 지연 21초 = 표본 주기 15초 + scrape 15초 범위
- `ALERTS{alertname="SqsDeadLetterQueueNotEmpty"}` pending → firing, Alertmanager v2 API active (`alerts-sqs-dlq-query-range.json`, `alertmanager-alerts-during-dlq.json`)
- 시험 후 큐 purge, 소비 큐·DLQ 모두 0건, 알림 해소

## 트레이드오프

- Alloy `privileged: true`와 호스트 마운트(루트 파일시스템 읽기 전용 포함): 로컬 격리 환경 한정(R6 범위와 동일)
- Alloy v1.22.0 상향: 로그 수집 설정은 그대로 동작, 이미지 해시(`infra/inventory.toml`) 갱신
- usage-service 스케줄러 스레드 2 → 3 (적체 표본 전용), SQS 호출 1회당 상한 2초
- 시계열 +462 (정상 상태), 지표 17종·`aiops-` 컨테이너로 제한

## 남은 한계

- SQS 적체는 `ApproximateNumberOfMessages*` 근사치 (SQS 정의상 즉시 일치 아님). 소비 서비스가 내려가면 gauge도 소실 (알림은 `absent` 대신 `TargetServiceDown`에 의존)
- SQS `ApproximateAgeOfOldestMessage`(가장 오래된 메시지 나이) 미수집. Floci CloudWatch에는 있으나 gauge 경로 미포함
- cAdvisor 시계열은 Linux Docker 호스트에서만 동작 (Docker Desktop macOS 가상 머신 경유 시 동작 여부 미시험). Alloy 문서의 Linux 전용 조건
- 메모리 한도 알림(`ContainerMemoryNearLimit`)은 한도 설정 컨테이너만 대상 (한도 0 = 무제한은 제외)
- 컨테이너 디스크 사용량(`container_fs_usage_bytes`)과 OOM 이벤트(`oom_event`) 미수집 (diskIO·cpu·memory·network만 활성)
- Floci 동일 Docker VM의 `aiops-` 이외 컨테이너(실험용 별도 스택)는 의도적으로 제외
- 시험은 Floci 에뮬레이터 기준. 실 AWS SQS 응답 지연·오류 모양은 미측정

## 재현 조건

```bash
docker compose -p aiops -f infra/compose.yaml up -d alloy
docker restart aiops-prometheus-1
curl -s http://127.0.0.1:19090/api/v1/query --data-urlencode 'query=count({job="cadvisor"})'
curl -s http://127.0.0.1:19090/api/v1/query --data-urlencode 'query=aiops_sqs_queue_messages'
docs/evidence/2026-12-09/infra-gaps/sqs-depth-experiment.sh 10 300
docs/evidence/2026-12-09/infra-gaps/call-preset.sh sqs_queue_messages
python3 docs/evidence/2026-12-09/infra-gaps/grafana-panel-check.py
```

- 참고 출처:
  - Alloy `prometheus.exporter.cadvisor`: <https://grafana.com/docs/alloy/latest/reference/components/prometheus/prometheus.exporter.cadvisor/>
  - SQS `GetQueueAttributes`: <https://docs.aws.amazon.com/AWSSimpleQueueService/latest/APIReference/API_GetQueueAttributes.html>
  - CloudWatch AWS/SQS 지표: <https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-available-cloudwatch-metrics.html>
  - cAdvisor Docker 29 containerd snapshotter 이슈: <https://github.com/google/cadvisor/issues/3860>, <https://github.com/google/cadvisor/issues/3976>

## 개정 (2026-12-09): 메모리 알림 규칙 검증

- `ContainerMemoryNearLimit`을 promtool 규칙 단위 시험으로 검증: 한도 대비 95% 컨테이너는 5분 경과 후 firing, 50% 컨테이너와 3분 시점은 미발화
- 재현: `docker run --rm --entrypoint promtool -v "$PWD/infra/prometheus:/p" prom/prometheus:v3.1.0 test rules /p/tests/container-memory.test.yml` (SUCCESS)
- 실제 컨테이너 최대 비율은 약 0.57이라 운영 스택 실발화는 미확인
