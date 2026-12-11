# EXP-0107: 로컬 인프라 슬림화 전후 비교

- 날짜: 2026-12-12
- Phase / 작업: Phase 16, 인프라 점검
- 대상: `infra/compose.yaml` 전체 컨테이너, 알림 경로, tool-runtime 멱등 경로
- 관련: ADR-0081(결정), ADR-0051·0053(대체됨), ADR-0071(자원 한도), ADR-0076

## 원시 데이터

`docs/evidence/2026-12-12/infra-slimdown/`

| 파일 | 내용 |
| --- | --- |
| `measure.sh` | 전·후 측정 스크립트(읽기 전용 + 스모크 3종, 장애 주입 0건) |
| `alert-latency.py` | Alertmanager API 주입 → alert-sink 도착 지연 측정 |
| `before/` | 변경 전: `containers-limits.tsv`, `docker-stats.tsv`, `cadvisor-working-set.json`, `summary-*.txt`, `colima-vm.txt`, `smoke.txt`, `chat-response.json`, `alert-latency.txt`, `loki-alert-smoke.txt` |
| `after/` | 변경 약 4분 뒤(cAdvisor에 폐지 컨테이너 잔존 시계열 포함, 자원 합계 부적합) 스모크·지연·`loki-alert-smoke.txt` |
| `after-steady/` | 변경 약 6분 뒤. 폐지 컨테이너 시계열 1개(`aiops-alertmanager-3-1`) 잔존 → 자원 합계 부적합 |
| `after-final/` | 변경 후 잔존 시계열 없는 최종 자원·스모크 |
| `redis-restart-recovery.txt` | 단일 Redis 재시작 복구(임시 컨테이너) |

## 질문

- HA 구성(Redis Sentinel·replica, Alertmanager 3-node)을 제거해도 target·알림 흐름이 유지되는가
- 제거로 컨테이너 수·한도·사용량이 얼마나 줄어드는가
- 단일 Redis의 재시작 복구는 Sentinel 승격(7초, EXP-0080)보다 느린가

## 재현 명령

```bash
docs/evidence/2026-12-12/infra-slimdown/measure.sh before   # 변경 전 스택
python3 docs/evidence/2026-12-12/infra-slimdown/alert-latency.py 3
make loki-alert-smoke
# 변경 적용
docker compose -p aiops -f infra/compose.yaml up -d --no-deps alertmanager tool-runtime
docker kill -s HUP aiops-prometheus-1
docs/evidence/2026-12-12/infra-slimdown/measure.sh after-final   # 폐지 컨테이너 시계열 소멸 확인 뒤(변경 약 6분)
python3 docs/evidence/2026-12-12/infra-slimdown/alert-latency.py 3
make loki-alert-smoke
```

임시 Redis: `docker run -d --name slimdown-scratch-redis redis:7.4-alpine redis-server --appendonly yes` 후 키 2,000개 기록, `docker restart`, `PONG`까지 시간 측정, 컨테이너 삭제.

## 인벤토리와 분류 (변경 전 32개)

한도는 `docker inspect` `HostConfig.Memory`, working set은 cAdvisor(`before/summary-working-set.txt`) 기준. 분류: **필수** = target·Incident Intelligence 흐름 소비자 존재, **HA** = 중복 구성, **관측** = 지표·로그·trace·알림 인프라.

| 컨테이너 | 목적·소비자 | 한도 MiB | working set MiB | 분류 |
| --- | --- | --- | --- | --- |
| chat-api | 채팅 API, UI 진입 | 768 | 480.6 | 필수 |
| agent-orchestrator | Agent Run 사가 | 768 | 538.2 | 필수 |
| llm-gateway | LLM 라우팅·쿼터 | 768 | 577.5 | 필수 |
| usage-service | 사용량 기록·SQS 소비 | 768 | 581.9 | 필수 |
| tool-runtime | 툴 실행, 멱등(Redis), 지표·incident 조회 툴 | 768 | 482.5 | 필수 |
| llm-provider | LLM 프록시, 장애 주입 | 256 | 60.8 | 필수 |
| mcp-catalog | 외부 MCP 서버(tool-runtime 클라이언트 `required=false`) | 128 | 47.0 | 필수(툴 목록) |
| evidence-capture | 증거 캡처 API(tool-runtime) | 1024 | 47.9 | 필수 |
| floci | SQS·SSM 에뮬레이터 | 768 | 199.0 | 필수 |
| postgres | target DB | 768 | 167.6 | 필수 |
| redis | 멱등 기록 | 128 | 14.2 | 필수 |
| intelligence-db | Intelligence 저장소 | 512 | 201.6 | 필수 |
| intelligence-api | Incident 조회(tool-runtime `incident_*`) | 256 | 49.2 | 필수(소비자 tool-runtime, 최근 6시간 호출 0건) |
| postgres-backup, intelligence-db-backup | 암호화 논리 백업(ADR-0055·0075) | 128, 128 | 0.7, 1.7 | 필수(데이터 보호) |
| postgres-backup-exporter | 백업 상태 지표·알림(ADR-0058) | 64 | 14.5 | 관측 |
| postgres-exporter | `pg_*` 지표(대시보드·`PostgresDown` 알림) | 64 | 12.1 | 관측 |
| redis-exporter | `redis_*` 지표(`infra_metrics` preset) | 64 | 12.4 | 관측 |
| prometheus | 지표·알림 규칙 | 768 | 148.5 | 관측 |
| alertmanager-1 | 알림 라우팅 | 128 | 25.5 | 필수(유지, 이름 `alertmanager`) |
| alert-sink | webhook 수신·기록(알림 스모크, Incident 입력) | 64 | 13.2 | 필수 |
| loki, alloy | 로그 집계·ruler, 로그 수집·cAdvisor 지표 | 512, 512 | 153.4, 271.4 | 관측 |
| tempo, otel-collector | trace 저장·조회, 수집 | 768, 512 | 102.2, 286.5 | 관측 |
| grafana | 대시보드 | 1280 | 452.8 | 관측 |
| **redis-replica** | Sentinel 승격 대상. 소비자 0(tool-runtime은 master만 사용) | 128 | 7.1 | **HA, 폐지** |
| **redis-sentinel-1..3** | master 감시·승격. 소비자: tool-runtime Sentinel URI | 64×3 | 3.8, 4.0, 3.8 | **HA, 폐지** |
| **alertmanager-2, -3** | gossip 복제. 소비자: Prometheus 대상 목록 | 128×2 | 37.6, 25.5 | **HA, 폐지** |

