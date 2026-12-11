---
id: ADR-0076
title: Compose 컨테이너 메모리 한도 재배분
status: proposed
tech: []
date: 2026-12-10
phase: P16
supersedes:
---

## 문제

2026-12-10 Docker 초기화 사건 이후 자원 한도 재배분 검토 필요. `docs/evidence/2026-12-10/docker-wipe/state-after.txt`의 15:36 KST 스냅샷에는 BuildKit 외 컨테이너·이미지와 프로젝트 볼륨이 없고 Docker 저장소 사용량은 666 MiB로 기록. 해당 상태는 Docker 자원이 비어 있었음을 확인하지만, 실행 주체와 명령, 개별 데이터 손실 범위는 확인 불가.

현재 Compose 메모리 한도 합계와 짧은 시간창에서 관찰한 최대 working set 사이에 큰 차이가 있으나, 메모리 한도를 과감히 낮추면 백업·콜드스타트·장시간 실험 중 OOM 위험 발생 가능.

## 기존 방식

컨테이너별 정적 `mem_limit`으로 메모리 상한 설정. Compose 서비스별 합계는 현재 작업 트리의 `docker compose config` 기준 13,760 MiB. 이 합계는 상한의 단순 합이며 실제 예약량·사용량이 아님.

## 측정 근거

| 측정 | 범위 | 결과 | 원시 데이터 |
| --- | --- | --- | --- |
| 콜드스타트 | 5분, 서비스별 17~19 표본 | scratch 컨테이너 제외 모든 `throttled_ratio=0.000`; 최대 working set/관측 한도 0.739(Grafana, 757.2/1,024 MiB) | `docs/evidence/2026-12-10/resource-reallocation/summary-coldstart-5min.tsv`, `raw-coldstart-5min-*.json` |
| 정상 부하 | 3 RPS, 150초, 450요청, 서비스별 11 표본 | 모든 `throttled_ratio=0.000`; 최대 비율 0.704(Grafana, 721.3/1,024 MiB), usage-service 최대 402.8/768 MiB | `docs/evidence/2026-12-10/resource-reallocation/summary-load1-3rps-150s.tsv`, `raw-load1-3rps-150s-*.json`, `load1-latency.txt` |
| 호스트·VM 스냅샷 | 부하 종료 후 1회 | Colima 가용 8,645 MiB, swap 0, 디스크 사용률 11%; macOS swap 사용 9,798.75 MiB | `docs/evidence/2026-12-10/resource-reallocation/host-vm-view-after-load1.txt` |

working set 최대/한도 비율이 낮은 주요 서비스는 콜드스타트·부하 순으로 `intelligence-db-backup` 0.5%/0.5%, `postgres-backup` 0.5%/0.4%, `evidence-capture` 1.7%/1.7%, Redis replica 3.5%/3.5%, Redis Sentinel 6.2~6.4%/6.2~6.4%, Tempo 8.9%/11.3%. 백업 작업 자체의 메모리 피크는 측정되지 않음.

측정 조건과 재현 명령은 EXP-0102 참조. 모든 결과는 5분 콜드스타트 또는 150초 부하 구간에 한정하며, 30분 이상 안정성 근거로 해석 금지.

## 요구사항

- 실측 피크와 정적 한도의 비율을 서비스별 확인 가능한 근거로 관리
- 백업·증거 캡처·Grafana 동작을 유지하면서 과도한 메모리 한도 후보 식별
- CPU 제한은 throttling 근거가 있을 때만 도입
- 인프라 서비스 제거·기술 추가 없이 현 단계 Compose 운영 유지
- 정적 한도 변경 전 해당 서비스의 콜드스타트와 업무 피크 측정

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | Docker Compose의 정적 `mem_limit` 사용. 5분 콜드스타트와 150초 부하 구간 측정 |
| 하위·대체 기술과 검토한 대안 | 한도 제거는 상한 초과와 VM OOM 위험을 다시 허용하므로 미선택. 현재 정적 메모리 한도 유지가 측정된 범위에서 가장 단순한 대안. 메모리 reservation 및 CPU quota는 관측된 필요가 없어 미도입. Kubernetes requests/limits는 단일 로컬 Compose 환경의 요구 범위를 넘어 미도입 |
| 상향 조건 | 장시간·백업 작업에서 메모리 피크 또는 CPU throttling이 재현되고 Compose의 정적 한도로 해결 불가할 때 reservation·CPU 제어 검토. Compose 운영 제약이 반복 측정으로 확인될 때만 Kubernetes ADR 검토 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| 기존 정적 한도 유지 | OOM 위험 억제, 적용 단순 | 낮은 사용률 서비스의 한도 합계 지속 | throttling 0.000; 단기 측정만 확보 |
| 낮은 사용률 서비스 한도 축소 | VM의 최악 조건 상한 감소 | 짧은 표본으로 backup·기동 피크 미확인 | backup 0.4~0.5%, evidence-capture 1.7% 사용률 관측 |
| 메모리 reservation·CPU quota 추가 | 자원 경합 제어 세밀화 | 근거 부족, Compose 설정 복잡도 증가 | reservation·CPU limit 효과 미측정 |
| Kubernetes requests/limits | 다중 노드 스케줄링·격리 | 로컬 단일 VM 운영에 과도한 구성 | 미측정, 도입 불필요 |
| 인프라 서비스 제거 | 한도 합계 감소 | 기능·운영 경로 손실, 현재 근거로 불필요성 미입증 | 서비스 제거 실험 미실시 |

