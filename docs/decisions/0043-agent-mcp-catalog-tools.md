---
id: ADR-0043
title: assistant-basic의 외부 MCP 카탈로그 툴 사용
status: accepted
tech: []
date: 2026-12-08
phase: Phase 16
supersedes:
---

## 문제

- tool-runtime이 외부 MCP 카탈로그 툴을 발견해도 에이전트 허용 목록에 없어 실제 Agent Run에서 사용 0건
- 외부 MCP 연결이 툴 목록·직접 실행 경로에서만 검증되고 대화형 에이전트 경로는 미검증
- 서비스 상태·이력 질문에 로컬 툴만 사용해 외부 카탈로그 활용 가치 미확인

## 기존 방식

- `assistant-basic` 허용 목록: `calculator`, `knowledge_search`, `current_time`
- `ToolCatalog`가 허용 목록과 tool-runtime 툴 목록의 교집합을 모델에 제공
- 외부 MCP 툴 이름은 `mcp_catalog_*` 접두사
- 시드 마이그레이션 V2·V6·V7

## 측정 근거

- `AgentRunSagaTests` 단건·다중 툴 호출 37건
- 외부 MCP 툴 사용 시험 0건
- 실제 스택에서 모델이 `mcp_catalog_*`를 선택하는 비율 미측정

## 요구사항

- `assistant-basic`이 외부 MCP 카탈로그 툴 4종을 사용 가능
- 외부 서버 미설정 시 기존처럼 툴 목록에서 제외
- 시스템 프롬프트에 서비스 상태·이력·카탈로그 용도 명시
- 기존 계산·문서 검색·현재 시각 동작 불변
- 기존 시드 UUID 유지

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 기존 에이전트 허용 목록 확장. 새 에이전트·에이전트 선택 UI 미도입 |
| 하위·대체 기술과 검토한 대안 | (1) 새 에이전트 시드: 기존 UI가 고정 agent_id를 사용해 사용자 선택 경로 필요 → 보류. (2) 모든 에이전트 허용: plain 에이전트의 단일 모델 호출 의미 훼손 → 기각. (3) assistant-basic 확장: 기존 대화 UI에서 즉시 사용, 툴 부재 시 자동 제외 → 선택 |
| 상향 조건 | 외부 MCP 툴 선택률이 낮거나 에이전트별 권한 분리가 필요하면 전용 에이전트·에이전트 선택 API·툴 정책 분리 검토 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| assistant-basic 허용 목록 확장 (선택) | 기존 UI·프롬프트 재사용, 툴 부재 시 자동 제외 | 모든 기본 대화에 외부 툴 노출 | EXP-0072 |
| 새 에이전트 시드 | 권한 분리 | UI agent_id 선택 필요 | 보류 |
| 모든 에이전트 허용 | 구현 최소 | plain 에이전트 의미 훼손 | 미해당 |
| 에이전트 미연결 | 변경 0 | 외부 툴 사용 0건 | 미해당 |

## 선정 이유

- V8에서 `assistant-basic.allowed_tools`에 `mcp_catalog_*` 4종 추가
- `ToolCatalog`가 tool-runtime 발견 목록과 교집합을 계산하므로 외부 서버 미설정 시 자동 제외
- 시스템 프롬프트에 서비스 상태·이력·카탈로그 용도 추가
- `RecordingToolClient`에 외부 툴 정의 추가, 사가 테스트로 실제 스텝·결과 전달 검증

## 도입 결과

| 검사 | 명령 | 결과 |
| --- | --- | --- |
| 사가 테스트 | `cd target-system && ./gradlew :services:agent-orchestrator:test --tests '*AgentRunSagaTests'` | 38건 통과 |
| 외부 툴 실행 | `executesExternalMcpCatalogTool` | 스텝 COMPLETED, 툴 이름 일치 |
| 모델 툴 목록 | 동일 테스트 | `mcp_catalog_service_list` 포함 |
| 기존 단건 | 사가 테스트 | 회귀 0건 |
| 전체 검사 | `make check` | 통과 |

- 실제 스택 모델 선택률·지연 미측정
- Compose E2E 대화 0건

## 트레이드오프

- 기본 대화 프롬프트에 외부 툴 4종 추가로 모델 툴 목록 증가
- 외부 서버 장애 시 툴 목록에서 사라져 모델 선택 불가 (fail-open)
- 외부 툴 입력·결과가 로컬 툴과 같은 실행 경로를 공유

## 남은 한계

- 실제 모델의 `mcp_catalog_*` 선택률 0건
- 에이전트별 외부 툴 권한 분리 0건
- 외부 툴 실행 지연·실패율 미측정
- 에이전트 선택 UI 0건

## 재현 조건

- 커밋: 이 ADR과 같은 PR
- 명령: `cd target-system && ./gradlew :services:agent-orchestrator:test`, `make check`
- 시드: Flyway V8
- 스모크: `make up` 후 `make exp-mcp-catalog`
- 환경: JDK 21, Docker Compose

## 결정 승인

소유자 승인 (2026-12-08): 구현과 검증 완료로 승인.

## 추가 확인

- V8은 기존 allowed_tools를 유지하며 4종을 추가
- `ToolCatalog` 교집합으로 외부 서버 미설정 시 자동 제외
- 스모크 스크립트는 `make exp-mcp-catalog`로 실행
- 컴포즈 대화 E2E는 아직 미실행
