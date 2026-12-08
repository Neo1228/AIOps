---
id: ADR-0042
title: MCP 카탈로그 상태 이력·가동률·Prometheus 지표
status: accepted
tech: []
date: 2026-12-08
phase: Phase 16
supersedes:
---

## 문제

- `service_status`는 현재 상태만 반환해 일시 장애·회복 패턴 확인 불가
- 가동률·마지막 상태를 MCP 툴로 조회할 수단 0건
- health probe 성공·실패·지연이 지표로 노출되지 않아 운영 관측 불가
- 장애 판단에 필요한 최소 SLO 근거 부재

## 기존 방식

- `StatusProbe`가 Actuator health를 2초 캐시로 조회
- `service_status`·`service_list`·`catalog_search`가 현재 상태만 사용
- 프로세스 메모리에 이력 0건
- Prometheus `/metrics` 0건

## 측정 근거

- `test_health.py` 상태 매핑·캐시 5건, 이력 1건
- `test_app.py` MCP 툴·리소스·프롬프트·metrics 12건
- 실제 서비스 대상 이력 수집 시간·샘플 손실률 미측정

## 요구사항

- 서비스별 최근 상태 표본 보관 (기본 60개)
- `service_history` 툴: 표본·총 표본 수·가동률·마지막 상태
- 리소스 `catalog://services/<name>/history`
- `/metrics`에 요청 수·probe 결과·probe 지연 노출
- 상태 이력은 프로세스 메모리 한정, 외부 저장소 미도입

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 프로세스 메모리 ring buffer + Prometheus client. DB·모니터링 저장소 미도입 |
| 하위·대체 기술과 검토한 대안 | (1) 현재 상태만 유지: 이력·가동률 0건 → 기각. (2) PostgreSQL 이력: 서비스 DB 의존·마이그레이션 추가, 60샘플 규모에 과잉 → 보류. (3) Prometheus 질의: 장기 이력·SLO에 적합하나 현재 서버가 Prometheus 의존 없이 동작해야 함 → 보류. (4) 메모리 ring buffer + `/metrics`: 구현 최소, 현재 상태 도구와 지표 동시 제공 → 선택 |
| 상향 조건 | 재기동 후 이력 보존·장기 SLO가 필요하면 PostgreSQL 또는 Prometheus 질의로 교체. 다중 인스턴스 집계가 필요하면 공유 저장소 검토 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| 메모리 ring buffer + Prometheus (선택) | 의존 최소, 즉시 조회, 지표 노출 | 재기동 시 이력 소실, 60개 상한 | EXP-0071 |
| PostgreSQL 이력 | 영속·질의 | DB 의존·스키마 | 보류 |
| Prometheus 질의 | 장기 이력·SLO | 외부 의존·질의 지연 | 보류 |
| 이력 미보관 | 변경 0 | 가동률·회복 판단 불가 | 미해당 |

## 선정 이유

- `StatusProbe._history`가 서비스별 `deque(maxlen=CATALOG_HISTORY_SIZE)` 유지
- `history`가 최근 limit 표본, 전체 표본 수, `UP/전체` 가동률, 마지막 상태 반환
- `service_history` 툴과 `/history` 리소스로 같은 데이터 노출
- `prometheus_client` Counter·Histogram으로 probe 결과·지연 기록
- `/metrics`는 인증 없이 노출 (Prometheus scrape 전제)

## 도입 결과

| 검사 | 명령 | 결과 |
| --- | --- | --- |
| 이력·가동률 | `cd target-system/external/mcp-catalog && uv run --locked pytest -q` | 27건 통과 |
| 표본 | `test_history_records_samples_and_uptime` | UP·DOWN 2건, uptime 0.5 |
| MCP 툴 | `test_service_history_returns_samples_and_uptime` | samples·uptime |
| 리소스 | `test_resources_list_and_read_include_live_status` | history 리소스 포함 |
| 지표 | `test_metrics_exposes_request_counter` | `mcp_catalog_requests_total` |
| 전체 검사 | `make check` | 통과 |

- 실제 서비스 5종 이력 수집 시간·메모리 사용량 미측정

## 트레이드오프

- 재기동 시 이력 소실
- 서비스당 60개 표본 상한
- `/metrics` 인증 0건 (Prometheus scrape 전제, 로컬 격리)
- 가동률은 전체 표본 기준이며 SLO 목표·창(window) 정의 0건

## 남은 한계

- 장기 이력·SLO 목표·알림 0건
- 다중 인스턴스 이력 집계 0건
- probe 실패율·지연 분포의 실제 측정 0건
- `/metrics` 접근 제어 0건

## 재현 조건

- 커밋: 이 ADR과 같은 PR
- 명령: `cd target-system/external/mcp-catalog && uv run --locked pytest -q`
- 설정: `CATALOG_HISTORY_SIZE`, `CATALOG_API_TOKEN`, `CATALOG_RATE_LIMIT_PER_MINUTE`
- 환경: Python 3.12+, Docker Compose

## 결정 승인

소유자 승인 (2026-12-08): 구현과 검증 완료로 승인.

## 개정 (2026-12-08): REST 조회 API

- 배경: MCP 클라이언트 없이 사람·대시보드가 상태를 조회할 경로 필요
- 추가: `GET /v1/services`, `GET /v1/services/{service}`, `GET /v1/services/{service}/history`
- 보안: `/mcp`와 같은 bearer token·요청 제한. `/health`·`/metrics`는 공개
- 오류: 미등록 서비스 404
- 검증: `test_rest_service_endpoints_reuse_probe`, `test_rest_endpoints_require_token`, `test_rest_endpoints_share_rate_limit`
- 한계: REST와 MCP가 같은 probe·제한을 사용하므로 인증 실패·제한 로그가 한 경로에 혼합
- 재검토: REST 사용자별 권한·페이지네이션·SLO 필드가 필요하면 API 계약·인증 확장

### REST 응답 계약

| 필드 | 내용 |
| --- | --- |
| `service` | 서비스 이름 |
| `status` | 현재 또는 마지막 상태 |
| `samples` | `status`·`checked_at` 목록 |
| `samples_total` | 전체 표본 수 |
| `uptime` | `UP` 표본 / 전체 표본 |
| `last_status` | 마지막 표본 상태 |

- `limit`은 1~20으로 절삭
- 미등록 서비스는 404
- 응답은 MCP 리소스와 같은 `StatusProbe` 데이터
