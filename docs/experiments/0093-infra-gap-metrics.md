# EXP-0093: 인프라 지표 공백 해소 검증 - SQS 적체·컨테이너 자원·알림 상태

- 날짜: 2026-12-09
- Phase / 작업: Phase 16 인프라 지표 보강
- 코드 버전: `96952a8` + 미커밋 변경 (ADR-0067 구현분)
- 관련 ADR: ADR-0067, ADR-0066, ADR-0065

## 질문

- Floci 환경에서 SQS 큐 적체(소비 큐·DLQ)를 Prometheus 시계열로 관측 가능한가
- 현재 Docker 호스트(Docker 29.5.2, containerd 이미지 스토어)에서 Alloy 내장 cAdvisor가 컨테이너별 CPU·메모리를 제공하는가
- 신규 `infra_metrics` preset 6종이 실제 값을 반환하는가
- 결과에 따라: 신규 컨테이너(YACE·독립 cAdvisor) 도입 여부 결정

## 조건

| 항목 | 값 |
| --- | --- |
| 환경 | Docker Server 29.5.2, Ubuntu 24.04.4 LTS, 커널 6.8.0-117-generic, aarch64, storage driver overlayfs(containerd snapshotter) |
| 스택 | Compose project `aiops`, 컨테이너 30개, OpenAI primary, 호스트 Ollama 꺼짐 |
| SQS 시험 | 소비 계약을 위반하는 본문 `{"poison":N}` 10건을 `model-usage-events`에 `SendMessage`, 큐 설정 visibility 30초·`maxReceiveCount` 5 |
| 반복 횟수 | SQS 시험 2회 (1회차 20건, 2회차 10건), 나머지 1회 |
| 비교 후보 | Alloy v1.8.3·v1.22.0 내장 cAdvisor, `ghcr.io/google/cadvisor:v0.61.1` 단독 |
| 도구 | `docker`, `curl`, Floci Query 프로토콜 직접 호출(더미 자격 증명) |

## 결과

| 지표 | 결과 | 원시 경로 |
| --- | --- | --- |
| Floci `/metrics` | HTTP 404 | `floci-probe.txt` |
| Floci `GetQueueAttributes` | `ApproximateNumberOfMessages`·`NotVisible`·`Delayed` 응답 | `floci-getqueueattributes-main.txt` |
| Alloy v1.8.3 내장 cAdvisor | 컨테이너 시계열 0건(루트 cgroup 1건), `Failed to create existing container` 64건 | `cadvisor-candidates-working-set.txt` 절 A |
| cAdvisor v0.61.1 단독 | `container_memory_working_set_bytes` 34건 중 컨테이너 33건 | 같은 파일 절 B |
| Alloy v1.22.0 + `/run/containerd` + `containerd_namespace=moby` | `container_memory_working_set_bytes` 44건(루트 1건 포함, 같은 VM의 다른 스택 컨테이너 포함) | 같은 파일 절 C |
| 채택 후 `job="cadvisor"` 시계열 | 462개, 지표 이름 17종 | `cadvisor-series.txt` |
| cAdvisor scrape | 수집 2,100 샘플 → relabel 후 432, 0.059 s | 같은 파일 |
| `aiops-` 컨테이너 working set 시계열 | 32 (측정 시점 값. compose 실행 컨테이너 30개와 차이 2건의 원인 미확인) | 같은 파일 |
| Prometheus head series | 39,538 → 42,733 (+3,195, 초기 2분 무필터 수집 WAL 재생분 포함) | `prom-tsdb-status-before.json`, `prom-tsdb-status-after.json` |
| Alloy 사용량(채택 후) | CPU 1.72%, 메모리 104.3 MiB, 채택 전 값 미측정 | `docker-stats-after.txt` |
| SQS 시험 2회차 | 소비 큐 in_flight 10(1~147초) → DLQ visible 10(157초~) | `sqs-depth-timeline.tsv` |
| Prometheus 반영 지연 | 소비 큐 in_flight: 1초 시점 0, 11초 시점 10. DLQ visible: Floci 157초, Prometheus 178초 | 같은 파일 |
| SQS 시험 1회차 | 20건 주입 후 in_flight 20 → DLQ 20, 알림 firing | `sqs-depth-timeline-run1-raw.tsv`, `tool-runtime/sqs_queue_messages.json`, `tool-runtime/sqs_queue_messages_during_dlq.json` |
| `SqsDeadLetterQueueNotEmpty` | pending → firing, Alertmanager v2 `active` | `alerts-sqs-dlq-query-range.json`, `alertmanager-alerts-during-dlq.json` |
| 시험 종료 | 소비 큐·DLQ purge, 둘 다 0건, 알림 해소(`alerts: []`) | `sqs-depth-timeline.tsv` 마지막 줄 |
| `infra_metrics` 6종 | 6/6 `COMPLETED`, 항목 수 4·10·10·1·3·3 | `tool-runtime/*.json` |
| `container_memory_mb` 상위 | tempo 632 MiB, usage-service 437 MiB, llm-gateway 416 MiB | `tool-runtime/container_memory_mb.json` |
| `alertmanager_cluster_members` | 3개 노드 모두 3 | `tool-runtime/alertmanager_cluster_members.json` |
| Grafana panel 24~29 | 6/6 데이터 존재 (series 2·2·18·17·6·29) | `grafana-panel-check.json` |
| 단위 테스트 | usage-service·tool-runtime 합계 416건 실패 0 | 아래 재현 명령 |

