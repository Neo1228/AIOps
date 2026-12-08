---
id: ADR-0049
title: Promtail → Grafana Alloy 로그 수집 이관
status: accepted
tech: []
date: 2026-12-08
phase: Phase 16
supersedes: ADR-0047
---

## 문제

- Promtail: Grafana Labs 유지보수 종료 공지, 2026년 기준 보안·기능 갱신 0건
- Promtail 설정: scrape_config·relabel_config 분리, Loki 외 OTLP·메트릭 파이프라인과 공통 설정 부재
- Alloy: Promtail 후속 수집기, Docker discovery·Loki write를 같은 구성 언어로 제공

## 측정 근거

| 측정 | Promtail 3.4.2 | Alloy 1.8.3 | 원시 경로 |
| --- | --- | --- | --- |
| 메모리 | 39.78MiB | 125.6MiB | `docker stats --no-stream` |
| CPU | 0.46~1.57% | 0.33~1.70% | `docker stats --no-stream` |
| 로그 라벨 | service·container·stream | 동일 | Loki query |
| 수집 지연 | 기준선 | 0.45·0.535·0.659·1.061·1.064초 | `alloy_smoke.py` |
| 재기동 | positions 유지 | 첫 수집 6.011초, 이후 1.051·0.855초 | `alloy_smoke.py` |
| 설정 검증 | - | `alloy fmt` 종료 0 | `docker exec` |
| health | 9080 | `/ -/ready` 200 | curl |

Alloy 메모리는 Promtail의 약 3.2배다. 로컬 Compose에서 126MiB는 허용 범위이며, 유지보수 종료 리스크와 단일 파이프라인 이점이 비용을 정당화한다.

## 기존 방식

| 방식 | 한계 |
| --- | --- |
| Promtail | 유지보수 종료, 설정 파편화 |
| 파일 tail + 별도 스크립트 | 라벨·재시도·Docker discovery 직접 구현 |
| Fluent Bit | 경량이나 Loki 라벨·Alloy 생태계와 별도 구성 |
| OpenTelemetry Collector filelog | 표준이나 Docker 라벨·다중 테넌트 구성 복잡 |

## 요구사항

- Docker Compose 프로젝트 `aiops` 컨테이너 로그 수집
- `service`·`container`·`stream` 라벨 유지
- Loki push, 24h 보존
- 설정 파일 1개, health·UI 제공
- 재기동 후 수집 재개
- Promtail 제거, 이중 수집 0건

## 기술 후보

| 후보 | 장점 | 단점 |
| --- | --- | --- |
| Promtail 유지 | 기존 설정·낮은 메모리 | 유지보수 종료 |
| Grafana Alloy | Promtail 후속, Docker discovery, 통합 파이프라인 | 메모리 증가, River 학습 |
| Fluent Bit | 경량, 널리 사용 | Loki 라벨·Alloy 대비 별도 설정 |
| OTel Collector filelog | 표준 OTLP | Docker 라벨·재시작 위치 관리 복잡 |

## 선정 이유

Alloy는 Promtail의 Docker discovery·Loki write를 가장 가까운 형태로 대체하며, OTLP 로그·메트릭 파이프라인을 같은 구성 언어로 확장 가능 Fluent Bit·OTel Collector는 별도 학습·설정 비용이 더 크다.

## 결정

Promtail을 제거하고 Alloy 1.8.3으로 이관한다.

- 설정: `infra/alloy/config.alloy`
- discovery: Docker socket, Compose 라벨 `aiops`
- relabel: `container`, `stream`, `service`
- sink: `http://loki:3100/loki/api/v1/push`
- state: `alloy-data`
- UI/health: 127.0.0.1:12345
- Promtail 서비스·설정·볼륨·인벤토리 제거

```mermaid
flowchart LR
  D[Docker Containers] --> A[Alloy<br/>discovery.docker]
  A --> R[relabel<br/>service·container·stream]
  R --> L[loki.source.docker]
  L --> W[loki.write]
  W --> K[Loki 3100]
  A --> U[Alloy UI 12345]
```

## 단계 검토

| 구분 | 단계 | 기술 | 검토 결과 |
| --- | --- | --- | --- |
| 하위 | L0 | Docker logs 수동 조회 | 중앙 보존·라벨 0건 |
| 하위 | L1 | Promtail | 수집 동등, 유지보수 종료 |
| 대체 | L2 | Fluent Bit | 경량, Loki 라벨·Alloy 생태계 밖 |
| 채택 | L3 | Grafana Alloy | Promtail 후속, 통합 파이프라인 |
| 상위 | L4 | OTel Collector logs pipeline | 표준 OTLP, 구성 복잡 |

상향 조건: 로그를 OTLP로 통합하거나 메트릭·trace 파이프라인을 한 에이전트로 합칠 때.

## 도입 결과

| 항목 | 결과 |
| --- | --- |
| Docker target | Compose 컨테이너 수집 |
| 라벨 | `service`·`container`·`stream` 유지 |
| Loki 조회 | Alloy 경유 로그 1건 이상 |
| 수집 지연 | 0.45~1.064초 (5회) |
| 재기동 | 6.011초 콜드 스타트, 이후 0.855~1.051초 |
| 설정 검증 | `alloy fmt` 종료 0 |
| health | 200 |
| Promtail | 서비스·설정·볼륨 제거 |
| 이중 수집 | 0건 |

## 트레이드오프

- 메모리 39.78 → 125.6MiB (약 3.2배)
- Alloy UI·cluster 기본 포트 12345 추가
- River 구성 언어 학습 필요
- Alloy 자체 장애 시 로그 수집 중단
- Promtail 대비 바이너리·이미지 크기 증가

## 남은 한계

