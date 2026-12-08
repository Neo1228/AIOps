# 에이전트 프레임워크 재사용

외부 프레임워크는 **전면 도입하지 않고**, 라이선스가 호환되는 작은 구성요소만 이식한다 (ADR-0027).

## 후보 판정

| 프로젝트 | 라이선스 | 처리 |
| --- | --- | --- |
| AgentScope Java | Apache-2.0 | 도구 인터셉터 패턴 이식 |
| Agno | Apache-2.0 | 도구 훅 개념 참고 |
| Spring AI Alibaba | Apache-2.0 | ToolCallback·재시도 개념 참고 |
| LangGraph | MIT | 그래프·체크포인트 개념 참고 |
| LibreChat | MIT | Node UI, 제외 |
| Dify | NOASSERTION | 코드 복사 금지 |
| Open WebUI | NOASSERTION | 코드 복사 금지 |
| Mastra | NOASSERTION | 코드 복사 금지 |

## 이식 위치

```text
target-system/services/agent-orchestrator/src/main/java/aiops/target/orchestrator/run/application/tool/
  ToolCallPolicy.java      실행 전 정책 인터페이스
  ToolPolicyChain.java     order 내림차순 체인
  ArithmeticToolPolicy.java 산술 입력 calculator 강제
  ToolUseHeuristics.java   산술·시간 패턴
```

## 정책 추가 절차

1. `ToolCallPolicy` 구현, `order()`로 순서 지정 (큰 값이 먼저).
2. `ToolPolicyChain.defaults()`에 등록.
3. 위반 시 `ErrorDetail` 코드를 계약 `ErrorCode`에 추가.
4. 단위 시험: 위반·통과·순서.
5. `make check`.

## 라이선스 규칙

- Apache-2.0/MIT만 코드 이식 가능, `third_party/README.md`와 `NOTICE` 갱신.
- NOASSERTION(Dify·Open WebUI·Mastra)은 코드를 복사하지 않고 설계만 참고.
- 원본 파일을 그대로 넣지 않고, 이 저장소 스타일로 축소·적응한 경우에도 출처 기록.

## 테스트

```bash
cd target-system && ./gradlew :services:agent-orchestrator:test --tests '*AgentRunSagaTests'
make check
```
