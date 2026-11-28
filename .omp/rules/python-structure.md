---
description: Python 패키지 구조, 이름, 값 객체, 테스트 규칙 요약 (design-conventions §2.3, §3, §8, §9)
globs: ["**/*.py", "**/pyproject.toml"]
---

# Python 구조 규칙

원문: `docs/guides/design-conventions.md` §2.3, §3, §8, §9. 이름 근거: `docs/guides/naming-reference.md`. 원문과 다르면 원문 우선.

| 항목 | 규칙 |
|---|---|
| 레이아웃 | `src/<package>/`, `uv` 관리, 의존성은 `pyproject.toml` + `uv.lock` |
| 계층 | 모듈 서너 개 초과 시 `domain/`, `application/`, `adapters/`. 작은 서비스(`target-system/external/llm-provider/`)는 평평한 구조 허용 |
| 의존 방향 | `adapters → application → domain` |
| 값 객체 | `@dataclass(frozen=True)`, 생성 시 검증 |
| 조회 | 부재 가능 조회는 `find_*`(→ `None`), 반드시 있는 조회는 `get_*`(→ 예외) |
| 금지 이름 | 타입: `Manager`, `Helper`, `Util(s)`, `Processor`, `Data`, `Info`, `Item`, `Object`, `Impl`, `Wrapper`, 접두 `Common` 등 §3.2 목록. 패키지: `support`, `common(s)`, `util(s)`, `helper(s)`, `misc` (guardrails `check_naming`) |
| 테스트 | `test_<대상>.py`, `test_<행동>_when_<조건>` |
| 외부 의존 | 실제 구현 우선, 테스트 코드 안의 테스트 대역만 허용. 테스트 대역은 구현 방식 이름(`InMemory*`, `Fixed*`, `Recording*`) |

## Incident Intelligence (`intelligence/`, Phase 1부터)

- 패키지 `incident_intelligence`, 기능 패키지는 §9 목록 기준
- LLM 호출 코드는 `adapters/` 한정. 정규화·중복 제거·권한 검증·근거 ID 검증은 일반 코드 (R5)
- `evaluation/` import·경로 참조 금지 (R4)
- 비교 실험 대상은 전략 인터페이스(§3.3(c))

## 장애 주입 코드

- 스위치 이름은 메커니즘 기준, 시나리오 ID 금지 (R4)
- 해제(reset)와 자동 만료(TTL) 필수 (R6)
