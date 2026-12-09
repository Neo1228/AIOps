# Colima 호스트 운영 지침

Docker 호스트(Colima VM)의 기동 방식, 용량 산정, 점검, 중단 후 복구 순서. 근거: ADR-0074, EXP-0099. 호스트 변경(VM 재기동, 메모리 변경)은 같은 VM을 쓰는 다른 스택(`money-*`, `atlas-*`, `buildx_buildkit_pax-deploy0`)을 함께 중단하므로 사용자 승인 뒤 실행 (AGENTS.md R10).

## 현재 구성 (2026-12-09 19:40 KST 실측)

| 항목 | 값 | 확인 명령 |
| --- | --- | --- |
| 호스트 | macOS arm64, 물리 메모리 18 GiB (`hw.memsize` 19,327,352,832) | `sysctl hw.memsize` |
| VM | Colima 0.10.3, vz(Virtualization.Framework), virtiofs, CPU 10개, 메모리 13 GiB, 디스크 60 GiB | `colima list`, `~/.colima/default/colima.yaml` |
| Docker 인식 메모리 | `MemTotal` 13,568,761,856 | `docker info --format '{{.MemTotal}}'` |
| 구동 방식 | `brew services start colima` (launchd 라벨 `sh.brew.colima`, 호스트 에이전트 부모 PID 1) | `brew services list`, `ps -eo pid,ppid,sess,command \| grep hostagent` |
| `aiops` 컨테이너 | 31개 전부 `mem_limit` 지정, 한도 합계 14,400 MiB | `docs/evidence/2026-12-09/host-stability/capacity-model.txt` |

## 기동 방식

| 규칙 | 근거 |
| --- | --- |
| VM은 `brew services start colima`(launchd)로 기동 | 2026-12-09 VM 강제 종료 4회 중 확인 가능한 3회에서, 호스트 에이전트(`limactl hostagent`)가 에이전트 도구 세션(`colima start` 직접 실행)에서 시작되어 그 세션 종료 7~11분 뒤 사라짐 (상관, 메커니즘 미확인: ADR-0074 §원인). launchd 관리 하에서는 부모가 PID 1이고 세션이 분리 |
| 에이전트 도구 세션에서 `colima start`·`limactl start` 직접 실행 금지 | 위 행과 동일 근거. 불가피하면 `nohup`이 아니라 launchd 경유 |
| 크기 변경은 `colima.yaml`(또는 `colima start` 인자)로, VM 정지 후 시작할 때 적용 | CPU·메모리 변경은 VM 재기동을 수반(Colima README `colima start --cpu 4 --memory 8`). 같은 VM의 다른 스택이 함께 중단 |

### 크기 변경 명령 (실행 금지: 문서화 한정)

```bash
# 사용자 승인 후. 같은 VM의 다른 스택이 함께 중단됨
brew services stop colima
colima stop            # 이미 정지면 생략
colima start --cpu 10 --memory 13 --disk 60 --vm-type vz --mount-type virtiofs
colima stop && brew services start colima   # launchd 관리로 전환
```

## 용량 산정

| 규칙 | 값 | 상태 |
| --- | --- | --- |
| 컨테이너별 한도 | 실측 working set 최대 × 1.5 이상의 다음 단계 (ADR-0071) | 적용 중 |
| 한도 합계 / VM 메모리 | 1.25 이하를 목표. 현재 14,400 / 13,312 = 1.08 | 목표(가정). 초과 시 한도 낮추기보다 VM 메모리 또는 동거 스택 정리를 먼저 검토 |
| 실측 working set 최대의 합 + 동거 스택 + page cache 하한 | VM 메모리의 85% 이하 | 목표(가정). `aiops` 최대 합 약 6.0 GiB (EXP-0096) |
| 호스트 여유 | VM 메모리 + 호스트 앱이 물리 메모리를 넘지 않아야 함 | 현재 swap 5,674 / 6,144 MiB 사용 (19:41 KST `capacity-model.txt`). 메모리 상향은 호스트 swap을 키워 역효과 가능 |

판단: VM 메모리를 13 GiB에서 더 올리는 안과 `mem_reservation` 지정은 근거 없음.

| 안 | 판단 |
| --- | --- |
| VM 메모리 상향(예: 16 GiB) | 기각. 호스트 물리 18 GiB 중 호스트 앱·VM 프로세스(RSS 2,256 MiB)가 이미 swap 5.7 GiB를 사용. VM 중단 원인의 메모리 부족 입증 0건(ADR-0074 §측정 근거) |
| `mem_reservation` | 기각. 소프트 한도라 VM 단위 중단을 막지 못하고, 게스트 전역 OOM은 이번 기록에서 0건 |
| 한도 하향 | 보류. VM 13 GiB 기준 합계 1.08배로 초과 구독 아님. VM을 8 GiB로 되돌리면 1.8배 이상이므로 그때 재산정 |

