# 인프라 승인 규칙

인프라 서비스는 **인벤토리 등재 + 근거 ADR** 없이 추가·이미지 교체 금지. 규칙 위반은 `make lint-guardrails`가 차단한다 (AGENTS.md R2, R13).

## 적용 대상

- `infra/compose.yaml`의 모든 서비스
- 외부 이미지 서비스(`kind = external`): accepted ADR 필수
- 저장소 코드로 빌드하는 서비스(`kind = code`): 목적·제거 조건 필수, ADR은 해당 서비스 결정 문서

## 인벤토리

`infra/inventory.toml`의 `[services.<name>]` 항목이 기준이다.

| 키 | 의미 |
| --- | --- |
| `kind` | `external`(이미지) 또는 `code`(빌드) |
| `image_sha256` | `external`의 이미지 문자열 sha256. 태그 교체를 명시적 변경으로 고정 |
| `purpose` | 이 서비스가 없으면 불가능한 일 |
| `decision` | 근거 ADR. `external`은 accepted ADR만 허용 |
| `remove_when` | 제거·교체 조건 |

이미지 문자열을 인벤토리에 중복 기재하지 않고 해시로 고정한다. 게이트 기술 이름의 중복 표기와 검사 충돌을 피하고, 이미지 변경 시 해시 불일치로 드러내기 위해서다.

## 변경 절차

| 순서 | 작업 |
| --- | --- |
| 1 | 문제 정의: 현재 구성에서 실패하는 조건과 측정값 |
| 2 | 하위·대체 기술 검토: 서비스 추가 없이 해결 가능한지, 같은 목적의 더 낮은 단계 |
| 3 | ADR: `proposed` 초안 → 근거·측정·`## 단계 검토` 기록, accepted 전환 |
| 4 | 인벤토리 등재: `purpose`, `decision`, `remove_when`, `image_sha256` |
| 5 | compose 반영 후 `make lint-guardrails` |

이미지 교체는 3~4단계를 다시 거친다. 태그만 바꾸는 변경도 해시가 달라져 검사에서 실패한다.

## 검사 동작

| 상황 | 결과 |
| --- | --- |
| compose에만 서비스 추가 | 실패: 인벤토리 미등재 |
| 이미지 태그·저장소 변경 | 실패: `image_sha256` 불일치 |
| `external`의 `decision`이 미승인 ADR | 실패 |
| 인벤토리에만 남은 서비스 | 실패: compose와 불일치 |
| `purpose`·`remove_when` 누락 | 실패 |

## 현재 상태

- 등재 서비스 12개: 대상 시스템 6개(코드 빌드), 데이터·에뮬레이션·관측 6개(외부 이미지)
- 추가 도입 0건. trace 저장 상향(Tempo·Jaeger)은 ADR-0005·ADR-0014의 상향 조건 미충족으로 보류
- 전역 trace 회전 파일 약 768MB는 실행별 trace가 없는 배치 실행(p10~p18)의 유일한 근거라 삭제 보류. 실행별 추출이 채워진 뒤 ADR-0014 보관 규칙에 따라 정리

## 자원 한도 규칙

| 항목 | 규칙 |
| --- | --- |
| 메모리 한도 | 모든 서비스에 `mem_limit` 지정. 한도 없는 컨테이너는 `ContainerMemoryNearLimit` 대상 밖이라 OOM 전조 감시 불가 |
| 산정 | 실측 working set 최대 × 1.5 이상의 다음 단계. 미측정 서비스는 가정값으로 표시하고 측정 후 조정 (ADR-0071 표) |
| 재시작·로그 | `<<: *service-defaults`(restart `unless-stopped`, json-file 10 MB × 3 회전) 병합 |
| Go 서비스 | 한도의 약 80%를 `GOMEMLIMIT`로 지정해 GC가 한도 앞에서 동작하도록 설정 |
| CPU 한도 | 미설정. 지연 민감 서비스의 throttling 방지. 설정하려면 `container_cpu_cfs_throttled_periods_total` 전후 측정 필요 |
| 검증 | 변경 후 `container_spec_memory_limit_bytes` 노출과 `working_set / 한도 < 0.9` 확인, `docker inspect`의 `OOMKilled` 0건 확인 |

## 호스트 용량 규칙

| 항목 | 규칙 |
| --- | --- |
| 한도 합계 / VM 메모리 | 목표 1.25 이하(가정). 서비스 추가·한도 상향 시 합계를 `docs/guides/colima-host.md` 명령으로 재계산해 ADR 또는 PR에 기록. 현재 14,400 MiB / 13,312 MiB = 1.08 |
| VM 기동 | `brew services start colima`(launchd). 에이전트 도구 세션에서 `colima start` 직접 실행 금지 (ADR-0074) |
| cAdvisor 설정 | `infra/alloy/config.alloy`의 `containerd_namespace` 값 `moby` 금지. 팩토리 등록 순서에 따라 `name` 라벨이 컨테이너 ID가 되어 `aiops-*` 지표가 소실 (ADR-0074) |
| 호스트 크기 변경 | VM 재기동을 수반해 같은 VM의 타 스택이 중단. 사용자 승인 뒤 실행 |
