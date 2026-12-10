# EXP-0106: Tempo working set 급등 억제와 백업 작업 메모리 피크

- 날짜: 2026-12-11
- Phase / 작업: P16 / Compose 자원 한도 검토 후속
- 코드 버전: `a9e23dc` (`git rev-parse --short HEAD`, 작업 트리에 미커밋 변경 포함)
- 관련 ADR: ADR-0080, ADR-0071, ADR-0076

## 질문

1. Tempo working set이 약 30분 주기로 급등하는 원인과, 같은 부하에서 `GOMEMLIMIT`·한도 조정이 최대를 낮추는지.
2. `make backup-now` 1회의 메모리 피크가 한도 128 MiB 대비 어느 수준인지, 한도 변경 근거가 있는지.

## 조건

| 항목 | 값 |
| --- | --- |
| 시나리오 | 장애 주입 없는 공유 스택. Tempo 전후 비교 |
| 주입 메커니즘과 파라미터 | 미해당 |
| 부하 | `loadgen --rps 2 --duration 600 --seed 7`, 1200요청, 변형당 1회. 560초 시점 `POST /flush`(block 완료 강제) |
| Tempo 변형 | 변경 전 `GOMEMLIMIT` 1000MiB·한도 1,280m, V1 512MiB·1,280m, V2 384MiB·1,280m, V3 384MiB·768m. 변형마다 `aiops-tempo-1`만 재생성(데이터 볼륨 유지) |
| 격리 시험 | 별도 Tempo 2.6.1 컨테이너(tmpfs, 한도 1,280m, 2 spans/s, 420초, `max_block_duration: 2m`), A 기본 / B `parquet_row_group_size_bytes` 8,000,000 / C `GOMEMLIMIT` 400MiB |
| 백업 | `make backup-now` 3회(`backup_probe.py`), `compose run` 1회성 컨테이너 3회(`backup_peak.sh`), 서비스별 |
| 반복 횟수 | Tempo 변형당 1회, 백업 서비스당 3회 |
| 환경 | Colima aarch64 VM(10 CPU, 약 13 GiB), 호스트 Ollama 미사용. Docker·Colima 버전 기록 누락 |

## 결과

### Tempo: 이전 10시간 관찰 (변경 전 구성, 30초 간격)

| 지표 | 값 |
| --- | --- |
| working set 최소 / p50 / p95 / 최대 | 81.1 / 167.1 / 670.4 / 1,049.9 MiB |
| Go heap 사용 최대 | 859.0 MiB |
| 400 MiB 초과 구간 | 6회, 5분 안팎. 유휴 수준 668~735 MiB 4회, 1,036 MiB 1회, 128 spans/s 부하 중 1,050 MiB 1회 |
| 급등 폭 | 07:36~07:40Z에 130 → 734 MiB(heap 69 → 603 MiB, 표본 1칸) |

### Tempo: 같은 부하 전후 (운영 스택)

| 구성 | working set 최대 (MiB) | 평균 | heap 최대 | CPU 평균 / 최대 (core) | 요청 지연 p50 / p95 (ms) | HTTP 결과 |
| --- | --- | --- | --- | --- | --- | --- |
| 변경 전 | 628.5 | 342.0 | 538.1 | 0.0273 / 0.057 | 1,338 / 1,866 | 201 1200 |
| V1 512MiB | 505.9 | 250.0 | 445.7 | 0.0257 / 0.055 | 1,365 / 1,890 | 201 1198, 502 1, 504 1 |
| V2 384MiB | 373.6 | 170.1 | 339.2 | 0.0259 / 0.063 | 1,339 / 1,830 | 201 1200 |
| V3 384MiB·768m(최종) | 377.7 | 248.0 | 351.8 | 0.0314 / 0.127 | 1,307 / 1,806 | 201 1199, 502 1 |

유휴 상태 강제 flush(변경 전 구성, 부하 없음): working set 176.2 → 424.8 MiB(9초 안), 100초 최대 466.9 MiB.

### Tempo: 격리 시험 (2 spans/s, 420초)

| 변형 | working set 최대 (MiB) |
| --- | --- |
| A 기본 | 191.9 |
| B row group 8MB | 200.8 |
| C `GOMEMLIMIT` 400MiB | 156.8 |

### 백업 피크 (한도 128 MiB)

| 측정 | postgres-backup | intelligence-db-backup |
| --- | --- | --- |
| cgroup `memory.peak` 정확값, 3회 | 14.2 / 14.8 / 14.4 MiB | 21.3 / 21.6 / 21.8 MiB |
| `make backup-now` 중 cgroup 표본 최대, 3회 | 15.49 / 14.95 / 15.34 MiB | 23.11 / 23.03 / 23.06 MiB |
| 한도 대비 최대 비율 | 0.121 | 0.181 |
| `make backup-now` 종료 코드 | 0, 0, 0 | 같은 실행 |

## 해석