## 점검 명령

```bash
colima list                                    # 상태·CPU·메모리
docker info --format '{{.MemTotal}} {{.NCPU}}'
colima ssh -- bash -c 'free -m; cat /proc/pressure/memory; uptime'   # some/full avg300 > 5 이면 메모리 압박
docker stats --no-stream --format '{{.Name}}\t{{.MemUsage}}'        # 컨테이너 사용량
docker compose -p aiops -f infra/compose.yaml config -q && docker inspect $(docker ps -aq --filter label=com.docker.compose.project=aiops) --format '{{.HostConfig.Memory}}' | paste -sd+ - | bc   # 한도 합계(바이트)
sysctl vm.swapusage                            # 호스트 swap
```

OOM 직접 증거는 VM 안의 커널 로그(영구 저널 보존): `colima ssh -- sudo journalctl -b -1 -k | grep -E "oom-kill|Out of memory"`. `constraint=CONSTRAINT_MEMCG`는 컨테이너 한도 초과(컨테이너 단위), `CONSTRAINT_NONE`은 게스트 전체 부족.

VM 중단 흔적 확인:

| 확인 | 명령 | 해석 |
| --- | --- | --- |
| 부팅 이력 | `colima ssh -- journalctl --list-boots` | 마지막 항목 종료 시각이 중단 시각 하한 |
| 종료 기록 | `colima ssh -- last -x reboot shutdown` | `shutdown` 줄 없이 `reboot`가 이어지면 비정상 종료 |
| 호스트 측 종료 | `log show --start <시각> --end <시각> --predicate 'eventMessage CONTAINS "Virtualization.VirtualMachine"'` | `service state: SIGTERMed`·`removing active service` 시각 |
| 호스트 절전 | `pmset -g log \| grep -E ' (Sleep\|Wake) '` | 덮개 닫힘(Clamshell Sleep) 구간에는 VM이 일시 정지 |

## 중단 후 복구 순서

| 순서 | 작업 | 기준 |
| --- | --- | --- |
| 1 | `colima list`로 상태 확인 | `Stopped`이면 2, `Running`이면 4 |
| 2 | `brew services start colima` (launchd 경유) | 이미 `started`인데 VM만 죽은 경우 `brew services restart colima`는 사용자 승인 뒤 실행 |
| 3 | `docker ps`가 응답할 때까지 대기(약 20~60초) | `docker.sock` 응답 |
| 4 | `restart: unless-stopped` 컨테이너 자동 기동 확인 | 2026-12-09 19:38 기동: `aiops` 30개(Alloy 제외)가 호스트 에이전트 시작 16초 뒤 0.28초 안에 일제히 시작(`restart-recovery-launchd-boot.txt`). healthcheck 보유 26개 `healthy`까지 약 1분 |
| 5 | `docker ps -a --filter label=com.docker.compose.project=aiops`에서 `Exited`가 있으면 `make up` | 31개 전부 `Up` 확인 |
| 6 | cAdvisor 이름 확인: `curl -s 127.0.0.1:12345/api/v0/component/prometheus.exporter.cadvisor.docker/metrics \| grep -c 'name="aiops-'` | 약 31 이상. 0이면 ADR-0074 점검. 과거 우회(`docker restart aiops-alloy-1`)는 무작위 재추첨일 뿐이라 폐기 |
| 7 | 하드 종료 후 잔여물 점검: `docker system df`가 `rw layer snapshot not found for container <id>`로 실패하면 해당 컨테이너가 하드 종료로 손상된 것 | 대상 컨테이너가 `aiops` 소속이 아니면 소유자 확인 후 `docker rm`. 2026-12-09 `epic_vaughan`(타 스택) 1건 관측, 미조치 |

## 관측된 한계

- 호스트 중단 메커니즘은 상관만 확인, 직접 증거(종료 신호 송신 주체) 0건. 확인 방법: launchd 관리 구동 후 장시간 생존 여부(ADR-0074 §도입 결과의 생존 기록)
- 도구 세션 종료 시 호스트 에이전트가 함께 종료된다는 가설은 입증 전. 다른 원인(호스트 메모리 압박에 따른 프로세스 종료)은 통합 로그에서 증거가 발견되지 않았으나 배제는 아님
