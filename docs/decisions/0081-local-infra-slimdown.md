---
id: ADR-0081
title: 로컬 인프라 슬림화 - Redis Sentinel·replica와 Alertmanager 3-node cluster 폐지
status: accepted
tech: []
date: 2026-12-12
phase: Phase 16
supersedes: ADR-0051, ADR-0053
---

## 문제

- 로컬 단일 호스트 Compose 환경에 HA 구성 2건(Redis master·replica·Sentinel 3, Alertmanager 3-node cluster)이 컨테이너 7개와 `mem_limit` 합계 576 MiB를 차지하나, 두 ADR 모두 HA가 막아야 할 실제 장애 사례 0건. ADR-0051 문제 절은 "Redis 중지 시 503", ADR-0053은 "재시작 중 알림 유실 구간"이라는 가능성 서술이 전부
- 같은 호스트의 컨테이너 간 복제는 호스트·VM 장애를 막지 못함: 7개 컨테이너 전부 같은 Colima VM 한 대에서 실행 (ADR-0051·0053의 "다중 호스트·가용 영역 0건" 한계가 스스로 인정)
- Alertmanager cluster 도입(ADR-0053)이 Loki ruler 알림 경로를 조용히 끊음: 서비스 이름이 `alertmanager`에서 `alertmanager-1..3`으로 바뀌었으나 `infra/loki/loki.yaml`의 `alertmanager_url: http://alertmanager:9093`은 유지. ADR-0053의 검증 표(기존 규칙 10개, sink 1건)는 Loki ruler 경로를 검증 항목에 미포함
- 알림 전달이 40초로 늦음: 단일 노드 10초(`group_wait`)와 30초 차이. 원인은 cluster peer 대기(`--cluster.peer-timeout` 기본 15초 × 노드 위치)로 추정, 노드 위치별 대기는 미검증 (아래 측정)

## 기존 방식

| 구성 | ADR | 컨테이너 | `mem_limit` 합 | 주장한 효과 |
| --- | --- | --- | --- | --- |
| Redis master + replica + Sentinel 3 (quorum 2) | ADR-0051 | 5 (이 중 `redis` 유지, 폐지 4) | 128×1 + 64×3 = 320 MiB (폐지분) | master 중지 7초 승격 |
| Alertmanager 3-node gossip cluster | ADR-0053 | 3 | 128×3 = 384 MiB (폐지분은 2개 256 MiB) | 노드 1개 중지 시 전달 유지, dedupe |

폐지 대상 컨테이너: `redis-replica`, `redis-sentinel-1..3`, `alertmanager-2`, `alertmanager-3` (6개). `alertmanager-1`은 서비스 `alertmanager`로 이름 변경해 유지.

## 측정 근거

원시 데이터: `docs/evidence/2026-12-12/infra-slimdown/` (`before/`, `after/`, `after-steady/`, `after-final/`). 재현: `## 재현 조건`. 같은 스택·같은 스모크를 변경 전과 후에 실행. 다른 에이전트 작업이 같은 호스트에서 동시에 진행되어 자원 합계는 잡음 포함 (아래 한계).

### 구성·한도 (결정적 값)

| 항목 | 전 | 후 | 변화 | 원시 경로 |
| --- | --- | --- | --- | --- |
| Compose 컨테이너 수 | 32 | 26 | −6 | `before/summary-limits.txt`, `after-final/summary-limits.txt` |
| `mem_limit` 합 | 13,248 MiB | 12,672 MiB | −576 MiB | 같은 파일 |
| `mem_limit` 합 / VM 메모리 12,940 MiB | 102.4 % | 97.9 % | −4.5%p | `before/colima-vm.txt` (`free -m` total) |
| Prometheus 활성 Alertmanager | 3 | 1 | −2 | `GET /api/v1/alertmanagers` |

### 사용량 (working set, cAdvisor `container_memory_working_set_bytes`)

