# EXP-0096: 컨테이너 자원 한도·로그 회전·재시작 정책 적용 검증

- 날짜: 2026-12-09
- Phase / 작업: Phase 16 인프라 보강
- 코드 버전: `4093436` + 미커밋 변경 (ADR-0071 구현분)
- 관련 ADR: ADR-0071, ADR-0067, ADR-0045, ADR-0047, ADR-0049

## 질문

- 메모리 한도를 31개 `aiops` 컨테이너 전부에 적용해도 서비스가 정상 동작하는가 (OOM kill 0건, `healthy`, 대화 API 스모크 통과)
- 실측 working set 최대의 1.5배 이상 한도에서 `working set / 한도`가 0.9 미만에 머무는가
- OOM kill·재시작·cAdvisor 이름 해석 실패·Prometheus 크기 한도 접근을 알림으로 포착 가능한가 (`container_oom_events_total` 사용 가능 여부 포함)
- 기존 보존 설정(Prometheus 7d·1GB, Loki 24h, Tempo 24h, OTel 파일 회전)이 실제 데이터에서 동작하는가
- 결과에 따라: 한도 값 조정, OOM 감지 수단 선택

## 조건

| 항목 | 값 |
| --- | --- |
| 환경 | colima(Virtualization.Framework) Docker 29.5.2, CPU 4개, 메모리 8 GiB(`MemTotal` 8,308,355,072), 호스트 macOS arm64 |
| 스택 | Compose project `aiops`, 컨테이너 31개(타 작업이 추가한 `intelligence-api` 포함), OpenAI primary, 호스트 Ollama 꺼짐 |
| 측정 구간(변경 전) | 2026-12-09T04:52:34Z ~ 06:04:34Z 72분, 15초 간격, VM 중단 약 3분 공백 포함. cAdvisor 이력이 ADR-0067 도입 이후로 짧아 일 단위 이력 0건 |
| 보강 이력 | JVM·프로세스 지표 약 25시간(표본 6,039개 × 15초 환산, 결측 없다고 가정) |
| 부하 | 변경 전 `r-20261209-e51e`(RPS 2, 150초, 시드 42), 변경 후 `r-20261209-f4c9`(RPS 3, 120초, 시드 42) |
| 반복 횟수 | 부하·스모크·알림 시험 각 1회 (OOM 시험 2회, 1회차는 cAdvisor 이름 해석 실패로 무효 처리 후 재실행). 분산 미측정 |
| 변경 | 서비스별 `mem_limit`, 공통 앵커(`restart: unless-stopped`, `json-file` 10 MB × 3), Go 서비스 `GOMEMLIMIT`, JVM `MaxRAMPercentage` 75 → 60, `prometheus`·`grafana` 헬스체크, Prometheus self-scrape, 알림 규칙 3개 |
| 적용 방식 | `docker compose up -d --no-deps <service>`를 서비스별로 순차 실행(관측 → 보조 → Redis → Postgres·Floci → Java). 부하·스모크는 적용 후 수행 |
| 외부 사건 | 2026-12-09 15:50 KST 호스트 프로세스 종료로 VM 중단, 15:59 `colima start`. 원인 미규명. 타 작업이 agent-orchestrator·tool-runtime을 재빌드·재기동 |

## 결과

