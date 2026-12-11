# EXP-0102: Compose 자원 한도 재배분 근거

- 날짜: 2026-12-10
- Phase / 작업: P16 / Compose 자원 한도 검토
- 코드 버전: `2b6d2d1` (`git rev-parse --short HEAD`)
- 관련 ADR: ADR-0076 (proposed)

## 질문

짧은 콜드스타트와 정상 부하에서 컨테이너 메모리 working set·CPU throttling을 확인하고, 현재 Compose 메모리 한도 중 후속 측정 우선순위가 높은 서비스를 판별.

## 조건

| 항목 | 값 |
| --- | --- |
| 시나리오 | 장애 주입 없는 로컬 Compose 스택 콜드스타트 및 정상 부하 |
| 주입 메커니즘과 파라미터 | 미해당 |
| 콜드스타트 구간 | Prometheus query range 1796885477~1796885777, step 15초; 서비스별 표본 17~19건 |
| 부하 | 3 RPS, 150초, seed 42, 결과 450요청 |
| 부하 관측 구간 | Prometheus query range 1796885823~1796885980, step 15초; 서비스별 표본 11건 |
| 환경 | Colima aarch64 VM, 10 CPU, 약 13 GiB 메모리. Docker·Colima 버전 기록 누락 |
| 메모리 한도 합 | 현재 Compose 정규화 결과 13,760 MiB, `intelligence-db-backup` 128 MiB 포함. 개별 한도의 산술 합이며 예약량 아님 |

## 결과

| 지표 | 콜드스타트 5분 | 정상 부하 150초 |
| --- | --- | --- |
| 요청 결과 | 스모크 1건 HTTP 201, message·run `COMPLETED`, 지연 9.641초 | 450/450 HTTP 201; p50 1,226 ms, p95 1,724 ms, 최대 6,463 ms |
| 메모리 최대 / 한도 비율 최고 | Grafana 757.2/1,024 MiB = 0.739 | Grafana 721.3/1,024 MiB = 0.704 |
| 기타 주요 working set 최대 | tool-runtime 369.3/768 MiB; usage-service 368.1/768 MiB; chat-api 344.2/768 MiB; Alloy 292.0/512 MiB; OTel Collector 265.1/512 MiB; Floci 296.4/768 MiB | usage-service 402.8/768 MiB; tool-runtime 377.8/768 MiB; chat-api 378.2/768 MiB; Alloy 292.3/512 MiB; OTel Collector 285.5/512 MiB; Floci 323.5/768 MiB |
| 낮은 관측 비율 후보 | postgres-backup 0.6/128 MiB = 0.5%; intelligence-db-backup 0.6/128 MiB = 0.5%; evidence-capture 34.6/2,048 MiB = 1.7%; Redis replica 4.4/128 MiB = 3.5%; Tempo 114.1/1,280 MiB = 8.9% | postgres-backup 0.6/128 MiB = 0.4%; intelligence-db-backup 0.6/128 MiB = 0.5%; evidence-capture 34.6/2,048 MiB = 1.7%; Redis replica 4.5/128 MiB = 3.5%; Tempo 144.7/1,280 MiB = 11.3% |
| CPU throttled ratio | 관측 행 전체 0.000. 한도 없는 `aiops-backuptest-src` scratch는 분모에서 제외 | 관측 행 전체 0.000. 한도 없는 `aiops-backuptest-src` scratch는 분모에서 제외 |

## 2026-12-10 30분 post-recovery 관측

- 범위: Prometheus query_range 1796886294–1796888094, 15초 step, 현재 컨테이너 ID로 필터링해 같은 이름의 구 컨테이너 stale series 제외
- 표본: 32 컨테이너, 최대 working set/limit 0.630 (`agent-orchestrator` 484/768 MiB)
- Grafana 361.2/1,280 MiB, evidence-capture 36.1/1,024 MiB
- 원시: `docs/evidence/2026-12-10/resource-reallocation/post-recovery/{working-set-current,memory-limit-current,cpu-seconds-current}.json` — 로컬 보관(ADR-0082)
- 한계: 30분 단일 구간, backup peak·overnight·장애 부하 미측정

## 해석

콜드스타트와 3 RPS 정상 부하 모두에서 CPU throttling은 관찰되지 않음. Grafana working set은 기존 1,024 MiB 한도의 70~74% 수준. 1,280 MiB 상향은 최대 757.2 MiB의 1.69배 headroom으로 기존 1.5배 기준 충족.

`evidence-capture`는 측정 시점 한도 2,048 MiB 대비 최대 34.6 MiB로, 1,024 MiB로의 보수적 축소 적용. post-recovery 30분 측정에서도 36.1/1,024 MiB. 백업 컨테이너는 관측 working set이 0.6 MiB였지만 백업 작업 중 표본이 아니므로 128 MiB 한도 축소 판단 보류. 비율이 낮은 Redis·Tempo도 현재 자료만으로 축소하지 않고 각 기능 부하 측정 우선.

현재 작업 트리 Compose 한도 합계는 13,760 MiB. 신규 `intelligence-db-backup` 128 MiB가 포함되고 evidence-capture·Grafana 설정 후보도 반영된 합계. 해당 합계만으로 실제 메모리 수요나 호스트 압력을 추론하지 않음.

`docs/evidence/2026-12-10/docker-wipe/state-after.txt`의 15:36 KST Docker 상태는 BuildKit 외 컨테이너·이미지와 프로젝트 볼륨이 비어 있었음을 보여줌. Docker 초기화 사건의 상태는 확인되지만 actor·실행 명령·개별 데이터 손실 범위는 미확인.

