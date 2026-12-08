# EXP-0046: 외부 MCP 서버 툴 실행과 동시 호출

- 날짜: 2026-12-08
- Phase / 작업: MCP 클라이언트 브리지 검증
- 서버: 공식 MCP Python SDK 2.3.0 `MCPServer` 참조 서버
- 대상: target `tool-runtime` (로컬, 포트 8084)

## 질문

- 공식 SDK로 만든 외부 MCP 서버의 툴을 target 레지스트리가 발견·실행하는가
- 동시 호출에서 오류와 지연은 어느 수준인가

## 원시 데이터

- 동시 호출: `experiments/runs/mcp-external-concurrency.json`
- 서버 툴: `word_count`, `sum_numbers`, `describe_person`

## 재현 명령

```bash
uv run --project experiments --with 'mcp>=2.3' \
  python experiments/tools/mcp_sdk_server.py --port 9000

cd target-system
AIOPS_TARGET_TOOL_RUNTIME_MCP_CLIENTS_0_NAME=sdk \
AIOPS_TARGET_TOOL_RUNTIME_MCP_CLIENTS_0_URL=http://127.0.0.1:9000/mcp \
AIOPS_TARGET_TOOL_RUNTIME_MCP_CLIENTS_0_TOOL_PREFIX=mcp_sdk_ \
AIOPS_TARGET_TOOL_RUNTIME_MCP_CLIENTS_0_TIMEOUT=5s \
AIOPS_TARGET_TOOL_RUNTIME_MCP_CLIENTS_0_REQUIRED=true \
./gradlew :services:tool-runtime:bootRun --console=plain

python3 experiments/tools/mcp_external_probe.py \
  --out experiments/runs/mcp-external-concurrency.json
```

## 결과

- 레지스트리 툴: `calculator`, `current_time`, `knowledge_search`, `mcp_sdk_describe_person`, `mcp_sdk_sum_numbers`, `mcp_sdk_word_count`
- 배열 인자 호출 `mcp_sdk_sum_numbers(values=[1,2.5,3])`: `6.5`, `COMPLETED`
- 워밍업 3회 제외, 50요청·10 worker

| 지표 | 값 |
| --- | --- |
| 처리량 | 461.46 RPS |
| p50 | 19.2 ms |
| p95 | 24.55 ms |
| 오류 | 0 |

## 해석

- 공식 SDK 서버의 `tools/list`와 `tools/call`이 target 레지스트리·실행 경로에 연결
- 배열 스키마 툴이 원격 호출로 실행
- 10 worker·50요청에서 오류 0

## 한계

- 로컬 단일 프로세스·워밍업 후 측정. 콜드스타트·장시간 부하·네트워크 지연 미포함
- 참조 서버는 검증용. 운영 서비스 미해당
- 툴 실행 큐·외부 서버 동시성 상한 미분리
- 한 번의 실행 결과. 반복 분산 미측정