| 지표 | 변경 전 | 변경 후 | 원시 경로 |
| --- | --- | --- | --- |
| 메모리 한도 지정 컨테이너 | 6 / 30 | 31 / 31 | `compose-before-change.txt`, `limit-ratio-after-change.txt` |
| 한도 없는 컨테이너(cAdvisor `== 0`) | 24 | 0 | `limit-ratio-after-change.txt` |
| `working set / 한도` 최대 | 0.568(ADR-0067, 한도 있는 6개 한정) | 0.554(agent-orchestrator), 31개 전부 0.9 미만 | 같은 파일 |
| 재시작 정책 `unless-stopped` | 1 / 30 | 31 / 31 | `inspect-after-change.txt` |
| 로그 회전 설정 | 0 / 30 | 31 / 31 | 같은 파일 |
| 헬스체크 | 23 / 30 | 25 / 30(+ `intelligence-api` 포함 26 / 31) | 같은 파일 |
| 컨테이너 헬스 상태 | 미해당 | 헬스체크 있는 26개 전부 `healthy` | 같은 파일 |
| `OOMKilled=true` 또는 `RestartCount > 0` | 미해당 | 0개(VM 재기동 이후 상태). 06:19~06:50Z 구간 `ContainerRestarted`는 agent-orchestrator(타 작업 재기동)·alloy(본 작업 재시작)만 firing | `limit-ratio-after-change.txt`, `alert-e2e.txt` |
| 한도 합계 | 미해당 | 14,144 MiB = VM 메모리 1.79배(초과 구독). 변경 전 working set max 합 약 6.0 GiB(VM의 77%) | `docker compose config` 합산, `summary-before-full.tsv` |
| 스모크(chat-api 대화 API) | 미해당 | 201 `COMPLETED`, run `6a9c08fc-58b9-41d9-926b-05a3693bc216`, 5 step, 5.44초. 1차 시도는 타 작업의 orchestrator 재기동 중 `503 UPSTREAM_UNAVAILABLE` | `smoke-after-limits.json`, `smoke-attempt1-503.json`. VM 재기동·Grafana 한도 상향 후 재실행 201 `COMPLETED`(run `7b55b0d9-2a40-488f-8395-735ff80227c6`): `smoke-after-vm-restart.json` |
| 부하(한도 적용 후) | 한도 전 300건 전부 201, p50 1,457 ms, p95 3,816 ms (RPS 2) | 360건 전부 201, p50 1,307 ms, p95 2,154 ms (RPS 3). RPS가 달라 지연 비교 불가 | `load-latency.txt` |
| JVM heap 상한(Tenured) | 384 MiB | 308 MiB | `history-rss-before-change.txt`, 질의 `jvm_memory_max_bytes{id="Tenured Gen"}` |
| 로그 파일 합계 | 47,192 KiB(30개) | 6,124 KiB(31개, 생성 직후) | `disk-before-change.txt`, `disk-after-change.txt` |
| 로그 회전 동작 | 미해당 | 38 MB 출력 → 파일 3개(1.0 + 10.0 + 10.0 MB) | `log-rotation-probe.txt` |
| VM 중단 후 자동 복구 | 첫 중단: 29개 `Exited (255)`, 수동 `compose up` 필요(원시 미보존) | 둘째 중단: 31개 전부 `Up`, 26개 `healthy`, `colima start` 완료 후 54초 시점 | `vm-restart-recovery.txt` |
| `container_oom_events_total` | 미해당 | OOM kill 중 항상 0 (Alloy v1.22.0, 커널 oom-kill 9건, 재시작 3회) | `oom-probe-2-alloy-v1.22.0.txt`, `oom-probe-alloy-v1.22.0.txt` |
| `ContainerRestarted` 실제 시험 | 미해당 | OOM 반복 컨테이너에서 60초 시점 firing | `alert-e2e.txt` |
| `ContainerMemoryNearLimit` 실제 시험 | 미해당 | 비율 0.948 컨테이너: 30초 pending → 330초 firing → Alertmanager `active` | 같은 파일 |
| `promtool` | 16 rules | 19 rules `SUCCESS`, 시험 5건 통과(기존 1 + 신규 4) | `promtool-test.txt` |
| cAdvisor `name` 해석 | 미해당 | `docker restart` 후 31건, `compose` 재생성 후 0건, VM 자동 기동 후 0건 | `cadvisor-name-race.txt` |
| Prometheus 보존 | 7d·1GB 설정, 동작 미검증 | 7일 초과 블록 삭제 로그 확인, TSDB 블록 84.4 MB / 한도 1,073.7 MB | `prometheus-retention-delete.txt`, `prometheus-loki-state-after.txt` |
| Loki·Tempo 보존 | 가장 오래된 데이터 21시간(24시간 초과 0개) | 22시간(24시간 초과 0개) | `disk-details-before-change.txt`, `retention-check-after-change.txt` |
| OTel 파일 exporter | 4개 848,504 KiB | 4개(`traces.jsonl` 114,692 KiB로 증가, 회전 파일 3개 유지) | `disk-before-change.txt`, `disk-after-change.txt` |
| pg_dump 1회 | 미해당 | 3초, 최대 16.6 MiB, CPU 최대 87% | `pg-backup-resource.txt` |

