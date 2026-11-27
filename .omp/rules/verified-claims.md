---
description: 근거 없는 통과 주장·측정값 감지 (AGENTS.md R3, R9)
condition: "(?i)(pass|passed|passing|green|succeed|success|통과|성공|완료|\\d+(\\.\\d+)?\\s?(ms|s|%|초|건|배|rps|qps))"
question: "Does the reply claim that tests/checks pass, or state a measured number, without the command output from this session that supports it?"
scope: "text"
repeatMode: after-gap
---

근거 없는 주장 감지 (AGENTS.md R3, R9).

- 통과 주장에는 이번 세션의 실행 명령과 결과 출력 필요
- 측정값에는 원시 결과 경로와 재현 명령 필요. 미측정 값은 "가정"·"목표"
- 실행하지 못한 검사는 미실행으로 명시
