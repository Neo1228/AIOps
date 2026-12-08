---
id: ADR-0029
title: MCP Streamable HTTP 툴 노출
status: accepted
tech: [mcp]
date: 2026-12-08
phase: P17
supersedes:
---

## 문제

- 외부 AI 에이전트의 target 툴(calculator, knowledge_search, current_time) 사용 시 전용 HTTP 계약(`/v1/tools`, `/v1/tool-executions`) 직접 구현 필요
- 에이전트 프레임워크별 툴 어댑터 차이로 재사용 비용 발생
- 툴 실행의 허용 목록·스키마 검증·timeout 중복 구현 시 정책 분기

## 기존 방식

- agent-orchestrator의 `/v1/tool-executions` 단독 호출
- 외부 클라이언트용 표준 툴 발견·호출 인터페이스 0건

## 측정 근거

- 툴 정의·실행 경로: 기존 계약과 시험으로 확인 (`make check`, tool-runtime `ToolExecutionControllerTests`)
- 외부 MCP 클라이언트 접속 시험: 미측정. 표준 프로토콜 부재로 비교 실행 불가한 기능 공백

## 요구사항

- MCP `initialize`, `tools/list`, `tools/call` 지원
- 기존 툴 레지스트리·스키마 검증·timeout 재사용
- 미등록 툴·입력 위반은 프로토콜 오류, 실행 실패·timeout은 `isError: true`
- 세션 없는 단일 인스턴스 환경 동작

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | L1 직접 HTTP: `/v1/tools`, `/v1/tool-executions` |
| 하위·대체 기술과 검토한 대안 | L0 수동 문서·cURL 호출은 자동 발견·호출 불가. OpenAPI 기반 코드 생성은 언어·프레임워크별 어댑터 잔존. MCP 서버는 기존 HTTP 위에 표준 JSON-RPC 계층만 추가하므로 하위 자산 유지 |
| 상향 조건 | MCP 클라이언트 2종 이상 접속, 원격 MCP 서버 페더레이션 필요, 인증·세션 요구 발생 시 L2 MCP 게이트웨이 검토 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| 직접 HTTP 유지 | 추가 코드 0건 | 외부 에이전트 어댑터 중복 | 기능 공백 |
| MCP Java SDK | 스펙 구현 위임 | 의존성·스프링 통합 비용, 게이트 기술 | 미측정 |
| 자체 JSON-RPC 최소 구현 | 의존성 0건, 기존 서비스 재사용, 표면 최소 | 스펙 범위 제한, 직접 유지보수 | 6개 API 시험 통과 |
| MCP 게이트웨이 | 다중 서버·인증 통합 | 단일 서버에 과대 | 미해당 |

## 선정 이유

- 기존 툴 실행 서비스의 검증·timeout·큐 정책 재사용
- MCP 계층은 `tools/list`·`tools/call` 변환만 담당. SDK 없이 작은 표면으로 시작
- 게이트 기술 `mcp`는 이 ADR로 채택

## 도입 결과

- tool-runtime `POST /mcp` 추가. `initialize`, `tools/list`, `tools/call`, `prompts/list`, `prompts/get`, `resources/list`, `resources/read`, `ping`, `notifications/initialized` 처리
- `McpControllerTests` 6건 통과: 초기화, 목록, 계산 호출, 미등록 툴 오류, 실행 실패 `isError`, 알림 202
- 실제 HTTP 스모크(`experiments/runs/mcp-probe.json`): 툴 3개, initialize 165.19 ms(첫 요청), tools/list 3.85 ms, tools/call 15.95 ms
- 공식 MCP Python SDK 2.3.0 호환(`experiments/runs/mcp-sdk-probe.json`): 협상 버전 2025-11-25, initialize 7.89 ms, tools/list 7.33 ms, tools/call 4.44 ms
- 클라이언트 브리지: 설정된 외부 MCP 서버의 `tools/list` 결과를 로컬 레지스트리에 등록, `tools/call`을 원격으로 위임. `McpClientTests` 3건 통과(초기화·목록·호출, 스키마 필터, 원격 오류)
- 동적 갱신: `mcp-refresh-interval`(기본 60s) 주기로 재발견, 실패 시 기존 목록 유지. `ToolRegistryTests` 원격 교체 시험 통과
- 실제 외부 MCP 서버(공식 Python SDK 2.3.0 참조) 연결: 툴 3개 발견, 배열 인자 호출 `6.5`
- 동시 호출 50요청·10 worker: 461.46 RPS, p50 19.2 ms, p95 24.55 ms, 오류 0 (`EXP-0046`)
- 공식 SDK probe: prompts 2건·resources 6건·resource read 1건 통과
- 운영 외부 서비스·장시간 부하: 미측정

## 트레이드오프

- 무상태 엔드포인트. 세션·SSE·구독·서버 주도 알림 미지원
- MCP 호출의 Run 문맥 부재로 작업 공간·Run·툴 호출 ID 합성. 실행 기록 문맥 추적 제한
- 인증·권한은 서비스 네트워크 경계 의존
- 외부 MCP 서버 연결은 기동 시점. 서버 지연·실패가 기동 시간에 영향. `required=false`는 실패 허용, `true`는 기동 실패

## 남은 한계

- MCP 클라이언트(에이전트 측) 미구현. 외부 프레임워크 실제 연결 시험 미완료
- 스트리밍 응답, 도구 목록 변경 알림, OAuth 미지원
- 리소스 구독은 수락하지만 정적 문서라 변경 알림 0건
- 원격 툴 스키마는 최상위 `object`의 `string`·`integer`·`number`·`boolean`과 원시 타입 배열, 1단계 중첩 객체를 지원. 객체 배열·다단계 배열은 건너뜀
- 도구 목록은 주기 재발견. 수동 즉시 갱신·변경 알림 미지원
- 동시 호출 부하의 기존 실행 큐 포화 동작은 MCP 시험 범위 밖

## 재현 조건

```bash
cd target-system
./gradlew :services:tool-runtime:test --tests '*McpControllerTests' --tests '*McpClientTests' --console=plain
# tool-runtime 기동 후
python3 experiments/tools/mcp_probe.py --out experiments/runs/mcp-probe.json
uv run --project experiments --with 'mcp>=2.3' \
  python experiments/tools/mcp_sdk_probe.py --out experiments/runs/mcp-sdk-probe.json
```

- 계약: `contracts/http/tool-runtime.openapi.yaml` `/mcp`
- 구현: `target-system/services/tool-runtime/src/main/java/aiops/target/toolruntime/mcp/`
