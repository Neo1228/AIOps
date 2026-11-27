---
description: 장애 대상 시스템·계약·인프라의 대체 구현 표현(mock, fake, stub, dummy) 감지
condition: "(?i)\\b(mock|fake|stub|dummy)"
scope: "tool:edit(target-system/**/src/main/**), tool:write(target-system/**/src/main/**), tool:edit(target-system/external/**/src/**), tool:write(target-system/external/**/src/**), tool:edit(target-system/**/Dockerfile*), tool:write(target-system/**/Dockerfile*), tool:edit(target-system/**/pyproject.toml), tool:write(target-system/**/pyproject.toml), tool:edit(contracts/**), tool:write(contracts/**), tool:edit(infra/**), tool:write(infra/**)"
interruptMode: tool-only
repeatMode: always
---

대체 구현 표현 감지.

- 외부 의존은 실제 구현 우선, 테스트 코드 안의 테스트 대역만 허용
- LLM은 실제 로컬 모델(호스트 Ollama, OpenAI 호환 API). `llm-provider`(`target-system/external/llm-provider/`)는 장애 주입 담당 실제 프록시, 도구(tool-runtime)도 실제 동작 구현
- 테스트 대역은 구현 방식 이름: `InMemory*`, `Fixed*`, `Recording*`
- 테스트 코드 경로(`src/test/**`, `tests/**`)는 감지 범위 밖
