---
id: ADR-0074
title: Docker 호스트(Colima VM) 용량·기동 방식과 cAdvisor 컨테이너 이름 라벨 안정화
status: accepted
tech: []
date: 2026-12-09
phase: Phase 16
supersedes:
---

## 문제

- 2026-12-09 하루 Docker VM(Colima)이 4회 비정상 종료(14:52:47 이후, 15:50:41, 16:18:59, 19:35:59 KST). 이 때문에 Docker 의존 작업이 매번 중단되고 `docker system df`가 하드 종료 잔여 컨테이너(`rw layer snapshot not found`)에서 실패. 원인 미규명(ADR-0071 §문제)
- 컨테이너 한도 합계가 VM 메모리를 넘어(14,144 MiB 대 7.74 GiB, 1.79배) 메모리 부족이 중단 원인인지, 한도·VM 크기를 조정해야 하는지 판단 불가
- cAdvisor(Alloy v1.22.0 내장 `prometheus.exporter.cadvisor`)가 `compose up` 재생성·VM 자동 기동 뒤 `name` 라벨을 컨테이너 ID로 노출. Prometheus `name=~"aiops-.+"` 필터가 `aiops-*` 시계열을 전부 버려 Grafana 패널 26~29, 알림 3종, `InfraMetricsTool` 프리셋 2종이 데이터 0건. 우회(`docker restart aiops-alloy-1`)는 `make up`에 포함된 상태

## 기존 방식

| 항목 | 내용 |
| --- | --- |
| VM 기동 | 에이전트 도구 세션에서 `colima start` 직접 실행 (`nohup` 포함) |
| 한도·VM 크기 | 컨테이너별 한도만 규칙화(실측 최대 × 1.5 이상), 합계와 VM 크기의 관계 규칙 0건 |
| name 라벨 | 이상 감지 알림(`CadvisorContainerSeriesMissing`)과 `docker restart aiops-alloy-1` 우회 |

## 측정 근거

### VM 중단 4회 (원시: `docs/evidence/2026-12-09/host-stability/`)

| # | 시각(KST) | 증거 | 파일 |
| --- | --- | --- | --- |
| 1 | 14:52:47 직후 | 게스트 영구 저널이 14:52:47에 중단(`shutdown` 기록 0건), 14:53:39 Docker 무응답 | `vm-journal-files.txt`, 에이전트 호출 기록 |
| 2 | 15:50:41 | 호스트 `launchd`가 `limactl`(PID 81759)과 VM 서비스를 제거, 가동 3,137,953 ms. 게스트는 15:50:34까지 호스트 에이전트 로그 기록(15:49:54 시각 동기화 정상) | `macos-log-15-50-limactl.txt`, `../resource-limits/vm-restart-recovery.txt` 머리말 |
| 3 | 16:18:59 | VM 서비스 `service state: SIGTERMed`(PID 3513) | `macos-log-memorystatus-windows.txt` |
| 4 | 19:35:59 | `limactl hostagent`(PID 10629) 제거, 직전 시각 동기화 로그 19:35:51 | `ha.stderr.log` 마지막 줄, 통합 로그 질의 |

### 배제한 원인

| 가설 | 결과 | 근거 |
| --- | --- | --- |
| 게스트 전역 메모리 부족(OOM) | 배제 | 게스트 커널 로그 `constraint=CONSTRAINT_NONE` 0건. `CONSTRAINT_MEMCG` 22건은 전부 15:09~15:39 한도 32 MiB `tail` 프로세스(EXP-0096 OOM 시험 컨테이너, 시각 일치). 게스트 PSI(메모리) avg300 0.00 (`vm-journal-oom-summary.txt`, `vm-probe.txt`) |
| 호스트 절전·덮개 닫힘 | 배제(중단 1~4) | `pmset` 절전·깨움 기록 08:47:48 ~ 17:57 구간 0건(중단 1~3 포함). 중단 4(19:35:59)는 마지막 깨움 19:28:47 이후 절전 기록 0건. 덮개 닫힘(17:58~19:28)은 VM 가동 중 발생했으나 VM은 생존 (`pmset-sleep-wake-13-17.txt`, 게스트 가동 시간 1:32 대 호스트 경과 3:02) |
| 디스크 가득 참 | 배제 | `/var/lib/docker` 사용률 74%, 가용 38 GiB. 14:45 측정 가용 23 GiB(ATLAS 측정 스크립트 출력) |
| Docker Desktop 충돌 | 미해당 | Docker Desktop 프로세스 0건. 같은 VM 공유 스택은 `money-*`·`atlas-*`·`buildx_buildkit_pax-deploy0`(현재 실행 중 1개, 55 MiB) |

