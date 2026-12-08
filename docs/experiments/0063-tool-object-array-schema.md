# EXP-0063: 툴 입력 객체 배열과 입력 검증 API

- 날짜: 2026-12-08
- Phase / 작업: 툴 스키마 확장
- 대상: `InputSchema`, `evaluate_expressions`, `POST /v1/tools/{tool_name}/validate`

## 질문

- 배열 항목이 객체인 툴 입력 검증 가능 여부
- 객체 배열 안의 중첩 객체·배열·기본값을 재귀 검증하는가
- 실행 없이 입력만 검증하는 API가 같은 규칙을 적용하는가
- MCP 원격 툴의 객체 배열 스키마의 로컬 스키마 매핑 가능 여부

## 원시 데이터

- `target-system/services/tool-runtime/build/test-results/test/`
- `InputSchemaTests`, `ExpressionBatchToolTests`, `ToolInputValidationControllerTests`, `McpClientTests`
- 계약: `contracts/http/tool-runtime.openapi.yaml` (`validateToolInput`)

## 재현 명령

```bash
cd target-system
./gradlew :services:tool-runtime:test --console=plain
./gradlew :services:tool-runtime:test --tests '*InputSchemaTests' --tests '*ExpressionBatchToolTests' --tests '*ToolInputValidationControllerTests' --tests '*McpClientTests' --console=plain
```

## 결과

| 항목 | 결과 |
| --- | --- |
| 객체 배열 검증 | `items[0].name` 경로로 오류 보고 |
| 중첩 객체·배열 | 객체 안 객체 배열, 객체 배열 안 배열 검증 |
| 기본값 | 객체 배열 항목의 선택 속성 기본값 적용 |
| JSON Schema | `items.type=object`, `items.properties`, `minItems`·`maxItems` |
| 검증 API | 200, 404, 422, 400 경로 |
| MCP 매핑 | 원격 객체 배열 → `itemProperties` |
| 배치 툴 | 3개 식 중 1개 실패 시 `succeeded=2`, `failed=1` |
| 전체 툴 테스트 | `:services:tool-runtime:test` 통과 |

## 해석

- `InputProperty.itemProperties`: 배열 항목 객체 스키마 표현
- `InputSchema`: 중첩 객체·배열·기본값에 같은 검증 규칙 적용
- 입력 검증 API: 실행 경로와 같은 스키마 사용
- `evaluate_expressions`: 객체 배열 입력의 실제 사용 예

## 한계

- 배열 항목이 다시 원시 배열인 형태(`array of array`)는 미지원
- `oneOf`·`anyOf`·조건부 스키마 미지원
- `evaluate_expressions`의 에이전트 선택률 미측정
- 검증 API 지연 분포 미측정
