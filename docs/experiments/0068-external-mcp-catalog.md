# EXP-0068: 외부 MCP 카탈로그 서버

- 날짜: 2026-12-08
- Phase / 작업: 외부 MCP 서버
- 대상: `target-system/external/mcp-catalog`, tool-runtime MCP 클라이언트

## 질문

- 실제 프로세스가 MCP initialize·tools/list·tools/call을 제공하는가
- tool-runtime이 설정한 외부 서버 툴 발견 가능 여부
- 카탈로그 툴이 입력 스키마 부분 집합과 호환되는가
- 서버 장애가 tool-runtime 기동을 막지 않는가

## 원시 데이터

- `target-system/external/mcp-catalog/tests/`
- `target-system/services/tool-runtime/build/test-results/test/`
- Compose: `infra/compose.yaml` `mcp-catalog`
- 계약: `contracts/http/tool-runtime.openapi.yaml` `/mcp`

## 재현 명령

```bash
cd target-system/external/mcp-catalog
uv run --locked pytest -q
cd ../../..
cd target-system
./gradlew :services:tool-runtime:test --tests '*McpClientTests' --console=plain
docker compose -f infra/compose.yaml up -d mcp-catalog tool-runtime
```

## 결과

| 항목 | 결과 |
| --- | --- |
| Python MCP 테스트 | 8건 통과 |
| initialize | 세션 헤더·capabilities 반환 |
| tools/list | `catalog_search`, `service_status` 2건 |
| tools/call | `catalog_search` 랭킹 결과, `service_status` 상태 |
| 알림 | 202 |
| 오류 | 미지원 메서드 -32601, 잘못된 인자 -32602 |
| tool-runtime MCP 클라이언트 | 8건 통과 |
| Compose E2E | 미실행 |

## 해석

- 외부 프로세스가 실제 Streamable HTTP JSON-RPC 표면 제공
- Compose에서 `mcp-clients[0]` 실행 인자로 연결
- `required=false`라 카탈로그 장애 시 로컬 툴 유지

## 한계

- Compose 스택에서 발견·호출 E2E 0건
- 실제 컨테이너 간 지연·처리량 미측정
- 카탈로그 데이터가 실제 서비스 상태와 무관
- 인증·SSE 알림·리소스 미지원
