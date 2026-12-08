# EXP-0049: MCP 프롬프트·리소스 노출

- 날짜: 2026-12-08
- Phase / 작업: MCP 상호운용 보강
- 대상: tool-runtime `POST /mcp`

## 질문

- 외부 MCP 클라이언트가 target의 프롬프트 템플릿과 운영 문서를 발견·조회 가능한가
- 공식 SDK에서 `prompts/list`·`prompts/get`·`resources/list`·`resources/read`가 동작하는가

## 원시 데이터

- `experiments/runs/mcp-sdk-probe.json`

## 재현 명령

```bash
cd target-system
./gradlew :services:tool-runtime:bootRun --console=plain
# 다른 터미널
uv run --project experiments --with 'mcp>=2.3' \
  python experiments/tools/mcp_sdk_probe.py --out experiments/runs/mcp-sdk-probe.json
```

## 결과

| 단계 | 결과 | 지연 |
| --- | --- | --- |
| `prompts/list` | 2건 | 3.49 ms |
| `prompts/get` | 메시지 1건 | 3.44 ms |
| `resources/list` | 6건 | 4.43 ms |
| `resources/read` | `aiops://knowledge/tool-catalog` 1건 | 3.61 ms |

## 해석

- 공식 MCP Python SDK 2.3.0이 target의 프롬프트·리소스를 조회
- 툴·프롬프트·리소스가 같은 `/mcp` 엔드포인트에서 노출

## 한계

- 단일 실행·로컬 측정. 반복 분산 미측정
- 리소스 구독·변경 알림 미지원
- 프롬프트 인자 스키마는 최소 검증만 수행
