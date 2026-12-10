---
id: ADR-0080
title: Tempo 메모리 급등 억제(GOMEMLIMIT·한도 재산정), 백업 한도 유지, 감지 시험 스키마 dump 공용화
status: proposed
tech: []
date: 2026-12-11
phase: P16
supersedes:
---

## 문제

- Tempo working set이 약 30분 주기로 116~170 MiB에서 600~1,050 MiB로 급등. 10시간 구간 최대 1,049.9 MiB가 한도 1,280 MiB의 82%, `GOMEMLIMIT` 1000MiB의 1.05배. ADR-0071이 "한도 1,280 MiB = 최대 723 MiB의 1.8배"로 산정했으나 이후 최대가 1,050 MiB로 올라 여유 1.2배로 감소
- 백업 작업 1회의 메모리 피크가 미측정(ADR-0076 남은 한계). 한도 128 MiB의 적정 여부 판단 불가
- 조치 시험(`remediation_trial.py`)만 시험 스키마를 `pg_dump`로 보존(ADR-0077 개정). 감지 시험(`detection_trial.py`)은 중단·실패 시 DB 상태 보존 경로 0건

## 기존 방식

| 항목 | 내용 |
| --- | --- |
| Tempo | `mem_limit: 1280m`, `GOMEMLIMIT: 1000MiB`, `tempo.yaml`에 `compactor.compaction.block_retention: 24h`만 지정(ingester·block 설정은 Tempo 2.6.1 기본값) |
| 백업 | 서비스별 `mem_limit: 128m`, 피크 미측정 |
| 시험 dump | `remediation_trial.py` 내부 `dump_schema`. 감지 시험은 해당 기능 0건 |

## 측정 근거

### 급등 원인 (원시: `docs/evidence/2026-12-11/gap-closure/`)

| 관찰 | 결과 | 원시 경로 |
| --- | --- | --- |
| 이전 10시간(Prometheus `query_range`, 30초 간격, 컨테이너 가동 약 10시간, 한도 1,280 MiB) | working set 최소 81.1, p50 167.1, p95 670.4, 최대 1,049.9 MiB. Go heap 사용 최대 859.0 MiB, RSS 최대 1,034.6 MiB | `summary-before-10h.txt`, `raw-before-10h-*.json` |
| 400 MiB 초과 구간 6회 | 5분 안팎 지속. 2 spans/s 유휴 수준(live trace 약 10개)에서 668~735 MiB 4회와 1,036 MiB 1회, 128 spans/s 부하 중 1,050 MiB 1회 | 같은 파일 |
| 급등 시점 | 07:36:17Z 130 → 07:40:17Z 734 MiB, 한 표본 간격(30초)에 Go heap 69 → 603 MiB. 이후 625 → 443 → 144 MiB 순으로 약 6분에 걸쳐 회귀 | `raw-before-10h-working-set.json`, `raw-before-10h-go-heap-inuse.json` |
| 급등과 block 완료 | 같은 구간 `tempo_ingester_blocks_flushed_total` 증가. 컨테이너 로그에서 `head block cut`이 16:20:32Z·16:50:42Z(간격 30분 10초)이고 `block completed` 0.69~1.70초. `max_block_duration` 기본값 30분(Tempo 2.6 문서)과 일치 | `tempo-log-excerpt-before-recreate.txt`, `raw-before-10h-blocks-flushed-rate.json` |
| 강제 재현(`POST /flush`, 부하 없음) | working set 176.2 → 424.8 MiB, heap 사용 73.1 → 335.2 MiB가 9초 안에 상승 | `flush-before-idle.tsv`, `flush_probe.py` |
| heap 프로파일(flush 직후 `/debug/pprof/heap`) | 상위 할당이 `parquet-go` writer의 column buffer(`newRepeatedColumnBuffer`, 약 20 MiB 항목 3개)와 WAL 행 읽기(`rowGroupRows.init`, 7.3 MiB). 즉 WAL → 완성 block 변환 중 parquet 버퍼 | `pprof-heap-after-flush.txt` |
| Go 런타임 동작 | `go_memstats_heap_sys_bytes` p50 798 MiB, 한 번 오른 heap은 회수 지연, `GOMEMLIMIT` 1000MiB는 한계 근처에서야 GC 압력 부여 | `summary-before-10h.txt` |

수집 구간 한계: 이전 10시간 표본은 부하·유휴가 섞였고 단일 컨테이너 수명 하나.

