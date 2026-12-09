# Grafana Alloy

Docker Compose 로그 수집기. Promtail 대체. 근거: ADR-0049.

## 역할

- Docker socket에서 Compose 프로젝트 `aiops` 컨테이너 로그 발견
- `service`·`container`·`stream` 라벨 부여
- Loki `/loki/api/v1/push` 전송
- Alloy UI·health 127.0.0.1:12345

## 구성

```mermaid
flowchart LR
  D[Docker] --> A[discovery.docker]
  A --> R[discovery.relabel]
  R --> S[loki.source.docker]
  S --> W[loki.write]
  W --> L[Loki]
```

## 설정

`config.alloy`:

- `discovery.docker.containers`: socket, Compose 프로젝트 라벨
- `discovery.relabel.containers`: container·stream·service
- `loki.source.docker.containers`: Docker 로그 읽기
- `loki.write.loki`: Loki endpoint

## 실행·검증

```bash
docker compose -f infra/compose.yaml up -d alloy loki
docker exec aiops-alloy-1 alloy fmt /etc/alloy/config.alloy
make alloy-smoke
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:12345/-/ready
```

## 자원

| 항목 | 실측 |
| --- | --- |
| 메모리 | 125.6MiB |
| CPU | 0.33~1.70% |
| 수집 지연 | 0.45~1.064초 |
| 재기동 첫 수집 | 6.011초 |

## 트러블슈팅

| 증상 | 확인 |
| --- | --- |
| 로그 0건 | Docker target, Compose 라벨, 시간 범위 |
| Alloy 기동 실패 | `alloy fmt`, `docker logs aiops-alloy-1` |
| Loki push 실패 | Loki `/ready`, 네트워크 |
| 중복 로그 | `alloy-data` 위치, 재기동 |
| 라벨 누락 | relabel 규칙·Compose 라벨 |

## 보안

- Docker socket 읽기 전용 마운트
- Docker API 접근 권한과 동등
- 127.0.0.1:12345 UI, 인증 0건
- 외부 노출 금지

## 한계

- Promtail 대비 메모리 약 3.2배
- Alloy cluster·HA 0건
- 자원 상한 0건
- OTLP 로그 0건
- 라벨 카디널리티 측정 0건

## 라벨 스키마

| 라벨 | 원천 | 예 |
| --- | --- | --- |
| `service` | Compose 서비스 라벨 | `tool-runtime` |
| `container` | Docker 컨테이너 이름 | `aiops-tool-runtime-1` |
| `stream` | stdout·stderr | `stdout` |
| `service_name` | Docker 로그 메타데이터 | `tool-runtime` |
| `job` | Alloy 고정 | `integrations/docker` |

## LogQL 예시

```logql
{job="integrations/docker",service="tool-runtime"}
{job="integrations/docker",service="chat-api"} |= "OUTCOME_UNKNOWN"
{job="integrations/docker"} |= "<trace_id>"
```

## 운영 절차

| 상황 | 절차 |
| --- | --- |
| 최초 기동 | `up -d loki alloy`, `/ -/ready` 200 |
| 로그 0건 | Docker target, Compose 라벨, 시간 범위 |
| 설정 변경 | `alloy fmt` 후 재시작 |
| 재기동 | `alloy-data` 유지 |
| 자원 확인 | `docker stats --no-stream aiops-alloy-1` |
| 중지 | `docker compose stop alloy` |

## 메트릭

Prometheus job `alloy`가 `alloy:12345/metrics`를 scrape한다. 주요 지표:

| 지표 | 의미 |
| --- | --- |
| `alloy_build_info` | 버전·revision |
| `alloy_component_controller_evaluating` | 컴포넌트 평가 상태 |
| `alloy_component_controller_evaluations_total` | 평가 횟수 |
| `loki_source_docker_targets` | 수집 대상 수 |

## 보안 상세

- Docker socket은 읽기 전용
- Alloy UI 12345는 127.0.0.1 바인딩
- Alloy API에 인증 0건
- Docker socket 접근은 호스트 Docker 권한과 동등
- 로그에 프롬프트·응답 포함 가능성 → 접근 제한