| 항목 | 값 | 원시 경로 |
| --- | --- | --- |
| 폐지 컨테이너 7개(AM 3개 포함, AM 1개는 이름만 변경) 전 working set | 107.3 MiB | `before/summary-working-set.txt` |
| 후 단일 `alertmanager` | 23.7 MiB | `after-final/summary-working-set.txt` |
| 귀속 가능한 순감 | −83.6 MiB | 위 두 값의 차 |
| 전체 합(전 32 시리즈 → 후 26) | 5,024.7 → 4,993.5 MiB (−31.2) | 같은 파일 |
| 공통 26개 컨테이너 합 | 4,917.4 → 4,969.8 MiB (+52.4) | 같은 파일 |
| Colima VM `free -m` used | 5,095 → 6,589 MiB (+1,494) | `before/colima-vm.txt`, `after-final/colima-vm.txt` |

전체 합 −31.2 MiB는 슬림화 효과가 아니다. 공통 컨테이너 변동이 효과보다 큼: Tempo 102.2 → 357.5 MiB(head block 주기 flush, ADR-0080), Grafana 452.8 → 317.7, otel-collector 286.5 → 216.7, tool-runtime 482.5 → 426.9(재기동 직후 JVM). VM `used` 증가도 동일 호스트의 병행 작업 영향이고 슬림화와 무관. 신뢰 가능한 결과는 컨테이너 단위 귀속(−83.6 MiB)과 한도 합(−576 MiB) 두 값.

### 기능 스모크 (전·후 동일 명령)

| 스모크 | 전 | 후 | 원시 경로 |
| --- | --- | --- | --- |
| chat-api 대화 생성 → 메시지 1건 (실 LLM 경로) | 201, assistant `COMPLETED` | 201, assistant `COMPLETED` | `*/smoke.txt`, `*/chat-response.json` |
| tool-runtime 멱등 호출 (`make redis-smoke`) | `ok=true`, `reused=true` | `ok=true`, `reused=true` (REDIS_URI `redis://redis:6379`) | `*/smoke.txt` |
| `make alert-smoke` (Alertmanager → sink, 대기 20초) | `ok=false` (전달 40초 소요로 20초 대기 초과) | `ok=true` | `*/smoke.txt` |
| Alertmanager API 주입 → sink 도착 (3회) | 40.2·40.3·40.3초 | 10.1·10.0·10.2초 | `before/alert-latency.txt`, `after/alert-latency.txt` |
| `make loki-alert-smoke` (Loki ruler → Alertmanager → sink) | `ok=false`, 90초 무전달. Loki 로그 `lookup alertmanager ... no such host` | `ok=true`, 30.8초 | `before/loki-alert-smoke.txt`, `after/loki-alert-smoke.txt` |

### 단일 Redis 재시작 복구 (임시 컨테이너 `redis:7.4-alpine --appendonly yes`, 공유 스택 미접촉)

| 항목 | 값 |
| --- | --- |
| 키 2,000개 기록 후 `docker restart` | 0.5초에 `PONG` |
| 재기동 후 키 수·TTL | 2,000, TTL 599초(기록 시 600) |

원시 경로: `docs/evidence/2026-12-12/infra-slimdown/redis-restart-recovery.txt`. 참고: Sentinel 승격 7초(ADR-0051, `docs/experiments/0080-redis-sentinel-failover.md`)는 재시작보다 느림. Compose `restart: unless-stopped`가 프로세스 중단을 복구.

## 요구사항

- 컨테이너·한도를 실험에 필요한 만큼으로 축소 (target·Incident Intelligence 흐름 유지)
- Alertmanager 알림 경로(Prometheus rule·Loki ruler → Alertmanager → alert-sink) 전부 동작
- tool-runtime 멱등 기록 정상 (`make redis-smoke`)
- 데이터 볼륨 삭제 0건

## 단계 검토

