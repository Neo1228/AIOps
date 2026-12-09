# EXP-0099: Docker 호스트 중단 원인 조사와 cAdvisor 이름 라벨 안정화

- 날짜: 2026-12-09
- Phase / 작업: Phase 16 인프라 안정성
- 코드 버전: `03108d8` + 미커밋 변경 (ADR-0074 구현분)
- 관련 ADR: ADR-0074, ADR-0071, ADR-0067

## 질문

- 2026-12-09 Colima VM 비정상 종료 4회의 원인은 게스트 메모리 부족, 호스트 절전, 디스크, 외부 종료 중 무엇인가 (입증과 가설 분리)
- 한도 합계가 VM 메모리를 넘는 구성이 중단 원인인가, 한도 하향·VM 메모리 상향·`mem_reservation`이 정당한가
- Alloy v1.22.0 cAdvisor가 `name` 라벨을 컨테이너 ID로 노출하는 조건은 무엇이고 Alloy 재생성 반복에서 얼마나 자주 발생하는가
- 설정 변경으로 재발을 없애고 대시보드·알림·프리셋(`name=~"aiops-.+"`)을 그대로 유지하는가

## 조건

| 항목 | 값 |
| --- | --- |
| 환경 | colima(vz, virtiofs) Docker 29.5.2, CPU 10개, 메모리 13 GiB (`MemTotal` 13,568,761,856), 호스트 macOS arm64 물리 메모리 18 GiB |
| 스택 | Compose project `aiops` 31개 + 같은 VM의 타 스택(`buildx_buildkit_pax-deploy0` 실행 1개, 종료 컨테이너 다수) |
| VM 기동 | 20:00 이전은 에이전트 도구 세션, 19:38:38부터 `brew services start colima`(launchd) |
| 반복 횟수 | 수정 전 5회, 수정 후 시험 구성 10회, 최종 구성 6회 (Alloy만 `up -d --force-recreate --no-deps alloy`). 5초 간격 표본, 창 120초(수정 전)·60초·30초 |
| 측정 | Alloy cAdvisor 직접 출력(`/api/v0/component/prometheus.exporter.cadvisor.docker/metrics`)의 `container_memory_working_set_bytes` 시계열에서 `name="aiops-*"`, 64자리 hex `name`, 빈 `name` 개수 |
| 변경 | `containerd_namespace` `moby` → `aiops-cadvisor-unused`. 시험 구성에는 `allowlisted_container_labels=["com.docker.compose.service"]`가 추가되었고 최종 구성에서 제거 |
| 외부 사건 | 시험 중 타 에이전트 부하로 비-`aiops` 시계열 수가 33~40 사이 변동(타 스택 컨테이너 증감). `aiops-*` 31개는 불변 |

## 결과

### cAdvisor name 라벨

| 지표 | 수정 전 | 수정 후(시험 구성) | 수정 후(최종 구성) | 원시 경로 |
| --- | --- | --- | --- | --- |
| 재생성 중 이름 해석 실패 | 4 / 5 | 0 / 10 | 0 / 6 | `alloy-before/summary.txt`, `alloy-after/summary.txt`, `alloy-final/summary.txt` |
| 정상 `aiops-*` 31개 노출까지 | 정상 1회 5초 이내, 실패 4회는 120초 안 미회복 | 10회 전부 5초 이내 | 6회 전부 5초 이내 | `*-timeline.tsv` |
| containerd 팩토리가 먼저 등록된 횟수 | 4 | 9 | 6 | `order-vs-outcome.txt`, `alloy-final/summary.txt` |
| containerd 먼저일 때 결과 | 4 / 4 실패 | 9 / 9 정상 | 6 / 6 정상 | 위 행과 동일 |
| docker 먼저일 때 결과 | 1 / 1 정상 | 1 / 1 정상 | 0회 | 위 행과 동일 |
| 시계열 수 (`job="cadvisor"`, 지표 이름 17종) | 462 | 460 | 미재측정 | `prom-tsdb-status-*`(EXP-0093), `prom-count-after.json` |

- 실패 상태 표본: `name`이 64자리 hex이고 `image`가 `docker.io/library/<이미지>`(정상은 compose 이미지 이름). `alloy-before/before-run1-t120-sample.txt`
- 실패 상태에서는 `container_label_com_docker_compose_service` 시계열 라벨 부재 (3 / 3회, `alloy-label-probe/`). 정상 상태에서는 서비스 이름 존재
- VM 자동 기동 직후 실패 상태 재확인(수정 전 구성, 19:40 KST): `state-after-vm-autostart-19h40.txt`