### 상관 (인과 미입증)

| 중단 | VM을 기동한 에이전트와 기동 시각 | 그 에이전트의 마지막 도구 호출 | 중단까지 |
| --- | --- | --- | --- |
| 2 | MoneyInvariants, 14:58:20 | 15:39:25 | 11분 16초 |
| 3 | InfraResourceLimits, 15:59:20 | 16:11:41 | 7분 18초 |
| 4 | HotSkuHypotheses, 16:28:25 | 19:28:26 | 7분 33초 |

호스트 에이전트(`limactl hostagent`)는 PID 1 자식이지만 기동한 도구 셸과 같은 세션 ID(10589)를 공유. 기동 주체 확인 가능한 3회 모두 중단이 시작 에이전트 종료 7~11분 뒤. 가설: 서브에이전트 세션 정리 시 세션 단위로 호스트 에이전트도 종료. 중단 1은 기동 주체 미확인(전날 13:42 부팅). 종료 신호 송신 주체는 직접 증거 없음.

### 용량 (`capacity-model.txt`, 2026-12-09T10:42Z)

| 항목 | 값 |
| --- | --- |
| 호스트 물리 메모리 / VM | 18 GiB / 13 GiB(10 CPU), 2026-12-09 16:28 재기동으로 7.74 GiB에서 상향 |
| `aiops` 한도 합계 | 14,400 MiB (31개 전부 지정). 대 VM 1.08배 |
| `aiops` 현재 사용(`docker stats`) | 4,596 MiB, 동거 컨테이너 55 MiB |
| 게스트 | 사용 4,099 MiB, page cache 3,269 MiB, 가용 8,841 MiB |
| 호스트 swap | 5,674 / 6,144 MiB 사용. VM 프로세스 RSS 2,256 MiB |

### cAdvisor `name` 라벨 (`alloy-before/`, `alloy-after/`, `alloy-final/`, `order-vs-outcome.txt`)

| 조건 | 재생성 N회 중 실패 | 정상까지 | 비고 |
| --- | --- | --- | --- |
| 수정 전 `containerd_namespace="moby"` | 4/5 | 정상 1회는 5초 이내, 실패 4회는 120초 안 회복 0건 | 팩토리 등록 순서와 5/5 일치: containerd 먼저 → 실패 |
| 수정 후(compose 라벨 허용 포함 시험 구성) | 0/10 | 10회 전부 5초 이내 | 10회 중 9회가 containerd 먼저(수정 전이면 실패 조건) |
| 수정 후 최종 구성(라벨 허용 제거) | 0/6 | 6회 전부 5초 이내 | 6회 전부 containerd 먼저(수정 전이면 실패 조건) |
| 실패 상태의 compose 서비스 라벨 | 3/3회에서 시계열에 `container_label_com_docker_compose_service` 라벨 부재 | | containerd 핸들러의 컨테이너 라벨 제공 0건 (`alloy-label-probe/`) |

## 요구사항

