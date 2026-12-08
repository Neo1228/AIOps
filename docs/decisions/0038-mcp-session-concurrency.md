---
id: ADR-0038
title: MCP 클라이언트 세션 재초기화·연결 재사용·병렬 발견
status: accepted
tech: []
date: 2026-12-08
phase: Phase 16
supersedes:
---

## 문제

- 외부 MCP 서버의 세션이 만료(404)되면 툴 목록 조회가 실패하고 다음 갱신까지 원격 툴이 사라짐
- 주기 갱신마다 `McpClient`를 새로 만들어 초기화·세션 협상 비용 반복
- 여러 외부 MCP 서버의 발견이 순차 실행되어 서버 수에 비례해 기동·갱신 지연 증가
- MCP 호출 동시성·세션 공유의 안전성을 검증한 시험 0건

## 기존 방식

- `McpRemoteTools.discover`가 갱신마다 서버별 `McpClient` 생성
- `initialize`는 호출마다 initialize·notification 전송
- `listTools` 실패 시 재초기화 0건
- `McpToolRefresher`는 실패 로그만 기록, 지연·발견 수 지표 0건

## 측정 근거

- `McpClientTests` 기존 4건은 단일 스레드·단일 초기화만 검증
- 세션 만료·동시 호출·연결 재사용 시험 0건
- 실제 외부 서버 2개 이상의 발견 지연 분포 미측정

## 요구사항

- 세션 만료 시 읽기 전용 `tools/list` 1회 재초기화·재시도
- 툴 실행(`tools/call`)은 부수 효과 가능성으로 자동 재시도 금지
- `initialize`는 동시 호출에도 1회만 수행
- 서버별 연결을 갱신 간 재사용
- 서버별 발견을 병렬 실행하고 설정 순서로 병합
- 갱신 지연·실패·발견 툴 수 지표

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 기존 HTTP·JSON-RPC 클라이언트 보강. 새 인프라·게이트 기술 0건 |
| 하위·대체 기술과 검토한 대안 | (1) 갱신마다 새 연결: 구현 최소, 초기화 반복·세션 재사용 불가 → 기각. (2) 세션 만료 시 전체 레지스트리 초기화: 기존 툴 소실 위험 → 기각. (3) 연결 재사용 + 세션 재초기화: 연결·세션 수명을 클라이언트가 관리, 실패 범위 제한 → 선택 |
| 상향 조건 | MCP 서버가 세션 재개(resumability)·SSE 알림을 요구하거나 서버 10개 이상으로 발견 지연이 분 단위가 되면 전용 연결 풀·비동기 발견 검토 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| 연결 재사용 + 재초기화 (선택) | 초기화 1회, 세션 만료 복구, 동시 호출 안전 | 세션 상태를 클라이언트가 보유 | EXP-0067 |
| 갱신마다 새 연결 | 상태 미보유 | 핸드셰이크 반복 | 미해당 |
| 세션 만료 시 전체 재발견 | 구현 단순 | 기존 원격 툴 일시 소실 | 미해당 |
| 외부 연결 풀 라이브러리 | 다중 서버 관리 | 의존성·설정 추가, 현재 규모 과잉 | 미도입 |

## 선정 이유

- `McpClient`에 `initialized`·`sessionId` 상태와 `initialization` 잠금을 두어 동시 초기화 1회 보장
- `listTools`는 `McpSessionExpiredException`에서 세션 무효화 후 재초기화·재시도
- `callTool`은 재시도하지 않고 세션만 무효화
- `McpRemoteTools`가 `ConcurrentHashMap`으로 서버별 연결을 재사용하고 `CompletableFuture`로 발견을 병렬 실행
- `McpToolRefresher`가 `mcp.tool.refresh.duration`·`failures`·`discovered` 지표 기록

## 도입 결과

| 검사 | 명령 | 결과 |
| --- | --- | --- |
| MCP 단위 | `cd target-system && ./gradlew :services:tool-runtime:test --tests '*McpClientTests'` | 7건 통과 |
| 세션 복구 | `recoversFromExpiredSessionOnReadOnlyList` | 초기화 2회, 목록 성공 |
| 동시 호출 | `concurrentCallsShareOneSession` | 16건, 초기화 1회 |
| 연결 재사용 | `remoteToolsReuseConnectionAcrossDiscoveries` | 발견 2회, 초기화 1회 |
| 원격 툴 동시 실행 | `remoteToolExecutesConcurrentlyOnSharedSession` | 16건, 초기화 1회 |
| 갱신 지표 | `McpToolRefresherTests` | timer·failure·discovered 기록 |
| 전체 검사 | `make check` | 통과 |

- 실제 외부 MCP 서버 대상 지연·처리량 미측정
- 세션 만료 시 `tools/call` 자동 재시도 0건

## 트레이드오프

- 세션 ID·초기화 상태를 프로세스가 보유: 재기동 시 재초기화 필요
- `tools/call` 재시도 없음: 세션 만료 직후 호출은 실패하고 다음 호출에서 복구
- 병렬 발견은 서버별 실패를 설정 순서로 병합, 필수 서버 실패 시 전체 실패

## 남은 한계

- 실제 외부 MCP 서버 2개 이상 연결 시험 0건
- 세션 만료 후 동시 `tools/list` 경합의 재초기화 1회 보장 시험 0건
- MCP 서버 재시작·네트워크 단절 복구 시험 0건
- 발견 병렬화의 지연 개선 수치 미측정

## 재현 조건

- 커밋: 이 ADR과 같은 PR
- 명령: `cd target-system && ./gradlew :services:tool-runtime:test`
- 환경: JDK 21, 프로세스 내 HTTP 서버 테스트 대역

## 결정 승인

소유자 승인 (2026-12-08): 구현과 검증 완료로 승인.