## 선정 이유

Compose 구조와 서비스 구성을 유지. 150초 부하에서 throttling 0, 450/450 요청 HTTP 201로 CPU quota·reservation 추가 근거 미확인.

`evidence-capture` 한도는 2 GiB에서 1 GiB로 낮춤. 관측 최대 34.6 MiB는 측정 한도의 1.7%였고, 새 한도의 3.4%로 보수적 축소. Grafana 한도는 1,024 MiB에서 1,280 MiB로 상향. 최대 working set 757.2 MiB 대비 1.69배 headroom으로 ADR-0071의 1.5배 기준 충족.

30분 post-recovery 관측의 최대 working set/limit은 0.630 (`agent-orchestrator` 484/768 MiB), Grafana 361.2/1,280 MiB, evidence-capture 36.1/1,024 MiB. 본 판단은 단기 구간에 한정하며, 추가 한도 축소·서비스 제거·고도화 기술은 보류.

## 도입 결과

| 항목 | 결과 |
| --- | --- |
| Compose 한도 단순 합 | 현재 작업 트리 13,760 MiB. `intelligence-db-backup` 128 MiB 포함 |
| 콜드스타트 관측 | 전체 측정 구간에서 throttled ratio 0.000; Grafana working set 최대 757.2 MiB |
| 부하 관측 | 450/450 요청 HTTP 201; p50 1,226 ms, p95 1,724 ms, 최대 6,463 ms; Grafana working set 최대 721.3 MiB |
| post-recovery 관측 | 30분, 현재 컨테이너 ID별 최대 working set/limit; 최대 0.630 (agent-orchestrator 484/768 MiB), Grafana 361.2/1,280 MiB, evidence-capture 36.1/1,024 MiB. 원시(로컬 보관, ADR-0082 manifest): `docs/evidence/2026-12-10/resource-reallocation/post-recovery/working-set-current.json`, `memory-limit-current.json` |
| 자원 변경 효과 | 동일 조건 전후 비교 미실시. 성능·자원 개선량 미측정 |

## 트레이드오프

단기 데이터는 낮은 사용률 서비스의 후보를 찾지만 백업·콜드스타트 피크 누락 위험 존재. 한도 축소는 Docker VM의 최대 허용량 감소에 기여하나, 실제 메모리 회수나 호스트 swap 감소를 보장하지 않음. 1회 호스트 스냅샷의 macOS swap 사용량은 9,798.75 MiB이며 이 실험의 인과 효과는 미측정.

## 남은 한계

- 콜드스타트 관측 5분, 부하 관측 150초, post-recovery 관측 30분 단일 구간만 확보
- backup 실행 중 메모리 피크 미확인
- JVM·모델·Grafana 대시보드의 다른 업무 부하별 피크 미확인
- host/VM 크기 조정 명령 미실행, 자원 배분 전후 성능 비교 미실시
- post-recovery exporter query는 current Docker container ID 기준, 동일 name의 이전 container series 배제
- Docker 초기화 사건의 actor·명령·데이터 손실 범위 미확인. 백업 경로는 Docker 외부 bind mount를 사용하지만 이 사건에서 백업 복구 성공 여부 미검증
- CPU throttling은 두 관측 창에서 0.000; CPU 제한의 필요·효과는 미측정

## 재현 조건

| 항목 | 값 |
| --- | --- |
| 데이터 기준 | 2026-12-10 측정. `git rev-parse --short HEAD`: `2b6d2d1` |
| 메모리 설정 합계 | `docker compose -f infra/compose.yaml config --format json`의 `services.*.mem_limit` 정수 바이트 합계 |
| 콜드스타트 | Prometheus query range `1796885477`~`1796885777`, step 15초 |
| 부하 | `uv run --project experiments --locked python -m aiops_experiments.loadgen --rps 3 --duration 150 --seed 42` |
| 제한 | 같은 Colima VM에서 동일 이미지·동일 서비스 구성 필요. Docker·Colima 버전 기록 누락 |

Docker Compose의 `mem_limit`은 컨테이너 메모리 상한으로 적용. <https://docs.docker.com/compose/how-tos/resource-constraints/>. Colima VM 설정은 별도 구성 범위이며 본 실험에서는 변경하지 않음. <https://github.com/abiosoft/colima>.
