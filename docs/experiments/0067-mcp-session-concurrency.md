# EXP-0067: MCP 세션 복구와 동시 호출

- 날짜: 2026-12-08
- Phase / 작업: MCP 클라이언트 보강
- 대상: `McpClient`, `McpRemoteTools.discover`, `McpToolRefresher`

## 질문

- 세션 만료 후 읽기 전용 목록 조회가 재초기화로 복구되는가
- 동시 호출이 하나의 세션을 공유해도 안전한가
- 주기 발견이 연결을 재사용하는가
- 여러 서버 발견이 병렬 실행되는가
- 갱신 지연·실패·발견 수가 지표로 기록되는가

## 원시 데이터

- `target-system/services/tool-runtime/build/test-results/test/`
- `McpClientTests`, `McpToolRefresherTests`
- 설정: `aiops.target.tool-runtime.mcp-discovery-threads`

## 재현 명령

```bash
cd target-system
./gradlew :services:tool-runtime:test --tests '*McpClientTests' --tests '*McpToolRefresherTests' --console=plain
./gradlew :services:tool-runtime:test --console=plain
```

## 결과

| 항목 | 결과 |
| --- | --- |
| 세션 만료 | 첫 목록 404 -> 재초기화 -> 목록 성공 |
| 초기화 횟수 | 세션 복구 시 2회 |
| 동시 호출 | 16건, 초기화 1회 |
| 연결 재사용 | 발견 2회, 초기화 1회 |
| 원격 툴 동시 실행 | 16건, 초기화 1회 |
| 갱신 지표 | `mcp.tool.refresh.duration` 1회 |
| 실패 지표 | 필수 서버 연결 실패 1회 |
| 전체 툴 테스트 | 통과 |

## 해석

- `listTools`만 세션 만료 시 1회 재시도
- `callTool`은 재시도하지 않고 세션만 무효화
- `McpRemoteTools`가 서버별 `McpClient`를 재사용
- 발견 작업은 설정 순서로 병합

## 한계

- 실제 외부 MCP 서버 2개 이상 대상 발견 지연 미측정
- 세션 만료 직후 동시 `tools/list` 경합 시 재초기화 1회 보장 시험 0건
- MCP 서버 재시작·네트워크 단절 복구 시험 0건