- 원인 규명: 증거로 입증한 것과 가설을 분리
- name 라벨이 Alloy 재생성·VM 자동 기동과 무관하게 항상 컨테이너 이름
- 대시보드·알림·프리셋(`name=~"aiops-.+"`) 변경 0건
- 시계열 수 증가 0건, 새 컨테이너 0개
- 호스트 변경은 사용자 승인 뒤 (문서화한 명령만)

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | cAdvisor: Alloy 내장 exporter(ADR-0067 채택) + 재기동 우회. 호스트: 크기·기동 방식 규칙 0건 |
| 하위 대안 1: 재기동 우회(`docker restart`) 유지 | 기각: 팩토리 등록 순서를 다시 무작위로 뽑을 뿐. 수정 전 재생성 5회 중 4회 실패(실패율 약 80%, 5회라 정밀도 낮음)이고 자연 회복 0건. 우회의 성공 확률 보장 불가 |
| 하위 대안 2: 시작 지연·healthcheck로 Alloy 기동 순서 조정 | 기각: 원인이 Alloy 프로세스 내부의 팩토리 등록 순서(Go 맵 순회)이며 Docker 메타데이터 준비 시점과 무관. 지연으로 순서 변경 불가 |
| 하위 대안 3: compose 서비스 라벨(`container_label_com_docker_compose_service`)에서 `name` 재구성 | 기각: 실패 상태(containerd 핸들러)에서 이 라벨이 시계열에 부재(3/3회). 실패 상태에서 사용 불가, 정상 상태에서는 불필요 |
| 동급 대체: 컨테이너 ID → 이름 매핑을 다른 출처(Alloy `discovery.docker`)에서 조인 | 기각: Prometheus scrape 경로에서 조인 불가. 별도 컴포넌트와 remote_write 수신 필요(ADR-0067이 비활성 유지 결정) |
| 상위: 독립 cAdvisor 컨테이너(`ghcr.io/google/cadvisor`) | 보류: ADR-0067에서 평가. 새 컨테이너 1개와 인벤토리 등재 필요. 같은 팩토리 등록 코드 경로를 쓰므로 같은 결함 재발 가능성은 미측정. 상향 조건은 아래 |
| 상위: cAdvisor 의존 제거(Docker API `stats` 직접 수집) | 기각: 자체 수집기 구현·유지 비용, 지표 17종 재구현 |
| 선택 | `containerd_namespace`를 Docker 컨테이너가 없는 이름 공간으로 지정. 한 줄 설정 변경 |
| 호스트(VM 크기) 하위 대안: 한도 하향 | 보류: 한도 합계 대 VM 1.08배로 초과 구독 아님 |
| 호스트 동급 대체: `mem_reservation` | 기각: 소프트 한도라 VM 단위 중단 방지 불가, 게스트 전역 OOM 0건 |
| 호스트 상위: VM 메모리 상향 | 기각: 호스트 swap 이미 5.7 GiB 사용, 메모리 부족의 중단 원인 입증 0건 |
| 호스트 기동 방식 | `brew services start colima`(launchd) 채택: 호스트 에이전트의 부모를 PID 1로, 도구 세션과 분리. 효과는 생존 기록으로 검증 중(아래) |
| 상향 조건 | 수정 구성에서 name=ID 재발 1회라도 발생 시 독립 cAdvisor 컨테이너 검토. launchd 구동 후에도 VM이 비정상 종료되면 호스트 메모리 압박·`limactl` 로그를 원인으로 재조사 |

## 기술 후보

| 후보 | 비고 |
| --- | --- |
| `containerd_namespace` 변경 | 채택 |
| 재기동·지연·compose 라벨 재구성·ID 조인 | 위 표에서 기각 |
| 독립 cAdvisor | ADR-0067 평가분. 보류 |

## 선정 이유

원인은 cAdvisor 코드 경로. `lib/container/factory.go`의 `InitializePlugins`가 플러그인 맵을 순회해 컨테이너 팩토리를 등록하고, `NewContainerHandler`는 등록 순서대로 처음 처리 가능한 팩토리를 사용. 맵 순회 순서는 Go에서 무작위. containerd 팩토리는 64자리 hex cgroup 이름이면 containerd 이름 공간(`containerd_namespace`)에서 컨테이너를 조회해 성공하면 처리하고, 이 핸들러의 별칭 첫 항목은 컨테이너 ID. docker 팩토리 별칭 첫 항목은 컨테이너 이름. 로그의 `Registration of the ... container factory` 순서가 결과와 5/5 일치(`order-vs-outcome.txt`). containerd 팩토리의 조회 이름 공간을 `moby`가 아니게 하면 조회가 실패해 항상 docker 팩토리가 처리. docker 팩토리 자신의 containerd 조회는 `moby`를 코드에 고정해 이 설정과 무관(시험으로 확인: 설정 변경 후에도 디스크·네트워크 포함 지표 17종, 패널 26~29 데이터 유지).

## 도입 결과

