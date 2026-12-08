# 외부 에이전트 프레임워크 재사용 기록

2026-12-08 기준 후보 8개의 라이선스·스택 적합성을 확인하고, **호환 라이선스의 작은 구성요소만 이식**했다. 대량 코드 복사는 하지 않는다.

| 프로젝트 | 라이선스 | 스택 | 판정 | 반영 |
| --- | --- | --- | --- | --- |
| Agno + AgentOS | Apache-2.0 | Python | 참고 | 도구 훅·정책 분리 개념 |
| LibreChat | MIT | Node/React | 제외 | UI 서비스, Java/Python 스택과 불일치 |
| Spring AI Alibaba | Apache-2.0 | Java/Spring | 참고 | ToolCallback·재시도 개념 |
| Dify | NOASSERTION(추가 조건) | Python/Next.js | 코드 복사 제외 | 라이선스 조건 확인 전 이식 금지 |
| Open WebUI | NOASSERTION(브랜딩 조건) | Python/Svelte | 코드 복사 제외 | UI 서비스 |
| AgentScope Java | Apache-2.0 | Java | **이식** | 도구 인터셉터 아이디어·순서 규약 |
| Mastra | NOASSERTION | TypeScript | 코드 복사 제외 | 스택 불일치 |
| LangGraph + Agent Chat UI | MIT | Python/TS | 참고 | 그래프·체크포인트 개념, 자체 상태 머신 유지 |

## 이식 상세

- `target-system/services/agent-orchestrator/.../run/application/tool/`
  - `ToolCallPolicy`·`ToolPolicyChain`: AgentScope Java `ToolCallInterceptor`(Apache-2.0)의 실행 전 인터셉터·order 규약을 동기 사가에 맞게 축소.
  - `ArithmeticToolPolicy`·`ToolUseHeuristics`: 이 저장소 실험(EXP-0040~0042)에서 도출한 산술·시간 정책.
- 원본은 Reactor `Mono` 기반, 이 저장소는 블로킹 사가라 `Optional<ErrorDetail>`로 단순화했다. 원본 파일을 그대로 복사하지 않았다.

## 라이선스 준수

- Apache-2.0: `third_party/agentscope-java/NOTICE`에 저작권·라이선스 고지.
- MIT(Agno·LangGraph): 코드 복사 없이 개념 참고.
- NOASSERTION(Dify·Open WebUI·Mastra): 코드 복사 금지, 설계 비교만.