### 하위 영향 검증 (최종 구성)

| 대상 | 결과 | 원시 경로 |
| --- | --- | --- |
| Grafana 패널 26 / 27 / 28 / 29 | 시계열 11 / 28 / 31 / 48개, 4개 패널 전부 데이터 존재 | `grafana-panel-check-after.json` |
| 프리셋 `container_memory_mb`, `container_cpu_percent` | `COMPLETED`, 각 10 items | `preset-*.json` |
| `promtool check rules`, `promtool test rules`(container-health, container-memory) | 규칙 19개 `SUCCESS`, 시험 2개 파일 `SUCCESS` | `promtool-test.txt` |
| `CadvisorContainerSeriesMissing`·`ContainerMemoryNearLimit`·`ContainerRestarted` | `inactive`, health `ok` | `prometheus-rules-after.txt` |

### VM 중단 조사

| 항목 | 결과 | 원시 경로 |
| --- | --- | --- |
| 비정상 종료 횟수 | 4회: 14:52:47 직후, 15:50:41, 16:18:59, 19:35:59 KST | `vm-journal-files.txt`(저널 `last -x`), `macos-log-15-50-limactl.txt`, `macos-log-memorystatus-windows.txt` |
| 게스트 전역 OOM | 0건 (`CONSTRAINT_NONE` 0, `CONSTRAINT_MEMCG` 22건, 전부 한도 32 MiB `tail`, 15:09~15:39) | `vm-journal-oom-events.txt`, `vm-journal-oom-summary.txt` |
| 호스트 절전 | 중단 1~4 시각에 절전 기록 0건 | `pmset-sleep-wake-13-17.txt` |
| 중단 직전 게스트 | 중단 2: 15:50:34까지 호스트 에이전트 로그, 중단 4: 19:35:51까지 시각 동기화 정상 | `vm-restart-recovery.txt`, `ha.stderr.log` |
| 호스트 에이전트 세션 | 기동한 도구 셸과 같은 세션 ID, 부모 PID 1 | `ps` 출력(ADR-0074 §측정 근거) |
| 시작 에이전트 종료와 중단 간격 | 11분 16초, 7분 18초, 7분 33초 (3회) | ADR-0074 §상관 |
| VM 하드 종료 잔여물 | `docker system df` 실패: `rw layer snapshot not found for container <id>`(타 스택 `epic_vaughan`) | `docker-system-df.txt` |
| launchd 구동 후 자동 복구 | `aiops` 30개(Alloy 제외) 호스트 에이전트 시작 16초 뒤 0.28초 안에 일제히 시작, 전부 `unless-stopped`, 26개 `healthy` | `restart-recovery-launchd-boot.txt` |
| launchd 구동 후 생존 | 20:10:34 KST 가동 31분, 호스트 에이전트 PID 46389 부모 PID 1 | ADR-0074 §도입 결과 |

### 용량

| 지표 | 값 | 원시 경로 |
| --- | --- | --- |
| `aiops` 한도 합계 | 14,400 MiB (31개 전부 지정), VM 13,312 MiB 대비 1.08배 | `capacity-model.txt` |
| `aiops` 사용량 | 4,596 MiB | `docker-stats-all.txt` |
| 게스트 사용 / page cache / 가용 | 4,099 / 3,269 / 8,841 MiB | `capacity-model.txt` |
| 호스트 swap | 5,674 / 6,144 MiB 사용 | `capacity-model.txt` |

## 해석

