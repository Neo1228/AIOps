# MCP Catalog

외부 MCP 서버. tool-runtime이 Streamable HTTP JSON-RPC로 툴·리소스·프롬프트를 가져간다.

## 실행

```bash
uv sync --locked
uv run --locked python -m mcp_catalog
```

기본 포트 8091. Docker Compose는 `infra/compose.yaml`의 `mcp-catalog` 서비스 사용.

## 엔드포인트

| 경로 | 용도 |
| --- | --- |
| `GET /health` | 컨테이너 healthcheck |
| `GET /metrics` | Prometheus 지표 |
| `POST /mcp` | MCP JSON-RPC (initialize, tools, resources, prompts) |

## MCP 표면

| 유형 | 이름 | 내용 |
| --- | --- | --- |
| 툴 | `catalog_search` | 서비스 카탈로그 키워드 검색, 현재 상태 포함 |
| 툴 | `service_status` | 서비스 상태 (Actuator health) |
| 툴 | `service_list` | 카탈로그 전체 상태 |
| 툴 | `service_history` | 상태 표본·가동률 |
| 리소스 | `catalog://services/<name>` | 서비스 요약·태그·상태 JSON |
| 리소스 | `catalog://services/<name>/history` | 상태 표본·가동률 JSON |
| 프롬프트 | `service-overview` | 서비스 상태 요약 요청 |

## 설정

| 환경 변수 | 기본값 | 설명 |
| --- | --- | --- |
| `CATALOG_SERVICE_URLS` | Compose 서비스 URL | `name=url` 쉼표 목록, 기본값 덮어쓰기 |
| `CATALOG_HEALTH_TIMEOUT_SECONDS` | `1.0` | Actuator 요청 timeout |
| `CATALOG_HEALTH_CACHE_SECONDS` | `2.0` | 상태 캐시 TTL |
| `CATALOG_API_TOKEN` | 빈 값 | 설정 시 `/mcp` bearer token 필수 |
| `CATALOG_RATE_LIMIT_PER_MINUTE` | `120` | 클라이언트별 분당 요청 상한 |
| `CATALOG_HISTORY_SIZE` | `60` | 서비스별 상태 표본 상한 |

## 보안

- `/health`는 인증 없이 유지 (컨테이너 healthcheck).
- `/mcp`는 `CATALOG_API_TOKEN` 설정 시 `Authorization: Bearer <token>` 필수.
- 요청 상한 초과는 429, 인증 실패는 401, JSON-RPC error `-32000`.
- 감사 로그는 `mcp_catalog.audit` 로거에 JSON 한 줄. 토큰·헤더 값 미기록.
- 요청 제한은 프로세스 메모리 60초 고정 창. 다중 인스턴스 공유 0건.

## tool-runtime 연결

Compose의 tool-runtime 실행 인자.

```text
--aiops.target.tool-runtime.mcp-clients[0].name=catalog
--aiops.target.tool-runtime.mcp-clients[0].url=http://mcp-catalog:8091/mcp
--aiops.target.tool-runtime.mcp-clients[0].authorization=Bearer local-mcp-token
```

`required=false`라 카탈로그 장애 시 tool-runtime의 로컬 툴은 유지된다.

## 테스트

```bash
uv run --locked pytest -q
```

## 한계

- 정적 카탈로그 요약, 실제 배포·소유자 정보 미연동
- 상태 이력·SLO 0건
- 인증은 단일 공유 토큰, 사용자별 권한·회전 0건
- SSE 알림·리소스 구독 0건
- 다중 인스턴스 요청 제한 공유 0건

## 오류 응답

| 상황 | HTTP | JSON-RPC code |
| --- | --- | --- |
| 토큰 누락·불일치 | 401 | -32000 |
| 분당 상한 초과 | 429 | -32000 |
| 미지원 메서드 | 200 | -32601 |
| 잘못된 파라미터 | 200 | -32602 |

- 401·429 응답은 JSON-RPC error `id=null`
- 감사 로그는 표준 출력 JSON 한 줄
- 요청 제한 창은 60초 고정
- 다중 인스턴스 간 제한 공유 0건

## REST 조회

MCP 외에 사람·대시보드용 읽기 API를 제공한다. `/mcp`와 같은 bearer token·요청 제한을 적용한다.

| 경로 | 내용 |
| --- | --- |
| `GET /v1/services` | 전체 서비스 상태 |
| `GET /v1/services/{service}` | 서비스 상태 |
| `GET /v1/services/{service}/history?limit=10` | 상태 표본·가동률 |

미등록 서비스는 404. `/health`와 `/metrics`는 인증 없이 유지한다.

### REST 예시

```bash
TOKEN=local-mcp-token
curl -s -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8091/v1/services
curl -s -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8091/v1/services/chat-api
curl -s -H "Authorization: Bearer $TOKEN" "http://127.0.0.1:8091/v1/services/chat-api/history?limit=5"
```

`limit`은 1~20으로 제한한다. 응답은 `service`·`status`·`samples`·`samples_total`·`uptime`·`last_status`를 포함한다.

### MCP 호출 예시

```bash
TOKEN=local-mcp-token
curl -s -X POST http://127.0.0.1:8091/mcp \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":"1","method":"tools/list","params":{}}'
```

```bash
curl -s -X POST http://127.0.0.1:8091/mcp \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":"2","method":"tools/call","params":{"name":"service_history","arguments":{"service":"chat-api","limit":5}}}'
```

`initialize`는 `Mcp-Session-Id` 응답 헤더를 반환한다. `tools/list`·`tools/call`은 세션 헤더 없이도 동작한다.

`service_history` 응답의 `uptime`은 표본 기준이며 SLO 목표 필드는 아직 없다.

- `uptime` 0.0은 표본 0건 또는 전부 `UP` 아님
- `samples_total`은 limit과 무관한 전체 표본 수
- `last_status`는 마지막 표본 상태
- REST 조회는 MCP와 같은 요청 제한을 공유
- 미등록 REST 서비스는 404
- `/metrics`는 인증 없이 공개

## API 계약

REST 조회 계약은 `contracts/http/mcp-catalog.openapi.yaml`에 있다. MCP JSON-RPC 표면은 OpenAPI가 아니라 MCP 프로토콜을 따른다.

### 계약 범위

OpenAPI 계약은 REST 조회·health·metrics만 다룬다. MCP `tools/list`·`tools/call`·리소스·프롬프트는 JSON-RPC 표면이며 tool-runtime MCP 클라이언트 시험으로 검증한다.

- OpenAPI 계약 파일은 `contracts/http/mcp-catalog.openapi.yaml`
- REST는 bearer token·요청 제한 적용
- `/health`·`/metrics`는 인증 예외
- 상태 코드는 `UP`·`DEGRADED`·`DOWN`·`UNREACHABLE`·`UNKNOWN`
- uptime은 표본 기준
- 이력은 재기동 시 초기화
- OpenAPI 서버 URL 기본값은 로컬 8091
- REST 계약은 `services`·`observability` 태그로 구분
- bearerAuth는 전역 보안 스킴
- OpenAPI 경로는 `/v1/services` 하위
- `/metrics`는 `text/plain`
- `/health`는 `application/json`