- 급등은 ingester가 약 30분마다 head block을 완성할 때 발생. 근거: 급등 시각과 `head block cut`·`blocks_flushed` 일치, 부하 없는 `POST /flush`로 +250 MiB 재현, heap 프로파일의 parquet writer 버퍼. 변환 중 무엇이 크기를 정하는지는 미규명(격리 시험은 +95 MiB 수준만 재현, row group 크기 영향 0).
- `GOMEMLIMIT` 하향이 같은 부하 최대를 628.5 → 505.9(512MiB) → 373.6 MiB(384MiB)로 낮춤. CPU 평균은 0.0257~0.0314 core로 같은 크기이나 V3의 CPU 순간 최대 0.127 core는 변경 전 0.057보다 큼(원인 미분석).
- 요청 지연 p50·p95는 네 구성에서 ±5% 이내. 502·504 3건은 V1·V3에서만 발생했으나 원인 미분석, 변형당 1회라 Tempo 영향 유무 판단 불가.
- 백업 피크는 한도의 18% 이하라 128 MiB 변경 근거 0건. 한도 유지.

## 한계와 위협 요인

- Tempo 변형당 부하 1회. 반복 변동·block 주기 위상 차이로 평균 비교는 참고용. V3 cAdvisor 창 p50 331.8 MiB는 재생성 직후 plateau 포함
- 최종 구성에서 이전 10시간과 같은 장시간(30분 주기 다수 회) 관찰 미실시. 이전 10시간 최대 1,049.9 MiB가 억제되는지는 미측정
- 변경 후 유휴 강제 flush 재측정은 plateau 시작이라 급등 크기 측정 실패(삭제). 정착 뒤 재측정은 시간 제한으로 중단, 결과 0건
- 격리 시험은 운영 규모 급등 미재현. block 설정(`max_block_duration`, `max_block_bytes`) 효과 미측정
- 502·504 3건 원인 미분석
- 백업은 DB 68 MB·암호화 dump 2.9 MB 규모 3회. 규모 증가 시 피크 미측정. `docker stats --no-stream`은 4초 작업에서 표본 0건, 스트림 1표본(postgres 4.48 MiB)만 확보. cAdvisor는 1회성 컨테이너 미관측
- 감지 시험 dump 경로는 `subprocess` 대체 시험만, 실제 `detection_trial.py` 실행 0건

## 원시 데이터

- `docs/evidence/2026-12-11/gap-closure/summary-before-10h.txt`, `raw-before-10h-*.json`, `before-window.epoch`
- `docs/evidence/2026-12-11/gap-closure/tempo-log-excerpt-before-recreate.txt`, `pprof-heap-after-flush.txt`
- `docs/evidence/2026-12-11/gap-closure/flush-before-idle.tsv`, `flush-before-load.tsv`, `flush-v1-gomemlimit512-load.tsv`, `flush-v2-gomemlimit384-load.tsv`, `flush-v3-final-384-768m-load.tsv`, `probe-summary.txt`
- `docs/evidence/2026-12-11/gap-closure/summary-{before,v1-gomemlimit512,v2-gomemlimit384,v3-final-384-768m}-load.txt`, `raw-*-load-*.json`, `load-*.start.epoch`
- `docs/evidence/2026-12-11/gap-closure/load-before.log`, `load-v1-gomemlimit512.log`, `load-v2-gomemlimit384.log`, `load-v3-final-384-768m.log`, `load-latency-summary.txt`, `experiments/runs/r-20261210-{1742,3332,f1f2,bb5a}/load.jsonl`
- `docs/evidence/2026-12-11/gap-closure/lab-{A-default,B-rowgroup8mb,C-gomemlimit400}.tsv`, `lab-configs/`, `lab-run.log`
- `docs/evidence/2026-12-11/gap-closure/backup-run-{1,2,3}.{tsv,make.log}`, `backup-peak-exact.txt`, `docker-stats-stream-*.{tsv,log}`, `cadvisor-backup-run-working-set.txt`
- 수집기: `tempo_series.py`, `flush_probe.py`, `tempo_lab.py`, `backup_probe.py`, `backup_peak.sh` (같은 디렉터리)

## 재현 명령

```bash
# Tempo 전후 (변형마다 infra/compose.yaml의 tempo mem_limit·GOMEMLIMIT 변경 후)
docker compose -p aiops -f infra/compose.yaml up -d --no-deps tempo
date +%s > docs/evidence/2026-12-11/gap-closure/load-<이름>.start.epoch
uv run --project experiments --locked python -m aiops_experiments.loadgen --rps 2 --duration 600 --seed 7 &
python3 docs/evidence/2026-12-11/gap-closure/flush_probe.py --tag <이름> --seconds 700 --flush-at 560
python3 docs/evidence/2026-12-11/gap-closure/tempo_series.py --start <epoch> --end <epoch+700> --tag <이름> --step 15
# 이전 10시간 구간
python3 docs/evidence/2026-12-11/gap-closure/tempo_series.py --start 1796884307 --end 1796920307 --tag before-10h --step 30
# 격리 시험
python3 docs/evidence/2026-12-11/gap-closure/tempo_lab.py --name A-default --config docs/evidence/2026-12-11/gap-closure/lab-configs/A-default.yaml --seconds 420
# 백업 (저장소 루트)
for r in 1 2 3; do python3 docs/evidence/2026-12-11/gap-closure/backup_probe.py --run $r --out docs/evidence/2026-12-11/gap-closure; done
for s in postgres-backup intelligence-db-backup; do docs/evidence/2026-12-11/gap-closure/backup_peak.sh $s 3; done
# 시험 dump 단위 시험
cd intelligence && uv run pytest -q tests/test_trial_dump.py tests/test_remediation_trial.py
```