| 구분 | 단계 | 기술 | 검토 결과 |
| --- | --- | --- | --- |
| 채택 | L0 | 단일 Redis + `restart: unless-stopped` + AOF | 재시작 0.5초 복구, 키 2,000개 보존. 이 환경의 실패 모드(프로세스 중단)를 충족 |
| 하위 | L0 | 단일 Alertmanager (clustering 플래그 제거) | 전달 10초(전 40초), Loki ruler 경로 복구 |
| 폐지 | L1 | 수동 replica | 자동화 0건, 폐지 |
| 폐지 | L3 | Redis Sentinel (ADR-0051) | 호스트 1대에서 호스트 장애 방어 0건, 승격 7초 > 재시작 0.5초 |
| 폐지 | L3 | Alertmanager 3-node cluster (ADR-0053) | dedupe 대상(복수 Prometheus) 0개, 전달 지연 +30초 |
| 상위 | L4 | 다중 호스트 Sentinel·cluster | 아래 상향 조건 충족 시에만 재도입 |

기술 단계표(`docs/guides/tech-adoption.md`)는 고도화 기술을 "하위 한계 측정 후 상향"으로 정한다. ADR-0051·0053은 하위 단계(단일 인스턴스)의 한계를 측정하지 않고 L3로 건너뛰었고, 이 ADR이 L0로 환원한다.

상향 조건(재도입 기준):

- 다중 호스트 또는 다중 가용 영역 배포가 범위에 들어올 때
- 단일 Redis 재시작·장애 중 툴 실행 503 구간이 실험 지표(오류율·MTTR)에 측정 가능한 오염을 일으킬 때 (측정 전 가정 금지)
- 알림 전달 유실이 자동 조치 정밀도 지표에 영향을 준 사례가 기록될 때

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| 현상 유지(Sentinel·cluster) | 승격·dedupe 시연 가능 | 컨테이너 +6, 한도 +576 MiB, 알림 전달 +30초(40초 대 10초), Loki ruler 경로 단절 | 전달 40초, loki-alert-smoke 실패 |
| 단일 Redis + 단일 Alertmanager (채택) | 최소 구성, 전달 10초, 경로 단일 | 중단 중 툴 실행 503·알림 유실 구간 | 재시작 0.5초, 스모크 전부 통과 |
| Redis 대신 PostgreSQL 멱등 테이블 | Redis 컨테이너 제거 | ADR-0046이 Redis 원자 선점·TTL 이점을 근거로 채택. 구현 변경 범위가 인프라 슬림화 밖 | 미측정 |
| Alertmanager 제거, Prometheus만 | 컨테이너 −1 | 라우팅·억제·alert-sink 검증 경로 상실 | 미측정 |

## 선정 이유

- 호스트 1대에서 같은 VM 위의 복제본은 실패 모드를 줄이지 않고 구성만 늘림
- 실측으로 단일 Redis 재시작(0.5초)이 Sentinel 승격(7초)보다 빠름
- cluster 제거로 알림 전달 40초 → 10초, 서비스 이름 불일치로 끊겼던 Loki ruler 경로 복구
- 폐지분 한도 −576 MiB로 VM 한도 초과 구독(102.4 %)을 97.9 %로 축소

## 결정

- Redis: `redis` 단일 인스턴스. `redis-replica`, `redis-sentinel-1..3` 폐지, `infra/redis/sentinel.conf` 삭제
- tool-runtime `REDIS_URI=redis://redis:6379`
- Alertmanager: 서비스 `alertmanager` 단일 인스턴스(컨테이너 `aiops-alertmanager-1`), 포트 19093 유지, `--cluster.peer`·노드 2·3 폐지. gossip 기본 리스너는 유지: `alertmanager_cluster_members`(=1)가 `infra_metrics` preset에 남아 있기 때문
- Prometheus `alerting.alertmanagers`·`scrape_configs` 대상 `alertmanager:9093` 1개. Loki ruler `http://alertmanager:9093`은 변경 없이 유효
- Alertmanager 상태 볼륨은 이전 노드 1 볼륨 `aiops_alertmanager-data-1`을 재사용 (silence 유지)
- ADR-0048(라우팅·억제 규칙)은 유효. ADR-0053은 `supersedes: ADR-0048`로 선언되었으나 라우팅 규칙은 이 ADR 이후에도 ADR-0048 기준
- ADR-0051·0053 상태 `superseded`, `superseded_by: ADR-0081`
- 데이터 볼륨 삭제 0건. 미참조 볼륨 3개는 수동 정리 대상(아래)

