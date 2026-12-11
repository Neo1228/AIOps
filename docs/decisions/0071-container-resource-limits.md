---
id: ADR-0071
title: 컨테이너 자원 한도·로그 회전·재시작 정책과 OOM·보존 한도 알림
status: accepted
tech: []
date: 2026-12-09
phase: Phase 16
supersedes:
---

## 문제

- `aiops` 컨테이너 30개 중 `mem_limit` 지정 6개(Java 서비스 5개 768m, `evidence-capture` 2g), 24개 무제한 (`docs/evidence/2026-12-09/resource-limits/compose-before-change.txt`)
- Docker VM 메모리 7.74 GiB(`MemTotal` 8,308,355,072, CPU 4개)를 다른 스택과 공유 (`docker-host.txt`). 무제한 컨테이너는 VM 전체를 사용 가능하고, 한도 초과 시 컨테이너 단위 종료 대신 VM 전체 메모리 부족 위험
- `ContainerMemoryNearLimit`(`container_spec_memory_limit_bytes > 0` 한정, ADR-0067)은 한도 있는 6개만 평가. 나머지 24개는 어떤 비율에서도 알림 불가
- 컨테이너 로그: Docker `json-file` 기본값은 크기 무제한. 변경 전 `aiops` 컨테이너 로그 파일 합계 47,192 KiB(30개). 최대는 floci 16,416 KiB, intelligence-db 11,208 KiB
- 재시작 정책: 30개 중 `unless-stopped`는 `postgres-backup` 1개, Java 서비스 5개는 `restart: "no"`. 2026-12-09 하루 동안 Docker VM(colima)이 2회 중단(14:58 KST 재시작 확인, 15:50 KST 호스트 프로세스 종료 후 15:59 `colima start`). 첫 중단 후 `postgres-backup`만 자동 기동하고 나머지 29개는 `Exited (255)`로 남아 수동 `compose up` 필요 (세션 관측, 원시 출력 미보존). 중단 원인 미규명
- OOM 감지 수단 0건: ADR-0067 남은 한계("`oom_event` 미수집")
- Prometheus 자체 지표 미수집(`prometheus` job 없음)이라 TSDB 크기·보존 한도 접근 알림 불가
- 보존 설정(Prometheus 7d·1GB, Loki 24h, Tempo 24h, OTel 파일 회전)은 있으나 동작 검증 기록 0건

## 기존 방식

| 방식 | 한계 |
| --- | --- |
| Java 서비스 `x-java-service` 앵커(`mem_limit: 768m`, `-XX:MaxRAMPercentage=75`) | 인프라 24개 미적용. 힙 상한 75% + 비힙 최대 180 MiB가 한도의 98%에 도달 (아래 측정) |
| 한도 없음 + `docker stats` 수동 확인 | 시계열·알림·에이전트 인용 불가 (ADR-0067 기존 방식과 동일) |
| Docker 데몬 기본 `json-file` | 회전 없음, 로그 폭주 시 VM 디스크 소진 |
| `restart` 미지정 | VM·데몬 재시작 후 수동 복구 |

## 측정 근거

수집 기준: cAdvisor(`job="cadvisor"`) 시계열은 ADR-0067 도입 이후 존재해 이력이 짧다. 사용 가능한 전체 구간(2026-12-09T04:52:34Z ~ 06:04:34Z, 72분, 표본 간격 15초, VM 재시작 약 3분 공백 포함)과 별도 부하 구간(06:01:48Z~06:04:21Z, `r-20261209-e51e`, RPS 2×150초)을 사용. 30분 이상 구간 조건은 충족하나 일 단위 분포는 아님.

