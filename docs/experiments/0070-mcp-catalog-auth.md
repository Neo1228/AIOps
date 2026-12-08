# EXP-0070: 외부 MCP 카탈로그 접근 제어

- 날짜: 2026-12-08
- Phase / 작업: MCP 카탈로그 인증·요청 제한
- 대상: `mcp-catalog` `/mcp`, `McpClient` Authorization

## 질문

- 토큰 설정 시 인증 없는 `/mcp` 요청이 거절되는가
- 정상 bearer token 요청이 통과하는가
- `/health`가 인증 없이 동작하는가
- 분당 요청 상한 초과가 429로 거절되는가
- 감사 로그에 토큰 값이 기록되지 않는가
- tool-runtime이 Authorization 헤더를 전송하는가

## 원시 데이터

- `target-system/external/mcp-catalog/tests/test_security.py`
- `target-system/services/tool-runtime/build/test-results/test/`
- `McpClientTests.sendsConfiguredAuthorizationHeader`
- Compose: `infra/compose.yaml` (`CATALOG_API_TOKEN`, tool-runtime 인자)

## 재현 명령

```bash
cd target-system/external/mcp-catalog
uv run --locked pytest -q
cd ../../..
cd target-system
./gradlew :services:tool-runtime:test --tests '*McpClientTests' --console=plain
```

## 결과

| 항목 | 결과 |
| --- | --- |
| 인증 누락 | 401, JSON-RPC -32000 |
| 인증 성공 | 200, tools/list |
| health | 인증 없이 200 |
| 요청 제한 | 상한 1에서 두 번째 요청 429 |
| 감사 로그 | `result=unauthorized`, 토큰 문자열 0건 |
| Java 헤더 | `Bearer test-token` 수신 |
| MCP 서버 테스트 | 22건 통과 |
| MCP 클라이언트 테스트 | 9건 통과 |
| 전체 검사 | `make check` 통과 |

## 해석

- 토큰 미설정 시 기존 무인증 로컬 동작 유지
- 요청 제한은 프로세스 메모리 60초 창
- 감사 로그는 클라이언트·경로·결과만 기록
- Compose에서 카탈로그와 tool-runtime 토큰 일치

## 한계

- 실제 컨테이너 간 인증 지연·분당 처리량 미측정
- 다중 인스턴스 요청 제한 공유 0건
- 토큰 회전·만료 0건
- 사용자별 권한 0건
- 잘못된 토큰은 401, 정상 토큰과 구분
- 요청 제한은 클라이언트 키별 독립
- 공유 토큰 문자열은 감사 로그·응답에 미노출
- 토큰 미설정 시 `/mcp` 무인증 로컬 모드
- Compose healthcheck는 `/health`만 조회
- tool-runtime 실행 인자와 카탈로그 환경 변수의 토큰 일치 필요
- 토큰 불일치 시 원격 툴 미발견, 로컬 툴 유지 (`required=false`)
