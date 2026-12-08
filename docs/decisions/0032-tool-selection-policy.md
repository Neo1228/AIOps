---
id: ADR-0032
title: 입력 의도 기반 도구 선택 정책
status: accepted
tech: []
date: 2026-12-08
phase: P17
supersedes:
---

## 문제

- 산술·시간 의도가 없는 입력에서도 모델이 calculator·current_time을 호출해 불필요 도구 실행이 발생
- 반대로 영어 산술 표현(`12 times 7`)은 계산기 필요 판정에서 누락

## 기존 방식

- `ArithmeticToolPolicy`: 산술 입력에서 calculator 외 도구 호출 거부
- 계산기·시간 도구의 역방향 차단 0건
- 리마인더 1회

## 측정 근거

- 정책 전: OpenAI 도구 준수 9/12, `no-tool` 50% (EXP-0050)
- 정책 후: 12/12, `no-tool` 100% (EXP-0052)
- 정확도 100% 유지

## 요구사항

- 산술·시간 의도 없는 calculator·current_time 호출 차단
- 영어 산술 표현 인식
- 정책 거절은 모델에 도구 오류로 반환, Run 지속

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | L1 입력 휴리스틱 + 도구 정책 체인 |
| 하위·대체 기술과 검토한 대안 | L0 프롬프트 안내만 사용은 무시 가능. L1 정책은 규칙 기반·결정적. 모델 기반 의도 분류는 추가 호출·지연. L1을 먼저 적용하고 오탐률을 측정 |
| 상향 조건 | 정당한 도구 사용 거부 2회 이상, 다국어·복합 의도에서 오탐 증가 시 모델 기반 의도 분류 검토 |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| 프롬프트 안내만 | 추가 코드 0건 | 모델 무시 | 정책 전 75% |
| 규칙 기반 정책 | 결정적·비용 0 | 표현 범위 제한 | 100% (12/12) |
| 모델 의도 분류 | 표현 유연 | 호출 비용·지연 | 미측정 |

## 선정 이유

- 기존 `ToolPolicyChain`에 정책 하나를 추가하는 작은 변경
- 프로브 기준 도구 준수 75% → 100%, 정확도 유지

## 도입 결과

- `ToolSelectionPolicy`: 의도 없는 calculator·current_time 거부
- `ToolUseHeuristics`: 영어 산술 표현 추가
- 리마인더 1회 유지
- `ToolSelectionPolicyTests` 3건, OpenAI 12요청 100%

## 트레이드오프

- 정당한 계산기 사용 거부 가능성. 입력에 `계산기`·`calculator`가 있으면 허용
- 정책 거절 시 모델 호출 1회 추가 가능
- p50 1978.8 → 2336.3 ms

## 남은 한계

- 다국어·복합 의도·암묵적 산술 미지원
- 정책 오탐률 자동 측정 0건
- 사건당 2회, 단일 모델

## 재현 조건

```bash
python3 experiments/tools/tool_call_probe.py \
  --out experiments/runs/tool-quality-openai-policy-20261208.json --runs 2
cd target-system
./gradlew :services:agent-orchestrator:test \
  --tests '*ToolSelectionPolicyTests' --tests '*ToolPolicyChainTests' --console=plain
```
