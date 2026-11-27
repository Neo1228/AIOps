---
description: HTTP·이벤트 계약(contracts/) 작성 규칙 — 계약 선행, 경로·필드·이벤트·오류 형식, 정답 누설 금지 (design-conventions §5)
globs: ["contracts/**"]
---

# 계약 규칙

원문: `docs/guides/design-conventions.md` §5, `docs/architecture/target-system.md`. 이름·오류 형식의 최종 근거: `docs/guides/naming-reference.md`.

| 대상 | 위치 | 규칙 |
|---|---|---|
| HTTP API | `contracts/http/<service>.openapi.yaml` | 구현보다 먼저 수정. 경로 `/v1/<복수 명사, kebab-case>`, 생성은 `201` + `Location` + `Idempotency-Key` |
| 상태 전이 API | 같은 파일 | CRUD로 표현 불가한 전이는 하위 리소스 `POST` |
| JSON 필드 | 공통 | `snake_case`, 시각 ISO-8601 UTC, 식별자 UUID 문자열 |
| 이벤트 | `contracts/events/<event-name>.v<N>.schema.json` | 과거형 사건 이름, 공통 필드는 §5.3 기준 |
| 오류 응답 | 모든 HTTP 계약 | RFC 9457 Problem Details(`application/problem+json`) + 확장 `code`·`category`·`request_id`·`trace_id` (`common.yaml` `Problem`). 세부는 §5.4와 naming-reference 기준 |

## 호환성

- 필드 추가: 하위 호환, 같은 버전
- 필드 삭제·의미 변경: 새 버전(`v<N+1>`) 파일
- 오류 코드: 한 번 정한 뒤 변경 금지

## 금지

- 시나리오 ID(S01~S14), 시나리오 낱말, 원인 라벨 (R4)
- 대체 구현 표현(mock, fake, stub, dummy). 외부 의존은 실제 구현, 외부 LLM 제공자 프록시는 `llm-provider`
- 고카디널리티 값이 들어가는 지표 태그 정의

## 변경 순서

1. 계약 수정
2. 영향받는 서비스·소비자 목록 작성
3. 구현과 계약 테스트 수정
