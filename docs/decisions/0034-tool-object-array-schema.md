---
id: ADR-0034
title: 툴 입력 객체 배열 — InputProperty.itemProperties와 입력 검증 API
status: accepted
tech: []
date: 2026-12-08
phase: Phase 16
supersedes:
---

## 문제

- tool-runtime 입력 스키마는 배열 항목을 원시 타입만 지원해 `expressions: [{expression, label}]` 형태를 표현 불가
- 배열 항목 객체를 검증하지 못하면 배치 입력 툴은 `List<Map>`을 무검증으로 받거나 툴별 수동 검증을 중복 구현해야 함
- MCP 원격 툴의 객체 배열 스키마를 로컬 `InputSchema`로 옮기면 툴의 조용한 제외
- 실행 없이 입력만 확인할 경로가 없어 호출 측이 실행 실패로만 스키마 오류 확인

## 기존 방식

- `InputProperty`는 `itemType` 하나만 가짐
- `InputSchema.checkArray`는 `checkPrimitive`만 호출하고 `ARRAY`·`OBJECT` 항목을 거절
- MCP `property` 매핑은 배열 항목 `type=object`에서 `null`을 반환해 툴을 제외
- 입력 검증은 `POST /v1/tool-executions` 실행 경로에서만 수행

## 측정 근거

- 기존 `InputSchemaTests`는 원시 배열·중첩 객체만 검증 (객체 배열 0건)
- MCP `McpClientTests`의 `bad` 툴은 `items.type=object`라 발견 목록에서 제외
- 실행 전 검증 API의 호출 지연은 미측정
- 기준선: `cd target-system && ./gradlew :services:tool-runtime:test`

## 요구사항

- 배열 항목 객체의 속성·필수 여부·기본값·중첩 객체·중첩 배열 검증
- 오류 위치는 `arguments.items[0].name`처럼 항목 인덱스 포함
- JSON Schema 노출은 `items.type=object`, `items.properties`, `additionalProperties=false`
- MCP 원격 툴의 객체 배열 스키마 매핑
- 실행 없이 검증·기본값 적용 결과를 반환하는 API
- 객체 배열 입력의 실제 사용 툴 1종

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 입력 검증 직접 구현 유지. ADR-0007의 상향 조건(배열·중첩 객체) 일부 충족, 그러나 `oneOf`·`anyOf`·조건부 스키마는 미사용 |
| 하위·대체 기술과 검토한 대안 | (1) 툴별 수동 검증: 툴 1종 추가마다 검증 코드 중복, 스키마 노출과 검증 규칙 불일치 위험 → 기각. (2) `List<Map>` 무검증: 잘못된 항목이 실행 중간 실패, 부분 실행·오류 위치 불명확 → 기각. (3) 범용 JSON Schema 라이브러리: 전체 키워드 지원 대신 의존성·오류 메시지 변환 추가, 현재 키워드 부분 집합으로 충분 → 보류 |
| 상향 조건 | `oneOf`·`anyOf`·조건부 스키마 또는 배열 항목 원시 배열이 필요해지면 범용 라이브러리 재검토. 원격 MCP 툴 100종 초과로 매핑 유지보수가 반복되면 스키마 변환기 분리 검토 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| `itemProperties` 재귀 스키마 (선택) | 기존 `InputSchema` 규칙 재사용, 오류 경로 일관, 의존성 부재 | 지원 키워드 부분 집합 유지 | EXP-0063 |
| 툴별 수동 검증 | 구현 자유도 | 중복·불일치 | 미해당 |
| 범용 JSON Schema 라이브러리 | 전체 키워드 | 의존성·메시지 변환 | 미도입 |
| 검증 API 미추가 | 변경 최소 | 실행 전 검증 불가 | 미해당 |

## 선정 이유

- `InputProperty.itemProperties`가 배열 항목 객체 스키마를 보유하고, `InputSchema.checkArray`가 `new InputSchema(itemProperties).validate`로 재귀 검증
- 배열은 정확히 하나의 항목 스키마(`itemType` 또는 `itemProperties`)만 허용
- `evaluate_expressions`가 객체 배열 입력을 실제 사용 (항목별 성공·실패 반환)
- 검증 API는 실행 경로와 같은 `InputSchema.validate`를 호출해 규칙 이원화 방지
- MCP 매핑은 `items.type=object`일 때 `properties`·`required`를 재귀 변환

## 도입 결과

| 검사 | 명령 | 결과 |
| --- | --- | --- |
| 툴 단위·slice·계약 | `cd target-system && ./gradlew :services:tool-runtime:test` | 통과 |
| 객체 배열 스키마 | `InputSchemaTests` | 객체 배열·중첩 경로·기본값·오류 경로 통과 |
| 배치 툴 | `ExpressionBatchToolTests` | 3건 중 1건 실패 시 `succeeded=2`, `failed=1` |
| 검증 API | `ToolInputValidationControllerTests` | 200·400·404·422 경로 통과 |
| MCP 매핑 | `McpClientTests` | 객체 배열 `rows` 매핑·중첩 오류 통과 |

- 입력 검증 API와 배치 툴의 지연 분포는 미측정

## 트레이드오프

- 스키마 키워드가 늘어날 때마다 직접 구현 유지보수 필요
- 객체 배열 항목마다 `InputSchema` 객체 생성으로 검증 비용 증가 (입력 항목 상한으로 완화)
- `evaluate_expressions`는 에이전트 허용 목록에 추가하지 않아 모델 선택률은 미검증

## 남은 한계

- 배열 항목이 다시 원시 배열인 형태 미지원
- `oneOf`·`anyOf`·조건부 스키마 미지원
- 검증 API 지연·처리량 미측정
- `evaluate_expressions`의 에이전트 도구 선택률 미측정

## 재현 조건

- 커밋: 이 ADR과 같은 PR
- 명령: `cd target-system && ./gradlew :services:tool-runtime:test`
- 계약: `contracts/http/tool-runtime.openapi.yaml` (`validateToolInput`)
- 환경: JDK 21, 외부 서비스 의존 부재

## 결정 승인

소유자 승인 (2026-12-08): 구현과 검증 완료로 승인.