한도 산정 표(서비스별 p50·p95·max·한도·여유 배수)는 ADR-0071 `## 도입 결과`.

## 해석

- 질문 1 답: 31개 한도 적용 후 `OOMKilled` 0건, 헬스체크 보유 컨테이너 전부 `healthy`, 스모크 201 `COMPLETED`, 부하 360건 전부 201. 단, 관측 구간은 한도 적용 후 약 45분이고 장애 주입 부하는 미포함
- 질문 2 답: 최대 비율 0.554. 한도 산정 시 max × 1.5 이상 단계를 사용해 여유 배수 1.5배 이상(Grafana 1.5배, Alloy 1.6배, Java 1.7~1.8배)
- 질문 3 답: `container_oom_events_total`은 사용 불가(OOM kill 중 값 0). 대신 `container_start_time_seconds` 변경 감지(`ContainerRestarted`)가 OOM kill 후 자동 재시작을 60초 내 포착. 한도 근접 알림은 실제 컨테이너로 5분 `for`를 거쳐 Alertmanager까지 전달
- 질문 4 답: Prometheus는 7일 초과 블록을 삭제(로그 확인). Loki·Tempo는 24시간 초과 데이터 0개이나 가장 오래된 데이터가 21~22시간이라 삭제 동작의 직접 증거는 아님(24시간 도달 전). OTel 파일 합계는 설정 상한(약 1 GiB) 이내
- 예상 밖 결과 1: 한도 적용 직전 Grafana(구 컨테이너)가 663.1 MiB까지 상승해 초기 한도 768 MiB(비율 0.86)를 1 GiB로 상향. 변경 전 구간 max는 494.4 MiB였고, 한도 후 보강 구간에서 반증
- 예상 밖 결과 2: Alloy 재생성·VM 자동 기동 직후 cAdvisor `name` 라벨이 컨테이너 ID여서 `aiops-*` 시계열 전부 소실. `docker restart`로 복구. `CadvisorContainerSeriesMissing`이 이 상태를 감지하도록 추가
- 예상 밖 결과 3: Tempo 재기동 후 working set 최대 381.5 MiB(변경 전 723.0 MiB). `GOMEMLIMIT` 효과 여부는 부하·기동 조건이 달라 단정 불가
- 예상 밖 결과 4: 같은 날 VM이 2회 중단. 재시작 정책 적용 전후로 복구 방식이 달라진 것은 관측되나(수동 29개 → 자동 31개), 중단 원인(메모리 부족 여부 포함)은 미규명

## 한계와 위협 요인

- 변경 전 구간 72분, 일 단위 분포 미측정. 한도 산정은 그 구간 max 기준이며 야간 배치·장시간 부하 미반영
- 부하는 1회·RPS 2~3. 장애 주입 시나리오 부하 하 메모리 미측정(실험 영역 외)
- 변경 전·후 부하 RPS가 달라 지연 개선·악화 주장 불가
- Java 서비스 `MaxRAMPercentage` 75 → 60은 힙 사용 최대(147.4 MiB) 기준 근거. 대용량 입력 하의 GC 동작 미측정
- Loki·Tempo 저장소 디스크 크기 알림 0건(Loki 크기 지표 미제공). 보존은 시간 기반 설정만 확인
- OOM 직접 증거는 커널 로그뿐(VM 재기동 시 소실). `ContainerRestarted`는 의도적 재기동과 OOM을 구분 불가
- `docker system df -v` 불가(다른 스택의 깨진 컨테이너 스냅샷 오류)로 볼륨 크기는 `du` 기준
- 알림 실제 시험 중 Alertmanager→alert-sink 경로에 시험 알림 2종 기록 (임시 컨테이너 `aiops-memprobe`·`aiops-oomprobe`)
- 세션 관측값(첫 VM 중단 후 29개 `Exited (255)`, intelligence-db 경고 줄 수, Loki 폐기 표본 수)은 원시 출력 보존 실패