### 격리 시험 (공유 스택 외 Tempo 2.6.1 컨테이너, tmpfs, 2 spans/s, 420초, `max_block_duration: 2m`)

| 변형 | working set 최대 | 해석 |
| --- | --- | --- |
| A: 기본 block 설정 | 191.9 MiB | 3회 cut에서 heap 증가 약 +95 MiB. 운영의 +600 MiB 급등 재현 실패 |
| B: `parquet_row_group_size_bytes: 8000000`(기본 100MB의 8%) | 200.8 MiB | A와 차이 0. row group 크기는 이 조건에서 지렛대 아님 |
| C: A + `GOMEMLIMIT` 400MiB | 156.8 MiB | 격리 환경 heap이 한도에 못 미쳐 효과 판단 불가 |

격리 시험은 급등 크기를 재현하지 못했다(운영 block은 실제 span·속성 구성이 더 크고 30분치). 따라서 "parquet 설정 변경으로 급등 제거"는 입증하지 못했고, 아래 운영 시험의 `GOMEMLIMIT` 조정만 근거로 채택. 원시: `lab-A-default.tsv`, `lab-B-rowgroup8mb.tsv`, `lab-C-gomemlimit400.tsv`, `tempo_lab.py`, `lab-configs/`.

### 같은 부하 전후 비교 (운영 스택, 같은 Tempo 데이터 볼륨, `aiops-tempo-1`만 재생성)

조건: `loadgen --rps 2 --duration 600 --seed 7` 1200요청 + 560초 시점 `POST /flush`로 block 완료 강제. 변형당 1회. working set은 컨테이너 cgroup `memory.current - inactive_file`(1초 간격 표본 645개).

| 구성 | working set 최대 | 평균 | heap 사용 최대 | CPU 평균 | 부하 HTTP 결과 | 원시 |
| --- | --- | --- | --- | --- | --- | --- |
| 변경 전: `GOMEMLIMIT` 1000MiB, 한도 1,280m | 628.5 MiB | 342.0 | 538.1 | 0.0273 core | 1200/1200 HTTP 201 | `flush-before-load.tsv`, `summary-before-load.txt`, `load-before.log` |
| V1: `GOMEMLIMIT` 512MiB, 1,280m | 505.9 MiB | 250.0 | 445.7 | 0.0257 core | 201 1198, 502 1, 504 1 | `flush-v1-gomemlimit512-load.tsv`, `load-v1-gomemlimit512.log` |
| V2: `GOMEMLIMIT` 384MiB, 1,280m | 373.6 MiB | 170.1 | 339.2 | 0.0259 core | 1200/1200 HTTP 201 | `flush-v2-gomemlimit384-load.tsv`, `load-v2-gomemlimit384.log` |
| V3(최종): `GOMEMLIMIT` 384MiB, 768m | 377.7 MiB | 248.0 | 351.8 MiB | 0.0314 core | 201 1199, 502 1 | `flush-v3-final-384-768m-load.tsv`, `load-v3-final-384-768m.log` |

부하 지연(요청 지연 p50 / p95, ms): 변경 전 1,338 / 1,866, V1 1,365 / 1,890, V2 1,339 / 1,830, V3 1,307 / 1,806 (`load-latency-summary.txt`, 원시 `experiments/runs/r-20261210-{1742,3332,f1f2,bb5a}/load.jsonl`). 502·504 3건의 원인은 미분석(Tempo는 요청 경로 밖, Collector 영구 큐가 전송을 비동기 처리). 변형당 1회라 우연과 Tempo 영향을 구분하지 못함.

주의: V3의 Prometheus 창 working set p50 331.8 MiB는 재생성 직후 block 완료 plateau가 길게 이어진 구간을 포함(`summary-v3-final-384-768m-load.txt`). 변경 전·V1·V2 평균과 직접 비교는 부하 시점·block 주기 위상이 달라 참고용.

### 백업 작업 메모리 (`make backup-now` 3회)