부하 종료 후 Colima 가용 메모리 8,645 MiB, guest swap 0, 디스크 사용률 11%; macOS swap 사용량은 같은 시점 9,798.75 MiB. 단일 스냅샷이며 본 자원 설정 변경으로 호스트 압력이 변했다는 근거 아님.

## 한계와 위협 요인

- 콜드스타트 관측은 5분, 정상 부하는 150초로 30분 안정성·장시간 실험 대표성 미확인
- 서비스별 표본 수가 짧고, backup 작업·증거 캡처 피크 동시 측정 미실시
- cAdvisor working set은 cgroup `memory.peak` 전체와 다르며 순간 최대 누락 가능성
- 실험 전후 동일 조건 자원 비교가 없어 한도 변경의 성능·메모리 개선 효과 미측정
- Compose 한도 합계는 용량 상한 단순 합. VM 소비·macOS swap 사용량과 일대일 대응 불가
- Docker·Colima 버전 미기록, 호스트 스냅샷은 한 시점만 기록
- Docker 초기화 사건의 행위자·명령·손실 범위를 증거에서 확인 불가

## 원시 데이터

- `docs/evidence/2026-12-10/resource-reallocation/summary-coldstart-5min.tsv`
- `docs/evidence/2026-12-10/resource-reallocation/raw-coldstart-5min-{working-set,limit,cpu-seconds,cpu-cores,periods,throttled-periods}.json` — 로컬 보관(ADR-0082)
- `docs/evidence/2026-12-10/resource-reallocation/summary-load1-3rps-150s.tsv`
- `docs/evidence/2026-12-10/resource-reallocation/raw-load1-3rps-150s-{working-set,limit,cpu-seconds,cpu-cores,periods,throttled-periods}.json` — 로컬 보관(ADR-0082)
- `docs/evidence/2026-12-10/resource-reallocation/prom-window.py`
- `docs/evidence/2026-12-10/resource-reallocation/coldstart-analyze.py`
- `docs/evidence/2026-12-10/resource-reallocation/docker-events-coldstart.jsonl`, `docker-stats-coldstart.tsv` — 로컬 보관(ADR-0082, 45MB 이벤트 로그), 아래 분석 명령은 보관본을 같은 경로에 복원한 뒤 실행
- `docs/evidence/2026-12-10/resource-reallocation/load1.log`, `load1-latency.txt`, `smoke-coldstart.json`
- `docs/evidence/2026-12-10/resource-reallocation/cgroup-snapshot.sh`, `cgroup-snapshot-coldstart-t5min.tsv`, `cgroup-snapshot-after-coldstart.tsv`, `cgroup-snapshot-after-load1.tsv`, `cgroup-snapshot-after-captures.tsv`
- `docs/evidence/2026-12-10/resource-reallocation/host-vm-view-after-load1.txt`, `jvm-memory-after-load1.txt`
- `docs/evidence/2026-12-10/docker-wipe/state-after.txt`, `dockerd-journal.txt`

## 재현 명령

```bash
# Compose 정규화 서비스 메모리 한도 단순 합
docker compose -f infra/compose.yaml config --format json | python3 -c 'import json,sys; s=json.load(sys.stdin)["services"]; v=[int(x["mem_limit"]) for x in s.values() if x.get("mem_limit")]; print(f"services={len(v)} total_mib={sum(v)/1048576:.0f}")'

# 기존 5분 콜드스타트 시각으로 Prometheus query_range 재수집
out=$(mktemp -d)
python3 docs/evidence/2026-12-10/resource-reallocation/prom-window.py --start 1796885477 --end 1796885777 --tag coldstart-5min --out "$out"

# 기존 150초 부하 관측 시각으로 Prometheus query_range 재수집
out=$(mktemp -d)
python3 docs/evidence/2026-12-10/resource-reallocation/prom-window.py --start 1796885823 --end 1796885980 --tag load1-3rps-150s --out "$out"

# 콜드스타트 이벤트 및 docker stats 분석
python3 docs/evidence/2026-12-10/resource-reallocation/coldstart-analyze.py --events docs/evidence/2026-12-10/resource-reallocation/docker-events-coldstart.jsonl --stats docs/evidence/2026-12-10/resource-reallocation/docker-stats-coldstart.tsv --window 300

# 부하 생성 절차 재현(새 run 생성)
uv run --project experiments --locked python -m aiops_experiments.loadgen --rps 3 --duration 150 --seed 42

# 원시 결과 확인
cat docs/evidence/2026-12-10/resource-reallocation/load1-latency.txt
```

## 30분 부하와 trial 동시 관측 (2026-12-11)

- 구간 1,821초: 2 RPS 부하 3,600건(`r-20261210-c57a`)과 실주입 trial `p40` 동시 실행
- 컨테이너 32개 최대 working set/한도: Tempo 1,050/1,280 MiB = 0.820, usage-service 587/768 = 0.764, llm-gateway 566/768 = 0.738, agent-orchestrator 534/768 = 0.695
- CPU throttled periods 합계 0, OOMKilled·재시작 컨테이너 0
- Tempo 0.820으로 기존 최대 0.630 초과. 한도 1,280 MiB 유지, 상향 판단은 장시간 추가 관측 후
- 원시: `docs/evidence/2026-12-11/final-runs/resource-window.json`, `load-30min.log`
- 한계: 백업 실행 중 피크 미측정, 단일 30분 구간