관측 중복 점검 결과: 대시보드·알림·preset 소비자 없는 exporter·수집기 0개. 폐지 외 추가 제거 0건.

## 결과

| 항목 | 전 | 후 | 비고 |
| --- | --- | --- | --- |
| 컨테이너 수 | 32 | 26 | −6 |
| `mem_limit` 합 | 13,248 MiB | 12,672 MiB | −576 MiB, VM 12,940 MiB 대비 102.4 % → 97.9 % |
| 폐지분 working set → 후속 단일 AM | 107.3 MiB → 23.7 MiB | 귀속 순감 −83.6 MiB | |
| working set 전체 합 | 5,024.7 MiB | 4,993.5 MiB | −31.2 MiB. 잡음(Tempo flush +255, Grafana −135 등)이 지배, 슬림화 효과 아님 |
| Colima VM `free -m` used | 5,095 MiB | 6,589 MiB | +1,494 MiB. 병행 작업 영향, 슬림화 효과 판정 불가 |
| 알림 지연(API 주입 → sink, 3회) | 40.2 / 40.3 / 40.3초 | 10.1 / 10.0 / 10.2초 | 잔여 지연은 `group_wait` 10초. 차이 30초의 원인은 cluster peer 대기로 추정(미검증) |
| `make alert-smoke` | 실패(20초 대기 초과) | 통과 | |
| `make loki-alert-smoke` | 실패(90초, DNS 오류) | 통과(30.8초) | 사전 결함: `alertmanager` 호스트명 부재 |
| chat-api 메시지 | 201, `COMPLETED` | 201, `COMPLETED` | 1건 표본, 지연 비교 미수행 |
| `make redis-smoke` | 통과 | 통과 | `REDIS_URI=redis://redis:6379` |
| 단일 Redis 재시작 복구 | — | 0.5초, 2,000키 보존 | 임시 컨테이너, Sentinel 승격 7초(EXP-0080) 대비 |
| Prometheus 활성 Alertmanager | 3 | 1 | `/api/v1/alertmanagers` |
| 규칙·설정 검증 | — | `promtool check config` 통과, 규칙 22개 통과, 단위 시험 3개 파일 통과, `amtool check-config` 통과, `compose config -q` 통과 | |

## 해석

- 6개 컨테이너 제거는 한도 −576 MiB, 귀속 사용량 −83.6 MiB. 사용량은 한도보다 훨씬 작음: HA 컨테이너 한도의 대부분은 미사용 여유
- 효과가 가장 큰 항목은 자원이 아니라 알림 경로. cluster가 알림 지연을 30초 늘렸고, 서비스 이름 변경이 Loki ruler 알림을 끊었으나 ADR-0053 검증은 이를 미발견
- 전체 사용량 감소는 입증 불가. 병행 작업과 JVM·Tempo 주기 동작이 −83.6 MiB보다 큼

## 한계

- 반복 측정 1회. 전체 합 비교는 잡음 지배 (n≥3 반복 0건)
- 변경 중 tool-runtime·Alertmanager 재기동 구간(약 20초)의 알림·툴 실행 오류는 관측만 하고 정량화 안 함
- `alert-latency.py`는 Alertmanager에 직접 주입. Prometheus 평가 지연(15초 주기, `for`) 미포함
- 단일 Redis 재시작은 임시 컨테이너 측정. tool-runtime 재연결·오류율 미측정
- 미참조 볼륨 `aiops_redis-replica-data`, `aiops_alertmanager-data-2`, `aiops_alertmanager-data-3` 삭제 안 함 (수동 정리 대상)
- 실 LLM(OpenAI) 호출 경로 1건 사용. Ollama 미가동