| 항목 | 결과 | 원시 경로 |
| --- | --- | --- |
| working set 분포(30개 컨테이너) | 표 아래 한도 표의 p50·p95·max | `summary-before-full.tsv`, `raw-before-full-working-set.json`(로컬 보관, ADR-0082), 수집기 `collect.py` |
| CPU | p95 최대 0.36 core(floci), 순간 최대 1.13 core(agent-orchestrator 기동 구간). 한도 없는 컨테이너라 throttling 비율은 정의상 0(`throttled_max_ratio` 전부 0.000)이고 CPU 한도 판단 근거로 미사용 | `summary-before-full.tsv` |
| JVM(이력 약 25시간, 표본 6,039개 × 15초 환산, 결측 없다고 가정) | heap 사용 최대 83.7~147.4 MiB, 비힙 최대 155.5~180.3 MiB, GC 후 live data 최대 48.1~75.1 MiB. 75% 설정의 heap 상한 합계 556.8 MiB | `history-rss-before-change.txt` |
| 프로세스 RSS(7일 중 존재 구간) 최대 | tempo 723.1 MiB, grafana 362.1, alloy 281.0, loki 172.6, alertmanager 45.0 | 같은 파일 |
| Tempo 메모리 주기 | 약 30분 주기로 116 MiB → 617~723 MiB 급등 후 회귀 (05:31~05:36Z 636~723 MiB) | `raw-before-full-working-set.json`(로컬 보관, ADR-0082) |
| Docker 로그 파일(변경 전) | aiops 30개 합계 47,192 KiB, 최대 floci 16,416 KiB. intelligence-db 로그는 반복 경고 `collation version mismatch`가 대부분(세션 관측: 49,981줄 중 경고 16,642건 × 3줄, 원시 미보존) | `disk-before-change.txt`, `disk-after-change.txt`(전후 합계 비교) |
| Docker 로그 회전 동작 | `--log-opt max-size=10m --log-opt max-file=3`에서 약 38 MB 출력 시 파일 3개(1.0 + 10.0 + 10.0 MB)만 유지, 보존 줄 137,641 / 400,000 | `log-rotation-probe.txt` |
| VM 재기동 후 자동 복구 | `restart: unless-stopped` 적용 후 VM 시작 54초 시점 31개 전부 `Up`, 헬스체크 있는 26개 전부 `healthy` | `vm-restart-recovery.txt` |
| `container_oom_events_total` | Alloy v1.22.0에서 `oom_event` 활성화, 한도 32 MiB 컨테이너가 반복 OOM kill(커널 `oom-kill` 로그 9건, `RestartCount` 3)되는 동안 값 계속 0 | `oom-probe-2-alloy-v1.22.0.txt`, `oom-probe-alloy-v1.22.0.txt`(커널 로그), 상류 이슈 grafana/alloy#7361 |
| `docker inspect` `OOMKilled` | 재시작 정책이 있으면 재시작 직후 `false`로 초기화되어 사후 확인 불가(관측: `OOMKilled=true`는 `Status=restarting` 구간에서만) | `oom-probe-alloy-v1.22.0.txt` |
| 재시작 시각 지표 | 같은 시험에서 `container_start_time_seconds`가 재시작마다 변경, 같은 `id` 라벨 유지 | `oom-probe-2-alloy-v1.22.0.txt` |
| cAdvisor `name` 라벨 | `compose up` 재생성·VM 자동 기동 직후 `name="aiops-*"` 시계열 0건(라벨이 컨테이너 ID), `docker restart` 후 31건 | `cadvisor-name-race.txt` |
| Prometheus | `--storage.tsdb.retention.time=7d`, `retention.size=1GiB`. 데이터 디렉터리 158,316 KiB(약 155 MiB, 변경 전), 블록 64.1 MB·WAL 88.8 MB(`prometheus_tsdb_*` 바이트, 수집 시각 상이), head series 52,029. 7일 초과 블록 삭제 로그 확인 | `disk-before-change.txt`, `disk-details-before-change.txt`, `prometheus-loki-state-after.txt`, `prometheus-retention-delete.txt` |
| Loki | `retention_period: 24h` + compactor. 청크 323개 5.5 MiB, 가장 오래된 청크 21시간(24시간 초과 0개). 수집량 5분 평균 최대 8.3 KB/s, 최근 1시간 7.3 MB | `disk-details-before-change.txt` |
| Tempo | `block_retention: 24h`. 블록 94개 29.1 MiB, 가장 오래된 블록 21시간 | 같은 파일 |
| OTel 파일 exporter | `max_megabytes: 256`, `max_backups: 3`. 실측 파일 4개 합계 848,504 KiB(약 829 MiB, 상한 약 1 GiB) | `disk-before-change.txt` 절 `otel output` |
| PostgreSQL | `max_wal_size` 1024MB, `min_wal_size` 80MB(기본값), `pg_wal` 82 MiB(postgres)·147 MiB(intelligence-db). 로그는 stdout(`logging_collector=off`) | `disk-details-before-change.txt` |
| pg_dump 백업 1회 | 3초, 메모리 최대 16.6 MiB, CPU 최대 87%(표본 2개) | `pg-backup-resource.txt` |

