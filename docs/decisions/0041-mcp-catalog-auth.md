---
id: ADR-0041
title: 외부 MCP 카탈로그 접근 제어 — bearer token·요청 제한·감사 로그
status: accepted
tech: []
date: 2026-12-08
phase: Phase 16
supersedes:
---

## 문제

- 외부 MCP 카탈로그가 인증 없이 `/mcp`를 노출해 로컬 네트워크의 임의 클라이언트가 툴을 호출 가능
- 반복 호출·오용을 제한하는 요청 상한 0건
- 누가 어떤 MCP 메서드를 호출했는지 감사 기록 0건
- tool-runtime MCP 클라이언트에 인증 헤더 전달 경로 0건

## 기존 방식

- `mcp-catalog` `/mcp` 무인증
- `McpClient`는 `Content-Type`·`Accept`·세션 헤더만 전송
- `McpClientProperties`에 인증 설정 필드 0건
- 서버 요청 로그는 uvicorn 접근 로그에 한정

## 측정 근거

- `mcp-catalog` 보안 테스트 0건
- `McpClientTests` 인증 헤더 시험 0건
- 인증 실패·제한 응답 지연 미측정

## 요구사항

- `CATALOG_API_TOKEN` 설정 시 `/mcp` bearer token 필수
- `/health`는 인증 없이 유지 (컨테이너 healthcheck)
- 분당 요청 상한, 초과 시 429
- 인증·제한 결과를 감사 로그로 기록 (토큰 값 미기록)
- tool-runtime이 설정된 Authorization 헤더를 전송
- 토큰 미설정 시 기존 로컬 동작 유지

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 단일 공유 bearer token + 프로세스 메모리 요청 제한. OAuth2·mTLS·API gateway 미도입 |
| 하위·대체 기술과 검토한 대안 | (1) 무인증 유지: 로컬 격리 환경이지만 다른 컨테이너·호스트 프로세스 접근 가능 → 기각. (2) 네트워크 정책만: Compose 기본 네트워크에서 서비스 간 접근 제어 불충분 → 보류. (3) OAuth2/JWT: 발급·키 회전·검증 인프라 필요, 단일 외부 서버 규모에 과잉 → 미도입. (4) 공유 bearer token: 구현·검증 단순, 로컬 실험 범위 충족 → 선택 |
| 상향 조건 | 외부 사용자·다중 팀·토큰 회전이 필요하면 OAuth2 client credentials 또는 mTLS 검토. 다중 인스턴스에서 요청 제한 공유가 필요하면 Redis·게이트웨이 검토 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| 공유 bearer token + 메모리 제한 (선택) | 구현 최소, tool-runtime 설정만 추가 | 토큰 회전·인스턴스 간 제한 공유 0건 | EXP-0070 |
| 무인증 | 변경 0 | 접근 통제 0 | 미해당 |
| OAuth2/JWT | 표준·세분 권한 | 발급·검증 인프라 | 미도입 |
| API gateway | 중앙 정책·관측 | 인프라 추가 | 미도입 |

## 선정 이유

- FastAPI 라우트 진입에서 `Authorization: Bearer <token>` 상수 비교
- 요청 제한은 `deque` 기반 60초 고정 창, 키는 토큰+클라이언트 호스트
- 감사 로그는 `mcp_catalog.audit` 로거에 JSON 한 줄, 토큰·헤더 값 미기록
- `McpClientProperties.authorization`과 `McpClient` 헤더 전송으로 tool-runtime 연결
- Compose에서 `CATALOG_API_TOKEN`과 tool-runtime 실행 인자를 함께 설정

## 도입 결과

| 검사 | 명령 | 결과 |
| --- | --- | --- |
| 보안 테스트 | `cd target-system/external/mcp-catalog && uv run --locked pytest -q` | 22건 통과 |
| 인증 누락 | 401, JSON-RPC error -32000 | 통과 |
| 인증 성공 | 200, tools/list | 통과 |
| health | 인증 없이 200 | 통과 |
| 요청 제한 | 상한 1에서 두 번째 429 | 통과 |
| 감사 로그 | `result=unauthorized`, 토큰 문자열 미포함 | 통과 |
| Java 헤더 | `sendsConfiguredAuthorizationHeader` | `Bearer test-token` 수신 |
| 전체 검사 | `make check` | 통과 |

- 실제 컨테이너 간 인증·제한 지연 미측정
- 다중 인스턴스 제한 공유 시험 0건

## 트레이드오프

- 공유 토큰은 사용자별 권한·회전 미지원
- 메모리 요청 제한은 프로세스별로 독립
- 토큰을 Compose 실행 인자에 두므로 프로세스 목록 노출 가능성 (로컬 실험 한정)
- healthcheck는 인증 예외로 공개

## 남은 한계

- OAuth2·mTLS·사용자별 권한 0건
- 다중 인스턴스 요청 제한 공유 0건
- 토큰 회전·만료 0건
- 감사 로그 보존·검색 0건

## 재현 조건

- 커밋: 이 ADR과 같은 PR
- 명령: `cd target-system/external/mcp-catalog && uv run --locked pytest -q`, `cd target-system && ./gradlew :services:tool-runtime:test --tests '*McpClientTests'`
- 설정: `CATALOG_API_TOKEN`, `CATALOG_RATE_LIMIT_PER_MINUTE`, tool-runtime `mcp-clients[0].authorization`
- 환경: Python 3.12+, JDK 21, Docker Compose

## 결정 승인

소유자 승인 (2026-12-08): 구현과 검증 완료로 승인.

## 추가 검증

- 잘못된 토큰·누락 토큰 모두 401
- 요청 제한은 클라이언트 키별 독립
- 공백 authorization 설정은 null로 정규화
- Compose 구문 검사 통과
- 토큰 불일치 시 원격 툴 미발견·로컬 툴 유지