## 원시 데이터

- `docs/evidence/2026-12-09/resource-limits/` 전체
  - 수집 스크립트: `collect.py`, `history-rss.sh`, `measure-disk.sh`, `retention-check.sh`, `alert-e2e.sh`
  - 변경 전: `compose-before-change.txt`, `summary-before-full.tsv`, `summary-before-load.tsv`, `raw-before-*.json`(10KB 초과분 로컬 보관, ADR-0082), `history-rss-before-change.txt`, `disk-before-change.txt`, `disk-details-before-change.txt`, `docker-host.txt`
  - 변경 후: `inspect-after-change.txt`, `limit-ratio-after-change.txt`, `summary-after-full.tsv`, `summary-after-load.tsv`, `raw-after-*.json`(10KB 초과분 로컬 보관, ADR-0082), `history-rss-after-change.txt`, `disk-after-change.txt`, `retention-check-after-change.txt`, `prometheus-loki-state-after.txt`, `prometheus-retention-delete.txt`
  - 시험: `oom-probe-alloy-v1.22.0.txt`, `oom-probe-2-alloy-v1.22.0.txt`, `cadvisor-name-race.txt`, `alert-e2e.txt`, `promtool-test.txt`, `log-rotation-probe.txt`, `pg-backup-resource.txt`, `vm-restart-recovery.txt`
  - 스모크·부하: `smoke-after-limits.json`, `smoke-after-limits.log`, `smoke-attempt1-503.json`, `smoke-attempt1-503.log`, `smoke-after-vm-restart.json`, `smoke-after-vm-restart.log`, `load-latency.txt`
- `experiments/runs/r-20261209-e51e/`, `experiments/runs/r-20261209-f4c9/` (`load.jsonl`, 저장소 제외)

## 재현 명령

```bash
# 변경 전 측정 (Prometheus 이력, 구간은 에포크 초)
python3 docs/evidence/2026-12-09/resource-limits/collect.py --out docs/evidence/2026-12-09/resource-limits --start 1796774689 --end 1796796289 --tag before-full
bash docs/evidence/2026-12-09/resource-limits/history-rss.sh
bash docs/evidence/2026-12-09/resource-limits/measure-disk.sh before-change
bash docs/evidence/2026-12-09/resource-limits/retention-check.sh

# 구성 검증
docker compose -p aiops -f infra/compose.yaml config -q
docker run --rm -v "$PWD/infra/prometheus:/p:ro" --workdir /p/tests --entrypoint sh prom/prometheus:v3.1.0 \
  -c 'promtool check rules ../rules/target-system.yml && promtool test rules container-memory.test.yml container-health.test.yml'

# 적용 (서비스별 순차, 의존 서비스 재생성 방지)
docker compose -p aiops -f infra/compose.yaml up -d --no-deps <service>
docker restart aiops-alloy-1

# 변경 후 확인
curl -sG http://127.0.0.1:19090/api/v1/query --data-urlencode \
  'query=max by (name) (container_memory_working_set_bytes{job="cadvisor",name=~"aiops-.+"}) / max by (name) (container_spec_memory_limit_bytes{job="cadvisor",name=~"aiops-.+"} > 0)'
docker inspect $(docker ps -q --filter name=aiops-) --format '{{.Name}} {{.HostConfig.Memory}} {{.State.OOMKilled}} {{.RestartCount}}'
python3 docs/evidence/2026-12-09/step-limit/probe.py --agent-id 00000000-0000-4000-8000-000000000101 --label smoke-after-limits --runs 1 --out docs/evidence/2026-12-09/resource-limits
make exp-load RPS=3 DURATION=120
bash docs/evidence/2026-12-09/resource-limits/alert-e2e.sh
```