- 질문 1 답: 입증된 것은 (a) 호스트 에이전트 프로세스가 외부 요인으로 4회 사라짐, (b) 게스트는 직전까지 응답, 전역 OOM·디스크 가득 참·절전은 0건. 원인 후보는 도구 세션 종료에 따른 세션 정리(상관 3 / 3, 간격 7~11분)와 호스트 메모리 압박(swap 92% 사용). 어느 쪽도 종료 신호 송신 주체를 직접 확인하지 못해 미입증 가설
- 질문 2 답: 메모리 부족 입증 증거 0건. 한도 합계 1.08배(VM 13 GiB 기준)는 초과 구독이 아니고 한도 하향·VM 상향·`mem_reservation` 모두 근거 미확보. VM을 8 GiB로 되돌리면 합계가 1.8배 이상이라 그때 재산정
- 질문 3 답: 조건은 cAdvisor 컨테이너 팩토리 등록 순서(containerd가 docker보다 먼저). 로그 순서와 결과가 수정 전 5 / 5 일치. 순서는 프로세스 기동마다 무작위로 보이며(Go 맵 순회, 코드 근거는 ADR-0074 §선정 이유) 수정 전 발생률 4 / 5(표본 5)
- 질문 4 답: 가능. `name`·`image` 라벨 형식이 정상 상태와 같고 패널·프리셋·알림 규칙 변경 0건. 재생성 16회(containerd 먼저 15회) 전부 정상
- 예상 밖 결과 1: 기존 우회 `docker restart`는 재추첨이라 해결이 아님. 2회 연속 성공은 우연 가능(`cadvisor-name-race.txt`)
- 예상 밖 결과 2: 호스트 에이전트가 PID 1 자식이어도 세션을 공유해 도구 세션 종료의 영향을 받을 가능성

## 한계와 위협 요인

- 중단 원인은 상관만. 중단 1은 기동 주체 미확인. 종료 신호 송신 주체 미확인
- launchd 구동 후 생존 관측 31분. 반증 가능 조건(VM 재중단) 관측 전이라 효과 미입증
- name 라벨 수정은 containerd 먼저 15회 정상이나 표본 소수. 상류(Alloy·cAdvisor) 버전 상향 시 재시험 필요. 시험 구성(라벨 허용 포함)과 최종 구성이 달라 시험 구성 10회는 최종 구성의 직접 증거가 아님(최종 6회가 보강)
- 호스트 메모리 압박 가설은 통합 로그 보존·수준 한계로 배제 못 함
- 한도 합계/VM 비율 목표와 85% 기준은 가정. 장애 주입 부하 하 메모리 미측정
- `prom_aiops` 열은 5분 staleness 때문에 Alloy 재생성 직후 값이 이전 상태를 반영(수정 전 표의 `prom_aiops` 31은 이전 정상 시계열). 판정은 `name_aiops`·`name_id` 열 기준
- Prometheus 규칙 설명 변경은 Prometheus 재시작 전까지 미반영 (`/-/reload` 403)

## 원시 데이터

- `docs/evidence/2026-12-09/host-stability/`
  - 시험 스크립트: `alloy-recreate-probe.sh`, 구성 스냅샷 `config.alloy.final`
  - name 라벨: `alloy-before/`, `alloy-after/`, `alloy-final/`, `alloy-label-probe/`, `order-vs-outcome.txt`, `state-after-vm-autostart-19h40.txt`
  - VM 중단: `vm-probe.txt`, `vm-journal-*.txt`, `macos-log-*.txt`, `pmset-sleep-wake-13-17.txt`
  - 용량·복구: `capacity-model.txt`, `docker-stats-all.txt`, `docker-system-df.txt`, `restart-recovery-launchd-boot.txt`
  - 검증: `grafana-panel-check-after.json`, `preset-*.json`, `promtool-test.txt`, `prometheus-rules-after.txt`, `prom-count-after.json`

## 재현 명령

```bash
E=docs/evidence/2026-12-09/host-stability
# 수정 전 재현: infra/alloy/config.alloy의 containerd_namespace를 "moby"로 되돌린 뒤
$E/alloy-recreate-probe.sh before 5 $E/alloy-before 120
# 수정 후
$E/alloy-recreate-probe.sh final 6 $E/alloy-final 30
# 하위 영향
python3 docs/evidence/2026-12-09/infra-gaps/grafana-panel-check.py 26 27 28 29
bash docs/evidence/2026-12-09/infra-gaps/call-preset.sh container_memory_mb
docker run --rm --entrypoint promtool -v $PWD/infra/prometheus:/p prom/prometheus:v3.1.0 test rules /p/tests/container-health.test.yml /p/tests/container-memory.test.yml
# 중단 조사
colima ssh -- journalctl --list-boots
colima ssh -- last -x reboot shutdown
log show --start '2026-12-09 15:50:20' --end '2026-12-09 15:50:45' --predicate 'eventMessage CONTAINS "Virtualization.VirtualMachine"'
```