- 5개 서비스 동시 부하에서 p95 수집 지연 미측정
- Alloy 재기동 시 위치 보존 정확도·중복률 미측정
- Alloy 메모리 상한·자원 제한 0건
- OTLP 로그 파이프라인 0건
- Alloy cluster·고가용성 0건
- 라벨 카디널리티·디스크 사용량 미측정

## 재현 조건

```bash
docker compose -f infra/compose.yaml up -d alloy loki
docker exec aiops-alloy-1 alloy fmt /etc/alloy/config.alloy
make alloy-smoke
```

## 결정 승인

소유자 승인 (2026-12-08): 구현과 검증 완료로 승인.

## 구성 근거

- `discovery.docker`: Docker API 컨테이너 목록 5초 주기 갱신
- `discovery.relabel`: 컨테이너 이름 `/` 접두사 제거, Compose 서비스 라벨을 `service`로 복사
- `loki.source.docker`: Docker 로그 스트림 읽기, Loki push 전달
- `loki.write`: Loki 단일 엔드포인트, Alloy 기본 재시도 정책
- `alloy-data`: 수집 위치·컴포넌트 상태 보존

## 마이그레이션 절차

1. Alloy 설정·서비스 추가, 기존 Promtail 유지
2. Alloy `/ -/ready`·Loki 라벨 확인
3. Promtail 중지, Alloy 단독 수집 확인
4. Promtail 서비스·설정·볼륨·인벤토리 제거
5. `make check`, 문서·ADR 갱신

## 실패 모드

| 실패 | 영향 | 대응 |
| --- | --- | --- |
| Docker socket 접근 실패 | target 0건 | socket 마운트·권한 확인 |
| Alloy 설정 오류 | 기동 실패 | `alloy fmt`, 로그 확인 |
| Loki 중지 | push 실패·버퍼 | Loki 복구 후 재전송 |
| Alloy 중지 | 신규 로그 수집 중단 | 재기동, `alloy-data` 유지 |
| 라벨 relabel 오류 | service 누락 | relabel 규칙 확인 |

## 운영 기준

- Alloy health `/ -/ready` 200
- Docker target 1건 이상
- Loki `{job="integrations/docker"}` 조회
- 수집 지연 2초 이내 목표
- 메모리 200MiB 이하 감시
- Promtail 설정·볼륨 재도입 금지

## 보안·권한

- Docker socket 읽기 전용, Docker API 권한과 동등
- Alloy UI 12345는 127.0.0.1 바인딩, 인증 0건
- 로그 본문에 사용자 프롬프트·모델 응답 포함 가능성
- 외부 노출 시 reverse proxy·인증·TLS 필요
- Alloy 설정 파일은 읽기 전용 마운트

## 관측

| 지표 | 의미 |
| --- | --- |
| `up{job="alloy"}` | scrape 상태 |
| `alloy_build_info` | 버전 |
| `alloy_component_controller_evaluating` | 컴포넌트 평가 |
| `loki_source_docker_targets` | 수집 대상 |

## 수집 지연·자원

| 회차 | 지연 |
| --- | --- |
| 1 | 0.45초 |
| 2 | 0.535초 |
| 3 | 0.659초 |
| 4 | 1.061초 |
| 5 | 1.064초 |

- p50 0.659초, 재기동 첫 수집 6.011초
- 메모리 Promtail 39.78 → Alloy 125.6MiB
- CPU Promtail 0.46~1.57% → Alloy 0.33~1.70%

## Promtail 제거 확인

| 항목 | 결과 |
| --- | --- |
| Compose `promtail` 서비스 | 0건 |
| `infra/loki/promtail.yaml` | 삭제 |
| `promtail-positions` 볼륨 | 삭제 |
| 인벤토리 `promtail` | 삭제 |
| Alloy 단독 수집 | 확인 |
| 이중 수집 | 0건 |
| Alloy scrape | `up{job="alloy"}=1` |

## 검증 명령

```bash
docker exec aiops-alloy-1 alloy fmt /etc/alloy/config.alloy
make alloy-smoke
curl -s http://127.0.0.1:19090/api/v1/query?query=up%7Bjob%3D%22alloy%22%7D
curl -s 'http://127.0.0.1:12345/metrics' | head
```

## 남은 개선

- Alloy 자원 상한·메모리 제한
- 수집 위치 보존 정확도 측정
- 5개 서비스 동시 부하
- OTLP 로그 파이프라인
- Alloy cluster·HA
- Grafana Alloy 대시보드

## 참고

- `infra/alloy/README.md`
- `docs/experiments/0078-alloy-migration.md`
- `infra/loki/README.md` (Loki 조회)

## 비교표

| 항목 | Promtail | Alloy |
| --- | --- | --- |
| 유지보수 | 종료 | 활성 |
| 설정 | scrape_config | River |
| Docker discovery | 지원 | 지원 |
| Loki write | 지원 | 지원 |
| OTLP | 제한 | 지원 |
| 메모리 | 39.78MiB | 125.6MiB |

## 재현성

| 항목 | 값 |
| --- | --- |
| 이미지 | `grafana/alloy:v1.8.3` |
| Compose project | `aiops` |
| Loki | `grafana/loki:3.4.2` |
| 상태 | `alloy-data` |

## 결과

- 수집·라벨 동등
- 지연 1초 내외
- 메모리 3.2배
- Promtail 제거

## 검증 표

| 항목 | 결과 |
| --- | --- |
| alloy fmt | 0 |
| ready | 200 |
| Docker target | 1건 이상 |
| 로그 조회 | 1건 |
| 지연 | 0.45~1.064초 |
| scrape | up=1 |
| check | 통과 |

## 결론 요약

기능·라벨 동등, 메모리 비용 증가, 유지보수 종료 리스크 제거.

## 승인

- 2026-12-08 accepted
- 소유자 승인