| 변경 | 내용 |
| --- | --- |
| `infra/alloy/config.alloy` | `containerd_namespace = "aiops-cadvisor-unused"`와 사유 주석 |
| `Makefile` `up` | `docker restart` 우회 제거. `aiops-*` 이름 노출을 최대 60초 대기해 확인, 실패 시 경고 |
| `infra/prometheus` | `CadvisorContainerSeriesMissing` 설명에서 `docker restart` 안내 제거(규칙 로직 불변, `promtool test rules` 통과). 반영은 Prometheus 재시작 필요(`/-/reload` 403) |
| `docs/guides/colima-host.md` | 호스트 기동·용량·점검·복구 지침 |
| 호스트 | `brew services start colima`로 VM 기동(오케스트레이터 실행, 19:38:38). 크기 변경 미실행 |

검증: 수정 후 재생성 시험: 시험 구성 `0/10`·최종 구성 `0/6` 실패(수정 전 `4/5`), Grafana 패널 26~29 시계열 11·28·31·48개(최종 구성 재검증), 프리셋 `container_memory_mb`·`container_cpu_percent` `COMPLETED` (`grafana-panel-check-after.json`, `preset-*.json`). VM 생존 기록: 2026-12-09 20:08:17 KST 게스트 가동 29분, 20:10:34 31분, 호스트 에이전트 PID 46389(가동 19:38:38, 부모 PID 1), `brew services list`: `colima started`.

## 트레이드오프

- 설정값 `aiops-cadvisor-unused`는 의미를 주석으로만 보호. `moby`로 되돌리면 재발. 설정 파일 주석과 `infra/alloy/README.md`에 경고 기록
- 상류 동작(Go 맵 순회)에 기댄 우회. Alloy·cAdvisor가 팩토리 우선순위를 명시적으로 바꾸면 재평가
- VM 메모리 상향을 기각해 대형 동거 스택(ATLAS 13 GiB 요구)과 동시 부하 시 여유가 줄어듦. 한도 합계는 목표 1.25배 이하로 관리

## 남은 한계

- 호스트 중단 원인 미입증: 도구 세션 종료와의 상관 3/3(표본 3), 메커니즘·신호 송신 주체 미확인. launchd 구동의 효과는 생존 기간이 20:08 기준 30분으로 아직 부족. 반증 조건: launchd 구동 중 VM 비정상 종료
- 호스트 메모리 압박(swap 사용률 92%)은 별도 원인 후보로 남아 있고, 통합 로그에 메모리 종료 증거가 없을 뿐 배제는 아님(보존 기간·로그 수준 한계)
- 한도 합계/VM 1.25배·실측 합 85% 기준은 가정. 장애 주입 부하 하 합계 미측정
- name 라벨 수정은 재생성 10회(시험 구성)+6회(최종 구성) 시험. 이름 공간 불일치가 향후 버전에서 달리 동작할 가능성(Alloy 상향 시 재시험 필요)
- `docker system df`를 실패시키는 하드 종료 잔여 컨테이너 `epic_vaughan`(타 스택)은 미조치

## 재현 조건

```bash
# name 라벨 시험 (수정 전 구성은 config.alloy의 containerd_namespace를 "moby"로 되돌린 뒤)
docs/evidence/2026-12-09/host-stability/alloy-recreate-probe.sh <label> <runs> <out-dir> [window-seconds]
python3 docs/evidence/2026-12-09/infra-gaps/grafana-panel-check.py 26 27 28 29
bash docs/evidence/2026-12-09/infra-gaps/call-preset.sh container_memory_mb
# VM 중단 흔적
colima ssh -- bash -s < /tmp/vmprobe.sh   # docs/evidence/2026-12-09/host-stability/vm-probe.txt 의 명령 모음
log show --start '2026-12-09 15:50:20' --end '2026-12-09 15:50:45' --predicate 'eventMessage CONTAINS "Virtualization.VirtualMachine"'
```

참고:

- cAdvisor 팩토리 등록·선택: <https://github.com/google/cadvisor/blob/master/lib/container/factory.go>, Alloy v1.22.0 통합 <https://github.com/grafana/alloy/blob/v1.22.0/internal/static/integrations/cadvisor/cadvisor.go>
- Alloy 이슈: <https://github.com/grafana/alloy/issues/6308> (Docker 29 containerd 이미지 스토어에서 name = ID, 미해결)
- cAdvisor containerd snapshotter 지원: <https://github.com/google/cadvisor/pull/3709>
- Colima 자동 기동: <https://github.com/abiosoft/colima> (`brew services start colima`)
- EXP-0099, ADR-0071, ADR-0067, `docs/guides/colima-host.md`