| 측정 | postgres-backup | intelligence-db-backup | 원시 |
| --- | --- | --- | --- |
| cgroup `memory.peak` 정확값(`compose run` 1회성 컨테이너 3회) | 14.2 / 14.8 / 14.4 MiB | 21.3 / 21.6 / 21.8 MiB | `backup-peak-exact.txt`, `backup_peak.sh` |
| `make backup-now` 중 cgroup 표본(0.2초 간격) 최대 | 15.49 / 14.95 / 15.34 MiB | 23.11 / 23.03 / 23.06 MiB | `backup-run-{1,2,3}.tsv`, `backup_probe.py` |
| 한도 대비 최대 비율 | 0.121 | 0.181 | 위 표본 |
| `docker stats` | 스트림 1표본 4.48 MiB(3.5%) | 표본 미확보 | `docker-stats-stream-*.tsv` |
| cAdvisor | 1회성 컨테이너(`*-run-*`) 시계열 0건(수명 4초가 15초 scrape 주기보다 짧음). 상시 컨테이너는 0.58~0.64 MiB(유휴) | | `cadvisor-backup-run-working-set.txt` |

백업 DB 크기: intelligence 68 MB(`pg_database_size`), 암호화 dump 2.9 MB.

## 요구사항

- 같은 부하에서 Tempo working set 최대를 `GOMEMLIMIT`·한도로 낮추되, 요청 지연·CPU 악화 0건 목표(결과: 지연 ±5% 이내, CPU 최대 0.127 vs 0.057 core 악화, 502·504 3건 원인 미분석으로 미충족)
- 한도는 ADR-0071 규칙(실측 최대 × 1.5 이상의 다음 단계) 유지
- Tempo 데이터 볼륨 유지, 해당 서비스만 재생성
- 백업 한도는 정확한 피크 증거가 있을 때만 변경
- 감지 시험 종료 경로의 스키마 dump는 시험 오류를 가리지 않고, 두 시험이 같은 구현 공유

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 정적 `mem_limit` + Go `GOMEMLIMIT`, Tempo 단일 바이너리·기본 block 설정. 장시간 가동 중 급등이 한도의 82%까지 상승 |
| 하위: 현행 유지(`GOMEMLIMIT` 1000MiB, 1,280m) | 기각: 10시간 최대 1,049.9 MiB로 `ContainerMemoryNearLimit`(0.9 = 1,152 MiB)까지 여유 약 100 MiB. 같은 부하 변경 전 최대 628.5 MiB |
| 하위: `GOMEMLIMIT`만 낮춤(512MiB → 384MiB) | 채택. 같은 부하 최대 628.5 → 505.9 → 373.6 MiB. 설정 1줄, 서비스 추가·재구성 0건. GC가 한도 앞에서 동작해 heap 상승분을 회수(Go GC 가이드의 soft limit) |
| 동급 대체: Tempo block 설정(`parquet_row_group_size_bytes`, `max_block_duration`, `max_block_bytes`) | 보류: 격리 시험에서 row group 8MB 효과 0(191.9 → 200.8 MiB), 운영 규모 급등 미재현. `max_block_duration`을 줄이면 block 수가 늘어 compaction 부하 증가 가능, 미측정. 상류 보고(grafana/tempo 토론 #1946)는 `max_block_bytes` 하향이 ingester 메모리를 낮췄다고 하나 분산 구성 대상이며 이 환경 재현 0건 |
| 동급 대체: Tempo 수집량 제한(`overrides.ingestion`) | 기각: 목적은 급등(span 수가 아닌 block 완료 시점 할당). 유휴 2 spans/s에서도 668~735 MiB 급등 관측 |
| 상위: 한도만 상향(1,280m → 2,048m) | 기각: 원인 미해결, VM 한도 합계만 증가(ADR-0074 합계 1.25배 이하 관리 원칙) |
| 상위: 한도만 하향(768m), `GOMEMLIMIT` 유지 | 기각: Go는 `GOMEMLIMIT` 1000MiB가 768m 한도보다 높아 OOM kill 전에 GC 압력 0건 |
| 상위: Tempo 제거(Collector file exporter만 유지) | 기각: Grafana trace 조회 경로 손실(ADR-0045). 현 근거로 불필요 |
| 상향 조건 | `GOMEMLIMIT` 384MiB에서도 working set이 한도의 0.9를 넘거나 `ContainerRestarted`·OOM 재현 → block 설정 단계(`max_block_duration`, `max_block_bytes`) 측정, 그다음 한도 상향 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| `GOMEMLIMIT` 하향 + 한도 768m | 변경 2줄. GC가 한도 앞에서 회수 | 한도에 근접하면 GC 빈도·CPU 증가 위험 | 최대 628.5 → 373.6~377.7 MiB, CPU 평균 0.0273 → 0.0259~0.0314 core |
| Tempo block 설정 조정 | 급등 자체 완화 가능성 | 격리 시험 효과 0, compaction 증가 가능 | row group 8MB 191.9 → 200.8 MiB(격리) |
| 한도 상향 | 단순 | 원인 방치 | 미측정 |
| 백업 한도 128m 유지 | 근거 확보(피크 대 한도 0.181) | 0건 | 피크 최대 23.11 MiB(0.181) |
| 백업 한도 하향(예: 64m) | VM 한도 합 64 MiB 감소 ×2 | 피크 대 한도 비율이 0.36으로 ADR-0071 기준(×1.5 이상)은 만족하나 DB 증가 시 여유 감소, 이득 미미 | 미적용 |
| 시험 dump 공용 모듈 `trial_dump.py` | 두 시험이 같은 구현·같은 오류 정책 | 모듈 하나 추가 | 단위 시험 통과(아래) |

## 선정 이유

급등은 ingester가 30분마다 WAL을 parquet block으로 완성할 때 만드는 임시 버퍼가 원인으로 보인다. 근거는 급등 시각과 `head block cut`·`blocks_flushed` 일치, 부하 없는 `POST /flush`로 +250 MiB 재현, heap 프로파일의 parquet writer 버퍼다. 다만 격리 시험이 크기를 재현하지 못해 변환 중 어떤 설정이 크기를 정하는지는 입증하지 못했다. 그래서 원인 쪽 설정(block·row group)이 아닌 Go 런타임 쪽 조절 `GOMEMLIMIT`을 선택했다. GC가 한도 앞에서 회수하므로 heap 급등이 억제되고, 같은 부하에서 working set 최대가 628.5 → 373.6 MiB(384MiB)로 낮아졌다. CPU 평균은 0.0259~0.0314 core로 변경 전 0.0273과 같은 크기. 한도는 최대 377.7 MiB × 1.5 = 566.6 MiB의 다음 단계 768 MiB. 1,280 MiB 대비 512 MiB(합계 한도) 감소.

백업 한도는 정확한 피크(최대 22.9 MiB, 표본 최대 23.11 MiB)가 128 MiB의 18% 이하라 변경 근거가 없고, 줄여도 합계 이득이 작아 유지한다.

시험 dump는 `remediation_trial.py`의 구현을 `experiments/tools/trial_dump.py`로 옮겨 `detection_trial.py`도 종료 경로에서 호출. 시험 오류가 이미 있으면 dump 실패를 경고로 남겨 원 오류 보존, 시험이 성공했으면 dump 실패를 전파. `remediation_trial.py`는 기존 정리 루프를 그대로 두고 import만 변경(기존 시험 57건 통과).

## 도입 결과

| 변경 | 내용 |
| --- | --- |
| `infra/compose.yaml` `tempo` | `mem_limit` 1280m → 768m, `GOMEMLIMIT` 1000MiB → 384MiB, 사유 주석. Tempo 데이터 볼륨 유지, `aiops-tempo-1`만 재생성(`up -d --no-deps tempo`) 3회(512MiB, 384MiB, 최종 768m) |
| `infra/tempo/tempo.yaml` | 변경 0건 |
| `infra/prometheus/rules/target-system.yml` | 변경 0건. 기존 `ContainerMemoryNearLimit`(0.9 × 768 MiB = 691.2 MiB)이 최대 377.7 MiB의 1.83배에서 동작하므로 Tempo 전용 규칙 불필요 |
| 백업 서비스 | 변경 0건 (128m 유지) |
| `experiments/tools/trial_dump.py` | `dump_schema`(원자적 게시, 기존 경로 거부, 실패 시 임시 파일 삭제)와 `dump_schema_at_trial_end` |
| `experiments/tools/detection_trial.py` | `finally`에서 watch·work 종료 뒤 `<이름>-logs/schema.dump` 저장. 종료 실패 시에도 dump 시도 |
| `experiments/tools/remediation_trial.py` | `dump_schema`를 `trial_dump`에서 import (동작 불변) |
| 시험 | `intelligence/tests/test_trial_dump.py` 신규 8건 + `test_remediation_trial.py` 기존 전부 통과(합계 57건: 신규 8 + 기존 49) |

검증: `docker compose -p aiops -f infra/compose.yaml config -q` 통과, `promtool check config` 통과, ruff 통과.

## 트레이드오프

- Tempo 메모리 여유는 `GOMEMLIMIT` 의존. 한도 근처에서 GC가 잦아지는 위험은 CPU 평균(0.0259~0.0314 core)으로만 확인했고 최악 구간 CPU는 최대 0.127 core(V3)로 변경 전 0.057보다 큼. 원인 미분석
- 급등 자체는 사라지지 않고 높이만 낮아짐. block 완료 시점 CPU·지연 영향은 별도 측정 0건
- 감지 시험이 종료 시 `pg_dump`를 실행해 종료가 수 초 늘고, 컨테이너 `aiops-intelligence-db-1` 이름에 의존(`remediation_trial.py`와 동일)

## 남은 한계

- 변형당 부하 1회(600초)라 반복 변동 미측정. 이전 10시간 최대 1,049.9 MiB를 `GOMEMLIMIT` 384MiB가 같은 장시간 조건에서 억제하는지는 미측정(최종 구성 장시간 관찰 0건)
- 부하 502 2건·504 1건의 원인 미분석. 변경 전·V2는 0건, V1·V3에 각 1~2건. Tempo와의 인과 미입증·미반증
- 격리 시험이 운영 규모 급등을 재현하지 못해 block 설정 효과는 미측정. `max_block_duration`·`max_block_bytes` 변경은 미시험
- 변경 후 유휴 상태 `POST /flush` 재측정 100초 1회는 이미 상승 plateau에서 시작해 급등 크기 측정 실패(`flush-after-idle.tsv`는 이 작업이 만든 무효 측정 파일로 폐기, 결과 신뢰 불가). 정착 후 재측정(대기 후 실행 예정이던 `after-idle-settled`)은 중단되어 결과 0건
- 백업 피크는 DB 크기 68 MB·dump 2.9 MB에서 3회. 크기 증가 시 피크 변화 미측정. cAdvisor의 1회성 백업 컨테이너 관측 0건
- 감지 시험의 실제 `pg_dump` 경로는 `subprocess` 대체 시험만 통과. 실제 감지 시험(`detection_trial.py`) 실행은 미실시(지시에 따라 실행 금지)
- Docker·Colima 버전 미기록

## 재현 조건

```bash
# 전후 비교 (공유 스택, 장애 주입 0건)
uv run --project experiments --locked python -m aiops_experiments.loadgen --rps 2 --duration 600 --seed 7 &
python3 docs/evidence/2026-12-11/gap-closure/flush_probe.py --tag <이름> --seconds 700 --flush-at 560
python3 docs/evidence/2026-12-11/gap-closure/tempo_series.py --start <epoch> --end <epoch+700> --tag <이름> --step 15
# 적용
docker compose -p aiops -f infra/compose.yaml up -d --no-deps tempo
# 격리 시험
python3 docs/evidence/2026-12-11/gap-closure/tempo_lab.py --name A-default --config docs/evidence/2026-12-11/gap-closure/lab-configs/A-default.yaml
# 백업 피크
python3 docs/evidence/2026-12-11/gap-closure/backup_probe.py --run 1 --out docs/evidence/2026-12-11/gap-closure
docs/evidence/2026-12-11/gap-closure/backup_peak.sh postgres-backup 3
# 시험
cd intelligence && uv run pytest -q tests/test_trial_dump.py tests/test_remediation_trial.py
```

참고:

- Tempo 2.6 구성(ingester `max_block_duration` 기본 30m, block `parquet_row_group_size_bytes` 기본 100MB, `block_retention`): <https://grafana.com/docs/tempo/v2.6.x/configuration/>
- Go GC 가이드(메모리 한도 `GOMEMLIMIT`, soft limit): <https://go.dev/doc/gc-guide>
- Tempo ingester 주기 메모리 급등 사례: <https://github.com/grafana/tempo/issues/4792>, `max_block_bytes` 하향 효과 토론: <https://github.com/grafana/tempo/discussions/1946>
- Docker 메모리 제한: <https://docs.docker.com/engine/containers/resource_constraints/>
- ADR-0045, ADR-0057, ADR-0071, ADR-0076, ADR-0077, EXP-0106

## 적용 상태

- `proposed`: `GOMEMLIMIT` 384MiB·`mem_limit` 768m은 적용 중이나 30분 block cut 수회에 걸친 장시간 관측 미확보. 확보 전까지 `ContainerMemoryNearLimit`(691 MiB)로 감시, 502·504 재발 시 이전 값(1000MiB, 1280m) 복귀
