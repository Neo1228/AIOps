---
id: ADR-0027
title: 외부 에이전트 프레임워크 재사용 — AgentScope 인터셉터 패턴 이식, 전체 도입 보류
status: accepted
tech: []
date: 2026-12-08
phase: P17
supersedes:
---

## 문제

- 에이전트 도구 정책·캐시·리마인더를 사가에 직접 추가하면서 정책 검사 코드 증가.
- 외부 프레임워크를 전면 도입하면 코드는 줄지만, DB 상태 머신·장애 주입·측정 통제가 프레임워크 동작에 종속.
- 후보마다 라이선스·언어·UI 포함 여부가 달라 “전부 복사”는 법적·구조적 위험 존재.

## 기존 방식

- `AgentRunSaga`가 허용 목록·산술 선택 차단·중복 캐시·리마인더를 직접 검사
- 외부 프레임워크 의존성 0건, 모든 상태 전이를 DB 조건부 UPDATE로 관리

## 측정 근거

| 항목 | 값 | 출처 |
| --- | --- | --- |
| 후보 라이선스 | Apache-2.0 3, MIT 2, NOASSERTION 3 | GitHub license API |
| 도구 정책 코드 | 사가 내 분기 2곳 + 패턴 상수 | 변경 전 `AgentRunSaga` |
| 이식 후 | 정책 인터페이스·체인·휴리스틱 분리, 사가 분기 1곳 | 이 ADR 구현 |
| 프레임워크 전면 도입 비용 | 상태·도구·계측 어댑터 재작성, 미측정 | — |

## 요구사항

- Apache-2.0/MIT 호환 범위에서만 코드를 이식하고 출처·라이선스 기록
- 정책 검사 순서·확장 지점을 인터페이스로 분리.
- 기존 사가 상태·계약·장애 주입 동작 변경 0건.
- 새 런타임·인프라 의존성 0건

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 자체 사가 + 정책 코드 인라인 |
| 하위·대체 기술과 검토한 대안 | (1) 전체 프레임워크 도입: 상태·계측 이중화, 라이선스·스택 혼합. (2) 코드 대량 복사: 유지보수·라이선스 위험. (3) 호환 라이선스 소형 패턴 이식(채택): 정책 인터셉터만 분리. (4) 현상 유지: 정책 추가 시 사가 비대 |
| 상향 조건 | 정책 5개 이상 또는 도구 실행 훅이 3곳 이상 필요해지면 프레임워크 어댑터 계층 검토. Python 분석 계층에서 그래프 분기가 2단계 이상 늘면 LangGraph ADR 검토 |

## 기술 후보

| 후보 | 라이선스 | 판정 |
| --- | --- | --- |
| AgentScope Java | Apache-2.0 | 인터셉터 개념 이식 |
| Agno | Apache-2.0 | 도구 훅 개념 참고, 코드 미복사 |
| Spring AI Alibaba | Apache-2.0 | ToolCallback·재시도 개념 참고 |
| LangGraph | MIT | 그래프·체크포인트 개념 참고, 자체 상태 머신 유지 |
| LibreChat | MIT | Node UI 서비스, 제외 |
| Dify | NOASSERTION | 코드 복사 제외 |
| Open WebUI | NOASSERTION | 코드 복사 제외 |
| Mastra | NOASSERTION | TS 스택, 코드 복사 제외 |

## 선정 이유

- 정책 검사는 사가의 동기 실행에 그대로 맞고, 인터셉터 순서 개념만으로 확장 지점 확보.
- 프레임워크 전면 도입은 실험 통제(장애·도구 정책·쿼터)를 프레임워크 내부 위임.
- 라이선스가 명확한 Apache-2.0 코드만 고지와 함께 이식.

## 도입 결과

- `ToolCallPolicy`·`ToolPolicyChain`·`ArithmeticToolPolicy`·`ToolUseHeuristics` 추가.
- `AgentRunSaga`의 산술 선택 차단이 정책 체인 호출로 대체. 동작·오류 코드 동일.
- `third_party/README.md`, `NOTICE`에 출처·라이선스 기록.

## 트레이드오프

- 인터페이스·체인 계층 소폭 증가.
- 프레임워크의 체크포인트·시각화·UI 이점 미확보.

## 남은 한계

- Python 분석 계층의 프레임워크 재사용은 미착수.
- AgentScope의 Reactor 기반 실행·취소·스트리밍은 미이식.
- Dify·Open WebUI·Mastra 라이선스 조건 검토는 법무 확인 전 보류.

## 재현 조건

```bash
cd target-system && ./gradlew :services:agent-orchestrator:test --tests '*AgentRunSagaTests'
make check
```