미참조 볼륨(사용자 승인 뒤 `docker volume rm`): `aiops_redis-replica-data`, `aiops_alertmanager-data-2`, `aiops_alertmanager-data-3`.

## 도입 결과

- 컨테이너 32 → 26, `mem_limit` 합 13,248 → 12,672 MiB, 폐지분 귀속 working set −83.6 MiB
- 알림 전달 40초 → 10초, Loki ruler 경로 실패 → 30.8초 전달
- 기능 스모크(chat 메시지, 멱등, alert-smoke, loki-alert-smoke) 후 4건 전부 통과
- Prometheus 규칙 22개(`promtool check rules`), 규칙 단위 시험 3개 파일 통과, `amtool check-config` 통과, `docker compose config -q` 통과

## 트레이드오프

- Redis 프로세스·컨테이너 재기동 중(약 0.5초~) 툴 실행 503 `UPSTREAM_UNAVAILABLE`, 멱등 기록은 AOF 복구
- Alertmanager 재시작·중지 중 알림 전달 구간 유실 가능. Prometheus·Loki ruler가 firing 알림을 주기 재전송(resend-delay 기본 1분)하므로 복구 후 재전달
- ADR-0051·0053의 HA 시연(승격·gossip dedupe)을 로컬에서 재현하려면 compose 이력(git)에서 복원

## 남은 한계

- 자원 합계 효과는 잡음 때문에 귀속값(−83.6 MiB)만 신뢰 가능. 동일 부하 반복 측정(`n≥3`)은 미수행
- Redis 중단 구간의 툴 실행 오류율은 미측정: 재시작 0.5초는 임시 컨테이너 측정이고 tool-runtime Lettuce 재연결 시간 미포함
- Alertmanager 중지 중 알림 유실량은 미측정 (ADR-0053도 0건)
- `InfraMetricsTool`의 `alertmanager_cluster_members` preset은 항상 1을 반환하는 값. 별도 정리 후보(Java 서비스 소유 작업)
- `LettuceRedisSentinelUriTests`는 Sentinel URI 해석 클라이언트 기능 시험이라 유지. 서비스 코드의 Sentinel 지원 자체는 제거 안 함
- `docs/experiments/0080-redis-sentinel-failover.md`, `0082-alertmanager-cluster.md`는 당시 측정의 이력 문서로 유지

## 재현 조건

```bash
# 측정 (전·후 동일). 결과 디렉터리 label: before | after | after-final
docs/evidence/2026-12-12/infra-slimdown/measure.sh <label>
python3 docs/evidence/2026-12-12/infra-slimdown/alert-latency.py 3
make loki-alert-smoke
# 적용
docker compose -p aiops -f infra/compose.yaml up -d --no-deps alertmanager tool-runtime
docker kill -s HUP aiops-prometheus-1
# 검증
docker compose -p aiops -f infra/compose.yaml config -q
docker exec aiops-prometheus-1 promtool check config /etc/prometheus/prometheus.yml
docker exec aiops-alertmanager-1 amtool check-config /etc/alertmanager/alertmanager.yml
python3 tools/guardrails/guardrails.py
```

환경: Colima 단일 VM(10 vCPU, 13 GiB, `free -m` total 12,940 MiB), Docker Compose 프로젝트 `aiops`, 측정 시각은 호스트 시계 기준 2026-12-10 21:49~22:01 UTC.

## 결정 승인

소유자 승인 (2026-12-12): 로컬 인프라 과잉 구성(HA replica·Sentinel·Alertmanager 다중 노드) 제거와 관련 ADR 대체를 승인.