## 해석

- 질문 1 답: 소비 서비스 gauge로 소비 큐 → DLQ 이동 관측 성공
  - 소비 큐 체류 약 150초 = visibility 30초 × `maxReceiveCount` 5 (설정값 일치)
  - DLQ 알림 firing 도달
  - YACE 컨테이너 불필요
- 질문 2 답: Alloy v1.8.3은 이 호스트에서 컨테이너 식별 실패 (로그 `read-write layer ID` 오류)
  - `/run/containerd` 마운트와 `containerd_namespace = "moby"` 지정 시 v1.22.0 동작
  - 독립 cAdvisor v0.61.1도 동작, 컨테이너 증가로 미채택
- 질문 3 답: preset 6종 모두 값 반환
  - `alerts_firing`은 알림 0건일 때 `{} 0` 한 항목 반환 (`or on() vector(0)`)
- 예상 밖 결과: 1회차 종료 직후 2회차 첫 행의 Prometheus DLQ 값 20 = 직전 시험 잔여 메시지, 2회차 시작 purge 반영 전 표본

## 한계와 위협 요인

- Floci 에뮬레이터 기준. 실 AWS SQS의 지연·오류 모양은 미측정
- SQS 시험 2회, 나머지 1회. 분산·반복 변동 미측정
- Alloy 교체 전 CPU·메모리 미측정이라 증가량 단정 불가
- Prometheus head series 증가는 무필터 초기 수집 구간 포함. 정상 상태 증가분은 `job="cadvisor"` 462개
- Docker Desktop macOS 등 다른 호스트에서 Alloy cAdvisor 동작 여부 미시험
- `ContainerMemoryNearLimit`은 규칙 평가(`promtool`)와 현재 비율(최대 0.568)만 확인. 실제 firing 시험 0건

## 원시 데이터

- `docs/evidence/2026-12-09/infra-gaps/` 전체 (Floci 탐침, cAdvisor 후보 비교, 시계열 수, Prometheus TSDB 상태, SQS 시험 타임라인, 알림 상태, tool-runtime 응답, Grafana panel 확인)

## 재현 명령

```bash
# 스택·구성 반영
docker compose -p aiops -f infra/compose.yaml build usage-service tool-runtime
docker compose -p aiops -f infra/compose.yaml up -d alloy usage-service tool-runtime
docker restart aiops-prometheus-1 aiops-grafana-1

# cAdvisor 시계열
curl -s http://127.0.0.1:19090/api/v1/query --data-urlencode 'query=count({job="cadvisor"})'
curl -s http://127.0.0.1:12345/api/v0/component/prometheus.exporter.cadvisor.docker/metrics | grep -c '^container_memory_working_set_bytes'

# SQS 적체 시험 (큐를 purge하고 종료 시 다시 purge)
docs/evidence/2026-12-09/infra-gaps/sqs-depth-experiment.sh 10 300

# infra_metrics preset
for p in sqs_queue_messages container_memory_mb container_cpu_percent alerts_firing alertmanager_alerts_by_state alertmanager_cluster_members; do
  docs/evidence/2026-12-09/infra-gaps/call-preset.sh "$p"
done

# Grafana panel 데이터
python3 docs/evidence/2026-12-09/infra-gaps/grafana-panel-check.py

# 규칙·테스트
docker exec aiops-prometheus-1 promtool check rules /etc/prometheus/rules/target-system.yml
cd target-system && ./gradlew spotlessApply :services:usage-service:test :services:tool-runtime:test --console=plain -q
```
