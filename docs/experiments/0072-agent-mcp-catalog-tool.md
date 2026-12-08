# EXP-0072: assistant-basic 외부 MCP 카탈로그 툴

- 날짜: 2026-12-08
- Phase / 작업: 에이전트 외부 MCP 툴
- 대상: `assistant-basic`, `mcp_catalog_service_list`

## 질문

- assistant-basic 허용 목록에 외부 MCP 카탈로그 툴이 포함되는가
- 모델 툴 목록에 외부 툴이 노출되는가
- 외부 툴 호출이 TOOL_CALL 스텝·결과 전달로 이어지는가
- 기존 툴 동작이 유지되는가

## 원시 데이터

- `target-system/services/agent-orchestrator/build/test-results/test/`
- `executesExternalMcpCatalogTool`
- 마이그레이션: `V8__enable_mcp_catalog_tools.sql`
- 스모크: `experiments/tools/mcp_catalog_smoke.py`

## 재현 명령

```bash
cd target-system
./gradlew :services:agent-orchestrator:test --tests '*AgentRunSagaTests' --console=plain
make check
make up
make exp-mcp-catalog
```

## 결과

| 항목 | 결과 |
| --- | --- |
| 허용 목록 | `mcp_catalog_*` 4종 추가 |
| 모델 툴 목록 | `mcp_catalog_service_list` 포함 |
| 툴 실행 | TOOL_CALL COMPLETED |
| 결과 | tool-runtime 응답이 모델 메시지로 전달 |
| 기존 사가 | 38건 통과 |
| 전체 검사 | `make check` 통과 |
| Compose 스모크 | 미실행 |

## 해석

- 허용 목록과 tool-runtime 발견 목록의 교집합으로 외부 툴 노출
- 외부 서버 미설정 시 자동 제외
- V8 시드가 기존 assistant-basic UUID를 유지

## 한계

- 실제 모델의 외부 툴 선택률 미측정
- Compose 스택 E2E 대화 0건
- 외부 툴 지연·실패율 미측정
- 에이전트별 권한 분리 0건
- V8은 `allowed_tools || ARRAY[...]`로 기존 목록 유지
- 시스템 프롬프트에 `mcp_catalog_*` 용도 추가
- 외부 툴 4종은 tool-runtime 발견 목록과 교집합
- 외부 서버 미설정 시 모델 툴 목록에서 자동 제외
- Compose 스모크는 `make exp-mcp-catalog` (tool-runtime 필요)
- 카탈로그 도구 이름은 `mcp_catalog_` 접두사
- 실제 모델 선택률은 미측정
