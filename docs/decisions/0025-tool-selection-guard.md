---
id: ADR-0025
title: 산술 입력의 calculator 도구 선택 강제
status: accepted
tech: []
date: 2026-12-08
phase: P17
supersedes:
---

## 문제

- 산술 입력에서 모델이 knowledge_search를 선택 사례 존재(EXP-0041 divide-by-zero 1건).
- 도구 설명·리마인더만으로는 잘못된 도구 선택 차단 미흡.

## 기존 방식

- 모델이 선택한 도구를 그대로 실행 (허용 목록 검증만)
- 산술 리마인더는 도구 누락 시에만 동작

## 측정 근거

| 항목 | 값 | 출처 |
| --- | --- | --- |
| divide-by-zero 도구 준수 | 2/3 → 3/3 | EXP-0042 |
| 응답 정확 | 18/18 | EXP-0042 |
| 기대·금지 도구 준수 | 15/18 | EXP-0042 |

- 남은 실패는 리마인더 1회로 교정되지 않은 도구 누락·불필요 호출.

## 요구사항

- 산술 패턴이 입력에 있고 calculator가 허용된 경우, calculator 외 도구 호출을 실행하지 않고 오류 결과를 모델에 전달
- 오류 코드는 계약에 추가: `TOOL_SELECTION_REJECTED`
- 계산기 도구 설명에 “모든 산술, knowledge_search 사용 금지” 명시
- 새 의존성·인프라 0건

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 모델 선택 신뢰 + 사후 리마인더 |
| 하위·대체 기술과 검토한 대안 | (1) 도구 설명만: 선택 오류 잔존. (2) 리마인더만: 이미 선택한 잘못된 도구 실행 차단 미흡. (3) 사가 사전 차단(채택): 실행 전 거부, 오류 결과로 모델 재선택 유도. (4) `tool_choice` 강제: 모든 산술에 단일 도구 지정은 다도구 질의 제약 |
| 상향 조건 | 사전 차단 후에도 잘못된 선택이 20% 이상이면 모델별 도구 선택 정책·`tool_choice` 도입 검토 |

## 기술 후보

| 후보 | 판단 |
| --- | --- |
| 사가 사전 차단 | 채택. 결정적, 계약 오류 코드 재사용 |
| 도구 설명 강화 | 보조. 단독 불충분 |
| 모델 프롬프트 | 보조. 단독 불충분 |

## 선정 이유

- 잘못된 도구를 실행하지 않아 부작용·불필요 조회 차단.
- 모델은 오류 결과를 받고 올바른 도구를 재선택 기회 확보.
- 기존 도구 허용 목록·오류 전달 구조 그대로 사용.

## 도입 결과

- divide-by-zero 산술에서 knowledge_search 호출이 차단되고 calculator로 재선택(3/3).
- two-step 산술 2/3, 시간 2/3, no-tool 2/3로 일부 누락·불필요 호출 잔존.
- 지연 p50 2,803ms (표본 18건, 변동).

## 트레이드오프

- 모델 재선택으로 모델 호출 1회 증가 가능.
- 산술 패턴 오탐 시 정상 도구 호출 차단 가능(현재 정규식 범위 한정).

## 남은 한계

- 리마인더 1회 제한으로 완고한 누락 잔존.
- 불필요 calculator 호출(비산술)은 차단 0건.
- 산술 패턴이 모든 자연어 표현 포괄 0건.

## 재현 조건

```bash
cd target-system && ./gradlew :services:agent-orchestrator:test --tests '*AgentRunSagaTests'
make up && make llm-up && make exp-preflight
python3 experiments/tools/tool_call_probe.py --runs 3 \
  --out experiments/runs/tool-quality-selection.json
```

## 개정 (2026-12-08): 입력 의도 기반 역방향 차단

- 추가: `ToolSelectionPolicy`가 산술·시간 의도 없는 calculator·current_time 호출을 거부 (ADR-0032).
- 영어 산술 표현(`times` 등)을 `ToolUseHeuristics`에 추가.
- 결과: OpenAI 프로브 도구 준수 75% → 100%, 정확도 100% 유지 (EXP-0050·0052).
- 남은 한계: 다국어·복합 의도, 정책 오탐률 자동 측정.