## 요구사항

- 모든 `aiops` 컨테이너에 메모리 한도를 적용해 `ContainerMemoryNearLimit`을 전 컨테이너로 확대
- 한도 = max(실측 최대 × 1.5 이상의 다음 단계, 하한 64 MiB). 상태 저장소(Postgres·intelligence-db·Floci)는 한 단계 위
- JVM 힙 상한과 컨테이너 한도 정렬(비힙 실측 포함)
- 한도 도입 후 `OOMKilled` 0건, 모든 컨테이너 `healthy`, `working set / 한도 < 0.9`
- Docker 로그 회전, VM 재시작 후 자동 복구
- OOM·재시작·Prometheus 저장소 크기·cAdvisor 이름 해석 실패 알림 (`promtool` 시험 + 실제 컨테이너 시험)
- CPU 한도는 throttling 측정 근거가 있을 때만

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 컨테이너 정적 자원 한도 1단계 부분 적용: Java 5개와 `evidence-capture`만 `mem_limit`, 알림은 한도 있는 컨테이너 한정 (ADR-0067) |
| 하위 대안 1: 한도 없음 유지 + 알림만 | 기각: `ContainerMemoryNearLimit`이 한도 > 0 컨테이너만 평가해 24개 무감시. 한도 없는 Tempo는 723 MiB까지 급등(`raw-before-full-working-set.json`(로컬 보관, ADR-0082))하고 컨테이너별 최대의 합계(약 6.0 GiB)는 VM 7.74 GiB의 77%로 동시 최대 도달 시 여유 부족 |
| 하위 대안 2: Docker 데몬 전역 `log-opts`(`daemon.json`) | 기각: colima VM 설정은 저장소 밖이라 재현·리뷰 불가. 서비스별 `logging` 지정이 저장소에서 검증 가능 |
| 동급 대체: Compose `deploy.resources.limits.memory` | 같은 효과이나 기존 코드(`mem_limit` 앵커)와 표기 이원화. 기각 |
| 동급 대체: `mem_reservation`·cgroup `memory.high`(소프트 한도) | 기각: 초과 시 종료 대신 reclaim 지연만 발생해 알림 기준(`working set / 한도`)과 의미 불일치 |
| 동급 대체: OOM 지표 `container_oom_events_total` | 기각: Alloy v1.22.0에서 OOM kill 중에도 0 유지(실측, 상류 이슈 #7361). 대신 `container_start_time_seconds` 변경 감지 사용 |
| 상위: Kubernetes requests·limits + VPA | 미해당: 단일 호스트 Compose. 상향 조건은 다중 노드 전환 또는 한도 갱신 자동화 필요(수동 갱신이 월 1회 초과 시 기준은 가정) |
| 상향 조건 | `OOMKilled`·`ContainerRestarted` 실사건 발생, 또는 `working set / 한도 > 0.9` 알림 재발, 또는 장시간 부하(1일 이상) 분포가 아래 표 max를 넘는 경우 → 해당 서비스 한도 재산정 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| **서비스별 `mem_limit` + 공통 앵커(`restart`·`logging`)** | 저장소에서 리뷰 가능, 기존 Java 앵커와 같은 방식, cAdvisor 한도 지표 즉시 노출 | 값 산정·갱신 수동 | 31/31 한도 노출, 최대 비율 0.554 |
| **Go 서비스 `GOMEMLIMIT`(한도의 약 80%)** | GC가 한도 앞에서 동작해 OOM 여유 확보 | 서비스별 환경 변수 추가 | Tempo 재기동 후 working set 최대 381.5 MiB(변경 전 723.0, 부하·기동 조건 상이) |
| **`ContainerRestarted`(start_time 변경)** | OOM kill·크래시 모두 포착, 실제 컨테이너 시험 통과 | `compose up` 재기동도 포착(의도적 변경 구분 불가) | OOM 반복 컨테이너에서 60초 내 firing |
| **`PrometheusStorageNearLimit` + `prometheus` self-scrape(11 시계열)** | 보존 한도 접근을 TSDB 지표로 직접 감시 | 시계열 11개 추가 | `promtool test` 통과 |
| **`CadvisorContainerSeriesMissing`(`absent`)** | 이름 해석 실패로 한도 알림이 전부 무력해지는 상태 감지 | 복구는 수동(`docker restart aiops-alloy-1`) | 재현 시험에서 pending 진입 확인 |
| 한도 + `cpus` | CPU 독점 방지 | 지연 민감 서비스 throttling 위험, 근거 측정 0건 | 미적용 |
| Loki 저장소 크기 알림 | 디스크 소진 조기 경보 | Loki는 저장소 크기 지표 미제공 | 미적용(남은 한계) |
| 미도입 | 변경 0건 | 24개 무감시 지속 | 미해당 |

## 선정 이유

한도는 컨테이너 단위 실패 격리의 최소 수단이고, 알림 규칙(`ContainerMemoryNearLimit`)이 이미 있어 값만 채우면 감시 범위가 6개에서 31개로 늘어난다. 산정은 실측 최대의 1.5배 이상 다음 단계로 통일해 근거를 표로 남긴다. 상태 저장소·Floci는 큐·캐시 적재량 증가 가능성이 있어 한 단계 위 값을 둔다. Java 서비스는 한도 768m를 유지하고 `MaxRAMPercentage`를 75 → 60으로 내린다. 힙 상한 576 MiB + 비힙 최대 180 MiB(약 756 MiB)는 한도의 98%라 힙이 가득 차면 컨테이너 OOM 위험이 있고, heap 사용 최대는 147.4 MiB·live data 최대 75.1 MiB라 60%(약 460 MiB)도 충분하다.

OOM 감지는 상류 결함으로 `container_oom_events_total` 사용이 불가해, `restart: unless-stopped`와 `container_start_time_seconds` 변경 감지를 조합한다. 재시작 정책이 없으면 OOM kill 후 컨테이너가 종료 상태로 남아 `up`·`absent` 계열 알림에 의존해야 하고, VM 재시작 후에도 수동 복구가 필요하다. 로그 회전은 서비스별 `logging` 지정으로 컨테이너 생성 시 적용해 데몬 설정에 의존하지 않는다. 보존 기간(Prometheus 7d, Loki·Tempo 24h, OTel 256 MB × 3)은 이미 설정되어 있고 측정 결과 동작과 일치해 값은 변경하지 않는다.

## 도입 결과

한도 표(변경 전 실측 → 적용 한도). 수치는 `summary-before-full.tsv` 기준이며 단위는 MiB.

| 서비스 | p50 (MiB) | p95 (MiB) | max (MiB) | 한도 | 한도/max | 직전 한도 | 비고 |
|---|---|---|---|---|---|---|---|
| tempo | 116.9 | 652.8 | 723.0 | 1280 MiB | 1.8배 | 무제한 | 30분 주기 flush 급등(116 → 723). `GOMEMLIMIT` 1000MiB |
| evidence-capture | 46.1 | 58.2 | 654.2 | 2048 MiB | 3.1배 | 2g | 기존 2g 유지. 헤드리스 브라우저 캡처 시 급등 |
| grafana | 337.4 | 479.2 | 663.1 | 1024 MiB | 1.5배 | 무제한 | 한도 적용 직전 구 컨테이너 663.1 MiB(`raw-after-full-working-set.json`(로컬 보관, ADR-0082))를 max로 사용. `GOMEMLIMIT` 800MiB |
| llm-gateway | 416.0 | 417.8 | 439.8 | 768 MiB | 1.7배 | 768m |  |
| usage-service | 415.6 | 436.6 | 436.6 | 768 MiB | 1.8배 | 768m |  |
| agent-orchestrator | 413.1 | 423.3 | 424.6 | 768 MiB | 1.8배 | 768m |  |
| tool-runtime | 409.3 | 420.6 | 420.6 | 768 MiB | 1.8배 | 768m |  |
| chat-api | 414.1 | 417.7 | 417.7 | 768 MiB | 1.8배 | 768m |  |
| floci | 65.0 | 240.0 | 327.4 | 768 MiB | 2.3배 | 무제한 | 상태·큐 적재량에 따라 증가 가능: 한 단계 위 |
| alloy | 111.0 | 286.2 | 320.8 | 512 MiB | 1.6배 | 무제한 | `GOMEMLIMIT` 420MiB |
| prometheus | 266.9 | 304.3 | 306.1 | 768 MiB | 2.5배 | 무제한 | `GOMEMLIMIT`은 Prometheus가 cgroup 한도의 90%로 자동 설정 |
| otel-collector | 116.4 | 241.4 | 280.7 | 512 MiB | 1.8배 | 무제한 | `memory_limiter` limit_mib 256의 2배. `GOMEMLIMIT` 420MiB |
| postgres | 206.9 | 213.3 | 221.6 | 768 MiB | 3.5배 | 무제한 | 상태 저장소: 1.5배 단계(512m)보다 한 단계 위 |
| loki | 106.9 | 172.2 | 184.1 | 512 MiB | 2.8배 | 무제한 | `GOMEMLIMIT` 400MiB |
| llm-provider | 57.5 | 89.4 | 98.1 | 256 MiB | 2.6배 | 무제한 |  |
| intelligence-db | 47.8 | 71.7 | 72.8 | 512 MiB | 7.0배 | 무제한 | 상태 저장소(pgvector): 한 단계 위 |
| mcp-catalog | 45.7 | 52.6 | 55.7 | 128 MiB | 2.3배 | 무제한 |  |
| alertmanager-1 | 26.3 | 44.1 | 47.9 | 128 MiB | 2.7배 | 무제한 |  |
| postgres-backup-exporter | 19.2 | 21.3 | 31.0 | 64 MiB | 2.1배 | 무제한 |  |
| alertmanager-3 | 26.4 | 28.6 | 29.3 | 128 MiB | 4.4배 | 무제한 |  |
| alertmanager-2 | 25.3 | 27.3 | 27.6 | 128 MiB | 4.6배 | 무제한 |  |
| postgres-exporter | 10.2 | 18.6 | 20.3 | 64 MiB | 3.2배 | 무제한 |  |
| alert-sink | 12.9 | 18.5 | 18.5 | 64 MiB | 3.5배 | 무제한 |  |
| redis-exporter | 10.8 | 16.4 | 17.7 | 64 MiB | 3.6배 | 무제한 |  |
| redis | 6.6 | 14.0 | 16.1 | 128 MiB | 8.0배 | 무제한 | AOF 재작성 fork 여유 |
| redis-replica | 5.8 | 6.5 | 6.7 | 128 MiB | 19.1배 | 무제한 | master와 같은 한도 |
| redis-sentinel-1 | 3.7 | 4.4 | 6.2 | 64 MiB | 10.3배 | 무제한 |  |
| redis-sentinel-3 | 3.6 | 4.1 | 5.0 | 64 MiB | 12.8배 | 무제한 |  |
| redis-sentinel-2 | 3.6 | 4.7 | 4.9 | 64 MiB | 13.1배 | 무제한 |  |
| postgres-backup | 0.5 | 0.6 | 16.6 | 128 MiB | 7.7배 | 무제한 | max는 pg_dump 1회 실측(`pg-backup-resource.txt`), 덤프 크기 증가 여유 |

| 항목 | 변경 전 | 변경 후 | 원시 경로 |
| --- | --- | --- | --- |
| 메모리 한도 지정 컨테이너 | 6 / 30 | 31 / 31 (cAdvisor `spec_memory_limit_bytes == 0` 컨테이너 0개) | `compose-before-change.txt`, `limit-ratio-after-change.txt` |
| `working set / 한도` 최대 | 한도 있는 6개 한정, 0.568(ADR-0067 시점) | 31개 중 0.554(agent-orchestrator), 전부 0.9 미만 | `limit-ratio-after-change.txt` |
| 한도 합계 | 미해당 | 14,144 MiB = VM 메모리의 1.79배(초과 구독, 상한이지 예약 아님). 변경 전 실측 max 합 약 6.0 GiB(VM의 77%) | `docker compose config` 합산 |
| 재시작 정책 | `unless-stopped` 1개 | 31 / 31 | `inspect-after-change.txt` |
| 로그 회전 | 미설정 | 31 / 31 (`max-size 10m`, `max-file 3`, 컨테이너당 최대 30 MB) | 같은 파일 |
| 헬스체크 | 23 / 30 | 25 / 30 (`prometheus`·`grafana` 추가). 타 작업 추가 `intelligence-api` 포함 시 26 / 31 | 같은 파일, `docker compose config` |
| 로그 파일 합계 | 47,192 KiB (30개) | 6,124 KiB (31개, 신규 컨테이너 생성 직후) | `disk-before-change.txt`, `disk-after-change.txt` |
| OOM kill | 미해당 | 0건: `ContainerRestarted`는 실제 서비스 컨테이너 중 agent-orchestrator(타 작업의 재기동)·alloy(본 작업의 재기동)에서만 firing, `OOMKilled=true`·`RestartCount > 0` 컨테이너 0개(VM 재기동 이후 상태) | `limit-ratio-after-change.txt`, 06:19~06:50Z `ALERTS` 질의 |
| JVM heap 상한(Tenured) | 384 MiB | 308 MiB (`MaxRAMPercentage` 75 → 60) | `history-rss-before-change.txt`, 2026-12-09T07:05Z `jvm_memory_max_bytes` 질의 |
| 스모크 | 미해당 | chat-api 대화 API `201 COMPLETED`, run `6a9c08fc-58b9-41d9-926b-05a3693bc216`, 5 step. 1차 시도는 orchestrator 재기동 중 `503 UPSTREAM_UNAVAILABLE`(타 작업의 재생성, 기록 유지) | `smoke-after-limits.json`, `smoke-attempt1-503.json`. VM 재기동·Grafana 한도 상향 후 재실행: 201 `COMPLETED`, run `7b55b0d9-2a40-488f-8395-735ff80227c6`(`smoke-after-vm-restart.json`) |
| 부하 | 미해당 | `r-20261209-f4c9` RPS 3×120초 360건 전부 201, p50 1,307 ms, p95 2,154 ms (한도 전 `r-20261209-e51e` RPS 2×150초 300건 전부 201, p50 1,457, p95 3,816. RPS가 달라 지연 비교는 하지 않음) | `load-latency.txt` |
| 한도 적용 후 working set(`after-full`) | 미해당 | 최대 grafana 구 컨테이너 663.1 MiB(한도 적용 전 값), 신 컨테이너 최대는 evidence-capture 673.6 MiB(한도 2g의 0.33), usage-service 427.1, agent-orchestrator 428.2, tempo 381.5 | `summary-after-full.tsv` |
| 알림 규칙 | 16개 | 19개 (`ContainerRestarted`, `CadvisorContainerSeriesMissing`, `PrometheusStorageNearLimit`) | `promtool-test.txt` |
| 알림 실사건 시험 | 미해당 | 한도 32 MiB 컨테이너가 tmpfs 29 MB 점유(비율 0.948): `ContainerMemoryNearLimit` 30초 pending → 330초 firing(`for 5m`) → Alertmanager `active`. OOM 반복 컨테이너: `ContainerRestarted` 60초 firing | `alert-e2e.txt` |
| Prometheus 보존 | 7d / 1GB 설정, 동작 미검증 | 7일 초과 블록 `01M982Y10EMYZP2Z9V674D0QYJ`(최대 시각 2026-12-02T06:00Z) 삭제 로그 확인, 설정 유지 | `prometheus-retention-delete.txt` |

## 트레이드오프

- 한도 합계가 VM 메모리의 1.79배. 모든 컨테이너가 동시에 한도에 근접하면 VM 단위 메모리 부족이 발생하나, 실측 max 합(약 6.0 GiB, 동시 발생 가정 아님)은 VM의 77%. 컨테이너별 한도는 단일 폭주를 격리
- `restart: unless-stopped`의 크래시 루프 은폐 위험 → `ContainerRestarted`로 보완. 의도적 `compose up` 재기동에도 firing
- 한도 적용은 컨테이너 재생성 필요: 적용 중 서비스별 재기동(DB·Floci·Java 포함)과 Floci 컨테이너 재생성(데이터 볼륨 없음, 초기화 훅 재실행). 재기동은 한 번에 한 서비스씩 진행하고 healthy 확인
- Java 힙 상한 460 MiB로 축소: 힙 사용 최대 147.4 MiB 기준 여유 3.1배. 대용량 요청이 추가되면 재산정
- Go 서비스 `GOMEMLIMIT`은 소프트 한도라 힙 외 메모리(고루틴 스택, mmap)는 제어 대상 아님
- `prometheus` self-scrape 시계열 11개 추가, 지표 allowlist(`prometheus_tsdb_*` 5종 + `process_resident_memory_bytes`)로 제한

## 남은 한계

- 측정 구간 72분(+ 이후 한도 적용 구간 약 45분)이라 일 단위 분포·야간 배치·장시간 부하 미측정. 한도 산정은 그 구간의 max × 1.5 이상 단계. JVM·프로세스 RSS는 이력 약 25시간 보강
- 장애 주입 시나리오 부하 하의 working set 미측정(운영자 전용 실험 영역). 시나리오 중 한도 근접 시 `ContainerMemoryNearLimit`이 신호를 주나 한도 적정성은 미검증
- `container_oom_events_total` 사용 불가(Alloy 상류 결함). `docker inspect`의 `OOMKilled`는 재시작 후 초기화되어 사후 증거로 부족. OOM 직접 증거는 호스트 커널 로그(`dmesg`)뿐이고 VM 재기동 시 소실. `ContainerRestarted`는 OOM과 일반 종료 구분 불가
- cAdvisor `name` 라벨이 재생성·VM 자동 기동 직후 컨테이너 ID로 나오는 현상의 근본 원인 미규명(containerd 팩토리 우선 처리 가설, 미검증). 감지 알림(3분)과 수동 복구(`docker restart aiops-alloy-1`)만 제공. VM 자동 기동 직후에는 컨테이너 지표가 3분 이상 비어 `ContainerMemoryNearLimit` 평가 불가 구간 존재
- Loki·Tempo 저장소 디스크 크기 지표 미제공으로 크기 알림 0건. 보존은 시간 기반(24h)만 검증하며, 로그·trace 폭주 시 24시간 내 디스크 증가 상한은 Docker 로그 회전(컨테이너당 30 MB)과 Loki 기본 수집 한도(`ingestion_rate_mb` 4)에 의존
- Loki는 재기동 직후 `too_far_behind` 169,199건·`rate_limited` 13,806건 표본을 폐기하는 현상을 관측(세션 관측, 원시 값 미보존). Alloy 재기동 시 컨테이너 로그 재수집 구간 로그 유실 가능. 원인·영향 미조사
- intelligence-db(pgvector) 로그에 `collation version mismatch`(DB 생성 2.41, OS 2.36) 경고가 연결마다 반복. 로그 회전으로 디스크는 제한되나 근본 해결(`REFRESH COLLATION VERSION` 또는 이미지 고정)은 별도 결정 사항
- Postgres WAL은 기본 `max_wal_size` 1024MB가 상한. 측정(82·147 MiB) 범위에서 변경 0건
- CPU 한도 미적용: 순간 최대 1.13 core를 throttling 시험 없이 제한하면 JVM 기동·JIT 지연 위험. `evidence-capture`(브라우저 캡처 시 0.57 core 급등)·`postgres-backup`(pg_dump 87%) 같은 배치성 서비스는 후보이나 throttling 전후 측정 필요
- `intelligence-api`(타 작업 추가분)의 한도 지정 여부는 병합 시점에 따라 상이. 본 작업 측정(2026-12-09T06:22Z)에서는 256 MiB 한도 포함

## 재현 조건

```bash
# 측정 (Prometheus 이력 기준)
python3 docs/evidence/2026-12-09/resource-limits/collect.py --out docs/evidence/2026-12-09/resource-limits --start 1796774689 --end 1796796289 --tag before-full
bash docs/evidence/2026-12-09/resource-limits/history-rss.sh
bash docs/evidence/2026-12-09/resource-limits/measure-disk.sh <tag>
bash docs/evidence/2026-12-09/resource-limits/retention-check.sh

# 구성 검증
docker compose -p aiops -f infra/compose.yaml config -q
docker run --rm -v "$PWD/infra/prometheus:/p:ro" --workdir /p/tests --entrypoint sh prom/prometheus:v3.1.0 \
  -c 'promtool check rules ../rules/target-system.yml && promtool test rules container-memory.test.yml container-health.test.yml'

# 적용 (한 서비스씩, 의존 서비스는 재생성하지 않음)
docker compose -p aiops -f infra/compose.yaml up -d --no-deps <service>
docker restart aiops-alloy-1   # 재생성·VM 기동 후 cAdvisor name 라벨 복구

# 확인
curl -sG http://127.0.0.1:19090/api/v1/query --data-urlencode \
  'query=max by (name) (container_memory_working_set_bytes{job="cadvisor",name=~"aiops-.+"}) / max by (name) (container_spec_memory_limit_bytes{job="cadvisor",name=~"aiops-.+"} > 0)'
python3 docs/evidence/2026-12-09/step-limit/probe.py --agent-id 00000000-0000-4000-8000-000000000101 --label smoke-after-limits --runs 1 --out <dir>
make exp-load RPS=3 DURATION=120
bash docs/evidence/2026-12-09/resource-limits/alert-e2e.sh   # 임시 컨테이너 2개 생성·삭제

# 환경: colima(Virtualization.Framework) Docker 29.5.2, 4 CPU, 메모리 8 GiB(7.74 GiB 가용), Alloy v1.22.0, Prometheus v3.16.0
```