## 수집 지연

| 회차 | 지연 |
| --- | --- |
| 1 | 0.45초 |
| 2 | 0.535초 |
| 3 | 0.659초 |
| 4 | 1.061초 |
| 5 | 1.064초 |
| 재기동 첫 수집 | 6.011초 |

## 자원 비교

| 수집기 | 메모리 | CPU |
| --- | --- | --- |
| Promtail | 39.78MiB | 0.46~1.57% |
| Alloy | 125.6MiB | 0.33~1.70% |

## 제거 확인

| 항목 | 결과 |
| --- | --- |
| Compose promtail | 0건 |
| promtail.yaml | 삭제 |
| promtail-positions | 삭제 |
| inventory promtail | 삭제 |
| 이중 수집 | 0건 |

## 설정 검증

```bash
docker exec aiops-alloy-1 alloy fmt /etc/alloy/config.alloy
```

종료 0이면 문법 유효. 문법 오류 시 Alloy가 기동하지 않으므로 배포 전 검사한다.

## 재기동

```bash
docker compose -f infra/compose.yaml restart alloy
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:12345/-/ready
make alloy-smoke
```

재기동 직후 첫 수집 최대 6초, 이후 1초 내외.

## Alloy vs Promtail

| 항목 | Promtail | Alloy |
| --- | --- | --- |
| 유지보수 | 종료 | 활성 |
| 설정 | scrape_config | River |
| Docker discovery | 지원 | 지원 |
| Loki write | 지원 | 지원 |
| OTLP | 제한 | 지원 |
| 메모리 | 39.78MiB | 125.6MiB |
| UI | 9080 | 12345 |

## 재현성

| 항목 | 값 |
| --- | --- |
| 이미지 | `grafana/alloy:v1.8.3` |
| Compose project | `aiops` |
| Loki | `grafana/loki:3.4.2` |
| 상태 | `alloy-data` |

## 결과

- Docker 로그 수집·Loki push 동등
- 라벨 동일
- 수집 지연 1초 내외
- Promtail 유지보수 종료 리스크 제거
- 메모리 약 3.2배

## 참고

## 승인 링크

- ADR-0049
- EXP-0078
- `infra/loki/README.md`
- `infra/prometheus/prometheus.yml` (job `alloy`)

## 검증 표

| 항목 | 결과 |
| --- | --- |
| alloy fmt | 0 |
| ready | 200 |
| Docker target | 1건 이상 |
| 로그 조회 | 1건 |
| 수집 지연 | 0.45~1.064초 |
| scrape | up=1 |

## 결론

Promtail 기능 대체·라벨 동등·메모리 비용 증가.

## 승인

ADR-0049 accepted.

## 상태

accepted.

## 링크

- ADR-0049

## 운영 메모: cAdvisor 컨테이너 이름 라벨 (ADR-0071, ADR-0074)

- 원인: 내장 cAdvisor가 containerd·docker 컨테이너 팩토리를 무작위 순서로 등록하고, 먼저 등록된 팩토리가 컨테이너를 처리. containerd 팩토리가 먼저면 `name` 라벨이 컨테이너 ID가 되어 Prometheus `name=~"aiops-.+"` 필터가 전부 버림. 재생성 5회 중 4회 재현, 120초 안에 자연 회복 0건 (`docs/evidence/2026-12-09/host-stability/alloy-before/`)
- 대책: `containerd_namespace`를 Docker 컨테이너가 없는 이름 공간(`aiops-cadvisor-unused`)으로 지정. containerd 팩토리가 Docker 컨테이너를 처리하지 못해 docker 팩토리가 항상 처리. 이 값을 `moby`로 되돌리면 재발
- `docker restart aiops-alloy-1`은 같은 무작위 추첨의 재시행이라 해결책 아님 (폐기)
- 감지: `CadvisorContainerSeriesMissing` 알림(3분). 복구: Alloy 재생성
- `container_oom_events_total`은 Alloy v1.20 이후 항상 0 (grafana/alloy#7361)이라 사용 제외. OOM·재시작 감지는 `ContainerRestarted`(start_time 변경) 사용
