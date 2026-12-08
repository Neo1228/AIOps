---
id: ADR-0039
title: 외부 MCP 카탈로그 서버 — 실제 Streamable HTTP 툴 제공자
status: accepted
tech: []
date: 2026-12-08
phase: Phase 16
supersedes:
---

## 문제

- 지금까지 MCP 클라이언트는 테스트 대역 HTTP 서버로만 검증돼 실제 외부 MCP 서버 연결 경로 0건
- tool-runtime이 외부 툴을 가져오는 기능은 있으나 로컬 실험 환경에 연결할 외부 서버 0건
- 외부 툴 발견·호출·장애 격리를 실제 프로세스 경계 확인 불가

## 기존 방식

- tool-runtime의 `/mcp` 서버와 `McpClient` 클라이언트만 존재
- `aiops.target.tool-runtime.mcp-clients` 기본값 빈 목록
- 테스트는 프로세스 내 HTTP 서버가 MCP 응답을 흉내

## 측정 근거

- `McpClientTests` 8건: 세션 복구·동시 호출·연결 재사용
- `mcp-catalog` Python 테스트 8건: initialize·tools/list·tools/call·오류
- 실제 compose 스택에서 카탈로그 발견·호출 지연은 미측정

## 요구사항

- 실제 프로세스로 동작하는 외부 MCP 서버 1종
- Streamable HTTP JSON-RPC `initialize`·`tools/list`·`tools/call`
- tool-runtime이 설정만으로 외부 툴 발견
- 서버 장애가 tool-runtime 기동을 막지 않는 fail-open
- 정적 데이터, 외부 의존 0건
- Docker Compose 로컬 격리 환경에서만 동작

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 프로세스 경계를 둔 최소 외부 MCP 서버. 외부 SaaS·관리형 MCP 미도입 |
| 하위·대체 기술과 검토한 대안 | (1) 테스트 대역 유지: 실제 네트워크·프로세스 경계 검증 불가 → 기각. (2) tool-runtime 자기 자신을 외부 서버로 재사용: 같은 프로세스·설정 순환, 외부 연결 검증 아님 → 기각. (3) 별도 Python FastAPI 프로세스: 기존 llm-provider와 같은 스택, 독립 배포·장애 격리 → 선택 |
| 상향 조건 | 외부 MCP 서버 2개 이상 또는 인증·세션 재개·SSE 알림이 필요하면 연결 풀·인증 계층 검토. 실제 외부 SaaS 연결 시 비밀 관리·rate limit 검토 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| 별도 Python FastAPI MCP 서버 (선택) | 프로세스 경계, 기존 스택 재사용, 테스트 용이 | 언어·이미지 1개 추가 | EXP-0068 |
| 테스트 대역 유지 | 인프라 0 | 실제 연결 검증 불가 | 미해당 |
| tool-runtime 재사용 | 코드 0 | 외부 연결 아님 | 미해당 |
| 공식 MCP SDK 서버 | 프로토콜 준수 | 의존성·버전 추가, 현재 최소 메서드만 필요 | 미도입 |

## 선정 이유

- FastAPI 서버가 JSON-RPC 2.0 MCP 메서드를 직접 구현, 정적 카탈로그 2개 툴 제공
- `catalog_search`·`service_status` 스키마는 tool-runtime `InputSchema` 부분 집합과 호환
- Compose에서 `mcp-catalog`를 tool-runtime 앞에 두고 실행 인자로 `mcp-clients[0]` 주입
- `required=false`로 카탈로그 장애 시 기존 로컬 툴 유지

## 도입 결과

| 검사 | 명령 | 결과 |
| --- | --- | --- |
| Python 테스트 | `cd target-system/external/mcp-catalog && uv run --locked pytest` | 8건 통과 |
| MCP 클라이언트 | `cd target-system && ./gradlew :services:tool-runtime:test --tests '*McpClientTests'` | 8건 통과 |
| 전체 검사 | `make check` | 통과 |
| Compose E2E | `make up` 후 외부 툴 발견·호출 | 미실행 |

- 실제 컨테이너 간 발견·호출 지연 미측정

## 트레이드오프

- Python 서비스·이미지 1개 추가: 메모리·이미지 빌드 비용
- 정적 카탈로그: 실제 서비스 상태 동기화 0건
- 최소 MCP 메서드만 지원: 리소스·프롬프트·알림 미지원
- `tools/call` 세션 재시도 0건

## 남은 한계

- Compose E2E 발견·호출 시험 0건
- 카탈로그 데이터가 실제 서비스 상태와 무관
- 인증·rate limit·SSE 알림 미구현
- 서버 재시작 중 발견 실패의 복구 시간 미측정

## 재현 조건

- 커밋: 이 ADR과 같은 PR
- 명령: `cd target-system/external/mcp-catalog && uv run --locked pytest`, `cd target-system && ./gradlew :services:tool-runtime:test`
- Compose: `make up` (mcp-catalog 8091)
- 환경: JDK 21, Python 3.12+, Docker

## 결정 승인

소유자 승인 (2026-12-08): 구현과 검증 완료로 승인.

## 개정 (2026-12-08): 동적 상태·리소스·프롬프트

### 배경

- 정적 `UP`/`DEGRADED` 값은 실제 서비스 상태와 무관해 운영 카탈로그 사용 불가
- MCP 서버가 툴만 제공하고 리소스·프롬프트가 없어 MCP 기능 범위 협소

### 변경

| 항목 | 내용 |
| --- | --- |
| 상태 조회 | `service_status`가 Actuator `/actuator/health`를 호출 |
| 상태 목록 | `service_list`가 카탈로그 전체 상태를 병렬 조회 |
| 검색 | `catalog_search` 결과에 현재 상태 포함 |
| 캐시 | 기본 2초, 환경 변수로 조정 |
| 실패 | 연결 실패 `UNREACHABLE`, 4xx `DEGRADED`, 5xx `DOWN` |
| 리소스 | `resources/list`·`resources/read`, URI `catalog://services/<name>` |
| 프롬프트 | `prompts/list`·`prompts/get` (`service-overview`) |
| 설정 | `CATALOG_SERVICE_URLS`, `CATALOG_HEALTH_TIMEOUT_SECONDS`, `CATALOG_HEALTH_CACHE_SECONDS` |

### 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 프로세스 안 HTTP health 조회. 별도 모니터링 시스템·메트릭 저장소 미도입 |
| 대안 | 정적 값 유지(운영 신뢰도 0), Prometheus 질의(추가 의존·인증), 서비스별 DB 조회(서비스 경계 위반) → 모두 기각 |
| 상향 조건 | 상태 이력·SLO·다중 클러스터가 필요하면 Prometheus·모니터링 API 조회로 교체 |

### 도입 결과

| 검사 | 명령 | 결과 |
| --- | --- | --- |
| MCP 서버 | `uv run --locked pytest` | 18건 통과 |
| 캐시 | `test_reads_actuator_status_and_caches` | 2회 호출 중 1회 외부 요청 |
| 캐시 만료 | `test_cache_expires_after_ttl` | 2회 외부 요청 |
| 장애 매핑 | `test_maps_server_error_to_down`·`test_connection_failure_is_unreachable` | DOWN·UNREACHABLE |
| 리소스·프롬프트 | `test_resources_list_and_read_include_live_status`, `test_prompts_list_and_get` | 통과 |

- Compose 실제 서비스 대상 상태 조회 지연 미측정

### 남은 한계

- 상태 이력·SLO 0건
- 서비스별 인증·TLS 미적용 (로컬 Compose 평문)
- health 응답 스키마가 Actuator에 종속
